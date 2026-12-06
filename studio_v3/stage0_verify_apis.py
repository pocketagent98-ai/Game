"""Stage 0: Live API, Model, UPG-1 (30 RPM NIM Hard-Cap + Gemini Decision Router),
UPG-3 (Godot-Only Smart Skill Router), Music (Lyria 3.5), TTS (v1beta) & HF Vault Verification.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from studio_v3.router_v3 import StudioRouterV3

logger = logging.getLogger("studio_v3.stage0")


def run_stage0(out_dir: str | Path = "stage0_outputs", hf_repo: str = "") -> dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    router = StudioRouterV3()

    report: dict[str, Any] = {
        "stage": "stage0_verify_apis",
        "studio_version": router.config.get("version", "3.2.0"),
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "nvidia_discovered_count": len(router.live_nvidia_models),
        "checks": {},
    }

    # 1. Verify Innovation Architect (NVIDIA-first + Gemini fallback)
    logger.info("[Stage 0] Check 1/8: Testing innovation_architect...")
    try:
        txt, used = router.generate(
            "innovation_architect",
            "Give 3 original, copyright-safe gameplay twist ideas for a 2D/2.5D arcade puzzle game in 3 short bullets.",
            max_tokens=512,
            max_wall_s=90.0,
        )
        report["checks"]["innovation_architect"] = {"status": "PASS", "model_used": used, "chars": len(txt), "preview": txt[:240]}
    except Exception as exc:
        report["checks"]["innovation_architect"] = {"status": "FAIL", "error": str(exc)}

    # 2. Verify Fast NVIDIA Coder (poolside/laguna-xs-2.1 + 3-tier fallback)
    logger.info("[Stage 0] Check 2/8: Testing godot_coder...")
    try:
        txt, used = router.generate(
            "godot_coder",
            "Write a 6-line Godot 4.8 GDScript function `apply_drift_boost(delta: float, nitro: bool) -> float`.",
            max_tokens=512,
            max_wall_s=45.0,
        )
        report["checks"]["godot_coder"] = {"status": "PASS", "model_used": used, "chars": len(txt), "preview": txt[:220]}
    except Exception as exc:
        report["checks"]["godot_coder"] = {"status": "FAIL", "error": str(exc)}

    # 3. Verify Gatekeeper + 0ms-skip cooldown
    logger.info("[Stage 0] Check 3/8: Testing gatekeeper...")
    try:
        txt, used = router.generate(
            "gatekeeper",
            'Return ONLY valid JSON: {"ok": true, "engine": "godot_4.8"}',
            max_tokens=128,
            max_wall_s=30.0,
        )
        parsed = router.extract_json(txt)
        report["checks"]["gatekeeper"] = {"status": "PASS", "model_used": used, "parsed": parsed}
    except Exception as exc:
        report["checks"]["gatekeeper"] = {"status": "FAIL", "error": str(exc)}

    # 4. Verify UPG-1: Gemini High-Limit Decision Router (skill routing + log filtering) & 30 RPM NIM Hard-Cap
    logger.info("[Stage 0] Check 4/8: Testing UPG-1 Gemini Decision Router & 30 RPM NIM Limiter...")
    try:
        route_res = router.decide_route(
            "Build Godot 4.8 mobile touch controls and Jolt 3D vehicle physics",
            ["godot-4-gdscript", "unity-csharp", "godot-jolt-physics", "roblox-luau", "godot-mobile-touch", "unreal-cpp"],
            max_pick=3,
        )
        sample_log = (
            "INFO: Starting Godot 4.8 headless...\n" * 40
            + "SCRIPT ERROR: Invalid call. Nonexistent function 'look_at_target' in base 'Camera3D'.\n"
            + "   at: res://scripts/race_world.gd:142\n"
            + "ERROR: Failed loading resource: res://assets/models/car_01.glb\n"
            + "INFO: Exiting with status 1\n"
        )
        log_res = router.filter_error_log(sample_log, max_lines=5)
        nim_metrics = router.get_nim_rpm_metrics()
        assert nim_metrics["rpm_hard_cap"] == 30, f"Expected 30 RPM cap, got {nim_metrics['rpm_hard_cap']}"
        assert nim_metrics["min_gap_s"] >= 2.0, f"Expected >=2.0s gap, got {nim_metrics['min_gap_s']}"
        report["checks"]["upg1_decision_router_and_limiter"] = {
            "status": "PASS",
            "nim_metrics": nim_metrics,
            "route_test": route_res,
            "log_filter_test": log_res,
        }
    except Exception as exc:
        report["checks"]["upg1_decision_router_and_limiter"] = {"status": "FAIL", "error": str(exc)}

    # 5. Verify Gemini 4 Hydrogen directly
    logger.info("[Stage 0] Check 5/8: Testing Gemini 4 Hydrogen...")
    try:
        t0 = time.monotonic()
        txt = router._call_gemini(
            "gemini-4-hydrogen",
            "Reply with exactly: GEMINI_4_HYDROGEN_READY",
            max_tokens=64,
            thinking="low",
        )
        report["checks"]["gemini_4_hydrogen"] = {
            "status": "PASS",
            "elapsed_s": round(time.monotonic() - t0, 2),
            "preview": txt[:120],
        }
    except Exception as exc:
        report["checks"]["gemini_4_hydrogen"] = {"status": "FAIL", "error": str(exc)}

    # 6. Verify Original Music Generation (Lyria 3.5 v1beta -> Lyria RealTime WS -> Procedural)
    logger.info("[Stage 0] Check 6/8: Testing Lyria Music Generation...")
    music_res = router.generate_music_lyria(
        "Create a 12-second upbeat neon arcade puzzle menu music loop, 122 BPM, crisp synth, instrumental only.",
        out / "test_lyria_bgm.mp3",
        duration_s=10,
    )
    report["checks"]["music_lyria"] = music_res

    # 7. Verify Studio TTS (Gemini 3.8 Flash TTS on v1beta)
    logger.info("[Stage 0] Check 7/8: Testing Gemini 3.8 Flash TTS (v1beta)...")
    tts_res = router.generate_tts_v1beta(
        "Ready, Go!",
        out / "test_tts_voice.wav",
    )
    report["checks"]["tts_v1beta"] = tts_res

    # 8. Verify UPG-3: Godot-Only Smart Skill Router (blocks Unity/Unreal/Roblox, max 3 skills/call)
    logger.info("[Stage 0] Check 8/8: Testing UPG-3 Godot-Only Smart Skill Router...")
    try:
        from studio_v3.skills_router import GodotSkillsRouter

        sr = GodotSkillsRouter(router=router)
        noisy_extras = ["unity-urp-shaders", "unreal-ue5-blueprints", "roblox-luau-datastore"]
        puzzle_pick = sr.select_skills(
            "godot_core_engineer",
            "Build 8x8 Neon Block Surge puzzle grid with mobile drag controls and combo scoring",
            genre="puzzle_2d_3d",
            extra_candidates=noisy_extras,
            max_skills=3,
        )
        racing_pick = sr.select_skills(
            "godot_core_engineer",
            "Build 3D Turbo Drift Horizon vehicle steering, drift physics and mobile touch HUD",
            genre="racing_3d",
            extra_candidates=noisy_extras,
            max_skills=3,
        )
        assert puzzle_pick["skill_count"] <= 3 and racing_pick["skill_count"] <= 3
        assert puzzle_pick["blocked_non_godot_count"] == 3 and racing_pick["blocked_non_godot_count"] == 3
        report["checks"]["upg3_godot_skills_router"] = {
            "status": "PASS",
            "puzzle_pick": puzzle_pick,
            "racing_pick": racing_pick,
        }
    except Exception as exc:
        report["checks"]["upg3_godot_skills_router"] = {"status": "FAIL", "error": str(exc)}

    report["nim_rpm_metrics"] = router.get_nim_rpm_metrics()
    report["call_stats"] = router.call_stats
    report_path = out / "stage0_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("[Stage 0] Wrote report -> %s", report_path)

    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if hf_token:
        try:
            from huggingface_hub import HfApi

            api = HfApi(token=hf_token)
            user = api.whoami().get("name", "user")
            target_repo = hf_repo.strip() or os.environ.get("HF_DATASET_REPO", "").strip() or f"{user}/apex-drift-studio-vault"
            api.create_repo(repo_id=target_repo, repo_type="dataset", private=True, exist_ok=True)
            uploaded: list[str] = []
            for f in sorted(out.iterdir()):
                if f.is_file():
                    dest = f"verification/stage0/{f.name}"
                    api.upload_file(path_or_fileobj=str(f), path_in_repo=dest, repo_id=target_repo, repo_type="dataset")
                    uploaded.append(dest)
            report["hf_vault_sync"] = {"status": "PASS", "repo": target_repo, "files": uploaded}
            report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            report["hf_vault_sync"] = {"status": "FAIL", "error": str(exc)}
            report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n=== STAGE 0 VERIFICATION SUMMARY ===")
    print(json.dumps(report, indent=2, ensure_ascii=False))

    if (
        report["checks"].get("upg1_decision_router_and_limiter", {}).get("status") != "PASS"
        or report["checks"].get("upg3_godot_skills_router", {}).get("status") != "PASS"
    ):
        raise RuntimeError("UPG-1 / UPG-3 verification failed in Stage 0")
    return report
