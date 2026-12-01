"""Studio V3.1 Modular Stage Runner (`python3 -m studio_v3.run_stage --stage ...`)."""

from __future__ import annotations

import argparse
import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("studio_v3.runner")


def main() -> int:
    parser = argparse.ArgumentParser(description="Autonomous AI Game Studio V3.1 Stage Runner")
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

    logger.info("=== Studio V3.1 Running Stage: %s ===", args.stage)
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

    logger.error("Stage '%s' is queued for next modular build phase after Stage 0 passes.", args.stage)
    return 2


if __name__ == "__main__":
    sys.exit(main())
