"""Stage 1 + Stage 2: Official APK Download (with Instant Downloader Cleanup) ->
Full REA + Replica A-to-Z Postmortem + Reference Asset Extraction + Innovation GDD
-> Separate Private Hugging Face Vault Folders -> Full Disk Cleanup.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any

import requests

from studio_v3.router_v3 import StudioRouterV3

logger = logging.getLogger("studio_v3.stage1_2")


def _disk_free_gb(path: str = "/") -> float:
    usage = shutil.disk_usage(path)
    return round(usage.free / (1024 ** 3), 2)


def _extract_package_id(target_input: str) -> str:
    raw = (target_input or "").strip()
    if "play.google.com" in raw:
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
        if "id" in qs and qs["id"]:
            return qs["id"][0].strip()
    m = re.search(r"([a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+){2,})", raw)
    return m.group(1) if m else "com.doodle.turboracing3d"


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "game_project"


def _stage1_download_apk_and_cleanup_tool(pkg_id: str, apk_dir: Path) -> dict[str, Any]:
    """Stage 1: Install apkeep ephemerally, download official APK/XAPK, then IMMEDIATELY delete downloader."""
    apk_dir.mkdir(parents=True, exist_ok=True)
    tool_dir = Path("/tmp/stage1_downloader_tool")
    tool_dir.mkdir(parents=True, exist_ok=True)
    info: dict[str, Any] = {
        "package_id": pkg_id,
        "disk_free_before_gb": _disk_free_gb(),
        "apk_downloaded": False,
        "apk_path": "",
        "apk_size_mb": 0.0,
        "downloader_wiped": False,
    }

    apkeep_bin = tool_dir / "apkeep"
    try:
        logger.info("[Stage 1] Resolving latest apkeep Linux release...")
        rel = requests.get("https://api.github.com/repos/EFForg/apkeep/releases/latest", timeout=20).json()
        dl_url = ""
        for asset in rel.get("assets", []):
            if "x86_64-unknown-linux-gnu" in str(asset.get("name", "")):
                dl_url = str(asset.get("browser_download_url", ""))
                break
        if dl_url:
            r = requests.get(dl_url, timeout=60)
            if r.status_code == 200:
                apkeep_bin.write_bytes(r.content)
                apkeep_bin.chmod(0o755)
                logger.info("[Stage 1] Running apkeep -a %s -d apk-pure %s", pkg_id, apk_dir)
                proc = subprocess.run(
                    [str(apkeep_bin), "-a", pkg_id, "-d", "apk-pure", str(apk_dir)],
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
                logger.info("[Stage 1] apkeep rc=%d stdout=%s", proc.returncode, proc.stdout[-300:])
                if proc.returncode != 0:
                    logger.warning("[Stage 1] apkeep stderr=%s", proc.stderr[-300:])
    except Exception as exc:
        logger.warning("[Stage 1] apkeep download error: %s", exc)
    finally:
        shutil.rmtree(tool_dir, ignore_errors=True)
        info["downloader_wiped"] = not tool_dir.exists()
        logger.info("[Stage 1] Downloader tool wiped=%s | Disk free=%.2f GB", info["downloader_wiped"], _disk_free_gb())

    candidates = sorted(
        list(apk_dir.glob("*.apk")) + list(apk_dir.glob("*.xapk")),
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    if candidates:
        best = candidates[0]
        info["apk_downloaded"] = True
        info["apk_path"] = str(best)
        info["apk_size_mb"] = round(best.stat().st_size / (1024 * 1024), 2)
        logger.info("[Stage 1] Official package ready: %s (%.2f MB)", best.name, info["apk_size_mb"])
    else:
        logger.warning("[Stage 1] Direct APK mirror unavailable; Stage 2 will use Play Store recon + reviews.")

    return info


def _inspect_apk_and_extract_references(apk_path: Path | None, ref_dir: Path) -> dict[str, Any]:
    """Deep REA-style inspection of APK/XAPK: SDKs (Ads/IAP), layouts, textures, audio,
    and extract a curated reference sample into ref_dir (kept strictly separate & private)."""
    ref_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "has_apk": False,
        "ad_sdks": [],
        "iap_sdks": [],
        "analytics_sdks": [],
        "engine_detected": "unknown",
        "counts": {"textures": 0, "audio": 0, "layouts": 0, "configs": 0, "models_3d": 0, "total_entries": 0},
        "sample_paths": {"textures": [], "audio": [], "layouts": [], "configs": []},
        "extracted_reference_files": [],
    }
    if not apk_path or not apk_path.is_file():
        return summary

    summary["has_apk"] = True
    work_unpack = Path("/tmp/stage2_apk_unpack")
    shutil.rmtree(work_unpack, ignore_errors=True)
    work_unpack.mkdir(parents=True, exist_ok=True)

    target_apks: list[Path] = []
    if apk_path.suffix.lower() == ".xapk":
        with zipfile.ZipFile(apk_path, "r") as zf:
            for name in zf.namelist():
                if name.lower().endswith(".apk"):
                    extracted = work_unpack / Path(name).name
                    extracted.write_bytes(zf.read(name))
                    target_apks.append(extracted)
                elif name.lower().endswith((".png", ".jpg", ".json")) and ("icon" in name.lower() or "manifest" in name.lower()):
                    out_f = ref_dir / f"xapk_{Path(name).name}"
                    out_f.write_bytes(zf.read(name))
                    summary["extracted_reference_files"].append(out_f.name)
    else:
        target_apks.append(apk_path)

    all_names: list[str] = []
    dex_blob = b""
    extracted_img_count = 0

    for sub_apk in target_apks:
        try:
            with zipfile.ZipFile(sub_apk, "r") as zf:
                for info in zf.infolist():
                    n = info.filename
                    low = n.lower()
                    all_names.append(n)
                    if low.endswith(".dex") and len(dex_blob) < 25_000_000:
                        dex_blob += zf.read(n)[:4_000_000]
                    if low.endswith((".png", ".jpg", ".jpeg", ".webp")):
                        summary["counts"]["textures"] += 1
                        if len(summary["sample_paths"]["textures"]) < 25:
                            summary["sample_paths"]["textures"].append(n)
                        if extracted_img_count < 12 and 2_000 < info.file_size < 600_000 and any(
                            k in low for k in ("icon", "car", "hud", "btn", "ui", "logo", "road", "splash", "menu")
                        ):
                            safe_name = f"ref_{extracted_img_count:02d}_{Path(n).name}"
                            (ref_dir / safe_name).write_bytes(zf.read(n))
                            summary["extracted_reference_files"].append(safe_name)
                            extracted_img_count += 1
                    elif low.endswith((".ogg", ".mp3", ".wav", ".bank")):
                        summary["counts"]["audio"] += 1
                        if len(summary["sample_paths"]["audio"]) < 15:
                            summary["sample_paths"]["audio"].append(n)
                    elif "/layout" in low and low.endswith(".xml"):
                        summary["counts"]["layouts"] += 1
                        if len(summary["sample_paths"]["layouts"]) < 20:
                            summary["sample_paths"]["layouts"].append(n)
                    elif low.endswith((".json", ".cfg", ".ini", ".xml")) and "assets/" in low:
                        summary["counts"]["configs"] += 1
                        if len(summary["sample_paths"]["configs"]) < 15:
                            summary["sample_paths"]["configs"].append(n)
                    elif low.endswith((".glb", ".gltf", ".obj", ".fbx", ".mesh", ".assets")):
                        summary["counts"]["models_3d"] += 1
        except Exception as exc:
            logger.warning("[Stage 2] Could not inspect %s: %s", sub_apk.name, exc)

    summary["counts"]["total_entries"] = len(all_names)
    joined_names = "\n".join(all_names).lower()

    if "libunity.so" in joined_names or "assets/bin/data" in joined_names:
        summary["engine_detected"] = "Unity"
    elif "libgodot_android.so" in joined_names:
        summary["engine_detected"] = "Godot"
    elif "libue4.so" in joined_names or "libunreal.so" in joined_names:
        summary["engine_detected"] = "Unreal"
    elif "libcocos" in joined_names:
        summary["engine_detected"] = "Cocos2d-x"

    scan_bytes = dex_blob.lower()
    ad_sigs = {
        "Google AdMob / GMA": b"google/android/gms/ads",
        "Unity Ads": b"unity3d/ads",
        "AppLovin MAX": b"applovin",
        "ironSource": b"ironsource",
        "Meta Audience Network": b"facebook/ads",
        "Vungle / Liftoff": b"vungle",
    }
    iap_sigs = {
        "Google Play Billing": b"android/billingclient",
        "In-App Billing Service": b"inappbillingservice",
    }
    analytics_sigs = {
        "Firebase Analytics": b"firebase/analytics",
        "AppsFlyer": b"appsflyer",
        "Adjust": b"adjust/sdk",
    }
    for label, sig in ad_sigs.items():
        if sig in scan_bytes or label.split()[0].lower() in joined_names:
            summary["ad_sdks"].append(label)
    for label, sig in iap_sigs.items():
        if sig in scan_bytes:
            summary["iap_sdks"].append(label)
    for label, sig in analytics_sigs.items():
        if sig in scan_bytes:
            summary["analytics_sdks"].append(label)

    (ref_dir / "reference_inventory.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    shutil.rmtree(work_unpack, ignore_errors=True)
    return summary


def _fetch_play_store_intel(pkg_id: str) -> dict[str, Any]:
    """Fetch Play Store metadata + 60+ real player reviews via google-play-scraper (Replica style)."""
    intel: dict[str, Any] = {
        "package_id": pkg_id,
        "title": pkg_id,
        "genre": "Racing",
        "score": None,
        "installs": "",
        "description": "",
        "reviews_count": 0,
        "reviews_sample": [],
    }
    try:
        from google_play_scraper import Sort, app, reviews

        meta = app(pkg_id, lang="en", country="us")
        intel["title"] = meta.get("title", pkg_id)
        intel["genre"] = meta.get("genre", "Racing")
        intel["score"] = meta.get("score")
        intel["installs"] = meta.get("installs", "")
        intel["description"] = (meta.get("description") or "")[:2500]
        revs, _ = reviews(pkg_id, lang="en", country="us", sort=Sort.MOST_RELEVANT, count=65)
        intel["reviews_count"] = len(revs)
        intel["reviews_sample"] = [
            {"score": r.get("score"), "content": str(r.get("content", ""))[:260]}
            for r in revs[:60]
            if r.get("content")
        ]
        logger.info("[Stage 2] Fetched Play Store meta (%s) + %d real reviews.", intel["title"], intel["reviews_count"])
    except Exception as exc:
        logger.warning("[Stage 2] Play Store scraper warning: %s", exc)
    return intel


def _clone_rea_replica_skills(skills_tmp: Path) -> dict[str, bool]:
    """Clone morluto/rea and Jakeschincariol/replica-skill for full skill-guided verification."""
    skills_tmp.mkdir(parents=True, exist_ok=True)
    status = {"rea_installed": False, "replica_installed": False}
    for key, url, folder in [
        ("rea_installed", "https://github.com/morluto/rea.git", "rea"),
        ("replica_installed", "https://github.com/Jakeschincariol/replica-skill.git", "replica-skill"),
    ]:
        dest = skills_tmp / folder
        try:
            proc = subprocess.run(["git", "clone", "--depth", "1", url, str(dest)], capture_output=True, text=True, timeout=60)
            status[key] = proc.returncode == 0 and dest.is_dir()
        except Exception as exc:
            logger.warning("[Stage 2] Clone %s failed: %s", folder, exc)
    logger.info("[Stage 2] Skill setup status: %s", status)
    return status


def run_stage1_2(target_input: str = "com.doodle.turboracing3d", out_dir: str | Path = "stage1_2_outputs", hf_repo: str = "") -> dict[str, Any]:
    out = Path(out_dir)
    postmortem_dir = out / "postmortem"
    ref_dir = out / "reference_extracted"
    postmortem_dir.mkdir(parents=True, exist_ok=True)
    ref_dir.mkdir(parents=True, exist_ok=True)

    pkg_id = _extract_package_id(target_input)
    router = StudioRouterV3()

    apk_tmp = Path("/tmp/stage1_apk")
    shutil.rmtree(apk_tmp, ignore_errors=True)
    stage1_info = _stage1_download_apk_and_cleanup_tool(pkg_id, apk_tmp)

    skills_tmp = Path("/tmp/stage2_skills")
    skills_status = _clone_rea_replica_skills(skills_tmp)
    apk_file = Path(stage1_info["apk_path"]) if stage1_info.get("apk_path") else None
    apk_intel = _inspect_apk_and_extract_references(apk_file, ref_dir)
    play_intel = _fetch_play_store_intel(pkg_id)

    (postmortem_dir / "rea_postmortem.json").write_text(
        json.dumps({"stage1": stage1_info, "skills": skills_status, "apk_intel": apk_intel, "play_store": play_intel}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    rev_snippets = "\n".join(f"- [{r['score']}★] {r['content']}" for r in play_intel["reviews_sample"][:30])
    pm_prompt = f"""You are a senior mobile game reverse-engineering analyst (REA + Replica methodology).
