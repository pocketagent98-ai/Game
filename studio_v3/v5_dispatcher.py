"""SK Game Studio v5.0 — Central v5:* Task Dispatcher."""

from __future__ import annotations

import argparse
import json
import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("studio_v3.v5_dispatcher")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target-input", required=True)
    parser.add_argument("--hf-repo", default="")
    args = parser.parse_args()

    target = args.target_input.strip()
    if target == "v5:upg2_router":
        from studio_v3.router_v5_safe import run_v5_upg2_self_test

        res = run_v5_upg2_self_test()
        print(json.dumps(res, indent=2))
        return 0 if res.get("status") == "PASS" else 1

    if target == "v5:upg3_asset_factory":
        from studio_v3.asset_factory_v5 import run_v5_upg3_asset_factory

        res = run_v5_upg3_asset_factory(out_dir="stage3_outputs", hf_repo=args.hf_repo)
        print(json.dumps(res, indent=2))
        return 0 if res.get("status") == "PASS" else 1

    if target == "v5:upg4_agent_coder":
        from studio_v3.agent_coder_v5 import run_v5_upg4_self_test

        res = run_v5_upg4_self_test(out_dir="stage4_5_outputs")
        print(json.dumps(res, indent=2))
        return 0 if res.get("status") == "PASS" else 1

    if target == "v5:upg5_strict_qa":
        from studio_v3.video_qa_auditor_v4 import run_v5_upg5_strict_qa_self_test

        res = run_v5_upg5_strict_qa_self_test(out_dir="stage4_5_outputs", hf_repo=args.hf_repo)
        print(json.dumps(res, indent=2))
        return 0 if res.get("status") == "PASS" else 1

    if target == "v5:upg6_release_gate":
        from studio_v3.release_publisher_v5 import run_v5_upg6_release_gate

        res = run_v5_upg6_release_gate(out_dir="stage6_outputs", hf_repo=args.hf_repo)
        print(json.dumps(res, indent=2))
        return 0 if res.get("status") == "PASS" else 1

    if target.startswith("v5:game:"):
        tag = target.split("v5:game:", 1)[1].strip()
        from studio_v3.release_publisher_v5 import run_v5_full_game_pipeline

        res = run_v5_full_game_pipeline(tag=tag, out_dir="stage6_outputs", hf_repo=args.hf_repo)
        print(json.dumps(res, indent=2))
        return 0 if res.get("status") == "PASS" else 1

    logger.error("Unknown v5 target_input: %s", target)
    return 1


if __name__ == "__main__":
    sys.exit(main())
