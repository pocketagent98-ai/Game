"""Stage 0: Live API, Model, Music (Lyria 3.5), TTS (v1beta) & HF Vault Verification.

Runs independently in ~2-3 minutes to prove every critical provider & fallback works
before running Stage 1-6. Produces:
- `stage0_outputs/stage0_report.json`
- `stage0_outputs/test_lyria_bgm.mp3` (or `.wav`)
- `stage0_outputs/test_tts_voice.wav`
And backs them up to the user's Private Hugging Face Vault (`verification/stage0/`).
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
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "nvidia_discovered_count": len(router.live_nvidia_models),
        "checks": {},
    }

    logger.info("[Stage 0] Check 1/6: Testing moonshotai/kimi-k3.1-pro (Innovation Architect)...")
    try:
        txt, used = router.generate(
            "innovation_architect",
            "Give 3 original, copyright-safe gameplay twist ideas for a 3D arcade highway racing game in 3 short bullet points.",
            max_tokens=512,
            max_wall_s=150.0,
        )
        report["checks"]["innovation_architect"] = {"status": "PASS", "model_used": used, "chars": len(txt), "preview": txt[:260]}
    except Exception as exc:
        report["checks"]["innovation_architect"] = {"status": "FAIL", "error": str(exc)}

    logger.info("[Stage 0] Check 2/6: Testing godot_coder (poolside/laguna-xs-2.1)...")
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

    logger.info("[Stage 0] Check 3/6: Testing gatekeeper + 0ms-skip cooldown...")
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

    logger.info("[Stage 0] Check 4/6: Testing Gemini 4 Hydrogen (rare flagship backup)...")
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

    logger.info("[Stage 0] Check 5/6: Testing Lyria 3.5 Music Generation...")
    music_res = router.generate_music_lyria(
        "Create a 15-second upbeat synthwave arcade racing menu music loop, 124 BPM, crisp drums, energetic bass, instrumental only.",
        out / "test_lyria_bgm.mp3",
        duration_s=10,
    )
    report["checks"]["music_lyria"] = music_res

    logger.info("[Stage 0] Check 6/6: Testing Gemini 3.8 Flash TTS (v1beta)...")
    tts_res = router.generate_tts_v1beta(
        "Three, two, one, go! Turbo boost activated!",
        out / "test_tts_voice.wav",
    )
    report["checks"]["tts_v1beta"] = tts_res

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
    return report
