"""SK Game Studio v6.0 — Modular Stage Runner (`studio/run_v6.py`)."""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from studio.router import StudioRouterV6
from studio.skills_router import SkillsRouterV6
from studio.stage1_extractor import run_stage1
from studio.stage2_assets import run_stage2
from studio.stage3_godot_dsh import run_stage3

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("studio.run_v6")

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "v6_outputs"


def _cmd_version(cmd: list[str]) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
        out = ((proc.stdout or "") + " " + (proc.stderr or "")).strip().splitlines()
        return out[0][:120] if out else f"rc={proc.returncode}"
    except Exception as exc:
        return f"error: {exc}"


def run_f6_1_verify() -> dict[str, Any]:
    """Verify Step 0 Safe Cleanup + F6-1 Infra, Cache, Godot 4.8, Sculta, MCP, Audio & Router."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    legacy_dirs = ["studio_core", "studio_v3", "blender_scripts", "genre_blueprints", "playtest_bots", "config"]
    remaining_legacy = [d for d in legacy_dirs if (ROOT / d).exists()]
    protected_ok = (ROOT / "published_games").is_dir() and (ROOT / ".github" / "workflows" / "sync_workflows.yml").is_file()

    cache_root = Path.home() / ".cache" / "sk_studio_v6"
    tools_status = {
        "godot": _cmd_version(["godot", "--version"]),
        "sculta_present": shutil.which("sculta") is not None,
        "sculta_help": _cmd_version(["sculta", "--help"]),
        "ffmpeg": _cmd_version(["ffmpeg", "-version"]),
        "pulseaudio": _cmd_version(["pulseaudio", "--version"]),
        "xvfb": shutil.which("xvfb-run") is not None,
        "node": _cmd_version(["node", "--version"]),
        "godot_ai_mcp_cloned": (cache_root / "mcp" / "godot-ai").is_dir(),
        "export_templates_cached": any((cache_root / "godot" / "templates").glob("*/android_release.apk")),
    }

    router = StudioRouterV6()
    router_report = router.self_test()

    ok = (
        protected_ok
        and len(remaining_legacy) == 0
        and "4.8" in tools_status["godot"]
        and tools_status["sculta_present"]
        and tools_status["xvfb"]
        and tools_status["export_templates_cached"]
        and router_report.get("ok", False)
    )

    report = {
        "checkpoint": "F6-1",
        "status": "PASS" if ok else "FAIL",
        "step0_cleanup": {
            "protected_intact": protected_ok,
            "remaining_legacy_dirs": remaining_legacy,
        },
        "tools": tools_status,
        "router": router_report,
    }
    (OUT_DIR / "f6_1_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def run_f6_2_verify() -> dict[str, Any]:
    """Verify F6-2: Godot-only awesome-gamedev-agent-skills, 7 specialist roles, and max-3 Gemini router."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    skills_router = SkillsRouterV6()
    report = skills_router.self_test(require_live_llm=True)
    (OUT_DIR / "f6_2_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def run_f6_3_verify(game_id: str, genre: str) -> dict[str, Any]:
    """Verify F6-3: Stage 1 Cleanroom Blueprint + Stage 2 Sculta/Budget/4-View/Audio + HF Checkpoints."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    s1 = run_stage1(game_id=game_id, genre=genre, out_dir=OUT_DIR, upload_hf=True, use_llm=True)
    s2 = run_stage2(game_id=game_id, blueprint_path=Path(s1["blueprint_path"]), out_dir=OUT_DIR, upload_hf=True)

    ok = (
        s1.get("status") == "PASS"
        and s2.get("status") == "PASS"
        and s2.get("mobile_budget", {}).get("all_within_budget", False)
        and s2.get("gpl_binaries_in_output", 1) == 0
    )
    report = {
        "checkpoint": "F6-3",
        "status": "PASS" if ok else "FAIL",
        "stage1": s1,
        "stage2": s2,
    }
    (OUT_DIR / "f6_3_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def run_f6_4_verify(game_id: str, genre: str) -> dict[str, Any]:
    """Verify F6-4: Stage 1 + Stage 2 + Stage 3 Godot 4.8 gl_compatibility Xvfb boot + dsh self-healing."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    s1 = run_stage1(game_id=game_id, genre=genre, out_dir=OUT_DIR, upload_hf=False, use_llm=True)
    s2 = run_stage2(game_id=game_id, blueprint_path=Path(s1["blueprint_path"]), out_dir=OUT_DIR, upload_hf=False)
    s3 = run_stage3(
        game_id=game_id,
        blueprint_path=Path(s1["blueprint_path"]),
        stage2_dir=OUT_DIR / "stage2" / game_id,
        out_dir=OUT_DIR,
        upload_hf=True,
        run_godot=True,
    )

    report = {
        "checkpoint": "F6-4",
        "status": "PASS" if s3.get("status") == "PASS" else "FAIL",
        "stage3": s3,
    }
    (OUT_DIR / "f6_4_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="SK Game Studio v6.0 Modular Stage Runner")
    parser.add_argument("--stage", required=True, help="Stage or checkpoint ID to run")
    parser.add_argument("--game-id", default="v6.0-neon-block-surge", help="Target game ID")
    parser.add_argument("--genre", default="puzzle_2d_3d", help="Target game genre")
    args = parser.parse_args()

    if args.stage == "f6_1_verify":
        rep = run_f6_1_verify()
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "f6_2_verify":
        rep = run_f6_2_verify()
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "f6_3_verify":
        rep = run_f6_3_verify(args.game_id, args.genre)
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "f6_4_verify":
        rep = run_f6_4_verify(args.game_id, args.genre)
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "stage1":
        rep = run_stage1(args.game_id, args.genre, OUT_DIR, upload_hf=True, use_llm=True)
        print(json.dumps(rep, indent=2))
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "stage2":
        bp = OUT_DIR / "stage1" / args.game_id / "blueprint.json"
        if not bp.is_file():
            s1 = run_stage1(args.game_id, args.genre, OUT_DIR, upload_hf=True, use_llm=True)
            bp = Path(s1["blueprint_path"])
        rep = run_stage2(args.game_id, bp, OUT_DIR, upload_hf=True)
        print(json.dumps(rep, indent=2))
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "stage3":
        bp = OUT_DIR / "stage1" / args.game_id / "blueprint.json"
        s2_dir = OUT_DIR / "stage2" / args.game_id
        if not bp.is_file():
            s1 = run_stage1(args.game_id, args.genre, OUT_DIR, upload_hf=True, use_llm=True)
            bp = Path(s1["blueprint_path"])
        if not s2_dir.is_dir():
            run_stage2(args.game_id, bp, OUT_DIR, upload_hf=True)
        rep = run_stage3(args.game_id, bp, s2_dir, OUT_DIR, upload_hf=True, run_godot=True)
        print(json.dumps(rep, indent=2))
        return 0 if rep["status"] == "PASS" else 1

    logger.error("Stage '%s' not yet implemented (complete upcoming F6 checkpoints first).", args.stage)
    return 1


if __name__ == "__main__":
    sys.exit(main())
