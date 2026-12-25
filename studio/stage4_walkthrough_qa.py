"""SK Game Studio v6.0 — Stage 4: Honest Video+Audio Walkthrough & Mobile Agent Tester (`studio/stage4_walkthrough_qa.py`).

ZERO FAKE FALLBACKS / HONEST NATIVE VIDEO+AUDIO QA ARCHITECTURE:
- Auto-syncs verified `projects/<game_id>/stage3/godot_project` from HF Vault when running standalone.
- Runs Mobile Agent Tester across 3 viewports (Phone 16:9 1280x720 EN, Phone 20:9 1440x648 HI, Tablet 4:3 1024x768 EN),
  verifying 0 errors, cold_start_ms < 3000, < 100 draw calls, gl_compatibility, and EN/HI localization.
- Captures real >= 120s `walkthrough.mp4` via Xvfb + PulseAudio (`sk_null.monitor`) + FFmpeg in `SK_WALKTHROUGH=1` mode.
- Verifies video & audio streams via `ffprobe` + `volumedetect` (`has_video`, `has_audio`, `duration_s >= 120`, `mean_audio_db > -50.0`).
- Uploads full `walkthrough.mp4` to Gemini Files API, polls until `ACTIVE`, and judges natively (Video+Audio)
  with honest `>= 8.0/10` pass gate (if Gemini judge fails -> returns 0.0 and FAIL; ZERO deterministic fallback).
- Uploads `walkthrough.mp4`, `mobile_test_report.json`, and `qa_report.json` to HF Vault `projects/<game_id>/stage4/` and wipes `/tmp`.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib import request as urlrequest

from studio.hf_vault import HFVaultV6
from studio.mobile_agent_tester import run_mobile_agent_tests
from studio.router import GEMINI_API_BASE, safe_extract_json

logger = logging.getLogger("studio.stage4_walkthrough_qa")

QA_TARGET_SCORE = 8.0
MIN_WALKTHROUGH_DURATION_S = 120.0
MIN_AUDIO_DB = -50.0
GEMINI_UPLOAD_BASE = "https://generativelanguage.googleapis.com/upload/v1beta/files"
GEMINI_FILES_BASE = "https://generativelanguage.googleapis.com/v1beta"


def _ensure_pulse_null_sink() -> bool:
    """Ensure PulseAudio daemon + `sk_null` null sink are running so Godot audio routes to `sk_null.monitor`."""
    pactl = shutil.which("pactl")
    pulseaudio = shutil.which("pulseaudio")
    if not pactl:
        return False

    chk = subprocess.run([pactl, "info"], capture_output=True, text=True, check=False)
    if chk.returncode != 0 and pulseaudio:
        subprocess.run([pulseaudio, "--start", "--exit-idle-time=-1"], capture_output=True, text=True, check=False)
        time.sleep(1.0)

    srcs = subprocess.run([pactl, "list", "short", "sources"], capture_output=True, text=True, check=False)
    if "sk_null.monitor" in (srcs.stdout or ""):
        return True

    subprocess.run(
        [pactl, "load-module", "module-null-sink", "sink_name=sk_null", "sink_properties=device.description=SK_Null_Sink"],
        capture_output=True,
        text=True,
        check=False,
    )
    subprocess.run([pactl, "set-default-sink", "sk_null"], capture_output=True, text=True, check=False)
    srcs2 = subprocess.run([pactl, "list", "short", "sources"], capture_output=True, text=True, check=False)
    return "sk_null.monitor" in (srcs2.stdout or "")


def _probe_video(mp4_path: Path) -> dict[str, Any]:
    if not mp4_path.is_file():
        return {"exists": False, "has_video": False, "has_audio": False, "duration_s": 0.0, "bytes": 0, "mean_audio_db": -91.0}

    size_bytes = mp4_path.stat().st_size
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {"exists": True, "has_video": False, "has_audio": False, "duration_s": 0.0, "bytes": size_bytes, "mean_audio_db": -91.0}

    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height:format=duration",
            "-of",
            "json",
            str(mp4_path),
        ],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    has_video = False
    has_audio = False
    duration_s = 0.0
    video_codec = ""
    audio_codec = ""
    width = 0
    height = 0
    try:
        data = json.loads(proc.stdout or "{}")
        for st in data.get("streams") or []:
            if st.get("codec_type") == "video":
                has_video = True
                video_codec = str(st.get("codec_name", ""))
                width = int(st.get("width", 0))
                height = int(st.get("height", 0))
            elif st.get("codec_type") == "audio":
                has_audio = True
                audio_codec = str(st.get("codec_name", ""))
        duration_s = float((data.get("format") or {}).get("duration", 0.0))
    except Exception:
        pass

    mean_vol_db = -91.0
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and has_audio:
        vproc = subprocess.run(
            [ffmpeg, "-i", str(mp4_path), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", vproc.stderr or "")
        if m:
            mean_vol_db = float(m.group(1))

    return {
        "exists": True,
        "bytes": size_bytes,
        "size_mb": round(size_bytes / (1024 * 1024), 2),
        "has_video": has_video,
        "has_audio": has_audio,
        "video_codec": video_codec,
        "audio_codec": audio_codec,
        "width": width,
        "height": height,
        "duration_s": round(duration_s, 2),
        "mean_audio_db": round(mean_vol_db, 1),
    }


def _record_walkthrough(
    proj_dir: Path,
    out_mp4: Path,
    *,
    duration_s: int = 125,
    width: int = 1280,
    height: int = 720,
) -> dict[str, Any]:
    """Record live Godot SK_WALKTHROUGH=1 gameplay on Xvfb + PulseAudio (`sk_null.monitor`) into H.264+AAC MP4."""
    godot_bin = shutil.which("godot")
    xvfb_bin = shutil.which("Xvfb")
    ffmpeg_bin = shutil.which("ffmpeg")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    if not (godot_bin and xvfb_bin and ffmpeg_bin):
        return {
            "recorded_live": False,
            "error": "Missing required binary (godot, Xvfb, or ffmpeg)",
            "probe": {"exists": False, "has_video": False, "has_audio": False, "duration_s": 0.0, "mean_audio_db": -91.0},
        }

    use_pulse = _ensure_pulse_null_sink()
    display_num = ":94"
    xvfb_proc = subprocess.Popen(
        [xvfb_bin, display_num, "-screen", "0", f"{width}x{height}x24", "-ac"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1.2)

    env = os.environ.copy()
    env["DISPLAY"] = display_num
    env["LIBGL_ALWAYS_SOFTWARE"] = "1"
    env["SK_WALKTHROUGH"] = "1"
    env["SK_AUTOPLAY"] = "1"
    env["SK_SMOKE_TEST"] = "0"
    env["SK_SCREENSHOT_AUDIT"] = "0"
    env["SK_LOCALE"] = "en"
    if use_pulse:
        env["PULSE_SINK"] = "sk_null"

    godot_cmd = [
        godot_bin,
        "--path",
        str(proj_dir),
        "--rendering-driver",
        "opengl3",
        "--resolution",
        f"{width}x{height}",
    ]
    if use_pulse:
        godot_cmd += ["--audio-driver", "PulseAudio"]

    godot_log_path = out_mp4.parent / "godot_walkthrough.log"
    godot_log_fh = godot_log_path.open("w", encoding="utf-8", errors="replace")
    godot_proc = subprocess.Popen(
        godot_cmd,
        env=env,
        stdout=godot_log_fh,
        stderr=subprocess.STDOUT,
        text=True,
    )
    time.sleep(2.5)  # Allow Godot scene + BGM to initialize before capture

    ff_cmd = [
        ffmpeg_bin,
        "-y",
        "-video_size",
        f"{width}x{height}",
        "-framerate",
        "20",
        "-f",
        "x11grab",
        "-i",
        display_num,
    ]
    if use_pulse:
        ff_cmd += ["-f", "pulse", "-i", "sk_null.monitor"]
    else:
        ff_cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]

    ff_cmd += [
        "-t",
        str(duration_s),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "27",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]

    ff_rc = -1
    ff_err_tail = ""
    try:
        ff_proc = subprocess.run(
            ff_cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=duration_s + 120,
            check=False,
        )
        ff_rc = ff_proc.returncode
        ff_err_tail = (ff_proc.stderr or "")[-600:]
    finally:
        for p in (godot_proc, xvfb_proc):
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        try:
            godot_log_fh.close()
        except Exception:
            pass

    probe = _probe_video(out_mp4)
    return {
        "recorded_live": True,
        "ffmpeg_rc": ff_rc,
        "ffmpeg_err_tail": ff_err_tail,
        "pulse_audio_captured": use_pulse,
        "godot_log_path": str(godot_log_path),
        "probe": probe,
    }


def _upload_video_to_gemini_files_api(mp4_path: Path, api_key: str) -> tuple[str, str]:
    """Upload full walkthrough.mp4 via Gemini resumable Files API and poll until state == ACTIVE."""
    file_bytes = mp4_path.read_bytes()
    num_bytes = len(file_bytes)

    # 1. Start resumable upload session
    start_url = f"{GEMINI_UPLOAD_BASE}?key={api_key}"
    meta = json.dumps({"file": {"display_name": mp4_path.name}}).encode("utf-8")
    start_req = urlrequest.Request(
        start_url,
        data=meta,
        headers={
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(num_bytes),
            "X-Goog-Upload-Header-Content-Type": "video/mp4",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlrequest.urlopen(start_req, timeout=60) as resp:
        upload_url = resp.headers.get("X-Goog-Upload-URL") or resp.headers.get("x-goog-upload-url")
    if not upload_url:
        raise RuntimeError("Gemini Files API did not return X-Goog-Upload-URL")

    # 2. Upload MP4 bytes
    up_req = urlrequest.Request(
        upload_url,
        data=file_bytes,
        headers={
            "Content-Length": str(num_bytes),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
        },
        method="POST",
    )
    with urlrequest.urlopen(up_req, timeout=300) as resp:
        info = json.loads(resp.read().decode("utf-8"))
    fobj = info.get("file") if isinstance(info.get("file"), dict) else info
    file_name = str(fobj.get("name", ""))
    file_uri = str(fobj.get("uri", ""))
    if not file_name or not file_uri:
        raise RuntimeError(f"Gemini Files API upload returned incomplete metadata: {info}")

    # 3. Poll until ACTIVE
    deadline = time.time() + 240.0
    while time.time() < deadline:
        poll_url = f"{GEMINI_FILES_BASE}/{file_name}?key={api_key}"
        with urlrequest.urlopen(poll_url, timeout=30) as presp:
            pinfo = json.loads(presp.read().decode("utf-8"))
        state = str(pinfo.get("state", ""))
        if state == "ACTIVE":
            return file_name, str(pinfo.get("uri", file_uri))
        if state == "FAILED":
            raise RuntimeError(f"Gemini Files API processing FAILED: {pinfo}")
        time.sleep(3.0)

    raise TimeoutError(f"Gemini Files API video {file_name} did not become ACTIVE within 240s")


def _delete_gemini_file(file_name: str, api_key: str) -> None:
    if not file_name or not api_key:
        return
    try:
        req = urlrequest.Request(f"{GEMINI_FILES_BASE}/{file_name}?key={api_key}", method="DELETE")
        with urlrequest.urlopen(req, timeout=20):
            pass
    except Exception:
        pass


def _judge_video_audio_native_gemini(
    mp4_path: Path,
    mobile_report: dict[str, Any],
    video_info: dict[str, Any],
    blueprint: dict[str, Any],
) -> dict[str, Any]:
    """Honest Native Video+Audio Gemini Judge via Gemini Files API. ZERO fake fallbacks."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    probe = video_info.get("probe") or {}

    if not api_key:
        return {
            "overall_score": 0.0,
            "passed_qa_gate": False,
            "judge_model": "none",
            "error": "GEMINI_API_KEY missing — honest FAIL (zero fake fallback)",
            "strengths": [],
            "issues": ["GEMINI_API_KEY missing"],
        }

    if not mp4_path.is_file() or not probe.get("has_video") or not probe.get("has_audio"):
        return {
            "overall_score": 0.0,
            "passed_qa_gate": False,
            "judge_model": "none",
            "error": "Invalid or missing video/audio stream — honest FAIL",
            "strengths": [],
            "issues": ["Missing valid video or audio stream"],
        }

    prompt = (
        "You are an HONEST, strict AAA Mobile Game QA Director evaluating a live gameplay walkthrough video + audio.\n"
        f"Game: {blueprint.get('title', 'Nitro Surge: Track Rivals')} ({blueprint.get('genre', 'racing_3d')})\n"
        f"Mobile Agent Tester telemetry: status={mobile_report.get('status')}, "
        f"60fps_lock={mobile_report.get('mobile_60fps_lock_ok')}, "
        f"max_cold_start_ms={mobile_report.get('max_cold_start_ms')}, "
        f"max_draw_calls={mobile_report.get('max_estimated_draw_calls')}, "
        f"locales={mobile_report.get('locales_verified')}\n"
        f"FFprobe Video+Audio telemetry: duration_s={probe.get('duration_s')}, "
        f"resolution={probe.get('width')}x{probe.get('height')}, "
        f"mean_audio_db={probe.get('mean_audio_db')} dB\n\n"
        "Watch AND listen to the entire video from start to finish.\n"
        "AUTO-FAIL CONDITIONS (must score < 5.0 if ANY apply):\n"
        "- BoxMesh / primitive blocky placeholder cars instead of real 3D car meshes\n"
        "- Empty, broken, or black Home Showroom or Garage screen\n"
        "- Silent, missing, or broken audio (no BGM/SFX/engine sound)\n"
        "- Frozen video or unreadable/obstructed gameplay HUD\n\n"
        "Score honestly from 0.0 to 10.0 across:\n"
        "1. visual_polish (3D cars with real textures/paint, PBR track & side terrain, neon roadside props, lighting)\n"
        "2. garage_and_ui (Home showroom, Garage real car names, 4 green stat bars, paint change, upgrade animation, clean non-obstructive HUD)\n"
        "3. gameplay_action (smooth racing motion, steering/drift, nitro, rivals, ramps/pickups, finish fireworks & victory screen)\n"
        "4. audio_mix (audible BGM, engine loop, UI/upgrade/nitro/victory SFX)\n"
        "5. mobile_readiness (clean framing, readable HUD, 60 FPS architecture)\n\n"
        "Return STRICT JSON ONLY (no markdown prose):\n"
        "{\n"
        '  "overall_score": <float 0.0-10.0>,\n'
        '  "subscores": {"visual_polish": <float>, "garage_and_ui": <float>, "gameplay_action": <float>, "audio_mix": <float>, "mobile_readiness": <float>},\n'
        '  "auto_fail_triggered": <bool>,\n'
        '  "verdict_summary": "<concise honest summary of what you saw and heard>",\n'
        '  "strengths": ["..."],\n'
        '  "issues": ["..."]\n'
        "}"
    )

    file_name = ""
    try:
        logger.info("[Stage4 Gemini Files API] Uploading %s (%.2f MB)...", mp4_path.name, mp4_path.stat().st_size / (1024 * 1024))
        file_name, file_uri = _upload_video_to_gemini_files_api(mp4_path, api_key)
        logger.info("[Stage4 Gemini Files API] File ACTIVE: %s", file_name)

        last_err = ""
        for attempt in range(2):
            for model in ("gemini-3-flash-preview", "gemini-2.5-flash", "gemini-4-hydrogen", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"):
                try:
                    url = f"{GEMINI_API_BASE}/{model}:generateContent?key={api_key}"
                    payload = {
                        "contents": [
                            {
                                "role": "user",
                                "parts": [
                                    {"file_data": {"mime_type": "video/mp4", "file_uri": file_uri}},
                                    {"text": prompt},
                                ],
                            }
                        ],
                        "generationConfig": {"temperature": 0.15, "maxOutputTokens": 1200, "thinkingConfig": {"thinkingBudget": 0}},
                    }
                    req = urlrequest.Request(
                        url,
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    try:
                        with urlrequest.urlopen(req, timeout=180) as resp:
                            body = json.loads(resp.read().decode("utf-8"))
                    except Exception as inner_exc:
                        if "HTTP Error 400" in str(inner_exc):
                            payload["generationConfig"].pop("thinkingConfig", None)
                            req2 = urlrequest.Request(
                                url,
                                data=json.dumps(payload).encode("utf-8"),
                                headers={"Content-Type": "application/json"},
                                method="POST",
                            )
                            with urlrequest.urlopen(req2, timeout=180) as resp:
                                body = json.loads(resp.read().decode("utf-8"))
                        else:
                            raise
                    parts = body["candidates"][0]["content"]["parts"]
                    raw = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
                    parsed = safe_extract_json(raw)
                    if isinstance(parsed, dict) and "overall_score" in parsed:
                        score = round(float(parsed["overall_score"]), 2)
                        auto_fail = bool(parsed.get("auto_fail_triggered", False))
                        parsed["overall_score"] = score
                        parsed["passed_qa_gate"] = (score >= QA_TARGET_SCORE) and (not auto_fail)
                        parsed["pass_threshold"] = QA_TARGET_SCORE
                        parsed["judge_model"] = model
                        parsed["judge_mode"] = "native_video_audio_files_api"
                        return parsed
                    last_err = f"Non-JSON response from {model}: {raw[:200]}"
                except Exception as exc:
                    last_err = f"{model}: {str(exc)[:200]}"
                    logger.warning("Native Video+Audio Judge attempt %d %s failed: %s", attempt + 1, model, last_err)
                    time.sleep(6.2)
            if attempt == 0:
                logger.warning("Native Video+Audio Judge transient error across models — backing off 20s before retry...")
                time.sleep(20.0)

        return {
            "overall_score": 0.0,
            "passed_qa_gate": False,
            "judge_model": "failed",
            "judge_mode": "native_video_audio_files_api",
            "error": f"All Gemini models failed: {last_err}",
            "strengths": [],
            "issues": [last_err],
        }
    except Exception as exc:
        logger.error("Gemini Files API Video+Audio Judge failed: %s", exc)
        return {
            "overall_score": 0.0,
            "passed_qa_gate": False,
            "judge_model": "failed",
            "judge_mode": "native_video_audio_files_api",
            "error": str(exc)[:300],
            "strengths": [],
            "issues": [str(exc)[:300]],
        }
    finally:
        _delete_gemini_file(file_name, api_key)


def run_stage4(
    game_id: str,
    blueprint_path: Path,
    proj_dir: Path,
    out_dir: Path,
    *,
    duration_s: int = 125,
    upload_hf: bool = True,
    max_polish_rounds: int = 1,
) -> dict[str, Any]:
    """Execute Stage 4: HF Sync -> Mobile Agent Tester -> >=120s Xvfb+PulseAudio Walkthrough -> Native Video+Audio Gemini Judge."""
    tmp_sync_dir: Path | None = None
    try:
        # Auto-sync verified Stage 3 Godot project from HF Vault if not present locally
        if not (proj_dir / "project.godot").is_file():
            tmp_sync_dir = Path(tempfile.mkdtemp(prefix=f"sk_stage4_sync_{game_id}_"))
            vault = HFVaultV6()
            synced = vault.download_folder(f"projects/{game_id}/stage3/godot_project", tmp_sync_dir / "godot_project")
            logger.info("[Stage4 HF Sync] Downloaded %d Stage 3 Godot project files from HF Vault", synced)
            proj_dir = tmp_sync_dir / "godot_project"

        bp_file = blueprint_path if blueprint_path.is_file() else (proj_dir / "data" / "blueprint.json")
        blueprint = json.loads(bp_file.read_text(encoding="utf-8")) if bp_file.is_file() else {
            "game_id": game_id,
            "title": "Nitro Surge: Track Rivals",
            "genre": "racing_3d",
        }
        genre = str(blueprint.get("genre", "racing_3d"))

        # Ensure Godot 4.8 headless import pass runs before testing/recording so all GLBs/textures/audio are imported
        godot_bin = shutil.which("godot")
        if godot_bin and (proj_dir / "project.godot").is_file():
            logger.info("[Stage4] Running Godot headless --import pass...")
            subprocess.run(
                [godot_bin, "--headless", "--path", str(proj_dir), "--import", "--quit"],
                capture_output=True,
                text=True,
                timeout=240,
                check=False,
            )

        stage4_dir = out_dir / "stage4" / game_id
        if stage4_dir.exists():
            shutil.rmtree(stage4_dir)
        stage4_dir.mkdir(parents=True, exist_ok=True)
        mp4_path = stage4_dir / "walkthrough.mp4"

        # 1. Mobile Agent Tester (3 viewports: 16:9 EN, 20:9 HI, Tablet 4:3 EN)
        mobile_report = run_mobile_agent_tests(proj_dir, genre=genre, out_dir=stage4_dir)

        # 2. Record >= 120s real Video+Audio walkthrough in SK_WALKTHROUGH=1 mode
        video_info = _record_walkthrough(proj_dir, mp4_path, duration_s=max(125, int(duration_s)))
        probe = video_info.get("probe") or {}

        video_ok = (
            bool(video_info.get("recorded_live"))
            and bool(probe.get("has_video"))
            and bool(probe.get("has_audio"))
            and float(probe.get("duration_s", 0.0)) >= MIN_WALKTHROUGH_DURATION_S
            and float(probe.get("mean_audio_db", -91.0)) > MIN_AUDIO_DB
        )

        # 3. Real Native Video+Audio Gemini Judge via Gemini Files API (ZERO fake fallbacks)
        qa_verdict = _judge_video_audio_native_gemini(mp4_path, mobile_report, video_info, blueprint)

        ok = (
            mobile_report.get("status") == "PASS"
            and video_ok
            and bool(qa_verdict.get("passed_qa_gate", False))
            and float(qa_verdict.get("overall_score", 0.0)) >= QA_TARGET_SCORE
        )

        report: dict[str, Any] = {
            "stage": "stage4",
            "status": "PASS" if ok else "FAIL",
            "game_id": game_id,
            "walkthrough_mp4": str(mp4_path),
            "mobile_agent_tester": mobile_report,
            "video_capture": video_info,
            "video_audio_gate_ok": video_ok,
            "qa_verdict": qa_verdict,
        }
        (stage4_dir / "qa_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

        hf_res: dict[str, Any] = {"uploaded": False}
        if upload_hf:
            vault = HFVaultV6()
            hf_res = vault.upload_folder(
                stage4_dir,
                remote_prefix=f"projects/{game_id}/stage4",
                commit_message=f"stage4({game_id}): honest video+audio walkthrough ({probe.get('duration_s', 0)}s) & native Gemini QA ({qa_verdict.get('overall_score', 0)}/10)",
                delete_patterns="*",
            )
        report["hf_checkpoint"] = hf_res
        (stage4_dir / "qa_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report
    finally:
        if tmp_sync_dir and tmp_sync_dir.exists():
            shutil.rmtree(tmp_sync_dir, ignore_errors=True)
            print(f"[Stage4 Cleanup] VERIFIED: tmp_sync_deleted={not tmp_sync_dir.exists()}", flush=True)