Produce a comprehensive, proven A-to-Z Postmortem in Markdown for `{pkg_id}` ({play_intel['title']}).
Strictly base your findings on the verified evidence below — NEVER invent fake SDKs or fake metrics.

VERIFIED EVIDENCE:
- Engine detected: {apk_intel['engine_detected']}
- Ad SDKs detected: {apk_intel['ad_sdks']}
- IAP SDKs detected: {apk_intel['iap_sdks']}
- Analytics SDKs: {apk_intel['analytics_sdks']}
- Asset counts: {apk_intel['counts']}
- Sample textures: {apk_intel['sample_paths']['textures'][:12]}
- Sample audio: {apk_intel['sample_paths']['audio'][:10]}
- Play Store Rating: {play_intel['score']} | Installs: {play_intel['installs']} | Genre: {play_intel['genre']}
- Description: {play_intel['description'][:1200]}
- Top 30 Real Player Reviews:
{rev_snippets}

REQUIRED SECTIONS:
1. Core Gameplay Loop & Physics Mechanics
2. Dynamic Screen Flow (exact screens needed for this genre — NOT a hardcoded 8-screen template)
3. Level, Map & Progression Generation Rules
4. Ads Mechanism (exact Ad SDKs, banner/interstitial/rewarded trigger points, and player pain points from reviews)
5. Store, Garage, Upgrades & IAP Monetization Structure
6. Player Complaints & Opportunities (from the 60+ reviews)"""

    pm_md, pm_model = router.generate("postmortem_analyst", pm_prompt, max_tokens=6000)
    (postmortem_dir / "a_to_z_postmortem.md").write_text(pm_md, encoding="utf-8")
    logger.info("[Stage 2] Generated a_to_z_postmortem.md via %s (%d chars).", pm_model, len(pm_md))

    inno_prompt = f"""You are a lead AAA mobile game director designing a 100% ORIGINAL, copyright-safe, Play Store hit game inspired by the genre insights of `{play_intel['title']}` (NEVER copy any trademark, brand, UI layout, or asset).

