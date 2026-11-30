"""Master Pipeline Orchestrator with Stage 0 Clean-Room Intel, HF Vault Sync, 3-Min Showcase & Compliance Gate.

Stages (Exact Sequence):
  0: Clean-Room Market Intel (`competitor_intel.py`: REA ephemeral APK scan + Replica A-to-Z postmortem + HF backup + wipe)
  1: Research & Master Blueprint (`research_architect.py` via Gemma 4 High Thinking)
  2: Blender 45-Car Factory FIRST, 3D Props, 512x512 App Icon & Original Audio (`asset_pipeline.py`)
  3: Core Godot 4.8 Build & Fresh Code Shield (`docs_rag.py` + `game_builder.py` via Gemma 4 High Thinking)
  4: Virtual Screen E2E Playtest + Vision QA + Final 3-Minute Showcase Video + CraftCheck (`runner_env.py` + `qa_vision.py` + `skills/craft_check/`)
  5: Strip Playtest Bots -> Mandatory `sweep.py` + `listing.py` Gate -> Android APK/AAB Export -> HF Final Vault Sync (`exporter.py` + `hf_sync.py`)
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from skills.craft_check.visual_verifier import run_craft_visual_check
from skills.replica.listing import generate_play_store_listing
from skills.replica.sweep import run_compliance_sweep
from studio_core.asset_pipeline import AssetPipeline
from studio_core.competitor_intel import CompetitorIntelOrchestrator
from studio_core.docs_rag import GodotDocsRAG
from studio_core.exporter import AndroidExporter
from studio_core.game_builder import GameBuilder
from studio_core.hf_sync import HFSyncManager
from studio_core.qa_vision import VisionQAPipeline
from studio_core.research_architect import ResearchArchitect
from studio_core.router import ModelRouter
from studio_core.runner_env import VirtualRunnerEnv

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("studio.orchestrator")


def load_checkpoint(state_file: Path) -> dict[str, Any]:
    if state_file.is_file():
        try:
            return json.loads(state_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"completed_stage": -1, "stages": {}}


def save_checkpoint(state_file: Path, stage_id: int, stage_name: str, summary: dict[str, Any]) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    cp = load_checkpoint(state_file)
    cp["completed_stage"] = max(int(cp.get("completed_stage", -1)), stage_id)
    cp["updated_at"] = datetime.now(timezone.utc).isoformat()
    cp.setdefault("stages", {})[str(stage_id)] = {
        "name": stage_name,
        "summary": summary,
    }
    state_file.write_text(json.dumps(cp, indent=2), encoding="utf-8")
    logger.info("[Orchestrator] Checkpoint saved: Stage %d (%s)", stage_id, stage_name)


def load_blueprint_from_disk(workspace_dir: Path, fallback_genre: str) -> dict[str, Any]:
    design_dir = workspace_dir / "design"
    arch = json.loads((design_dir / "architecture.json").read_text(encoding="utf-8"))
    return {
        "genre": arch.get("genre", fallback_genre),
        "architecture": arch,
        "file_tree": json.loads((design_dir / "file_tree.json").read_text(encoding="utf-8")),
        "economy": json.loads((design_dir / "economy.json").read_text(encoding="utf-8")),
        "levels": json.loads((design_dir / "levels.json").read_text(encoding="utf-8")),
        "assets_manifest": json.loads((design_dir / "assets_manifest.json").read_text(encoding="utf-8")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Autonomous Godot 4.8 AI Game Studio Orchestrator")
    parser.add_argument("--input-mode", choices=["competitor_re", "research", "prompt"], default="competitor_re")
    parser.add_argument("--game-prompt", type=str, default="")
    parser.add_argument("--genre", type=str, default="racing_3d")
    parser.add_argument("--reference-package-id", type=str, default="com.doodle.turboracing3d")
    parser.add_argument("--run-direct-apk-re", type=str, default="true")
    parser.add_argument("--target-apk-url", type=str, default="")
    parser.add_argument("--resume-from-stage", type=int, default=1, choices=[0, 1, 2, 3, 4, 5])
    parser.add_argument("--max-polish-rounds", type=int, default=4)
    parser.add_argument("--godot-bin", type=str, default="godot")
    parser.add_argument("--blender-bin", type=str, default="blender")
    args = parser.parse_args()

    repo_root = Path(".").resolve()
    workspace_dir = repo_root / "workspace"
    game_dir = workspace_dir / "game"
    qa_outputs_dir = repo_root / "qa_outputs"
    build_dir = repo_root / "build"
    state_file = repo_root / "state" / "checkpoint.json"

    router = ModelRouter(config_path=repo_root / "config" / "models.json")
    intel = CompetitorIntelOrchestrator(router=router, repo_root=repo_root)
    docs_rag = GodotDocsRAG(router=router, godot_bin=args.godot_bin)
    architect = ResearchArchitect(router=router, repo_root=repo_root)
    assets = AssetPipeline(router=router, repo_root=repo_root, blender_bin=args.blender_bin)
    builder = GameBuilder(router=router, docs_rag=docs_rag)
    runner = VirtualRunnerEnv(repo_root=repo_root, godot_bin=args.godot_bin)
    qa_vision = VisionQAPipeline(router=router, runner=runner, builder=builder)
    exporter = AndroidExporter(runner=runner, godot_bin=args.godot_bin)
    hf_sync = HFSyncManager()

    start_stage = args.resume_from_stage
    if start_stage > 1 and not (workspace_dir / "design" / "architecture.json").is_file():
        logger.warning(
            "[Orchestrator] Requested resume_from_stage=%d but workspace/design/architecture.json is absent; auto-falling back to Stage 1.",
            start_stage,
        )
        start_stage = 1
    effective_mode = args.input_mode

    # Stage 0: Clean-Room Competitor Intel (REA + Replica + A-to-Z Postmortem + HF Backup)
    if args.input_mode == "competitor_re" and start_stage <= 1:
        intel_summary = intel.run(
            reference_package_id=args.reference_package_id,
            run_direct_apk_re=(args.run_direct_apk_re.lower() == "true"),
            target_apk_url=args.target_apk_url,
            genre=args.genre if args.genre != "auto" else "racing_3d",
        )
        save_checkpoint(state_file, 0, "competitor_clean_room_intel", intel_summary)
        effective_mode = "research"

    # Stage 1: Research & Master Blueprint (Gemma 4 High Thinking)
    if start_stage <= 1:
        blueprint = architect.generate_master_blueprint(
            input_mode=effective_mode,
            game_prompt=args.game_prompt,
            requested_genre=args.genre,
            workspace_dir=workspace_dir,
        )
        save_checkpoint(state_file, 1, "research_and_blueprint", {"genre": blueprint["genre"]})
    else:
        blueprint = load_blueprint_from_disk(workspace_dir, args.genre)

    # Stage 2: Blender 45-Car Factory FIRST, 3D Props, App Icon & Original Audio
    assets_report_file = workspace_dir / "design" / "assets_report.json"
    if start_stage <= 2:
        assets_report = assets.run(blueprint["assets_manifest"], game_dir, genre=blueprint["genre"])
        assets_report_file.write_text(json.dumps(assets_report, indent=2), encoding="utf-8")
        save_checkpoint(state_file, 2, "assets_and_audio", assets_report)
    else:
        assets_report = (
            json.loads(assets_report_file.read_text(encoding="utf-8"))
            if assets_report_file.is_file()
            else {"models": [], "sfx": [], "bgm_tracks": [], "voices": []}
        )

    # Stage 3: Fresh Code Shield RAG + Core Godot 4.8 Build (Gemma 4 High Thinking)
    if start_stage <= 3:
        indexed = docs_rag.build_index(include_all_classes=False)
        logger.info("[Orchestrator] Indexed %d Godot 4.8 API classes for RAG", indexed)
        build_summary = builder.build_project(blueprint, assets_report, workspace_dir)
        save_checkpoint(state_file, 3, "core_build", build_summary)

    # Stage 4: Virtual Screen E2E Playtest + Vision QA + Final 3-Minute Showcase Video + CraftCheck
    if start_stage <= 4:
        qa_summary = qa_vision.run_qa_polish_loop(
            game_dir=game_dir,
            qa_outputs_dir=qa_outputs_dir,
            genre=blueprint["genre"],
            max_rounds=args.max_polish_rounds,
        )
        logger.info("[Orchestrator] Recording final 3+ minute full walkthrough showcase video (qa_preview.mp4)...")
        showcase = runner.run_e2e_playtest(
            game_dir=game_dir,
            qa_outputs_dir=qa_outputs_dir,
            genre=blueprint["genre"],
            fps=15,
            max_frames=3100,
            long_preview=True,
        )
        qa_summary["showcase_video_mp4"] = showcase.get("preview_mp4", "")
        qa_summary["showcase_video_mb"] = showcase.get("preview_mp4_mb", 0.0)
        craft_report = run_craft_visual_check(router, qa_outputs_dir, showcase.get("telemetry", {}))
        qa_summary["craft_check"] = craft_report
        save_checkpoint(state_file, 4, "e2e_qa_and_polish", qa_summary)

    # Stage 5: Strip Playtest Bots -> Mandatory Compliance Sweep -> Play Store Listing -> Android Export -> HF Final Vault Sync
    if start_stage <= 5:
        runner.strip_playtest_harness(game_dir)
        sweep_report = run_compliance_sweep(game_dir)
        if not sweep_report["passed"]:
            raise RuntimeError(f"Compliance sweep BLOCKED export: {json.dumps(sweep_report['violations'])}")
        listing = generate_play_store_listing(out_path=build_dir / "play_store_listing.json")
        export_summary = exporter.export(game_dir, build_dir, blueprint["architecture"])
        export_summary["compliance_sweep_passed"] = True
        export_summary["play_store_title"] = listing["title"]
        export_summary["hf_final_sync"] = hf_sync.sync_final_deliverables(repo_root)
        save_checkpoint(state_file, 5, "package_and_export", export_summary)
        logger.info("[Orchestrator] Pipeline complete -> %s", json.dumps(export_summary))


if __name__ == "__main__":
    main()
