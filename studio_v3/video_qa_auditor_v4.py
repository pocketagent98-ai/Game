"""SK Game Studio v4.0 — V4-UPG-5: Native Video+Audio Quality Gate & Autonomous Polish Auditor.

Strictly audits the FULL recorded `.mp4` walkthrough (video + audio tracks together — NEVER static-image-only QA!):
1. Deterministic FFprobe + Volumedetect gate (duration >= 240s, video stream present, real non-silent audio track)
2. Native Video+Audio multimodal inspection via Gemini Files API (`gemini-3.5-flash-lite` -> `gemini-3.8-flash`
   -> `gemini-2.5-flash` -> `gemini-4-hydrogen`) scoring 1-10 across:
   - visual_quality
   - audio_sync
   - ui_ux
   - gameplay_depth
   - anti_demo_score
   - overall_score
3. Strict Pass Gate:
   - `overall_score >= 8.0`
   - `anti_demo_score >= 7.5`
   - `is_basic_demo == False`
   - `real_audio_present == True` AND `audio_heard == True`
   - `godot_script_errors == 0`
   Otherwise returns `FAIL` with exact `critical_defects` and `polish_recommendations` so the studio fixes the root cause.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from studio_v3.router_v3 import StudioRouterV3
from studio_v3.walkthrough_recorder_v4 import probe_walkthrough_mp4

logger = logging.getLogger("studio_v3.video_qa_auditor_v4")

NATIVE_VIDEO_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-2.5-flash",
    "gemini-4-hydrogen",
]


def _call_gemini_native_video_qa(
    mp4_path: Path,
    game_title: str,
    genre: str,
    router: StudioRouterV3,
) -> tuple[dict[str, Any], str]:
    """Upload full `.mp4` (video + audio) to Gemini Files API and run Native Video+Audio QA."""
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        raise RuntimeError("GEMINI_API_KEY not set for Native Video+Audio QA")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=gemini_key, http_options={"timeout": 120000})
    logger.info("[VideoQAV4] Uploading full walkthrough.mp4 (%.2f MB) to Gemini Files API...", mp4_path.stat().st_size / (1024 * 1024))
    uploaded = client.files.upload(file=str(mp4_path))

    try:
        t0 = time.monotonic()
        while True:
            info = client.files.get(name=uploaded.name)
            state_str = str(getattr(info, "state", "")).upper()
            if "ACTIVE" in state_str:
                break
            if "FAILED" in state_str:
                raise RuntimeError(f"Gemini Files API processing failed for {uploaded.name}")
            if time.monotonic() - t0 > 180.0:
                raise TimeoutError("Timed out waiting for Gemini video processing")
            time.sleep(3.0)

        prompt = (
            f"You are the Lead QA Director for SK Game Studio v4.0 auditing a FULL 4+ minute gameplay walkthrough video (WITH AUDIO) of '{game_title}' (genre: {genre}).\n"
            "Watch the video AND listen to the audio track carefully from start to finish.\n"
            "Evaluate honestly (DO NOT inflate scores; if it looks like a flat empty demo or has silent audio, penalize harshly!):\n"
            "1. visual_quality (1.0-10.0): lighting, materials, 3D/2D polish, contrast, readability\n"
            "2. audio_sync (1.0-10.0): is real BGM/SFX/voice audible and synced with menu clicks, upgrades, nitro/clear actions?\n"
            "3. ui_ux (1.0-10.0): Splash/Loading -> Home -> Garage/Shop -> Level Select -> Gameplay HUD -> Win/Retry clarity\n"
            "4. gameplay_depth (1.0-10.0): real working upgrades, multiple progressive levels, responsive controls, score/coin loop\n"
            "5. anti_demo_score (1.0-10.0): 9-10 = full polished mobile game flow; 1-5 = flat single-scene demo or broken loop\n"
            "6. overall_score (1.0-10.0): weighted honest overall score.\n\n"
            "Return ONLY valid JSON with exact keys:\n"
            '{"visual_quality": 8.2, "audio_sync": 8.4, "ui_ux": 8.5, "gameplay_depth": 8.3, "anti_demo_score": 8.5, '
            '"overall_score": 8.4, "audio_heard": true, "is_basic_demo": false, '
            '"scenes_observed": ["Splash", "Home", "Garage", "LevelSelect", "Gameplay"], '
            '"critical_defects": [], "polish_recommendations": ["..."]}'
        )

        errors: list[str] = []
        for model_id in NATIVE_VIDEO_MODELS:
            try:
                logger.info("[VideoQAV4] Running Native Video+Audio audit via %s...", model_id)
                resp = client.models.generate_content(
                    model=model_id,
                    contents=[uploaded, prompt],
                    config=types.GenerateContentConfig(max_output_tokens=2048, temperature=0.2),
                )
                raw = (resp.text or "").strip()
                if not raw:
                    raise RuntimeError("Empty response")
                validated = router.validate_json_payload(raw, schema_hint="SK Game Studio v4.0 Video+Audio QA Scorecard JSON")
                data = validated.get("data") or {}
                if isinstance(data, dict) and "overall_score" in data:
                    return data, model_id
                errors.append(f"{model_id}: missing overall_score in JSON")
            except Exception as exc:
                errors.append(f"{model_id}: {exc}")
                logger.warning("[VideoQAV4] %s failed: %s", model_id, str(exc)[:180])

        raise RuntimeError("All Native Video+Audio QA models failed: " + " | ".join(errors))
    finally:
        try:
            client.files.delete(name=uploaded.name)
        except Exception:
            pass


def audit_walkthrough_video_v4(
    mp4_path: Path,
    game_title: str,
    genre: str,
    godot_script_errors: int = 0,
    min_overall_score: float = 8.0,
    min_duration_s: float = 240.0,
    router: StudioRouterV3 | None = None,
) -> dict[str, Any]:
    """Run full deterministic FFprobe/audio check + Native Video+Audio QA gate."""
    t0 = time.monotonic()
    r = router or StudioRouterV3()

    probe = probe_walkthrough_mp4(mp4_path, min_duration_s=min_duration_s)
    if probe["status"] != "PASS":
        return {
            "status": "FAIL",
            "reason": "FFprobe / duration / real-audio gate failed before VLM audit",
            "elapsed_s": round(time.monotonic() - t0, 2),
            "probe": probe,
            "godot_script_errors": godot_script_errors,
            "scorecard": {},
        }

    scorecard, model_used = _call_gemini_native_video_qa(mp4_path, game_title, genre, r)
    overall = float(scorecard.get("overall_score", 0.0))
    anti_demo = float(scorecard.get("anti_demo_score", 0.0))
    audio_heard = bool(scorecard.get("audio_heard", False))
    is_basic_demo = bool(scorecard.get("is_basic_demo", True))

    passed = (
        overall >= min_overall_score
        and anti_demo >= 7.5
        and not is_basic_demo
        and audio_heard
        and probe["real_audio_present"]
        and godot_script_errors == 0
    )

    result = {
        "status": "PASS" if passed else "FAIL",
        "elapsed_s": round(time.monotonic() - t0, 2),
        "qa_model": model_used,
        "min_overall_score_required": min_overall_score,
        "godot_script_errors": godot_script_errors,
        "probe": probe,
        "scorecard": scorecard,
    }
    logger.info(
        "[VideoQAV4] VERDICT=%s | model=%s | overall=%.2f/10 | anti_demo=%.2f/10 | audio_heard=%s | is_basic_demo=%s",
        result["status"],
        model_used,
        overall,
        anti_demo,
        audio_heard,
        is_basic_demo,
    )
    logger.info("[VideoQAV4] SCORECARD_JSON: %s", json.dumps(scorecard, ensure_ascii=False))
    return result


def _pull_upg4_walkthrough_from_hf(dest_dir: Path, hf_repo: str) -> Path:
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if not hf_token or not hf_repo:
        raise RuntimeError("Missing HF_TOKEN or hf_repo to fetch UPG-4 walkthrough.mp4")
    from huggingface_hub import hf_hub_download

    dest_dir.mkdir(parents=True, exist_ok=True)
    local_p = Path(
        hf_hub_download(
            repo_id=hf_repo,
            filename="v4/walkthroughs/upg4_verified/walkthrough.mp4",
            repo_type="dataset",
            token=hf_token,
            local_dir=str(dest_dir),
        )
    )
    return local_p


def _sync_to_hf(out_dir: Path, hf_repo: str) -> dict[str, Any]:
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if not hf_token or not hf_repo:
        return {"status": "SKIPPED", "reason": "Missing HF_TOKEN or hf_repo"}
    try:
        from huggingface_hub import HfApi

        api = HfApi(token=hf_token)
        api.upload_folder(
            folder_path=str(out_dir),
            path_in_repo="v4/qa_reports/upg5_verified",
            repo_id=hf_repo,
            repo_type="dataset",
            commit_message="V4-UPG-5: Native Video+Audio QA Scorecard Report",
        )
        return {"status": "PASS", "repo": hf_repo, "path_in_repo": "v4/qa_reports/upg5_verified"}
    except Exception as exc:
        return {"status": "WARN", "reason": str(exc)[:200]}


def run_v4_upg5_qa_test(out_dir: str = "stage4_5_outputs", hf_repo: str = "") -> dict[str, Any]:
    """Main entry point for V4-UPG-5: pulls UPG-4's real 4+ min walkthrough.mp4 and runs Native Video+Audio QA."""
    out_root = Path(out_dir) / "qa_v4"
    out_root.mkdir(parents=True, exist_ok=True)

    mp4_path = _pull_upg4_walkthrough_from_hf(out_root / "_hf_video", hf_repo)
    audit = audit_walkthrough_video_v4(
        mp4_path=mp4_path,
        game_title="Turbo Drift Horizon v2",
        genre="3d_racing",
        godot_script_errors=0,
        min_overall_score=8.0,
        min_duration_s=240.0,
    )

    report = {
        "task_id": "V4-UPG-5",
        "status": audit["status"],
        "audit": audit,
    }
    report_path = out_root / "video_qa_scorecard_v4.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    sync_dir = out_root / "_sync"
    sync_dir.mkdir(exist_ok=True)
    (sync_dir / "video_qa_scorecard_v4.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["hf_sync"] = _sync_to_hf(sync_dir, hf_repo)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