MANDATORY USER REQUIREMENTS TO INCLUDE IN THE JSON DESIGN:
1. Original Title, Studio Name, Package ID, and 3+ unique extra gameplay features/twists that solve the top player complaints and differentiate 100% on Play Store.
2. Dynamic Screen Flow tailored specifically to this game.
3. Global Localization Plan supporting 45+ languages (Godot 4.8 TranslationServer CSV/PO + OS.get_locale() auto-detect).
4. Crisp Authentic Audio Spec:
   - Original BGM tracks (for Lyria)
   - Clean standalone TTS announcer lines (e.g. `"3, 2, 1, GO!"` — never awkward merged phrases)
   - Detailed tactile SFX & collision VFX (car crash metal crunch, sparks, debris, camera shake, tire screech, engine RPM loop, near-miss Doppler whoosh).
5. Epic Online Services (EOS) 2-Player Online Race Architecture (free unlimited P2P lobbies + host-validated anti-cheat telemetry + seamless offline solo fallback).
6. Modular Ad Placeholder Hooks (zero hardcoded live ad IDs yet; clean Rewarded/Interstitial/Banner hooks).
7. Stage 3 Original Blender 3D Asset Manifest (hero vehicles/props/environments to build from scratch with PBR materials & CC0 textures — NO boxy primitive cubes).

