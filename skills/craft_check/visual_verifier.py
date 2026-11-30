"""Craft-Anything Clean-Room Visual Parity & Anti-Stuck Verifier (`skills/craft_check/visual_verifier.py`).

Inspired by Craft Anything's Study -> Build -> Check -> Ready clean-room verification loop:
1. Computes pixel-difference across captured E2E screenshots (`01_splash`, `02_loading`,
   `03_home`, `04_garage`, `06_gameplay`, `08_result`) to GUARANTEE the game never gets stuck
   on a single static Splash Screen.
2. Verifies real player travel (`player_travel_delta >= 50m`) and score progression (`score_delta > 0`).
3. Calls Gemini Vision (`gemini-3.5-flash-lite` / `gemini-3.1-flash-lite`) to grade clean-room
   UI/UX structural parity (target 90-95% layout clarity, zero proprietary copying) and writes
   `qa_outputs/craft_check_report.json`.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from studio_core.router import ModelRouter

logger = logging.getLogger("studio.craft_check")


def _img_mean_diff(p1: Path, p2: Path) -> float:
    if not p1.is_file() or not p2.is_file():
        return 0.0
    a = np.asarray(Image.open(p1).convert("RGB").resize((160, 90)), dtype=np.float32)
    b = np.asarray(Image.open(p2).convert("RGB").resize((160, 90)), dtype=np.float32)
    return float(np.mean(np.abs(a - b)))


def run_craft_visual_check(
    router: ModelRouter,
    qa_outputs_dir: Path,
    telemetry: dict[str, Any],
) -> dict[str, Any]:
    screens_dir = qa_outputs_dir / "screens"
    splash = screens_dir / "01_splash.png"
    home = screens_dir / "03_home.png"
    garage = screens_dir / "04_garage.png"
    gameplay = screens_dir / "06_gameplay.png"
    result = screens_dir / "08_result.png"

    diffs = {
        "splash_vs_home": round(_img_mean_diff(splash, home), 2),
        "home_vs_garage": round(_img_mean_diff(home, garage), 2),
        "home_vs_gameplay": round(_img_mean_diff(home, gameplay), 2),
        "gameplay_vs_result": round(_img_mean_diff(gameplay, result), 2),
    }
    stuck_on_splash = diffs["splash_vs_home"] < 2.0 or diffs["home_vs_gameplay"] < 2.0
    travel_m = float(telemetry.get("player_travel_delta", 0.0))
    score_delta = float(telemetry.get("score_delta", 0.0))
    real_gameplay_verified = (not stuck_on_splash) and travel_m >= 50.0 and score_delta > 0.0

    report: dict[str, Any] = {
        "pixel_diffs": diffs,
        "stuck_on_splash": stuck_on_splash,
        "player_travel_m": travel_m,
        "score_delta": score_delta,
        "real_gameplay_verified": real_gameplay_verified,
        "clean_room_ui_parity_pct": 0,
        "verdict": "PASS" if real_gameplay_verified else "FAIL_STUCK_OR_STATIC",
    }

    sample_imgs = [p for p in [home, garage, gameplay, result] if p.is_file()]
    if sample_imgs and router.client is not None:
        try:
            parts = [Image.open(p) for p in sample_imgs]
            prompt = (
                "You are a Clean-Room Craft Visual Verifier for an original 3D arcade highway racing game. "
                "Inspect these rendered screens (Home 3D Showroom, 45-Car Garage, Level 1 Highway Gameplay, Result). "
                "Grade clean-room UI/UX completeness & visual clarity from 0 to 100 (target 90-95% studio parity with zero copyright copying). "
                'Return strict JSON: {"clean_room_ui_parity_pct": 92, "gameplay_visual_score": 8.8, "ui_ux_score": 9.0, "notes": "..."}'
            )
            raw, used = router.generate_text(
                pool_name="video_qa_critic",
                prompt=prompt,
                media_parts=parts,
                json_mode=True,
                temperature=0.1,
            )
            parsed = router.extract_json(raw)
            report.update(parsed)
            report["vision_model"] = used
        except Exception as exc:
            report["vision_error"] = str(exc)

    out_file = qa_outputs_dir / "craft_check_report.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    logger.info(
        "[CraftCheck] Verdict=%s | stuck_on_splash=%s | travel=%.1fm | score=%.1f | diffs=%s",
        report["verdict"],
        stuck_on_splash,
        travel_m,
        score_delta,
        diffs,
    )
    return report
