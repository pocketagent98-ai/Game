"""Ephemeral Direct-APK Clean-Room Structural Inspector (`skills/rea/apk_inspector.py`).

Downloads a target reference package ONLY into `/tmp/ephemeral_re/` using
`apkeep` (APKPure source) or an optional `target_apk_url`, performs a
metadata-only structural inspection (`apktool d --no-src` + manifest/SDK/resource
counting — never copying code or binary assets), logs transparent verification
metrics, returns an abstract JSON engineering postmortem, and ALWAYS wipes
`/tmp/ephemeral_re/` in a `finally:` block.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

logger = logging.getLogger("studio.rea")

EPHEMERAL_DIR = Path("/tmp/ephemeral_re")


def _wipe_ephemeral() -> None:
    if EPHEMERAL_DIR.exists():
        shutil.rmtree(EPHEMERAL_DIR, ignore_errors=True)
    logger.info("[REA] Ephemeral workspace %s permanently wiped.", EPHEMERAL_DIR)


def _fetch_package(package_id: str, target_apk_url: str = "") -> Path | None:
    EPHEMERAL_DIR.mkdir(parents=True, exist_ok=True)
    download_dir = EPHEMERAL_DIR / "downloads"
    download_dir.mkdir(parents=True, exist_ok=True)

    # 1. Try EFForg/apkeep (APKPure source)
    if shutil.which("apkeep"):
        cmd = [
            "apkeep",
            "-a",
            package_id,
            "-d",
            "apk-pure",
            "-o",
            "acknowledge_dangers=true",
            str(download_dir),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
            if proc.returncode == 0:
                found = sorted(
                    list(download_dir.glob("*.apk")) + list(download_dir.glob("*.xapk"))
                )
                if found:
                    size_mb = round(found[0].stat().st_size / (1024 * 1024), 2)
                    logger.info(
                        "[REA] VERIFIED APK DOWNLOAD: %s (%.2f MB) via apkeep into ephemeral dir.",
                        found[0].name,
                        size_mb,
                    )
                    return found[0]
            else:
                logger.warning("[REA] apkeep returned %d: %s", proc.returncode, proc.stderr[-250:])
        except Exception as exc:
            logger.warning("[REA] apkeep execution failed: %s", exc)

    # 2. Fallback to optional user-provided target_apk_url
    if target_apk_url.strip():
        out_path = download_dir / "reference.apk"
        try:
            req = urllib.request.Request(target_apk_url.strip(), headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                out_path.write_bytes(resp.read())
            if out_path.is_file() and out_path.stat().st_size > 1024:
                size_mb = round(out_path.stat().st_size / (1024 * 1024), 2)
                logger.info("[REA] VERIFIED FALLBACK APK DOWNLOAD: reference.apk (%.2f MB).", size_mb)
                return out_path
        except Exception as exc:
            logger.warning("[REA] Fallback URL download failed: %s", exc)

    return None


def _resolve_base_apk(archive_path: Path) -> Path:
    """If the archive is an .xapk bundle, extract and locate the primary base .apk."""
    if archive_path.suffix.lower() != ".xapk":
        return archive_path
    unpack_dir = EPHEMERAL_DIR / "xapk_unpacked"
    unpack_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path, "r") as zf:
        zf.extractall(unpack_dir)
    apks = sorted(unpack_dir.rglob("*.apk"), key=lambda p: p.stat().st_size, reverse=True)
    return apks[0] if apks else archive_path


def _inspect_manifest_and_counts(apk_path: Path) -> dict[str, Any]:
    """Run metadata-only structural scan (counts & SDK categories only; zero asset copying)."""
    summary: dict[str, Any] = {
        "archive_size_mb": round(apk_path.stat().st_size / (1024 * 1024), 2),
        "activities_count": 0,
        "services_count": 0,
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
        },
        "engine_hint": "unknown",
    }

    # Count archive entries by extension category without extracting binary assets
    with zipfile.ZipFile(apk_path, "r") as zf:
        names = zf.namelist()
        for name in names:
            low = name.lower()
            if "libunity.so" in low:
                summary["engine_hint"] = "Unity"
            elif "libgodot" in low:
                summary["engine_hint"] = "Godot"
            elif "libue4" in low or "libunreal" in low:
                summary["engine_hint"] = "Unreal"
            elif "libcocos" in low:
                summary["engine_hint"] = "Cocos2d-x"

            if low.endswith(".so"):
                summary["asset_counts"]["native_so_libs"] += 1
            elif low.endswith((".glb", ".gltf", ".fbx", ".obj", ".mesh", ".assets", ".bundle", ".ress")):
                summary["asset_counts"]["3d_models_or_bundles"] += 1
            elif low.endswith((".png", ".jpg", ".jpeg", ".webp", ".ktx", ".astc")):
                summary["asset_counts"]["textures_or_images"] += 1
            elif low.endswith((".ogg", ".wav", ".mp3", ".bank")):
                summary["asset_counts"]["audio_files"] += 1
            elif "/layout" in low and low.endswith(".xml"):
                summary["asset_counts"]["ui_layouts"] += 1
            elif low.endswith((".json", ".yaml", ".yml")):
                summary["asset_counts"]["config_json_xml"] += 1

    # Decode AndroidManifest.xml only (`apktool d --no-src`) to inspect SDK hooks & permissions
    if shutil.which("apktool"):
        meta_dir = EPHEMERAL_DIR / "manifest_only"
        cmd = ["apktool", "d", "--no-src", "-f", "-o", str(meta_dir), str(apk_path)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        manifest_path = meta_dir / "AndroidManifest.xml"
        if proc.returncode == 0 and manifest_path.is_file():
            try:
                tree = ET.parse(manifest_path)
                root = tree.getroot()
                android_ns = "{http://schemas.android.com/apk/res/android}"
                perms = [
                    el.attrib.get(f"{android_ns}name", "")
                    for el in root.findall("uses-permission")
                ]
                summary["permissions"] = sorted({p.split(".")[-1] for p in perms if p})
                app = root.find("application")
                if app is not None:
                    summary["activities_count"] = len(app.findall("activity"))
                    summary["services_count"] = len(app.findall("service"))
                    raw_xml = manifest_path.read_text(encoding="utf-8", errors="ignore").lower()

                    ad_markers = {
                        "Google AdMob / GMA": "google.android.gms.ads",
                        "Unity Ads": "unity3d.services.ads",
                        "AppLovin MAX": "applovin",
                        "IronSource": "ironsource",
                        "Meta Audience Network": "facebook.ads",
                        "Vungle / Liftoff": "vungle",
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

    logger.info(
        "[REA] STRUCTURAL POSTMORTEM: size=%.2fMB | engine=%s | activities=%d | ad_sdks=%s | iap_sdks=%s | assets=%s",
        summary["archive_size_mb"],
        summary["engine_hint"],
        summary["activities_count"],
        summary["detected_ad_sdks"],
        summary["detected_iap_sdks"],
        summary["asset_counts"],
    )
    return summary


def run_ephemeral_inspection(
    package_id: str,
    target_apk_url: str = "",
) -> dict[str, Any]:
    """Run ephemeral inspection and guarantee permanent wipe of `/tmp/ephemeral_re/`."""
    result: dict[str, Any] = {
        "mode": "ephemeral_direct_apk",
        "apk_analyzed": False,
        "fallback_to_public_recon": False,
        "structural_metrics": {},
    }
    try:
        archive = _fetch_package(package_id, target_apk_url=target_apk_url)
        if archive is None:
            result["fallback_to_public_recon"] = True
            logger.info("[REA] Direct APK mirror unavailable; falling back to public Play Store recon.")
            return result
        base_apk = _resolve_base_apk(archive)
        result["structural_metrics"] = _inspect_manifest_and_counts(base_apk)
        result["apk_analyzed"] = True
        return result
    finally:
        _wipe_ephemeral()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(run_ephemeral_inspection("com.doodle.turboracing3d"), indent=2))
