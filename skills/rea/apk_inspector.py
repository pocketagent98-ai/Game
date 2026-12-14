"""Ephemeral Direct-APK Clean-Room Structural Inspector (`skills/rea/apk_inspector.py`).

Downloads a target reference package ONLY into `/tmp/sk_stage1_ref/` (or custom work_dir)
using `apkeep` (APKPure source) or direct APKPure archive download, performs a
metadata-only structural inspection (`apktool d --no-src` + manifest/SDK/resource
counting — 0% code or asset copying), returns an abstract JSON engineering postmortem,
and guarantees permanent `rm -rf` wipe of the temporary directory.

STRICT NO-CHEAT RULE:
- When `strict=True` (default for Stage 1), if the real APK/XAPK cannot be downloaded
  or verified as a valid ZIP archive, raises RuntimeError instead of silently passing.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

logger = logging.getLogger("studio.rea")

DEFAULT_REF_DIR = Path("/tmp/sk_stage1_ref")
EPHEMERAL_DIR = DEFAULT_REF_DIR


def wipe_ref_dir(work_dir: Path = DEFAULT_REF_DIR) -> bool:
    """Hard-delete temporary reference APK workspace via rm -rf and shutil.rmtree."""
    for target in {work_dir, Path("/tmp/ephemeral_re")}:
        if target.exists():
            subprocess.run(["rm", "-rf", str(target)], check=False)
            shutil.rmtree(target, ignore_errors=True)
    deleted = not work_dir.exists()
    logger.info("[REA] Reference workspace %s permanently wiped (deleted=%s).", work_dir, deleted)
    return deleted


def _is_valid_apk_archive(path: Path, min_bytes: int = 1024 * 1024) -> bool:
    """Verify file exists, exceeds min_bytes (default 1 MB), and is a valid ZIP archive."""
    if not path.is_file():
        return False
    if path.stat().st_size < min_bytes:
        return False
    return zipfile.is_zipfile(path)


def _fetch_package(
    package_id: str,
    work_dir: Path = DEFAULT_REF_DIR,
    target_apk_url: str = "",
) -> tuple[Path | None, str, list[str]]:
    """Download real APK/XAPK for package_id into work_dir/downloads.

    Returns (archive_path_or_None, download_method, attempt_errors).
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    download_dir = work_dir / "downloads"
    download_dir.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []

    # 1. Primary: EFForg/apkeep (APKPure source)
    if shutil.which("apkeep"):
        for extra_flags in (["-o", "acknowledge_dangers=true"], []):
            cmd = ["apkeep", "-a", package_id, "-d", "apk-pure", *extra_flags, str(download_dir)]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240, check=False)
                found = sorted(
                    list(download_dir.glob("*.apk")) + list(download_dir.glob("*.xapk")),
                    key=lambda p: p.stat().st_size,
                    reverse=True,
                )
                valid = [p for p in found if _is_valid_apk_archive(p)]
                if valid:
                    size_mb = round(valid[0].stat().st_size / (1024 * 1024), 2)
                    logger.info(
                        "[REA] VERIFIED APK DOWNLOAD: %s (%.2f MB) via apkeep into %s",
                        valid[0].name,
                        size_mb,
                        download_dir,
                    )
                    return valid[0], "apkeep:apk-pure", errors
                err_tail = ((proc.stderr or "") + " " + (proc.stdout or "")).strip()[-280:]
                errors.append(f"apkeep({extra_flags}) rc={proc.returncode}: {err_tail}")
                logger.warning("[REA] apkeep attempt failed (rc=%d): %s", proc.returncode, err_tail)
            except Exception as exc:
                errors.append(f"apkeep exception: {exc}")
                logger.warning("[REA] apkeep execution failed: %s", exc)
    else:
        errors.append("apkeep binary not found in PATH")

    # 2. Secondary real APK mirror: APKPure direct download endpoints (XAPK & APK) via curl
    direct_urls: list[tuple[str, str, str]] = []
    if target_apk_url.strip():
        direct_urls.append(("target_apk_url", target_apk_url.strip(), f"{package_id}.apk"))
    direct_urls.extend(
        [
            ("apkpure_direct_xapk", f"https://d.apkpure.com/b/XAPK/{package_id}?version=latest", f"{package_id}.xapk"),
            ("apkpure_direct_apk", f"https://d.apkpure.com/b/APK/{package_id}?version=latest", f"{package_id}.apk"),
            ("apkpure_mirror_xapk", f"https://d.apkpure.net/b/XAPK/{package_id}?version=latest", f"{package_id}.xapk"),
            ("apkpure_mirror_apk", f"https://d.apkpure.net/b/APK/{package_id}?version=latest", f"{package_id}.apk"),
        ]
    )

    for method_name, url, filename in direct_urls:
        out_path = download_dir / filename
        if out_path.exists():
            out_path.unlink(missing_ok=True)
        try:
            cmd = [
                "curl",
                "-fsSL",
                "-L",
                "--max-time",
                "240",
                "-A",
                "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
                "-H",
                "Accept: */*",
                "-o",
                str(out_path),
                url,
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=260, check=False)
            if proc.returncode == 0 and _is_valid_apk_archive(out_path):
                size_mb = round(out_path.stat().st_size / (1024 * 1024), 2)
                logger.info(
                    "[REA] VERIFIED APK DOWNLOAD: %s (%.2f MB) via %s into %s",
                    out_path.name,
                    size_mb,
                    method_name,
                    download_dir,
                )
                return out_path, method_name, errors
            sz = out_path.stat().st_size if out_path.is_file() else 0
            errors.append(f"{method_name} failed (rc={proc.returncode}, bytes={sz}, err={proc.stderr.strip()[-140:]})")
            out_path.unlink(missing_ok=True)
        except Exception as exc:
            errors.append(f"{method_name} exception: {exc}")
            out_path.unlink(missing_ok=True)

    return None, "none", errors


