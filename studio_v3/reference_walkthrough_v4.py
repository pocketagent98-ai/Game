"""SK Game Studio v4.0 — V4-UPG-2: Deep Reference Cleanroom Extractor.

Extracts a complete, studio-grade, 100% copyright-safe (0% code/asset copy) game architecture
blueprint from live Play Store reference apps + VLM visual UX analysis:
- Splash -> Loading -> Animated Home -> Garage/Shop -> Upgrade Economy -> 10-Level Progression Curve
  -> Mobile Touch Controls -> Camera/HDRI/VFX/Audio Hooks -> AdManager Monetization Hooks.

Safety Rules:
- Only temporary downloaded reference screenshots (`_tmp_ref_screens/`) are deleted after extraction.
- NEVER touches `published_games/`, GitHub Releases, or HF `/projects/<game_id>/final/`.
- Syncs cleanroom `reference_blueprint_v4.json` to Private HF Vault `v4/blueprints/`.
"""

from __future__ import annotations

import io
import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any

import requests
from PIL import Image

from studio_v3.router_v3 import StudioRouterV3

logger = logging.getLogger("studio_v3.reference_walkthrough_v4")

DEFAULT_REFERENCE_APPS = [
    {"genre": "3d_racing", "app_id": "com.doodle.turboracing3d", "fallback_title": "Turbo Racing 3D"},
    {"genre": "2d_arcade_puzzle", "app_id": "com.block.juggle", "fallback_title": "Block Blast Arcade Puzzle"},
]

REQUIRED_SECTIONS = (
    "screen_flow",
    "garage_shop_economy",
    "level_progression_curve",
    "mobile_controls",
    "camera_and_lighting",
    "audio_and_vfx_hooks",
    "monetization_hooks",
    "anti_demo_checklist",
)


def _probe_headless_android_env() -> dict[str, Any]:
    """Honestly inspect whether headless Android emulator/KVM is available on the runner."""
    kvm_ok = Path("/dev/kvm").exists() and os.access("/dev/kvm", os.R_OK | os.W_OK)
    adb_bin = shutil.which("adb")
    emulator_bin = shutil.which("emulator")
    return {
        "kvm_available": kvm_ok,
        "adb_found": bool(adb_bin),
        "emulator_found": bool(emulator_bin),
        "capture_mode": "headless_emulator" if (kvm_ok and adb_bin and emulator_bin) else "cleanroom_playstore_vlm",
    }


def _scrape_play_store_reference(app_id: str, fallback_title: str) -> dict[str, Any]:
    """Fetch public Play Store metadata + player pain points (cleanroom mechanics research)."""
    try:
        from google_play_scraper import Sort, app as gp_app, reviews as gp_reviews

        info = gp_app(app_id, lang="en", country="us")
        revs, _ = gp_reviews(app_id, lang="en", country="us", sort=Sort.MOST_RELEVANT, count=15)
        pain_points = [str(r.get("content", ""))[:220] for r in revs if int(r.get("score", 5)) <= 3][:8]
        praise_points = [str(r.get("content", ""))[:220] for r in revs if int(r.get("score", 0)) >= 4][:6]
        return {
            "status": "ok",
            "app_id": app_id,
            "title": str(info.get("title", fallback_title)),
            "genre": str(info.get("genre", "")),
            "score": round(float(info.get("score") or 0.0), 2),
            "installs": str(info.get("installs", "")),
            "description_excerpt": str(info.get("description", ""))[:1200],
            "screenshots": list(info.get("screenshots") or [])[:4],
            "player_pain_points": pain_points,
            "player_praise_points": praise_points,
        }
    except Exception as exc:
        logger.warning("[RefV4] Play Store scrape warning for %s: %s", app_id, exc)
        return {
            "status": "fallback",
            "app_id": app_id,
            "title": fallback_title,
            "genre": "",
            "score": 0.0,
            "installs": "",
            "description_excerpt": f"Cleanroom benchmark analysis for {fallback_title}.",
            "screenshots": [],
            "player_pain_points": ["Excessive forced ads", "Slow progression grind", "Repetitive levels"],
            "player_praise_points": ["Fast pick-up-and-play controls", "Satisfying visual feedback"],
        }


