"""Studio V3.2 / V4.0 Modular Stage Runner (`python3 -m studio_v3.run_stage --stage ...`)."""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("studio_v3.runner")


def main() -> int:
    parser = argparse.ArgumentParser(description="Autonomous AI Game Studio V3.2/V4.0 Stage Runner")
    parser.add_argument(
        "--stage",
        required=True,
        choices=[
            "stage0_verify_apis",
            "stage1_2_postmortem",
            "stage3_blender_audio",
            "stage4_5_godot_preview",
            "stage6_security_release",
            "all_end_to_end",
        ],
    )
    parser.add_argument("--target-input", default="com.doodle.turboracing3d")
    parser.add_argument("--hf-repo", default="")
    args = parser.parse_args()

    logger.info("=== Studio Runner Stage: %s | target_input: %s ===", args.stage, args.target_input)

    # ------------------------------------------------------------------
    # SK Game Studio v4.0 Modular Dispatch (`v4:*` target_input routing)
    # ------------------------------------------------------------------
    if args.target_input == "v4:upg1_asset_scout":
        from studio_v3.asset_scout_v4 import run_v4_asset_scout

        res = run_v4_asset_scout(out_dir="stage3_outputs", hf_repo=args.hf_repo)
        return 0 if res.get("status") == "PASS" else 1

    if args.target_input.startswith("v4:upg2"):
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "google-play-scraper"], check=False)
        from studio_v3.reference_walkthrough_v4 import run_v4_reference_extractor

        res = run_v4_reference_extractor(
            target_input=args.target_input,
            out_dir="stage1_2_outputs",
            hf_repo=args.hf_repo,
        )
        return 0 if res.get("status") == "PASS" else 1

    if args.target_input == "v4:upg3_gameplay_builder":
        from studio_v3.gameplay_builder_v4 import run_v4_upg3_builder_test

        res = run_v4_upg3_builder_test(out_dir="stage4_5_outputs", hf_repo=args.hf_repo)
        return 0 if res.get("status") == "PASS" else 1

    if args.target_input == "v4:upg4_walkthrough_recorder":
        from studio_v3.walkthrough_recorder_v4 import run_v4_upg4_recorder_test

        res = run_v4_upg4_recorder_test(out_dir="stage4_5_outputs", hf_repo=args.hf_repo)
        return 0 if res.get("status") == "PASS" else 1

    if args.target_input == "v4:upg5_video_qa_auditor":
        from studio_v3.video_qa_auditor_v4 import run_v4_upg5_qa_test

        res = run_v4_upg5_qa_test(out_dir="stage4_5_outputs", hf_repo=args.hf_repo)
        return 0 if res.get("status") == "PASS" else 1

    if args.target_input == "v4:upg6_release_publisher":
        from studio_v3.release_publisher_v4 import run_v4_upg6_release_test

        res = run_v4_upg6_release_test(out_dir="stage6_outputs", hf_repo=args.hf_repo)
        return 0 if res.get("status") == "PASS" else 1

    if args.target_input.startswith("v4:game:"):
        game_id = args.target_input.split("v4:game:", 1)[1].strip()
        from studio_v3.release_publisher_v4 import run_v4_full_game_pipeline

        res = run_v4_full_game_pipeline(game_id=game_id, out_dir="stage6_outputs", hf_repo=args.hf_repo)
        return 0 if res.get("status") == "PASS" else 1

    # ------------------------------------------------------------------
    # Preserved v3.2 Stage Dispatch (100% Backwards-Compatible)
    # ------------------------------------------------------------------
    if args.stage == "stage0_verify_apis":
        from studio_v3.stage0_verify_apis import run_stage0

        res = run_stage0(out_dir="stage0_outputs", hf_repo=args.hf_repo)
        checks = res.get("checks", {})
        core_ok = (
            checks.get("innovation_architect", {}).get("status") == "PASS"
            and checks.get("godot_coder", {}).get("status") == "PASS"
            and checks.get("gatekeeper", {}).get("status") == "PASS"
        )
        return 0 if core_ok else 1

    if args.stage == "stage1_2_postmortem":
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "google-play-scraper"], check=False)
        from studio_v3.stage1_2_postmortem import run_stage1_2

        res = run_stage1_2(target_input=args.target_input, out_dir="stage1_2_outputs", hf_repo=args.hf_repo)
        return 0 if res.get("status") == "PASS" else 1

    if args.stage == "stage3_blender_audio":
        from studio_v3.stage3_blender_audio import run_stage3

        res = run_stage3(out_dir="stage3_outputs", hf_repo=args.hf_repo)
        return 0 if res.get("status") == "PASS" else 1

    if args.stage == "stage4_5_godot_preview":
        from studio_v3.stage4_5_godot_preview import run_stage4_5
        from studio_v3.stage5_qa_polish import run_stage5_post_gate

        res = run_stage4_5(out_dir="stage4_5_outputs", hf_repo=args.hf_repo)
        if res.get("status") != "PASS":
            return 1
        qa = run_stage5_post_gate(out_dir="stage4_5_outputs")
        return 0 if qa.get("upg4_qa_gate") == "PASS" else 1

    if args.stage == "stage6_security_release":
        from studio_v3.stage6_security_release import run_stage6

        res = run_stage6(out_dir="stage6_outputs", hf_repo=args.hf_repo)
        return 0 if res.get("status") == "PASS" else 1

    if args.stage == "all_end_to_end":
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "google-play-scraper"], check=False)
        from studio_v3.stage1_2_postmortem import run_stage1_2
        from studio_v3.stage3_blender_audio import run_stage3
        from studio_v3.stage4_5_godot_preview import run_stage4_5

        r12 = run_stage1_2(target_input=args.target_input, out_dir="stage1_2_outputs", hf_repo=args.hf_repo)
        if r12.get("status") != "PASS":
            return 1
        r3 = run_stage3(out_dir="stage3_outputs", hf_repo=args.hf_repo)
        if r3.get("status") != "PASS":
            return 1
        r45 = run_stage4_5(out_dir="stage4_5_outputs", hf_repo=args.hf_repo)
        return 0 if r45.get("status") == "PASS" else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
