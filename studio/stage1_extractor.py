"""SK Game Studio v6.0 — Stage 1: Cleanroom Blueprint Extractor (`studio/stage1_extractor.py`).

Workflow:
1. Optional APK/Reference metadata scan in `/tmp/sk_v6_ref_<game_id>` (extracts ONLY abstract
   pacing/screen/economy metrics — 0% copied assets, 0% copyright code/art).
2. Uses `SkillsRouterV6` (`game_director` role + max 3 Godot skills) + `StudioRouterV6` to generate
   a 100% original, genre-agnostic Cleanroom `blueprint.json` with English + Hindi localization,
   10 escalating levels, economy, asset manifest, audio manifest, and Mobile 60 FPS Lock.
3. Saves `blueprint.json` to Hugging Face Vault (`projects/<game_id>/stage1/blueprint.json`).
4. Hard cleanup (`rm -rf`) of any temporary reference/APK extraction directory in `finally:`.
"""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from studio.hf_vault import HFVaultV6
from studio.router import StudioRouterV6, safe_extract_json
from studio.skills_router import SkillsRouterV6

logger = logging.getLogger("studio.stage1_extractor")

MOBILE_LOCK_DEFAULTS = {
    "renderer": "gl_compatibility",
    "target_fps": 60,
    "frame_budget_ms": 16.6,
    "cold_start_max_s": 3.0,
    "max_draw_calls": 100,
    "hero_triangles_max": 15000,
    "prop_triangles_max": 1500,
    "texture_max_px": 1024,
    "apk_max_mb_2d": 35,
    "apk_max_mb_3d": 65,
    "no_ssao_ssr": True,
    "use_multimesh_and_pooling": True,
}