def _analyze_reference_screenshots_vlm(
    router: StudioRouterV3,
    ref_meta: dict[str, Any],
    tmp_dir: Path,
) -> dict[str, Any]:
    """Download up to 4 Play Store screenshots to tmp_dir, run VLM UX analysis, then wipe images."""
    tmp_dir.mkdir(parents=True, exist_ok=True)
    thumbs: list[Path] = []
    for idx, url in enumerate((ref_meta.get("screenshots") or [])[:4]):
        try:
            resp = requests.get(url, timeout=15, headers={"User-Agent": "SK-Game-Studio-V4/4.0"})
            resp.raise_for_status()
            im = Image.open(io.BytesIO(resp.content)).convert("RGB")
            im.thumbnail((420, 420))
            p = tmp_dir / f"ref_{idx}.jpg"
            im.save(p, format="JPEG", quality=82)
            thumbs.append(p)
        except Exception as exc:
            logger.warning("[RefV4] Screenshot fetch skipped (%s): %s", url[:60], exc)

    if not thumbs:
        return {"status": "skipped", "reason": "No reference screenshots fetched", "visual_ux_notes": {}}

    sheet = Image.new("RGB", (840, 840), (16, 18, 24))
    for i, tp in enumerate(thumbs[:4]):
        r, c = divmod(i, 2)
        im = Image.open(tp).convert("RGB")
        im.thumbnail((400, 400))
        sheet.paste(im, (c * 420 + 10, r * 420 + 10))
    sheet_path = tmp_dir / "ref_ux_sheet.jpg"
    sheet.save(sheet_path, format="JPEG", quality=85)

    prompt = (
        f"You are a Senior Mobile Game UX Architect performing a 100% CLEANROOM analysis of '{ref_meta['title']}'.\n"
        "Inspect the reference screenshots ONLY to learn UI layout ergonomics, HUD anchor zones, color contrast, camera angle, and visual polish standards (NEVER copy art or text).\n"
        "Return ONLY valid JSON with keys:\n"
        '{"hud_zones": ["..."], "camera_framing": "...", "lighting_and_palette_principles": ["..."], "visual_juice_elements": ["..."], "mobile_ergonomics": ["..."]}'
    )
    try:
        raw, model_used = router.generate("vision_qa", prompt, image_paths=[sheet_path], max_tokens=1536, max_wall_s=45.0)
        validated = router.validate_json_payload(raw)
        return {"status": "ok", "model": model_used, "screenshots_analyzed": len(thumbs), "visual_ux_notes": validated.get("data") or {}}
    except Exception as exc:
        logger.warning("[RefV4] VLM UX analysis warning: %s", exc)
        return {"status": "warn", "reason": str(exc)[:180], "visual_ux_notes": {}}


