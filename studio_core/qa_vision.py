"""3-Layer Visual QA & Commercial Polish Loop (Max 4 Rounds).

- Layer 1: Zero-cost local CPU Smoke Filter (`Mirage` by Cactus Compute, Apache-2.0)
  with graceful PIL brightness/variance fallback.
- Layer 2: 3D Spatial & Mobile UI Layout Gate (`gemini-robotics-er-2-preview`).
- Layer 3: Full Video QA & Commercial Play Store Critic (`gemini-3.5-flash-lite` /
  `gemini-3.1-flash-lite` + `gemini-3.8-live` UI-Flow Observer).
- Progression Gate (`gemini-decision-1`): continues until BOTH `gameplay_score >= 8.5`
  AND `ui_ux_score >= 8.5` (or max rounds reached).
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
from google.genai import types
from PIL import Image

from studio_core.game_builder import GameBuilder
from studio_core.live_client import LiveAPIClient
from studio_core.router import ModelRouter
from studio_core.runner_env import VirtualRunnerEnv

logger = logging.getLogger("studio.qa_vision")

COMMERCIAL_RUBRIC = """Evaluate this Godot 4.8 mobile game against our 10-point Play Store Commercial Rubric:
1. Visual Polish: ACES Tonemapping, Contact Shadows (4.8), Bloom/Glow, Fog, PBR speculars, Trail3D, Decals.
2. Game Feel (Juice): Dynamic camera FOV/tilt, micro screen-shake, hit/drift particles, responsive audio feedback.
3. Play Store UI/UX: Clean high-contrast typography, Godot 4.8 Auto Font Sizing, Theme Sounds, zero clipping,
   safe-area notch clearance, thumb-reachable touch controls, smooth 8-screen flow.
