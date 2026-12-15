"""SK Game Studio v6.0 — Mobile Agent Tester (`studio/mobile_agent_tester.py`).

Tests the generated Godot 4.8 (`gl_compatibility`) project across:
- 3 responsive mobile/tablet viewports:
  * phone_16_9_en (1280x720, en)
  * phone_20_9_hi (1440x648, hi)
  * tablet_4_3_en (1024x768, en)
- 2 languages: English (`en`) and Hindi (`hi`)
- Ultra-Fast Mobile Performance Lock:
  * `gl_compatibility` renderer, no SSAO/SSR/SDFGI
  * `cold_start_ms < 3000.0`
  * `MultiMeshInstance3D` + Object Pooling (`estimated_draw_calls < 100`)
  * 0 Godot script/parse/runtime errors
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from studio.stage3_godot_dsh import ERROR_PATTERNS, audit_mobile_lock

logger = logging.getLogger("studio.mobile_agent_tester")

TEST_PROFILES = [
    {"name": "phone_16_9_en", "width": 1280, "height": 720, "locale": "en", "device": "Phone 16:9"},
    {"name": "phone_20_9_hi", "width": 1440, "height": 648, "locale": "hi", "device": "Phone 20:9"},
    {"name": "tablet_4_3_en", "width": 1024, "height": 768, "locale": "en", "device": "Tablet 4:3"},
]


def _to_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bytes):
        return val.decode("utf-8", errors="replace")
    return str(val)


def _extract_telemetry(log_text: str) -> dict[str, Any]:
    for line in reversed(log_text.splitlines()):
        if "SK_TELEMETRY_JSON:" in line:
            raw = line.split("SK_TELEMETRY_JSON:", 1)[1].strip()
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    return {}


def _extract_errors(log_text: str) -> list[str]:
    errs: list[str] = []
    for line in log_text.splitlines():
        if any(pat in line for pat in ERROR_PATTERNS):
            errs.append(line.strip()[:260])
    return errs[:20]


def _run_profile_xvfb(
    proj_dir: Path,
    profile: dict[str, Any],
    timeout_s: int = 90,
    quit_after_frames: int = 90,
) -> dict[str, Any]:
    godot_bin = shutil.which("godot")
    xvfb_bin = shutil.which("xvfb-run")
    w = int(profile["width"])
    h = int(profile["height"])
    locale = str(profile["locale"])

    if not godot_bin or not xvfb_bin:
        return {
            "profile": profile["name"],
            "device": profile["device"],
            "resolution": f"{w}x{h}",
            "locale": locale,
            "ran": False,
            "passed": False,
            "errors": ["godot or xvfb-run binary missing"],
            "telemetry": {},
        }

    env = os.environ.copy()
    env["SK_SMOKE_TEST"] = "1"
    env["SK_AUTOPLAY"] = "1"
    env["SK_WALKTHROUGH"] = "0"
    env["SK_SCREENSHOT_AUDIT"] = "0"
    env["SK_LOCALE"] = locale
    env["LIBGL_ALWAYS_SOFTWARE"] = "1"

    cmd = [
        xvfb_bin,
        "-a",
        "-s",
        f"-screen 0 {w}x{h}x24",
        godot_bin,
        "--path",
        str(proj_dir),
        "--rendering-driver",
        "opengl3",
        "--resolution",
        f"{w}x{h}",
        "--quit-after",
        str(quit_after_frames),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=env,
            check=False,
        )
        combined = _to_text(proc.stdout) + "\n" + _to_text(proc.stderr)
    except subprocess.TimeoutExpired as exc:
        combined = _to_text(exc.stdout) + "\n" + _to_text(exc.stderr)
        combined += f"\nTIMEOUT after {timeout_s}s"

    errors = _extract_errors(combined)
    telemetry = _extract_telemetry(combined)
    cold_ms = float(telemetry.get("cold_start_ms", 9999.0)) if telemetry else 9999.0
    reported_locale = str(telemetry.get("locale", "")).lower()
    track_tel = telemetry.get("track") if isinstance(telemetry.get("track"), dict) else {}
    est_draw_calls = int(track_tel.get("estimated_draw_calls", 0)) if track_tel else 0
    draw_calls_ok = (est_draw_calls > 0) and (est_draw_calls < 100)
    locale_ok = (reported_locale == locale) if telemetry else False
    cold_ok = cold_ms < 3000.0
    passed = (len(errors) == 0) and bool(telemetry) and locale_ok and cold_ok and draw_calls_ok

    return {
        "profile": profile["name"],
        "device": profile["device"],
        "resolution": f"{w}x{h}",
        "locale": locale,
        "ran": True,
        "passed": passed,
        "cold_start_ms": cold_ms,
        "cold_start_ok": cold_ok,
        "estimated_draw_calls": est_draw_calls,
        "draw_calls_under_100": draw_calls_ok,
        "locale_verified": locale_ok,
        "errors": errors,
        "telemetry": telemetry,
    }


def run_mobile_agent_tests(
    proj_dir: Path,
    *,
    genre: str = "racing_3d",
    out_dir: Path | None = None,
    apk_path: Path | None = None,
) -> dict[str, Any]:
    """Run all 3 responsive mobile/tablet profiles + EN/HI localization + 60 FPS lock gate."""
    mobile_lock = audit_mobile_lock(proj_dir)
    lock_ok = bool(mobile_lock.get("all_passed", mobile_lock.get("passed", False)))

    profile_results: list[dict[str, Any]] = []
    for prof in TEST_PROFILES:
        res = _run_profile_xvfb(proj_dir, prof)
        profile_results.append(res)

    apk_audit: dict[str, Any] = {"checked": False}
    if apk_path and apk_path.is_file():
        size_mb = round(apk_path.stat().st_size / (1024 * 1024), 2)
        apk_audit = {
            "checked": True,
            "apk_path": str(apk_path),
            "apk_size_mb": size_mb,
        }

    all_profiles_ok = all(p["passed"] for p in profile_results)
    en_ok = any(p["locale"] == "en" and p["passed"] for p in profile_results)
    hi_ok = any(p["locale"] == "hi" and p["passed"] for p in profile_results)
    cold_starts = [
        float(p["telemetry"].get("cold_start_ms", 0.0))
        for p in profile_results
        if p.get("telemetry")
    ]
    max_cold_ms = round(max(cold_starts), 1) if cold_starts else 9999.0
    draw_calls_list = [
        int(p.get("estimated_draw_calls", 0))
        for p in profile_results
        if p.get("telemetry")
    ]
    max_draw_calls = max(draw_calls_list) if draw_calls_list else 0
    draw_calls_ok = (max_draw_calls > 0) and (max_draw_calls < 100)
    xvfb_fps_vals = [
        float(p["telemetry"].get("avg_fps", 0.0))
        for p in profile_results
        if p.get("telemetry")
    ]
    avg_xvfb_fps = round(sum(xvfb_fps_vals) / len(xvfb_fps_vals), 1) if xvfb_fps_vals else 0.0

    mobile_60fps_lock_ok = lock_ok and (max_cold_ms < 3000.0) and draw_calls_ok and all_profiles_ok

    score = 0.0
    if lock_ok:
        score += 3.0
    if all_profiles_ok:
        score += 3.0
    if en_ok and hi_ok:
        score += 2.0
    if max_cold_ms < 3000.0:
        score += 1.0
    if draw_calls_ok:
        score += 1.0
    score = round(min(10.0, score), 2)

    passed = lock_ok and all_profiles_ok and en_ok and hi_ok and draw_calls_ok

    report = {
        "tool": "mobile_agent_tester",
        "status": "PASS" if passed else "FAIL",
        "score_10": score,
        "mobile_60fps_lock_ok": mobile_60fps_lock_ok,
        "max_cold_start_ms": max_cold_ms,
        "max_estimated_draw_calls": max_draw_calls,
        "draw_calls_under_100": draw_calls_ok,
        "avg_xvfb_software_fps": avg_xvfb_fps,
        "locales_verified": {"en": en_ok, "hi": hi_ok},
        "mobile_lock_audit": mobile_lock,
        "apk_audit": apk_audit,
        "profiles": profile_results,
    }
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "mobile_test_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