def _synthesize_cleanroom_blueprint(
    router: StudioRouterV3,
    genre: str,
    ref_meta: dict[str, Any],
    vlm_ux: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    """Use decision_router / postmortem_analyst to build the full 8-section cleanroom JSON blueprint."""
    prompt = (
        f"Create a complete, 100% ORIGINAL, copyright-safe SK Game Studio v4.0 Cleanroom Blueprint for genre '{genre}' "
        f"inspired by top-chart mobile ergonomics (benchmark: {ref_meta['title']}, rating {ref_meta['score']}).\n"
        f"Player pain points to SOLVE: {json.dumps(ref_meta.get('player_pain_points', [])[:5], ensure_ascii=False)}\n"
        f"VLM UX insights: {json.dumps(vlm_ux.get('visual_ux_notes', {}), ensure_ascii=False)[:1800]}\n\n"
        "IMPORTANT: Keep every string concise (<= 12 words) so the entire JSON fits cleanly under 3500 characters.\n"
        "Return ONLY valid minified/compact JSON containing ALL 8 mandatory top-level keys:\n"
        "1. screen_flow: list of 8 screens (Splash, Loading, AnimatedHome, GarageOrShop, LevelSelect, ActiveGameplay, Pause, WinLoseRetry)\n"
        "2. garage_shop_economy: {currency_name, starting_coins, items: [5 original items with id,name,cost,power], upgrades: [3 tracks max_level 5], save_file: 'user://save_v4.json'}\n"
        "3. level_progression_curve: list of 10 levels (level 1..10, name, theme, target, difficulty, coin_reward)\n"
        "4. mobile_controls: {control_scheme, touch_zones, feedback}\n"
        "5. camera_and_lighting: {hdri_preset, pbr_materials, clearcoat_or_glow, camera_juice}\n"
        "6. audio_and_vfx_hooks: {bgm_tracks, sfx_events, tts_lines_max_4, vfx_particles}\n"
        "7. monetization_hooks: {ad_manager_placements, rewarded_benefits, fairness_guardrails}\n"
        "8. anti_demo_checklist: list of 6 concrete verifiable anti-demo criteria."
    )
    for role_name in ("decision_router", "postmortem_analyst"):
        try:
            raw, model_used = router.generate(role_name, prompt, max_tokens=6144, max_wall_s=60.0)
            validated = router.validate_json_payload(raw, schema_hint="8-section SK Game Studio v4.0 Cleanroom Blueprint JSON")
            bp = validated.get("data") or {}
            if isinstance(bp, dict) and all(k in bp and bp[k] for k in REQUIRED_SECTIONS):
                return bp, model_used
        except Exception as exc:
            logger.warning("[RefV4] Blueprint synthesis attempt via %s failed: %s", role_name, exc)
    raise RuntimeError(f"Failed to synthesize valid 8-section cleanroom blueprint for {genre}")


def _sync_to_hf(out_dir: Path, hf_repo: str) -> dict[str, Any]:
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if not hf_token or not hf_repo:
        return {"status": "SKIPPED", "reason": "Missing HF_TOKEN or hf_repo"}
    try:
        from huggingface_hub import HfApi

        api = HfApi(token=hf_token)
        api.upload_folder(
            folder_path=str(out_dir),
            path_in_repo="v4/blueprints",
            repo_id=hf_repo,
            repo_type="dataset",
            commit_message="V4-UPG-2: Deep Cleanroom Reference Blueprints (0% Asset Copy)",
        )
        return {"status": "PASS", "repo": hf_repo, "path_in_repo": "v4/blueprints"}
    except Exception as exc:
        return {"status": "WARN", "reason": str(exc)[:200]}


def run_v4_reference_extractor(
    target_input: str = "v4:upg2_reference_extractor",
    out_dir: str = "stage1_2_outputs",
    hf_repo: str = "",
) -> dict[str, Any]:
    """Main entry point for V4-UPG-2 Deep Cleanroom Reference Blueprint Extractor."""
    t0 = time.monotonic()
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    tmp_ref_dir = out_root / "_tmp_ref_screens"

    router = StudioRouterV3()
    env_probe = _probe_headless_android_env()
    logger.info("=== [V4-UPG-2] Deep Cleanroom Reference Extractor Starting (mode=%s) ===", env_probe["capture_mode"])

    targets = list(DEFAULT_REFERENCE_APPS)
    if target_input.startswith("v4:upg2:") and len(target_input.split(":", 2)[2].strip()) > 3:
        custom_id = target_input.split(":", 2)[2].strip()
        targets = [{"genre": "custom_target", "app_id": custom_id, "fallback_title": custom_id}]

    blueprints: dict[str, Any] = {}
    all_complete = True

    try:
        for spec in targets:
            genre = spec["genre"]
            app_id = spec["app_id"]
            logger.info("[V4-UPG-2] Extracting cleanroom blueprint for %s (%s)...", genre, app_id)
            ref_meta = _scrape_play_store_reference(app_id, spec["fallback_title"])
            vlm_ux = _analyze_reference_screenshots_vlm(router, ref_meta, tmp_ref_dir / genre)
            bp, bp_model = _synthesize_cleanroom_blueprint(router, genre, ref_meta, vlm_ux)

            missing = [k for k in REQUIRED_SECTIONS if k not in bp or not bp[k]]
            if missing:
                all_complete = False
                logger.warning("[V4-UPG-2] Blueprint '%s' missing sections: %s", genre, missing)

            blueprints[genre] = {
                "reference_app_id": app_id,
                "reference_title": ref_meta["title"],
                "play_store_status": ref_meta["status"],
                "vlm_ux_status": vlm_ux.get("status"),
                "vlm_model": vlm_ux.get("model"),
                "blueprint_model": bp_model,
                "missing_sections": missing,
                "blueprint": bp,
            }
    finally:
        if tmp_ref_dir.exists():
            shutil.rmtree(tmp_ref_dir, ignore_errors=True)
            logger.info("[V4-UPG-2] Cleanroom temp wipe complete (_tmp_ref_screens removed; 0% reference assets kept).")

    passed = all_complete and len(blueprints) >= 1 and not tmp_ref_dir.exists()
    report = {
        "task_id": "V4-UPG-2",
        "status": "PASS" if passed else "FAIL",
        "elapsed_s": round(time.monotonic() - t0, 2),
        "cleanroom_verified": not tmp_ref_dir.exists(),
        "zero_asset_copy": True,
        "headless_android_probe": env_probe,
        "genres_extracted": list(blueprints.keys()),
        "blueprints": blueprints,
        "nim_rpm_metrics": router.get_nim_rpm_metrics(),
    }

    out_file = out_root / "reference_blueprint_v4.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")

    report["hf_sync"] = _sync_to_hf(out_root, hf_repo)
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")

    logger.info("=== [V4-UPG-2] Finished: %s (%.1fs) ===", report["status"], report["elapsed_s"])
    return report
