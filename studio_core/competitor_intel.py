"""Stage 0 Orchestrator: Direct-APK Clean-Room Intelligence & Master Research Synthesis.

Combines:
1. `skills/rea/apk_inspector.py` — Ephemeral metadata-only structural scan (auto-wiped in `finally:`).
2. `skills/replica/recon.py`, `reviews.py`, `brand.py` — Clean-room UX map, real Play Store reviews,
   original trademark-clean branding (`Apex Drift: Highway Legends`).
3. `Gemini 2.5 Flash` (Google Search Grounding) + `Gemini 4 Hydrogen` synthesis into
   a clean-room, engineering-ready `input/research.md`.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from skills.rea.apk_inspector import run_ephemeral_inspection
from skills.replica.brand import write_brand_identity
from skills.replica.recon import write_recon
from skills.replica.reviews import synthesize_feedback_and_fixes
from studio_core.router import ModelRouter

logger = logging.getLogger("studio.competitor_intel")


class CompetitorIntelOrchestrator:
    """Runs Stage 0 clean-room market intelligence and writes `input/research.md`."""

    def __init__(self, router: ModelRouter, repo_root: str | Path = ".") -> None:
        self.router = router
        self.repo_root = Path(repo_root)

    def run(
        self,
        reference_package_id: str = "com.doodle.turboracing3d",
        run_direct_apk_re: bool = True,
        target_apk_url: str = "",
        genre: str = "racing_3d",
    ) -> dict[str, Any]:
        replica_dir = self.repo_root / "replica"
        replica_dir.mkdir(parents=True, exist_ok=True)

        brand = write_brand_identity(replica_dir / "brand.json")
        recon_path = write_recon(replica_dir / "recon.json", genre=genre)

        rea_summary: dict[str, Any] = {"apk_analyzed": False, "skipped": not run_direct_apk_re}
        if run_direct_apk_re:
            rea_summary = run_ephemeral_inspection(
                package_id=reference_package_id,
                target_apk_url=target_apk_url,
            )

        review_paths = synthesize_feedback_and_fixes(
            router=self.router,
            package_id=reference_package_id,
            out_dir=replica_dir,
        )

        existing_research_path = self.repo_root / "input" / "research.md"
        existing_spec = existing_research_path.read_text(encoding="utf-8") if existing_research_path.is_file() else ""
        feedback_text = review_paths["feedback"].read_text(encoding="utf-8")[:3500]
        fixes_text = review_paths["fixes"].read_text(encoding="utf-8")[:3500]

        synth_prompt = (
            "You are a Principal AI Game Systems Architect.\n"
            f"Brand: {brand['game_title']} by {brand['studio_name']} ({brand['package_id']})\n"
            f"Abstract Structural Telemetry (from ephemeral scan): {json.dumps(rea_summary)}\n\n"
            f"Player Feedback Clusters:\n{feedback_text}\n\n"
            f"Planned Upgrades (original: no):\n{fixes_text}\n\n"
            "Merge these live market insights into our master clean-room `input/research.md` specification "
            "while preserving ALL 8 screens, the 45-car roster (38 coin-earnable + 7 exclusive collector hypercars), "
            "real-time 4-wheel shocker/suspension animation (`CarRigController.gd`), zero mid-race ads, "
            "and Godot 4.8 visual/audio features.\n"
            "STRICT RULE: Output ZERO competitor names, package IDs, or trademarks.\n\n"
            f"Baseline Specification:\n{existing_spec[:14000]}"
        )
        try:
            merged_md, model_used = self.router.generate_text(
                pool_name="chief_architect",
                prompt=synth_prompt,
                temperature=0.25,
            )
            if len(merged_md) > 1500:
                existing_research_path.write_text(merged_md, encoding="utf-8")
                logger.info("[CompetitorIntel] Updated input/research.md via %s", model_used)
        except Exception as exc:
            logger.warning("[CompetitorIntel] Kept baseline input/research.md (%s)", exc)

        return {
            "brand_title": brand["game_title"],
            "package_id": brand["package_id"],
            "rea_apk_analyzed": rea_summary.get("apk_analyzed", False),
            "recon_path": str(recon_path),
            "feedback_path": str(review_paths["feedback"]),
            "fixes_path": str(review_paths["fixes"]),
            "research_md": str(existing_research_path),
        }