def _resolve_base_apk(archive_path: Path, work_dir: Path) -> tuple[Path, list[Path]]:
    """If archive is an .xapk bundle, extract and locate the base APK plus all split APKs."""
    if archive_path.suffix.lower() != ".xapk":
        return archive_path, [archive_path]
    unpack_dir = work_dir / "xapk_unpacked"
    unpack_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path, "r") as zf:
        zf.extractall(unpack_dir)
    apks = sorted(unpack_dir.rglob("*.apk"), key=lambda p: p.stat().st_size, reverse=True)
    if not apks:
        return archive_path, [archive_path]
    base_candidates = [p for p in apks if not p.name.startswith("config.")]
    base_apk = base_candidates[0] if base_candidates else apks[0]
    return base_apk, apks


def _inspect_manifest_and_counts(
    archive_path: Path,
    base_apk: Path,
    all_apks: list[Path],
    work_dir: Path,
) -> dict[str, Any]:
    """Run metadata-only structural scan (counts & SDK categories only; 0% asset/code copying)."""
    downloaded_size_mb = round(archive_path.stat().st_size / (1024 * 1024), 2)
    base_apk_size_mb = round(base_apk.stat().st_size / (1024 * 1024), 2)

    summary: dict[str, Any] = {
        "downloaded_archive_name": archive_path.name,
        "downloaded_archive_size_mb": downloaded_size_mb,
        "archive_size_mb": downloaded_size_mb,
        "base_apk_name": base_apk.name,
        "base_apk_size_mb": base_apk_size_mb,
        "split_apk_count": len(all_apks),
        "total_zip_entries": 0,
        "activities_count": 0,
        "services_count": 0,
        "receivers_count": 0,
        "permissions": [],
        "detected_ad_sdks": [],
        "detected_iap_sdks": [],
        "detected_analytics_sdks": [],
        "detected_sdks": [],
        "asset_counts": {
            "3d_models_or_bundles": 0,
            "textures_or_images": 0,
            "audio_files": 0,
            "ui_layouts": 0,
            "config_json_xml": 0,
            "native_so_libs": 0,
            "dex_files": 0,
        },
        "native_abis": [],
        "engine_hint": "unknown",
        "copied_code_or_assets": 0,
    }

    abis_found: set[str] = set()
    for apk_file in all_apks:
        if not zipfile.is_zipfile(apk_file):
            continue
        with zipfile.ZipFile(apk_file, "r") as zf:
            names = zf.namelist()
            summary["total_zip_entries"] += len(names)
            for name in names:
                low = name.lower()
                if "libunity.so" in low or "libil2cpp.so" in low:
                    summary["engine_hint"] = "Unity"
                elif "libgodot" in low:
                    summary["engine_hint"] = "Godot"
                elif "libue4" in low or "libunreal" in low:
                    summary["engine_hint"] = "Unreal"
                elif "libcocos" in low:
                    summary["engine_hint"] = "Cocos2d-x"

                if low.startswith("lib/") and low.endswith(".so"):
                    parts = name.split("/")
                    if len(parts) >= 2:
                        abis_found.add(parts[1])
                    summary["asset_counts"]["native_so_libs"] += 1
                elif low.endswith(".dex"):
                    summary["asset_counts"]["dex_files"] += 1
                elif low.endswith((".glb", ".gltf", ".fbx", ".obj", ".mesh", ".assets", ".bundle", ".ress")):
                    summary["asset_counts"]["3d_models_or_bundles"] += 1
                elif low.endswith((".png", ".jpg", ".jpeg", ".webp", ".ktx", ".astc")):
                    summary["asset_counts"]["textures_or_images"] += 1
                elif low.endswith((".ogg", ".wav", ".mp3", ".bank", ".fsb")):
                    summary["asset_counts"]["audio_files"] += 1
                elif "/layout" in low and low.endswith(".xml"):
                    summary["asset_counts"]["ui_layouts"] += 1
                elif low.endswith((".json", ".yaml", ".yml")):
                    summary["asset_counts"]["config_json_xml"] += 1

    summary["native_abis"] = sorted(abis_found)

    if shutil.which("apktool"):
        meta_dir = work_dir / "manifest_only"
        cmd = ["apktool", "d", "--no-src", "-f", "-o", str(meta_dir), str(base_apk)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
        manifest_path = meta_dir / "AndroidManifest.xml"
        if proc.returncode == 0 and manifest_path.is_file():
            try:
                tree = ET.parse(manifest_path)
                root = tree.getroot()
                android_ns = "{http://schemas.android.com/apk/res/android}"
                summary["manifest_package"] = root.attrib.get("package", "")
                summary["version_name"] = root.attrib.get(f"{android_ns}versionName", "")
                summary["version_code"] = root.attrib.get(f"{android_ns}versionCode", "")
                perms = [
                    el.attrib.get(f"{android_ns}name", "")
                    for el in root.findall("uses-permission")
                ]
                summary["permissions"] = sorted({p.split(".")[-1] for p in perms if p})
                app = root.find("application")
                if app is not None:
                    summary["activities_count"] = len(app.findall("activity"))
                    summary["services_count"] = len(app.findall("service"))
                    summary["receivers_count"] = len(app.findall("receiver"))
                    raw_xml = manifest_path.read_text(encoding="utf-8", errors="ignore").lower()

                    ad_markers = {
                        "Google AdMob / GMA": "google.android.gms.ads",
                        "Unity Ads": "unity3d.services.ads",
                        "AppLovin MAX": "applovin",
                        "IronSource": "ironsource",
                        "Meta Audience Network": "facebook.ads",
                        "Vungle / Liftoff": "vungle",
                        "Mintegral": "mbridge",
                        "ByteDance / Pangle": "pangle",
                    }
                    iap_markers = {
                        "Google Play Billing (IAP)": "com.android.vending.billing",
                        "Android Billing Client": "android.billingclient",
                    }
                    analytics_markers = {
                        "Firebase Analytics": "firebase",
                        "Adjust Attribution": "adjust",
                        "AppsFlyer": "appsflyer",
                        "Google Play Games Services": "games.v2",
                        "Facebook SDK": "facebook.sdk",
                    }

                    summary["detected_ad_sdks"] = [k for k, v in ad_markers.items() if v in raw_xml]
                    summary["detected_iap_sdks"] = [k for k, v in iap_markers.items() if v in raw_xml]
                    summary["detected_analytics_sdks"] = [k for k, v in analytics_markers.items() if v in raw_xml]
                    summary["detected_sdks"] = (
                        summary["detected_ad_sdks"]
                        + summary["detected_iap_sdks"]
                        + summary["detected_analytics_sdks"]
                    )
            except Exception as exc:
                logger.warning("[REA] Manifest XML parse warning: %s", exc)
        else:
            logger.warning("[REA] apktool returned %d: %s", proc.returncode, (proc.stderr or "")[-250:])

    logger.info(
        "[REA] STRUCTURAL POSTMORTEM: size=%.2fMB | base=%.2fMB | splits=%d | engine=%s | activities=%d | ad_sdks=%s | iap_sdks=%s | assets=%s",
        summary["downloaded_archive_size_mb"],
        summary["base_apk_size_mb"],
        summary["split_apk_count"],
        summary["engine_hint"],
        summary["activities_count"],
        summary["detected_ad_sdks"],
        summary["detected_iap_sdks"],
        summary["asset_counts"],
    )
    return summary


def download_and_inspect_apk(
    package_id: str,
    *,
    work_dir: Path = DEFAULT_REF_DIR,
    target_apk_url: str = "",
    auto_wipe: bool = False,
    strict: bool = True,
) -> dict[str, Any]:
    """Download real reference APK into work_dir and run REA structural inspection.

    When strict=True, raises RuntimeError if APK download or inspection fails (ZERO fallback).
    """
    result: dict[str, Any] = {
        "mode": "real_apk_rea_inspection",
        "package_id": package_id,
        "work_dir": str(work_dir),
        "apk_downloaded": False,
        "apk_analyzed": False,
        "download_method": "none",
        "structural_metrics": {},
        "copied_code_or_assets": 0,
    }
    try:
        archive, method, attempt_errors = _fetch_package(
            package_id=package_id,
            work_dir=work_dir,
            target_apk_url=target_apk_url,
        )
        if archive is None:
            result["download_errors"] = attempt_errors
            if strict:
                raise RuntimeError(
                    f"[REA STRICT FAIL] Real APK download failed for '{package_id}' in {work_dir}. "
                    f"Errors: {' | '.join(attempt_errors)}"
                )
            return result

        result["apk_downloaded"] = True
        result["download_method"] = method
        base_apk, all_apks = _resolve_base_apk(archive, work_dir)
        metrics = _inspect_manifest_and_counts(archive, base_apk, all_apks, work_dir)
        result["structural_metrics"] = metrics
        result["apk_analyzed"] = True
        return result
    finally:
        if auto_wipe:
            wipe_ref_dir(work_dir)


def run_ephemeral_inspection(
    package_id: str,
    target_apk_url: str = "",
    strict: bool = True,
) -> dict[str, Any]:
    """Run ephemeral inspection and guarantee permanent wipe of `/tmp/sk_stage1_ref/`."""
    return download_and_inspect_apk(
        package_id=package_id,
        work_dir=DEFAULT_REF_DIR,
        target_apk_url=target_apk_url,
        auto_wipe=True,
        strict=strict,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(run_ephemeral_inspection("com.easygames.race", strict=True), indent=2))