Return strict JSON:
{
  "gameplay_score": 0.0-10.0,
  "ui_ux_score": 0.0-10.0,
  "strengths": ["..."],
  "issues": ["..."],
  "patches": [{"file": "res://...", "instructions": "Exact code/scene fix"}]
}
"""


class VisionQAPipeline:
    """Executes the 3-layer QA inspection and iterative polish loop."""

    def __init__(
        self,
        router: ModelRouter,
        runner: VirtualRunnerEnv,
        builder: GameBuilder,
    ) -> None:
        self.router = router
        self.runner = runner
        self.builder = builder
        self.live_client = LiveAPIClient(router=router)

    def layer1_local_smoke_filter(self, screen_paths: list[Path]) -> dict[str, Any]:
        mirage_model = None
        engine_used = "pil_fallback"
        try:
            import cactus  # type: ignore[import-not-found]

            mirage_model = cactus.Mirage()
            engine_used = "cactus_mirage"
        except Exception as exc:
            logger.info("[QA-L1] Mirage unavailable (%s); using PIL luminance/variance filter.", exc)

        findings: list[dict[str, Any]] = []
        black_screens: list[str] = []

        for img_path in screen_paths:
            if not img_path.is_file():
                continue
            arr = np.asarray(Image.open(img_path).convert("RGB"), dtype=np.float32)
            mean_luma = float(arr.mean())
            std_luma = float(arr.std())
            is_blank = mean_luma < 6.0 or std_luma < 4.5
            desc = ""
            if mirage_model is not None:
                try:
                    desc = str(mirage_model.describe(str(img_path), "Describe UI elements and visibility."))
                    if "black screen" in desc.lower() or "completely empty" in desc.lower():
                        is_blank = True
                except Exception as exc:
                    logger.warning("[QA-L1] Mirage inference failed on %s: %s", img_path.name, exc)
            if is_blank:
                black_screens.append(img_path.name)
            findings.append(
                {
                    "screen": img_path.name,
                    "mean_luma": round(mean_luma, 1),
                    "std_luma": round(std_luma, 1),
                    "is_blank": is_blank,
                    "mirage_description": desc[:240],
                }
            )

        return {
            "engine": engine_used,
            "passed": len(black_screens) == 0 and len(findings) > 0,
            "black_screens": black_screens,
            "findings": findings,
        }

    def layer2_spatial_and_ergonomics(self, screen_paths: list[Path]) -> dict[str, Any]:
        selected = [p for p in screen_paths if any(k in p.name for k in ("03_home", "06_gameplay", "08_result"))]
        if not selected:
            selected = screen_paths[:3]
        parts = [types.Part.from_bytes(data=p.read_bytes(), mime_type="image/png") for p in selected if p.is_file()]
        if not parts:
            return {"spatial_issues": ["No screenshots available for spatial inspection."], "patches": []}

        prompt = (
            "Inspect these Godot 4.8 mobile game screenshots for:\n"
            "1. 3D grounding (floating/sinking cars or characters, wall clipping, awkward camera angles).\n"
            "2. Mobile touch ergonomics (notch/safe-area overlap, overlapping buttons, thumb reach).\n"
            'Return strict JSON: {"spatial_ok": bool, "spatial_issues": [...], '
            '"patches": [{"file": "res://...", "instructions": "..."}]}'
        )
        raw, used = self.router.generate_text(
            pool_name="spatial_inspector",
            prompt=prompt,
            media_parts=parts,
            json_mode=True,
        )
        parsed = self.router.extract_json(raw)
        parsed["model_used"] = used
        return parsed

    def layer3_commercial_video_qa(
        self,
        preview_mp4: Path | None,
        screen_paths: list[Path],
        telemetry: dict[str, Any],
    ) -> dict[str, Any]:
        live_obs = asyncio.run(
            self.live_client.observe_screen_flow(
                screen_paths=screen_paths,
                rubric_prompt="Check UI alignment, Auto Font Sizing, contrast, and zero clipping.",
            )
        )

        media_parts: list[Any] = []
        for p in screen_paths[:8]:
            if p.is_file():
                media_parts.append(types.Part.from_bytes(data=p.read_bytes(), mime_type="image/png"))
        if preview_mp4 and preview_mp4.is_file() and preview_mp4.stat().st_size < 18 * 1024 * 1024:
            media_parts.append(types.Part.from_bytes(data=preview_mp4.read_bytes(), mime_type="video/mp4"))

        prompt = (
            f"{COMMERCIAL_RUBRIC}\n\n"
            f"Telemetry:\n{json.dumps(telemetry, indent=2)}\n\n"
            f"Live Screen-Flow Notes:\n{json.dumps(live_obs, indent=2)[:2500]}"
        )
        raw, used = self.router.generate_text(
            pool_name="video_qa_critic",
            prompt=prompt,
            media_parts=media_parts,
            json_mode=True,
        )
        parsed = self.router.extract_json(raw)
        parsed["model_used"] = used
        parsed["live_observer_fallback"] = live_obs.get("used_rest_fallback", False)
        return parsed

    def gate_decision(self, gameplay_score: float, ui_ux_score: float, round_idx: int, max_rounds: int) -> bool:
        if gameplay_score >= 8.5 and ui_ux_score >= 8.5:
            return True
        if round_idx >= max_rounds:
            return True
        prompt = (
            f"QA Round {round_idx}/{max_rounds}: gameplay_score={gameplay_score}, ui_ux_score={ui_ux_score}. "
            'Threshold is BOTH >= 8.5. Return strict JSON: {"pass": bool, "reason": "..."}'
        )
        try:
            raw, _ = self.router.generate_text(pool_name="gatekeeper", prompt=prompt, json_mode=True)
            parsed = self.router.extract_json(raw)
            return bool(parsed.get("pass", False)) and gameplay_score >= 8.5 and ui_ux_score >= 8.5
        except Exception:
            return gameplay_score >= 8.5 and ui_ux_score >= 8.5

    def run_qa_polish_loop(
        self,
        game_dir: Path,
        qa_outputs_dir: Path,
        genre: str,
        max_rounds: int = 4,
    ) -> dict[str, Any]:
        history: list[dict[str, Any]] = []
        final_scores = {"gameplay_score": 0.0, "ui_ux_score": 0.0}

        for round_idx in range(1, max_rounds + 1):
            logger.info("[QA] === Starting QA & Polish Round %d/%d ===", round_idx, max_rounds)
            run_result = self.runner.run_e2e_playtest(game_dir, qa_outputs_dir, genre=genre)
            screen_paths = [Path(p) for p in run_result.get("screens", [])]
            mp4_path = Path(run_result["preview_mp4"]) if run_result.get("preview_mp4") else None

            l1 = self.layer1_local_smoke_filter(screen_paths)
            if not l1["passed"]:
                logger.warning("[QA] Layer 1 smoke filter caught blank/black screens: %s", l1["black_screens"])
                patches = [
                    {
                        "file": "res://scenes/ui/01_splash_screen.tscn",
                        "instructions": f"Fix blank/black viewport rendering detected on {l1['black_screens']}.",
                    }
                ]
                self.builder.apply_polish_patches(patches, game_dir)
                history.append({"round": round_idx, "layer1": l1, "action": "repaired_black_screen"})
                continue

            l2 = self.layer2_spatial_and_ergonomics(screen_paths)
            l3 = self.layer3_commercial_video_qa(mp4_path, screen_paths, run_result.get("telemetry", {}))

            g_score = float(l3.get("gameplay_score", 0.0))
            u_score = float(l3.get("ui_ux_score", 0.0))
            final_scores = {"gameplay_score": g_score, "ui_ux_score": u_score}

            round_record = {
                "round": round_idx,
                "layer1_engine": l1["engine"],
                "layer2": l2,
                "layer3": l3,
                "gameplay_score": g_score,
                "ui_ux_score": u_score,
            }
            history.append(round_record)

            if self.gate_decision(g_score, u_score, round_idx, max_rounds):
                logger.info("[QA] Gate passed on round %d (gameplay=%.1f, ui_ux=%.1f)", round_idx, g_score, u_score)
                break

            combined_patches = list(l2.get("patches", [])) + list(l3.get("patches", []))
            applied = self.builder.apply_polish_patches(combined_patches, game_dir)
            round_record["patches_applied"] = applied

        report_md = [
            "# Autonomous Godot 4.8 Studio — QA & Commercial Polish Report",
            f"- **Genre:** `{genre}`",
            f"- **Final Gameplay Score:** `{final_scores['gameplay_score']}/10`",
            f"- **Final UI/UX Score:** `{final_scores['ui_ux_score']}/10`",
            f"- **Rounds Executed:** `{len(history)}`",
            "",
            "## Round Breakdown",
        ]
        for h in history:
            report_md.append(f"### Round {h['round']}")
            report_md.append("```json")
            report_md.append(json.dumps(h, indent=2)[:2500])
            report_md.append("```")

        report_path = qa_outputs_dir / "polish_report.md"
        report_path.write_text("\n".join(report_md), encoding="utf-8")
        return {"final_scores": final_scores, "rounds": len(history), "report_path": str(report_path)}