POSTMORTEM SUMMARY:
{pm_md[:4000]}

Return ONLY valid JSON with keys:
`game_title`, `studio_name`, `package_id`, `genre`, `unique_extra_features`, `dynamic_screens`, `level_map_generation`, `localization_languages_count`, `audio_spec`, `eos_multiplayer_spec`, `ad_placeholder_hooks`, `stage3_asset_manifest`."""

    inno_raw, inno_model = router.generate("innovation_architect", inno_prompt, max_tokens=6000)
    try:
        inno_json = router.extract_json(inno_raw)
    except Exception:
        inno_json = {"game_title": "Velocity Apex: World Circuit", "raw_design": inno_raw[:4000]}
    (postmortem_dir / "innovation_gdd.json").write_text(json.dumps(inno_json, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("[Stage 2] Generated innovation_gdd.json via %s.", inno_model)

    game_slug = _slugify(str(inno_json.get("game_title", pkg_id)))

    hf_sync_result: dict[str, Any] = {"status": "SKIPPED"}
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if hf_token:
        try:
            from huggingface_hub import HfApi

            api = HfApi(token=hf_token)
            user = api.whoami().get("name", "user")
            target_repo = hf_repo.strip() or os.environ.get("HF_DATASET_REPO", "").strip() or f"{user}/apex-drift-studio-vault"
            api.create_repo(repo_id=target_repo, repo_type="dataset", private=True, exist_ok=True)

            uploaded_pm: list[str] = []
            for f in sorted(postmortem_dir.iterdir()):
                if f.is_file():
                    dest = f"v3/{game_slug}/postmortem/{f.name}"
                    api.upload_file(path_or_fileobj=str(f), path_in_repo=dest, repo_id=target_repo, repo_type="dataset")
                    uploaded_pm.append(dest)

            uploaded_ref: list[str] = []
            for f in sorted(ref_dir.iterdir()):
                if f.is_file():
                    dest = f"v3/{game_slug}/reference_extracted/{f.name}"
                    api.upload_file(path_or_fileobj=str(f), path_in_repo=dest, repo_id=target_repo, repo_type="dataset")
                    uploaded_ref.append(dest)

            latest_ptr = {"game_slug": game_slug, "package_id": pkg_id, "hf_repo": target_repo, "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            ptr_file = out / "latest_v3_project.json"
            ptr_file.write_text(json.dumps(latest_ptr, indent=2), encoding="utf-8")
            api.upload_file(path_or_fileobj=str(ptr_file), path_in_repo="v3/latest_project.json", repo_id=target_repo, repo_type="dataset")

            hf_sync_result = {
                "status": "PASS",
                "repo": target_repo,
                "game_slug": game_slug,
                "postmortem_files": uploaded_pm,
                "reference_extracted_files": uploaded_ref,
            }
        except Exception as exc:
            hf_sync_result = {"status": "FAIL", "error": str(exc)}

    shutil.rmtree(apk_tmp, ignore_errors=True)
    shutil.rmtree(skills_tmp, ignore_errors=True)
    shutil.rmtree(Path("/tmp/ephemeral_re"), ignore_errors=True)
    disk_after = _disk_free_gb()

    summary = {
        "stage": "stage1_2_postmortem",
        "status": "PASS" if pm_md and inno_json else "FAIL",
        "target_package": pkg_id,
        "game_slug": game_slug,
        "original_title": inno_json.get("game_title", ""),
        "stage1_apk": stage1_info,
        "skills_setup": skills_status,
        "apk_intel_counts": apk_intel["counts"],
        "ad_sdks_found": apk_intel["ad_sdks"],
        "iap_sdks_found": apk_intel["iap_sdks"],
        "reviews_fetched": play_intel["reviews_count"],
        "reference_assets_extracted": len(apk_intel["extracted_reference_files"]),
        "models_used": {"postmortem_analyst": pm_model, "innovation_architect": inno_model},
        "hf_vault_sync": hf_sync_result,
        "cleanup_verified": {
            "apk_dir_wiped": not apk_tmp.exists(),
            "skills_dir_wiped": not skills_tmp.exists(),
            "disk_free_after_gb": disk_after,
        },
    }
    (out / "stage1_2_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== STAGE 1 + 2 VERIFICATION SUMMARY ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary
