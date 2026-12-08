"""SK Game Studio v5.0 — V5-UPG-5: Strict Native Video+Audio Quality Gate (Zero 8.4 Bias).

Strictly audits the FULL recorded `.mp4` walkthrough (video + audio tracks together — NEVER static-image-only QA!):
1. Deterministic FFprobe + Volumedetect gate (duration >= 240s, video stream present, real non-silent audio track).
2. Strict Native Video+Audio multimodal inspection via Gemini Files API using flagship judges ONLY:
   `gemini-4-hydrogen` -> `gemini-3.8-flash` -> `gemini-2.5-flash` (NO `flash-lite`!).
3. Zero-Bias Prompt:
   - Placeholder schema uses `0.0` / `false` / `true` (NO `8.4` example numbers!).
   - Explicit baseline `5.0` rubric: empty road, placeholder boxes, missing/silent audio, or flat demo UI => hard REJECT.
4. Strict Pass Gate:
   - `overall_score >= 8.0`
   - `anti_demo_score >= 7.5`
   - `is_basic_demo == False`
   - `real_audio_present == True` AND `audio_heard == True`
   - `godot_script_errors == 0`
   Otherwise returns `FAIL` with exact `critical_defects` so `agent_coder_v5.py` fixes root causes iteratively.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from studio_v3.router_v3 import StudioRouterV3
from studio_v3.router_v5_safe import safe_extract_json
from studio_v3.walkthrough_recorder_v4 import probe_walkthrough_mp4

logger = logging.getLogger("studio_v3.video_qa_auditor_v4")

# Strict v5.0 judge chain — NO flash-lite!
NATIVE_VIDEO_MODELS = [
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-2.5-flash",
]


def _build_strict_qa_prompt(game_title: str, genre: str) -> str:
    return (
        f"You are the Strict QA Director for SK Game Studio v5.0 auditing a FULL 4+ minute gameplay walkthrough video "
        f"(WITH AUDIO) of '{game_title}' (genre: {genre}).\n"
        "Watch the entire video AND listen closely to the audio track from start to finish.\n\n"
        "STRICT SCORING RUBRIC (BASELINE = 5.0/10):\n"
        "- Start every category at 5.0 (average prototype). Only award >= 8.0 when you see genuine commercial mobile quality.\n"
        "- HARD REJECT RULES (set is_basic_demo=true and overall_score <= 4.5 if ANY apply):\n"
        "  * Empty road/void, untextured placeholder boxes, or static single-screen demo look.\n"
        "  * Missing audio, dead silence, or broken/unresponsive gameplay.\n"
        "  * Missing core mobile screens (must show Splash/Loading -> Home -> Garage/Shop -> Level Select -> Gameplay -> Win/Retry).\n\n"
        "Score 1.0 to 10.0 honestly across:\n"
        "1. visual_quality: lighting, materials, 3D/2D polish, contrast, readability\n"
        "2. audio_sync: real BGM + SFX audible and synced with clicks, upgrades, boosts/clears\n"
        "3. ui_ux: complete flow, crisp buttons, legible HUD, smooth transitions\n"
        "4. gameplay_depth: real progressive levels, upgrades, controls, win/lose/retry loop\n"
        "5. anti_demo_score: 8-10 = authentic mobile game; 1-5 = basic demo/prototype\n"
        "6. overall_score: honest weighted average\n\n"
        "Return ONLY valid JSON matching this exact schema (replace 0.0 placeholders with your true scores):\n"
        '{"visual_quality": 0.0, "audio_sync": 0.0, "ui_ux": 0.0, "gameplay_depth": 0.0, '
        '"anti_demo_score": 0.0, "overall_score": 0.0, "audio_heard": false, "is_basic_demo": true, '
        '"scenes_observed": [], "critical_defects": [], "polish_recommendations": []}'
    )


def _call_gemini_native_video_qa(
    mp4_path: Path,
    game_title: str,
    genre: str,
    router: StudioRouterV3,
) -> tuple[dict[str, Any], str]:
    """Upload full `.mp4` (video + audio) to Gemini Files API and run Strict Native Video+Audio QA."""
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        raise RuntimeError("GEMINI_API_KEY not set for Native Video+Audio QA")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=gemini_key, http_options={"timeout": 180000})
    logger.info(
        "[VideoQAV5] Uploading full walkthrough.mp4 (%.2f MB) to Gemini Files API...",
        mp4_path.stat().st_size / (1024 * 1024),
    )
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

        prompt = _build_strict_qa_prompt(game_title, genre)

        errors: list[str] = []
        for model_id in NATIVE_VIDEO_MODELS:
            try:
                logger.info("[VideoQAV5] Running Strict Native Video+Audio audit via %s...", model_id)
                resp = client.models.generate_content(
                    model=model_id,
                    contents=[uploaded, prompt],
                    config=types.GenerateContentConfig(max_output_tokens=2048, temperature=0.1),
                )
                raw = (resp.text or "").strip()
                if not raw:
                    raise RuntimeError("Empty response")
                try:
                    data = safe_extract_json(raw)
                except ValueError:
                    validated = router.validate_json_payload(
                        raw, schema_hint="SK Game Studio v5.0 Strict Video+Audio QA Scorecard JSON"
                    )
                    data = validated.get("data") or {}
                if isinstance(data, dict) and "overall_score" in data:
                    return data, model_id
                errors.append(f"{model_id}: missing overall_score in JSON")
            except Exception as exc:
                errors.append(f"{model_id}: {exc}")
                logger.warning("[VideoQAV5] %s failed: %s", model_id, str(exc)[:180])

        raise RuntimeError("All Strict Native Video+Audio QA models failed: " + " | ".join(errors))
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
    """Run full deterministic FFprobe/audio check + Strict Native Video+Audio QA gate."""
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
        "strict_v5_rubric": True,
        "min_overall_score_required": min_overall_score,
        "godot_script_errors": godot_script_errors,
        "probe": probe,
        "scorecard": scorecard,
    }
    logger.info(
        "[VideoQAV5] VERDICT=%s | model=%s | overall=%.2f/10 | anti_demo=%.2f/10 | audio_heard=%s | is_basic_demo=%s",
        result["status"],
        model_used,
        overall,
        anti_demo,
        audio_heard,
        is_basic_demo,
    )
    logger.info("[VideoQAV5] SCORECARD_JSON: %s", json.dumps(scorecard, ensure_ascii=False))
    return result


def _pull_upg4_walkthrough_from_hf(dest_dir: Path, hf_repo: str) -> Path:
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    target_repo = hf_repo or os.environ.get("HF_DATASET_REPO", "").strip() or "Kumarverma11/apex-drift-studio-vault"
    if not hf_token:
        raise RuntimeError("Missing HF_TOKEN to fetch walkthrough.mp4")
    from huggingface_hub import hf_hub_download

    dest_dir.mkdir(parents=True, exist_ok=True)
    local_p = Path(
        hf_hub_download(
            repo_id=target_repo,
            filename="v4/walkthroughs/upg4_verified/walkthrough.mp4",
            repo_type="dataset",
            token=hf_token,
            local_dir=str(dest_dir),
        )
    )
    return local_p


def _sync_to_hf(out_dir: Path, hf_repo: str) -> dict[str, Any]:
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    target_repo = hf_repo or os.environ.get("HF_DATASET_REPO", "").strip() or "Kumarverma11/apex-drift-studio-vault"
    if not hf_token:
        return {"status": "SKIPPED", "reason": "Missing HF_TOKEN"}
    try:
        from huggingface_hub import HfApi

        api = HfApi(token=hf_token)
        api.upload_folder(
            folder_path=str(out_dir),
            path_in_repo="v5/qa_reports/upg5_strict_verified",
            repo_id=target_repo,
            repo_type="dataset",
            commit_message="V5-UPG-5: Strict Native Video+Audio QA Scorecard Report (Zero 8.4 Bias)",
        )
        return {"status": "PASS", "repo": target_repo, "path_in_repo": "v5/qa_reports/upg5_strict_verified"}
    except Exception as exc:
        return {"status": "WARN", "reason": str(exc)[:200]}


def run_v4_upg5_qa_test(out_dir: str = "stage4_5_outputs", hf_repo: str = "") -> dict[str, Any]:
    """Backwards-compatible entry point running the strict v5.0 Native Video+Audio QA audit."""
    out_root = Path(out_dir) / "qa_v5"
    out_root.mkdir(parents=True, exist_ok=True)
    mp4_path = _pull_upg4_walkthrough_from_hf(out_root / "_hf_video", hf_repo)
    audit = audit_walkthrough_video_v4(
        mp4_path=mp4_path,
        game_title="Turbo Drift Horizon",
        genre="3d_racing",
        godot_script_errors=0,
        min_overall_score=8.0,
        min_duration_s=240.0,
    )
    report = {"task_id": "V5-UPG-5", "status": audit["status"], "audit": audit}
    (out_root / "video_qa_scorecard_v5.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def run_v5_upg5_strict_qa_self_test(out_dir: str = "stage4_5_outputs", hf_repo: str = "") -> dict[str, Any]:
    """V5-UPG-5 verification: validates zero 8.4 bias, no flash-lite, PulseAudio/FFmpeg readiness, and live strict judge."""
    out_root = Path(out_dir) / "v5_upg5_strict_qa"
    out_root.mkdir(parents=True, exist_ok=True)

    # 1. Verify zero 8.4 bias and no flash-lite in judge chain
    prompt_txt = _build_strict_qa_prompt("VerifyGame", "3d_racing")
    no_84_bias = ("8.4" not in prompt_txt) and ("0.0" in prompt_txt) and ("5.0" in prompt_txt)
    no_flash_lite = all("flash-lite" not in m for m in NATIVE_VIDEO_MODELS)

    # 2. Verify PulseAudio + FFmpeg + Xvfb are ready in CI
    pulse_ok = shutil.which("pulseaudio") is not None and shutil.which("pactl") is not None
    ffmpeg_ok = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
    xvfb_ok = shutil.which("xvfb-run") is not None or shutil.which("Xvfb") is not None
    sinks_out = ""
    if pulse_ok:
        p = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True, check=False)
        sinks_out = (p.stdout or "").strip()

    # 3. Live strict Native Video+Audio QA run on a real 4+ min walkthrough.mp4 from HF
    mp4_path = _pull_upg4_walkthrough_from_hf(out_root / "_hf_video", hf_repo)
    audit = audit_walkthrough_video_v4(
        mp4_path=mp4_path,
        game_title="Turbo Drift Horizon (Old v4 Baseline Audit)",
        genre="3d_racing",
        godot_script_errors=0,
        min_overall_score=8.0,
        min_duration_s=240.0,
    )
    valid_scorecard = isinstance(audit.get("scorecard"), dict) and "overall_score" in audit["scorecard"]
    used_strict_model = audit.get("qa_model", "") in NATIVE_VIDEO_MODELS

    gate_verified = no_84_bias and no_flash_lite and pulse_ok and ffmpeg_ok and xvfb_ok and valid_scorecard and used_strict_model
    report = {
        "task_id": "V5-UPG-5",
        "status": "PASS" if gate_verified else "FAIL",
        "checks": {
            "no_84_bias": no_84_bias,
            "no_flash_lite": no_flash_lite,
            "pulse_ok": pulse_ok,
            "ffmpeg_ok": ffmpeg_ok,
            "xvfb_ok": xvfb_ok,
            "pulse_sinks": sinks_out,
            "used_strict_model": audit.get("qa_model", ""),
            "valid_scorecard": valid_scorecard,
        },
        "live_strict_audit": audit,
    }
    (out_root / "v5_upg5_strict_qa_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["hf_sync"] = _sync_to_hf(out_root, hf_repo)
    logger.info(
        "[V5-UPG-5] Gate Verified=%s | model=%s | honest_score=%.2f/10 | verdict_on_v4_video=%s",
        report["status"],
        audit.get("qa_model", ""),
        float(audit.get("scorecard", {}).get("overall_score", 0.0)),
        audit.get("status"),
    )
    return report