def inspect_reference_apk_cleanroom(apk_path: Path | None) -> dict[str, Any]:
    """Extract ONLY abstract structural metrics from a reference APK (0% asset copy, hard cleanup)."""
    if not apk_path or not apk_path.is_file():
        return {"reference_used": False, "mode": "pure_cleanroom_design"}

    tmp_dir = Path(tempfile.mkdtemp(prefix="sk_v6_ref_"))
    try:
        size_mb = round(apk_path.stat().st_size / (1024 * 1024), 2)
        with zipfile.ZipFile(apk_path, "r") as zf:
            names = zf.namelist()
        audio_count = sum(1 for n in names if n.lower().endswith((".ogg", ".wav", ".mp3")))
        tex_count = sum(1 for n in names if n.lower().endswith((".png", ".webp", ".ktx", ".astc")))
        mesh_count = sum(1 for n in names if n.lower().endswith((".glb", ".gltf", ".obj", ".fbx")))
        return {
            "reference_used": True,
            "mode": "cleanroom_metric_only",
            "ref_apk_size_mb": size_mb,
            "ref_total_entries": len(names),
            "ref_audio_count": audio_count,
            "ref_texture_count": tex_count,
            "ref_mesh_count": mesh_count,
            "copied_assets": 0,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _normalize_blueprint(raw: dict[str, Any], game_id: str, genre: str, ref_metrics: dict[str, Any]) -> dict[str, Any]:
    """Guarantee every required Stage 2-5 blueprint section is present and schema-valid."""
    is_3d = "3d" in genre.lower() or "racing" in genre.lower()
    title = str(raw.get("title") or game_id.replace("-", " ").title()).strip()

    levels = raw.get("levels")
    if not isinstance(levels, list) or len(levels) < 10:
        levels = [
            {
                "level": i,
                "name": f"Stage {i}",
                "difficulty": round(1.0 + (i - 1) * 0.22, 2),
                "target_score": 1000 * i,
                "time_limit_s": 60 + i * 8,
            }
            for i in range(1, 11)
        ]

    assets = raw.get("assets_manifest")
    if not isinstance(assets, list) or len(assets) < 3:
        if is_3d:
            assets = [
                {"id": "hero_vehicle", "type": "3d_glb", "source": "sculta", "max_triangles": 12000, "desc": "Sleek low-poly arcade drift sports car with spoiler and wheels"},
                {"id": "track_barrier", "type": "3d_glb", "source": "sculta", "max_triangles": 1200, "desc": "Modular neon-trimmed racing track barrier"},
                {"id": "boost_pad", "type": "3d_glb", "source": "sculta", "max_triangles": 900, "desc": "Glowing chevron turbo boost pad prop"},
            ]
        else:
            assets = [
                {"id": "hero_block_crystal", "type": "3d_glb", "source": "sculta", "max_triangles": 6500, "desc": "Beveled futuristic neon puzzle crystal block"},
                {"id": "combo_totem", "type": "3d_glb", "source": "sculta", "max_triangles": 1200, "desc": "Stylized geometric combo multiplier prism"},
                {"id": "board_frame_corner", "type": "3d_glb", "source": "sculta", "max_triangles": 900, "desc": "Sleek sci-fi puzzle board corner bumper"},
            ]

    raw_audio = raw.get("audio_manifest")
    default_bgm = {"id": "bgm_main", "format": "ogg", "bpm": 124 if is_3d else 112, "mood": "energetic_arcade"}
    default_sfx = ["ui_click", "action_hit", "combo_up", "boost_whoosh", "fail_impact", "victory_chime"]
    if isinstance(raw_audio, dict):
        bgm_val = raw_audio.get("bgm")
        if isinstance(bgm_val, list) and bgm_val:
            bgm_val = bgm_val[0]
        if isinstance(bgm_val, dict):
            bgm_norm = {**default_bgm, **bgm_val}
        else:
            bgm_norm = dict(default_bgm)
        sfx_val = raw_audio.get("sfx")
        sfx_norm = sfx_val if isinstance(sfx_val, list) and sfx_val else list(default_sfx)
        audio = {"bgm": bgm_norm, "sfx": sfx_norm}
    else:
        audio = {"bgm": default_bgm, "sfx": default_sfx}

    loc = raw.get("localization")
    if not isinstance(loc, dict) or "en" not in loc or "hi" not in loc:
        loc = {
            "en": {
                "play": "PLAY",
                "pause": "PAUSE",
                "resume": "RESUME",
                "restart": "RESTART",
                "score": "SCORE",
                "best": "BEST",
                "combo": "COMBO",
                "game_over": "GAME OVER",
                "victory": "STAGE CLEAR",
            },
            "hi": {
                "play": "खेलें",
                "pause": "रुकें",
                "resume": "जारी रखें",
                "restart": "फिर से खेलें",
                "score": "स्कोर",
                "best": "सर्वश्रेष्ठ",
                "combo": "कॉम्बो",
                "game_over": "खेल समाप्त",
                "victory": "लेवल पूरा",
            },
        }

    return {
        "schema_version": "6.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "game_id": game_id,
        "genre": genre,
        "is_3d": is_3d,
        "title": title,
        "tagline_en": str(raw.get("tagline_en") or f"Fast 60 FPS {genre} arcade action"),
        "tagline_hi": str(raw.get("tagline_hi") or "तेज़ 60 FPS आर्केड एक्शन गेम"),
        "originality_guarantee": "100% cleanroom original design; 0% copied reference assets or GPL code in APK.",
        "reference_metrics": ref_metrics,
        "mobile_performance_lock": {
            **MOBILE_LOCK_DEFAULTS,
            "apk_max_mb": MOBILE_LOCK_DEFAULTS["apk_max_mb_3d"] if is_3d else MOBILE_LOCK_DEFAULTS["apk_max_mb_2d"],
        },
        "core_loop": raw.get("core_loop")
        or {
            "input": "One-tap / thumb drag or left-right steering + boost",
            "action": "Precision arcade placement or high-speed drift maneuvers",
            "feedback_juice": "Tween scale punch, combo pitch climb, hit-stop, screen shake, particle bursts",
            "progression": "10 escalating levels with unlockable skins and score multipliers",
        },
        "screens": raw.get("screens") or ["title_screen", "gameplay_hud", "pause_overlay", "garage_shop", "game_over_summary"],
        "levels": levels[:10],
        "economy": raw.get("economy")
        or {
            "soft_currency": "Sparks",
            "earn_per_clear": 25,
            "upgrades": ["score_boost", "shield_charge", "turbo_trail"],
        },
        "assets_manifest": assets,
        "audio_manifest": audio,
        "localization": loc,
    }


def run_stage1(
    game_id: str,
    genre: str,
    out_dir: Path,
    *,
    ref_apk: Path | None = None,
    upload_hf: bool = True,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Execute Stage 1: Cleanroom Blueprint generation -> HF Save -> temp cleanup."""
    stage_dir = out_dir / "stage1" / game_id
    stage_dir.mkdir(parents=True, exist_ok=True)

    ref_metrics = inspect_reference_apk_cleanroom(ref_apk)
    router = StudioRouterV6()
    skills_router = SkillsRouterV6(router=router)

    raw_bp: dict[str, Any] = {}
    model_used = "deterministic:fallback"
    selected_skills: list[str] = []

    if use_llm and router.gemini_api_key:
        ctx = skills_router.build_agent_context(
            role_id="game_director",
            task_description=f"Design a 100% original 60 FPS mobile Godot 4.8 cleanroom blueprint for '{game_id}' ({genre}) with 10 levels, economy, assets_manifest, audio_manifest, and English+Hindi localization.",
            genre=genre,
            max_skills=3,
            use_llm=True,
        )
        selected_skills = ctx["selected_skills"]
        prompt = (
            f"Create a cleanroom mobile game design blueprint JSON for game_id='{game_id}', genre='{genre}'.\n"
            f"Return STRICTLY valid JSON with keys: title, tagline_en, tagline_hi, core_loop (object), "
            f"screens (list), levels (list of 10 objects with level, name, difficulty, target_score, time_limit_s), "
            f"economy (object), assets_manifest (list of 3-5 objects with id, type='3d_glb', source='sculta', "
            f"max_triangles<=15000, desc), audio_manifest (object with bgm and sfx list), "
            f"localization (object with 'en' and 'hi' UI dictionaries)."
        )
        try:
            raw_text, model_used = router.generate_decision(
                prompt,
                system_instruction=ctx["system_prompt"][:5000],
                max_tokens=3072,
                expect_json=False,
            )
            parsed = safe_extract_json(raw_text)
            if isinstance(parsed, dict):
                raw_bp = parsed
        except Exception as exc:
            logger.warning("Stage 1 LLM blueprint generation fell back to normalized schema: %s", exc)

    blueprint = _normalize_blueprint(raw_bp, game_id, genre, ref_metrics)
    bp_path = stage_dir / "blueprint.json"
    bp_path.write_text(json.dumps(blueprint, indent=2, ensure_ascii=False), encoding="utf-8")

    hf_result: dict[str, Any] = {"uploaded": False, "skipped": not upload_hf}
    if upload_hf:
        vault = HFVaultV6()
        hf_result = vault.upload_file(
            bp_path,
            f"projects/{game_id}/stage1/blueprint.json",
            f"stage1({game_id}): save cleanroom blueprint.json",
        )

    return {
        "stage": "stage1",
        "status": "PASS",
        "game_id": game_id,
        "genre": genre,
        "title": blueprint["title"],
        "model_used": model_used,
        "selected_skills": selected_skills,
        "levels_count": len(blueprint["levels"]),
        "assets_planned": len(blueprint["assets_manifest"]),
        "localization_langs": sorted(blueprint["localization"].keys()),
        "blueprint_path": str(bp_path),
        "hf_checkpoint": hf_result,
    }
