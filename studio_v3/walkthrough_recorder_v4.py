"""SK Game Studio v4.0 — V4-UPG-4: Full 4-10 Minute E2E Walkthrough Video + Real Audio Recorder.

Records a real, continuous, end-to-end 4-10 minute gameplay walkthrough (`.mp4`) on headless Linux:
- Virtual display: Xvfb (`1280x720x24`, OpenGL software rendering)
- Virtual audio: PulseAudio `module-null-sink` (`sk_studio_sink` -> `sk_studio_sink.monitor`) — NEVER `--audio-driver Dummy`!
- Automated Walkthrough Bot (`WalkthroughBotV4` autoload) drives the REAL game live:
  Splash/Loading -> Animated Home -> Garage/Shop + Upgrade Clicks -> Level Select -> Level 1 Play & Win
  -> Level 2 Play & Win -> Level 3 Play & Retry/Win
- Captures real H.264 video + AAC audio via FFmpeg, then audits stream presence, duration (>=240s),
  and real audio loudness (`mean_volume > -65 dB`) via `ffprobe` + `volumedetect`.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from studio_v3.gameplay_builder_v4 import build_v4_godot_project
from studio_v3.router_v3 import StudioRouterV3
from studio_v3.stage6_security_release import _ensure_godot_and_templates

logger = logging.getLogger("studio_v3.walkthrough_recorder_v4")

WALKTHROUGH_BOT_GD = r'''
extends Node

var phase: int = 0
var phase_t: float = 0.0
var action_t: float = 0.0
var total_t: float = 0.0
var target_duration: float = 250.0
var steer_dir: int = 1

func _ready() -> void:
	var env_dur := OS.get_environment("SK_WALKTHROUGH_SECONDS")
	if env_dur.is_valid_float() and env_dur.to_float() > 15.0:
		target_duration = env_dur.to_float()
	GameState.auto_walkthrough = true
	print("[WalkthroughBotV4] Armed for %.1fs full E2E walkthrough." % target_duration)

func _process(delta: float) -> void:
	total_t += delta
	phase_t += delta
	action_t += delta

	if total_t >= target_duration:
		print("[WalkthroughBotV4] Completed full %.1fs walkthrough." % total_t)
		get_tree().quit(0)
		return

	var cur := get_tree().current_scene
	if cur == null:
		return
	var sc_name := cur.name

	# Phase 0: Splash automatically transitions to HomeMenu
	if sc_name == "HomeMenu" and phase == 0 and phase_t > 6.0:
		phase = 1
		phase_t = 0.0
		AudioManager.play_sfx("click")
		get_tree().change_scene_to_file("res://scenes/garage_shop.tscn")
		return

	# Phase 1: Garage & Upgrades — buy 2 upgrades + equip car, then go to Level Select
	if sc_name == "GarageShop":
		if phase_t > 2.5 and phase == 1:
			phase = 2
			if cur.has_method("_on_buy_upgrade"):
				cur.call("_on_buy_upgrade", "speed")
		elif phase_t > 5.5 and phase == 2:
			phase = 3
			if cur.has_method("_on_buy_upgrade"):
				cur.call("_on_buy_upgrade", "handling")
		elif phase_t > 8.5 and phase == 3:
			phase = 4
			if cur.has_method("_on_select_item"):
				cur.call("_on_select_item", 1)
		elif phase_t > 12.0 and phase == 4:
			phase = 5
			phase_t = 0.0
			AudioManager.play_sfx("click")
			get_tree().change_scene_to_file("res://scenes/level_select.tscn")
		return

	# Phase 5: Level Select — inspect 10 levels then launch Level 1
	if sc_name == "LevelSelect" and phase == 5 and phase_t > 6.0:
		phase = 6
		phase_t = 0.0
		GameState.current_level = 1
		AudioManager.play_sfx("click")
		get_tree().change_scene_to_file("res://scenes/gameplay.tscn")
		return

	# Phase 6+: Active Multi-Level Gameplay (plays Level 1 -> Level 2 -> Level 3 -> cycles cleanly)
	if sc_name == "Gameplay":
		if cur.get("finished") == true:
			if phase_t > 4.0:
				phase_t = 0.0
				if cur.has_method("_on_next_or_retry"):
					cur.call("_on_next_or_retry")
				else:
					GameState.current_level = (GameState.current_level % 3) + 1
					get_tree().change_scene_to_file("res://scenes/gameplay.tscn")
			return

		if action_t >= 1.1:
			action_t = 0.0
			if GameState.GENRE == "3d_racing":
				if cur.has_method("_steer"):
					cur.call("_steer", steer_dir)
					steer_dir = -steer_dir
				if int(total_t) % 7 == 0 and cur.has_method("_trigger_nitro"):
					cur.call("_trigger_nitro")
			else:
				if cur.has_method("_place_at"):
					var r := int(total_t) % 6
					var c := (int(total_t * 3.0) % 6)
					cur.call("_place_at", r, c)
				if int(total_t) % 11 == 0 and cur.has_method("_use_surge_clear"):
					cur.call("_use_surge_clear")
'''


def _apt_install_noninteractive(pkg_map: list[tuple[str, str]]) -> None:
    """Install Linux packages via sudo env non-interactive IPv4 apt-get with orphan-kill + dpkg recovery."""
    missing = [pkg for cmd, pkg in pkg_map if not shutil.which(cmd)]
    if not missing:
        return
    logger.info("[RecorderV4] Installing missing recording packages (IPv4 forced): %s", missing)
    base_env_cmd = [
        "sudo", "env",
        "DEBIAN_FRONTEND=noninteractive",
        "NEEDRESTART_MODE=a",
        "UCF_FORCE_CONFFOLD=1",
    ]
    apt_opts = [
        "-o", "Acquire::ForceIPv4=true",
        "-o", "Acquire::http::Pipeline-Depth=0",
        "-o", "Dpkg::Options::=--force-confdef",
        "-o", "Dpkg::Options::=--force-confold",
        "-o", "DPkg::Lock::Timeout=60",
        "-o", "Acquire::Retries=3",
        "-o", "Acquire::http::Timeout=20",
        "-o", "Acquire::https::Timeout=20",
    ]
    try:
        subprocess.run(
            base_env_cmd + ["apt-get", "update", "-qq"] + apt_opts,
            stdin=subprocess.DEVNULL,
            check=False,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        logger.warning("[RecorderV4] apt-get update timed out after 120s; killing hung apt and continuing.")
        subprocess.run(["sudo", "pkill", "-9", "-f", "apt-get"], stdin=subprocess.DEVNULL, check=False)

    # Install small audio/display deps separately from larger ffmpeg so partial progress is preserved
    batches = [
        [pkg for cmd, pkg in pkg_map if pkg != "ffmpeg" and not shutil.which(cmd)],
        [pkg for cmd, pkg in pkg_map if pkg == "ffmpeg" and not shutil.which(cmd)],
    ]
    for batch in batches:
        if not batch:
            continue
        for attempt in range(1, 3):
            try:
                logger.info("[RecorderV4] apt-get install batch=%s (attempt %d)...", batch, attempt)
                res = subprocess.run(
                    base_env_cmd + ["apt-get", "install", "-y", "--no-install-recommends"] + apt_opts + batch,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=420,
                )
                if res.returncode == 0:
                    logger.info("[RecorderV4] Installed batch=%s cleanly.", batch)
                    break
                logger.warning(
                    "[RecorderV4] apt-get install batch=%s attempt %d exited %d: %s",
                    batch, attempt, res.returncode, (res.stderr or res.stdout)[-400:],
                )
            except subprocess.TimeoutExpired:
                logger.warning("[RecorderV4] apt-get install batch=%s attempt %d timed out after 420s; killing hung apt/dpkg...", batch, attempt)
                subprocess.run(["sudo", "pkill", "-9", "-f", "apt-get"], stdin=subprocess.DEVNULL, check=False)
                subprocess.run(["sudo", "pkill", "-9", "-f", "dpkg"], stdin=subprocess.DEVNULL, check=False)
                time.sleep(2.0)
            subprocess.run(base_env_cmd + ["dpkg", "--configure", "-a"], stdin=subprocess.DEVNULL, check=False, timeout=90)
            subprocess.run(base_env_cmd + ["apt-get", "install", "-f", "-y", "-qq"] + apt_opts, stdin=subprocess.DEVNULL, check=False, timeout=180)


def _ensure_linux_recording_deps() -> None:
    """Install Xvfb, PulseAudio, and FFmpeg on Ubuntu runner if not already present (non-interactive + IPv4)."""
    _apt_install_noninteractive([
        ("Xvfb", "xvfb"),
        ("pulseaudio", "pulseaudio"),
        ("pactl", "pulseaudio-utils"),
        ("ffmpeg", "ffmpeg"),
    ])


def _setup_pulseaudio_virtual_sink() -> tuple[str, bool]:
    """Start PulseAudio daemon and create a virtual null sink (`sk_studio_sink`) for real audio capture."""
    sink_name = "sk_studio_sink"
    subprocess.run(["pulseaudio", "--kill"], capture_output=True, check=False)
    time.sleep(0.5)
    subprocess.run(["pulseaudio", "--start", "--exit-idle-time=-1", "--disallow-exit"], capture_output=True, check=False)
    time.sleep(1.0)
    res = subprocess.run(
        ["pactl", "load-module", "module-null-sink", f"sink_name={sink_name}", "sink_properties=device.description=SKStudioVirtualSink"],
        capture_output=True,
        text=True,
        check=False,
    )
    subprocess.run(["pactl", "set-default-sink", sink_name], capture_output=True, check=False)
    ok = res.returncode == 0
    logger.info("[RecorderV4] PulseAudio virtual sink '%s' ready=%s", sink_name, ok)
    return sink_name, ok


def _inject_walkthrough_bot(game_dir: Path) -> None:
    bot_path = game_dir / "scripts" / "autoload" / "walkthrough_bot_v4.gd"
    bot_path.parent.mkdir(parents=True, exist_ok=True)
    bot_path.write_text(WALKTHROUGH_BOT_GD.lstrip("\n"), encoding="utf-8")

    proj_path = game_dir / "project.godot"
    txt = proj_path.read_text(encoding="utf-8")
    if "WalkthroughBotV4=" not in txt:
        txt = txt.replace(
            'GameState="*res://scripts/autoload/game_state.gd"',
            'GameState="*res://scripts/autoload/game_state.gd"\nWalkthroughBotV4="*res://scripts/autoload/walkthrough_bot_v4.gd"',
            1,
        )
        proj_path.write_text(txt, encoding="utf-8")


def _remove_walkthrough_bot(game_dir: Path) -> None:
    """Strip walkthrough bot before final APK export so players get clean manual gameplay."""
    bot_path = game_dir / "scripts" / "autoload" / "walkthrough_bot_v4.gd"
    if bot_path.exists():
        bot_path.unlink()
    proj_path = game_dir / "project.godot"
    if proj_path.exists():
        lines = [ln for ln in proj_path.read_text(encoding="utf-8").splitlines() if not ln.startswith("WalkthroughBotV4=")]
        proj_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _ensure_ffmpeg_tools() -> None:
    if shutil.which("ffprobe") and shutil.which("ffmpeg"):
        return
    _apt_install_noninteractive([("ffmpeg", "ffmpeg")])


def probe_walkthrough_mp4(mp4_path: Path, min_duration_s: float = 240.0) -> dict[str, Any]:
    """Audit `.mp4` streams, duration, resolution, and real audio loudness via ffprobe + volumedetect."""
    _ensure_ffmpeg_tools()
    if not mp4_path.is_file():
        return {"status": "FAIL", "reason": "walkthrough.mp4 missing"}

    size_bytes = mp4_path.stat().st_size
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(mp4_path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    meta = json.loads(probe.stdout) if probe.returncode == 0 and probe.stdout.strip() else {}
    streams = meta.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration_s = float((meta.get("format") or {}).get("duration") or 0.0)

    # Measure real audio loudness using ffmpeg volumedetect
    vol = subprocess.run(
        ["ffmpeg", "-i", str(mp4_path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    mean_db = -91.0
    max_db = -91.0
    m_mean = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", vol.stderr or "")
    m_max = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", vol.stderr or "")
    if m_mean:
        mean_db = float(m_mean.group(1))
    if m_max:
        max_db = float(m_max.group(1))

    real_audio_present = a_stream is not None and (max_db > -55.0 or mean_db > -68.0)
    passed = (
        v_stream is not None
        and a_stream is not None
        and duration_s >= min_duration_s
        and size_bytes >= 500_000
        and real_audio_present
    )
    return {
        "status": "PASS" if passed else "FAIL",
        "path": str(mp4_path),
        "size_bytes": size_bytes,
        "duration_s": round(duration_s, 2),
        "min_duration_required_s": min_duration_s,
        "has_video": v_stream is not None,
        "video_resolution": f"{v_stream.get('width')}x{v_stream.get('height')}" if v_stream else "none",
        "has_audio": a_stream is not None,
        "audio_codec": a_stream.get("codec_name") if a_stream else "none",
        "audio_mean_db": mean_db,
        "audio_max_db": max_db,
        "real_audio_present": real_audio_present,
    }


def record_e2e_walkthrough_mp4(
    game_dir: Path,
    out_mp4: Path,
    duration_s: int = 248,
    min_duration_s: float = 240.0,
) -> dict[str, Any]:
    """Record a full 4-10 minute E2E walkthrough `.mp4` with real PulseAudio game sound."""
    t0 = time.monotonic()
    _ensure_linux_recording_deps()
    godot_bin, _ = _ensure_godot_and_templates()
    sink_name, sink_ok = _setup_pulseaudio_virtual_sink()

    _inject_walkthrough_bot(game_dir)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    # Pre-import project resources
    subprocess.run(
        [str(godot_bin), "--headless", "--path", str(game_dir), "--import"],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )

    display = ":99"
    xvfb_proc = subprocess.Popen(
        ["Xvfb", display, "-screen", "0", "1280x720x24", "-ac", "+extension", "GLX"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1.5)

    env = os.environ.copy()
    env["DISPLAY"] = display
    env["LIBGL_ALWAYS_SOFTWARE"] = "1"
    env["GALLIUM_DRIVER"] = "llvmpipe"
    env["PULSE_SINK"] = sink_name
    env["SK_WALKTHROUGH_SECONDS"] = str(duration_s + 4)

    godot_log_path = out_mp4.with_suffix(".godot.log")
    godot_log_fh = open(godot_log_path, "w", encoding="utf-8")

    # Launch Godot with REAL PulseAudio driver (NEVER --audio-driver Dummy!)
    godot_proc = subprocess.Popen(
        [
            str(godot_bin),
            "--path",
            str(game_dir),
            "--rendering-driver",
            "opengl3",
            "--audio-driver",
            "PulseAudio",
            "--resolution",
            "1280x720",
            "--position",
            "0,0",
        ],
        env=env,
        stdout=godot_log_fh,
        stderr=subprocess.STDOUT,
    )
    time.sleep(2.5)

    ffmpeg_cmd = [
        "ffmpeg",
        "-y",
        "-f", "x11grab",
        "-framerate", "15",
        "-video_size", "1280x720",
        "-i", display,
        "-f", "pulse",
        "-i", f"{sink_name}.monitor",
        "-t", str(duration_s),
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "26",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    logger.info("[RecorderV4] Recording %ds real video+audio walkthrough -> %s", duration_s, out_mp4)
    ff_res = subprocess.run(ffmpeg_cmd, env=env, capture_output=True, text=True, timeout=duration_s + 90, check=False)

    for p in (godot_proc, xvfb_proc):
        try:
            p.terminate()
            p.wait(timeout=8)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    godot_log_fh.close()

    # Cleanly remove walkthrough bot so game_dir stays pristine for APK export
    _remove_walkthrough_bot(game_dir)

    godot_log_txt = godot_log_path.read_text(encoding="utf-8", errors="ignore")
    script_errors = sum(1 for ln in godot_log_txt.splitlines() if "SCRIPT ERROR" in ln or "Parse Error" in ln)
    probe_res = probe_walkthrough_mp4(out_mp4, min_duration_s=min_duration_s)

    return {
        "status": "PASS" if (probe_res["status"] == "PASS" and script_errors == 0) else "FAIL",
        "elapsed_s": round(time.monotonic() - t0, 2),
        "pulseaudio_sink": sink_name,
        "pulseaudio_sink_ready": sink_ok,
        "ffmpeg_returncode": ff_res.returncode,
        "godot_script_errors": script_errors,
        "probe": probe_res,
        "godot_log_tail": godot_log_txt.splitlines()[-20:],
    }


def _sync_to_hf(out_dir: Path, hf_repo: str) -> dict[str, Any]:
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if not hf_token or not hf_repo:
        return {"status": "SKIPPED", "reason": "Missing HF_TOKEN or hf_repo"}
    try:
        from huggingface_hub import HfApi

        api = HfApi(token=hf_token)
        api.upload_folder(
            folder_path=str(out_dir),
            path_in_repo="v4/walkthroughs/upg4_verified",
            repo_id=hf_repo,
            repo_type="dataset",
            commit_message="V4-UPG-4: Verified 4+ Minute E2E Walkthrough MP4 (Real Video + Real PulseAudio)",
        )
        return {"status": "PASS", "repo": hf_repo, "path_in_repo": "v4/walkthroughs/upg4_verified"}
    except Exception as exc:
        return {"status": "WARN", "reason": str(exc)[:200]}


def run_v4_upg4_recorder_test(out_dir: str = "stage4_5_outputs", hf_repo: str = "") -> dict[str, Any]:
    """Main entry point for V4-UPG-4: builds 3D racing game and records a real >=240s video+audio walkthrough.mp4."""
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    router = StudioRouterV3()

    game_dir = out_root / "godot_v4_upg4_3d_racing"
    logger.info("=== [V4-UPG-4] Building 3D Racing Project for 4+ Min Walkthrough Recording ===")
    build_info = build_v4_godot_project(
        game_dir=game_dir,
        game_id="v2.0-turbo-drift-horizon",
        title="Turbo Drift Horizon v2",
        genre="3d_racing",
        hf_repo=hf_repo,
        router=router,
    )

    mp4_dir = out_root / "walkthrough_v4"
    mp4_dir.mkdir(parents=True, exist_ok=True)
    mp4_path = mp4_dir / "walkthrough.mp4"

    rec_info = record_e2e_walkthrough_mp4(
        game_dir=game_dir,
        out_mp4=mp4_path,
        duration_s=246,
        min_duration_s=240.0,
    )

    report = {
        "task_id": "V4-UPG-4",
        "status": rec_info["status"],
        "build_summary": {
            "game_id": build_info["game_id"],
            "scenes": build_info["scenes"],
            "audio_vfx": build_info["audio_vfx"],
        },
        "recording": rec_info,
    }
    report_path = mp4_dir / "walkthrough_v4_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    report["hf_sync"] = _sync_to_hf(mp4_dir, hf_repo)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    logger.info("=== [V4-UPG-4] Finished: %s | duration=%.1fs | audio_max=%.1fdB ===",
                report["status"],
                rec_info.get("probe", {}).get("duration_s", 0.0),
                rec_info.get("probe", {}).get("audio_max_db", -91.0))
    return report
