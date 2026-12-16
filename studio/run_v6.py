"""SK Game Studio v7.0 — Modular Stage Runner (`studio/run_v6.py`)."""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from studio.agent_tools import AgentToolBelt
from studio.ccgs_loader import CCGSLoader
from studio.dsh_runner import DSHRunnerV7
from studio.router import StudioRouterV6
from studio.skills_router import SkillsRouterV6
from studio.stage1_extractor import run_stage1
from studio.stage1_video_study import run_stage1_video_study
from studio.stage2_assets import run_stage2
from studio.stage3_godot_dsh import run_stage3
from studio.stage4_walkthrough_qa import run_stage4
from studio.stage5_release import run_stage5
from studio.test_zero_hardcoded_game import run_zero_hardcode_audit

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


def run_f7_factory_verify() -> dict[str, Any]:
    """Verify v7.0 Zero-Hardcode Autonomous Multi-Agent Factory: CI Guard + real dsh + CCGS + 39 Godot skills + Tool Belt + Godot MCP."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    zero_hardcode = run_zero_hardcode_audit()
    ccgs_report = CCGSLoader().self_test()
    skills_report = SkillsRouterV6().self_test(require_live_llm=True)
    tools_report = AgentToolBelt.self_test()
    dsh_report = DSHRunnerV7().self_test()

    godot_ver = _cmd_version(["godot", "--version"])
    protected_ok = (ROOT / "published_games").is_dir() and (ROOT / ".github" / "workflows" / "sync_workflows.yml").is_file()

    ok = (
        protected_ok
        and zero_hardcode.get("status") == "PASS"
        and ccgs_report.get("status") == "PASS"
        and skills_report.get("status") == "PASS"
        and tools_report.get("status") == "PASS"
        and dsh_report.get("status") == "PASS"
        and "4.8" in godot_ver
    )

    report = {
        "checkpoint": "F7-FACTORY-VERIFY",
        "status": "PASS" if ok else "FAIL",
        "protected_repo_paths_intact": protected_ok,
        "godot_version": godot_ver,
        "zero_hardcode_guard": zero_hardcode,
        "ccgs_loader": ccgs_report,
        "skills_router": skills_report,
        "agent_tools_and_godot_mcp": tools_report,
        "dsh_runner": dsh_report,
    }
    (OUT_DIR / "f7_factory_verify_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def run_f6_1_verify() -> dict[str, Any]:
    """Verify F6-1 Infra, Cache, Godot 4.8, Sculta, MCP, Audio & Router."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    protected_ok = (ROOT / "published_games").is_dir() and (ROOT / ".github" / "workflows" / "sync_workflows.yml").is_file()

    cache_root = Path.home() / ".cache" / "sk_studio_v6"
    tools_status = {
        "godot": _cmd_version(["godot", "--version"]),
        "dsh": _cmd_version(["dsh", "--version"]),
        "sculta_present": shutil.which("sculta") is not None,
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
        and "4.8" in tools_status["godot"]
        and tools_status["sculta_present"]
        and tools_status["xvfb"]
        and tools_status["export_templates_cached"]
        and router_report.get("ok", False)
    )
    report = {
        "checkpoint": "F6-1",
        "status": "PASS" if ok else "FAIL",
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


def run_f6_3_verify(game_id: str, genre: str, ref_package: str) -> dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    s1 = run_stage1(game_id=game_id, genre=genre, out_dir=OUT_DIR, ref_package=ref_package, upload_hf=True, use_llm=True)
    s2 = run_stage2(game_id=game_id, genre=genre)
    ok = (
        s1.get("status") == "PASS"
        and s2.get("status") == "PASS"
        and s2.get("mobile_budget", {}).get("all_within_budget", False)
        and s2.get("gpl_binaries_in_output", 1) == 0
    )
    report = {"checkpoint": "F6-3", "status": "PASS" if ok else "FAIL", "stage1": s1, "stage2": s2}
    (OUT_DIR / "f6_3_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def run_f6_4_verify(game_id: str, genre: str, ref_package: str) -> dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    s3 = run_stage3(
        game_id=game_id,
        blueprint_path=OUT_DIR / "stage1" / game_id / "blueprint.json",
        stage2_dir=OUT_DIR / "stage2" / game_id,
        out_dir=OUT_DIR,
        upload_hf=True,
        run_godot=True,
    )
    report = {"checkpoint": "F6-4", "status": "PASS" if s3.get("status") == "PASS" else "FAIL", "stage3": s3}
    (OUT_DIR / "f6_4_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def run_f6_5_verify(game_id: str, genre: str, ref_package: str) -> dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    bp = OUT_DIR / "stage1" / game_id / "blueprint.json"
    s3 = run_stage3(
        game_id=game_id,
        blueprint_path=bp,
        stage2_dir=OUT_DIR / "stage2" / game_id,
        out_dir=OUT_DIR,
        upload_hf=False,
        run_godot=True,
    )
    proj_dir = Path(s3["project_dir"])
    s4 = run_stage4(
        game_id=game_id,
        blueprint_path=proj_dir / "data" / "blueprint.json",
        proj_dir=proj_dir,
        out_dir=OUT_DIR,
        duration_s=125,
        upload_hf=True,
        max_polish_rounds=1,
    )
    s5 = run_stage5(
        game_id=game_id,
        blueprint_path=proj_dir / "data" / "blueprint.json",
        proj_dir=proj_dir,
        stage4_dir=OUT_DIR / "stage4" / game_id,
        out_dir=OUT_DIR,
        publish_release=False,
        upload_hf=True,
    )
    ok = s3.get("status") == "PASS" and s4.get("status") == "PASS" and s5.get("status") == "PASS"
    report = {"checkpoint": "F6-5", "status": "PASS" if ok else "FAIL", "stage4": s4, "stage5": s5}
    (OUT_DIR / "f6_5_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def run_all_end_to_end(game_id: str, genre: str, ref_package: str) -> dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    s1 = run_stage1(game_id=game_id, genre=genre, out_dir=OUT_DIR, ref_package=ref_package, upload_hf=True, use_llm=True)
    bp = Path(s1["blueprint_path"])
    s2 = run_stage2(game_id=game_id, genre=genre)
    s3 = run_stage3(
        game_id=game_id,
        blueprint_path=bp,
        stage2_dir=OUT_DIR / "stage2" / game_id,
        out_dir=OUT_DIR,
        upload_hf=True,
        run_godot=True,
    )
    proj_dir = Path(s3["project_dir"])
    s4 = run_stage4(
        game_id=game_id,
        blueprint_path=bp,
        proj_dir=proj_dir,
        out_dir=OUT_DIR,
        duration_s=125,
        upload_hf=True,
        max_polish_rounds=1,
    )
    s5 = run_stage5(
        game_id=game_id,
        blueprint_path=bp,
        proj_dir=proj_dir,
        stage4_dir=OUT_DIR / "stage4" / game_id,
        out_dir=OUT_DIR,
        publish_release=True,
        upload_hf=True,
    )
    ok = all(s.get("status") == "PASS" for s in (s1, s2, s3, s4, s5))
    report = {
        "checkpoint": "F7-E2E",
        "status": "PASS" if ok else "FAIL",
        "game_id": game_id,
        "genre": genre,
        "stage1": s1,
        "stage2": s2,
        "stage3": s3,
        "stage4": s4,
        "stage5": s5,
    }
    (OUT_DIR / f"end_to_end_{game_id}_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="SK Game Studio v7.0 Modular Stage Runner")
    parser.add_argument("--stage", required=True, help="Stage or checkpoint ID to run")
    parser.add_argument("--game-id", default="race_master_original", help="Target game ID")
    parser.add_argument("--genre", default="racing_3d", help="Target game genre")
    parser.add_argument("--ref-package", default="com.easygames.race", help="Reference Play Store package ID")
    args = parser.parse_args()

    if args.stage == "f7_factory_verify":
        rep = run_f7_factory_verify()
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "f6_1_verify":
        rep = run_f6_1_verify()
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "f6_2_verify":
        rep = run_f6_2_verify()
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "f6_3_verify":
        rep = run_f6_3_verify(args.game_id, args.genre, args.ref_package)
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "f6_4_verify":
        rep = run_f6_4_verify(args.game_id, args.genre, args.ref_package)
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "f6_5_verify":
        rep = run_f6_5_verify(args.game_id, args.genre, args.ref_package)
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "all_end_to_end":
        rep = run_all_end_to_end(args.game_id, args.genre, args.ref_package)
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "stage1":
        rep = run_stage1(args.game_id, args.genre, OUT_DIR, ref_package=args.ref_package, upload_hf=True, use_llm=True)
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "stage1_video_study":
        rep_a = run_stage1_video_study(game_id=args.game_id, ref_package=args.ref_package, upload_hf=True)
        return 0 if rep_a.get("status") == "PASS" else 1

    if args.stage == "stage2":
        import tempfile as _tf
        from studio.hf_vault import HFVaultV6 as _HFV6
        part_a_cached = False
        _tmp_vs = Path(_tf.mkdtemp(prefix="part_a_chk_"))
        try:
            _vs_file = _tmp_vs / "reference_video_study.json"
            if _HFV6().download_file(f"projects/{args.game_id}/stage1_video_study/reference_video_study.json", _vs_file) and _vs_file.is_file():
                _vs_data = json.loads(_vs_file.read_text(encoding="utf-8"))
                if _vs_data.get("capture_mode") and (_vs_data.get("screen_flow_timing") or _vs_data.get("how_to_beat_reference") or _vs_data.get("duration_min", 0) >= 4.0):
                    part_a_cached = True
        except Exception as _exc:
            print(f"[Part A] Cache check skipped ({_exc})", flush=True)
        finally:
            shutil.rmtree(_tmp_vs, ignore_errors=True)
        if not part_a_cached:
            rep_a = run_stage1_video_study(game_id=args.game_id, ref_package=args.ref_package, upload_hf=True)
            if rep_a.get("status") != "PASS":
                return 1
        rep_b = run_stage2(game_id=args.game_id, genre=args.genre)
        return 0 if rep_b.get("status") == "PASS" else 1

    if args.stage == "stage3":
        bp = OUT_DIR / "stage1" / args.game_id / "blueprint.json"
        s2_dir = OUT_DIR / "stage2" / args.game_id
        rep = run_stage3(
            game_id=args.game_id,
            blueprint_path=bp,
            stage2_dir=s2_dir,
            out_dir=OUT_DIR,
            upload_hf=True,
            run_godot=True,
        )
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "stage4":
        bp = OUT_DIR / "stage1" / args.game_id / "blueprint.json"
        proj_dir = OUT_DIR / "stage3" / args.game_id / "godot_project"
        rep = run_stage4(args.game_id, bp, proj_dir, OUT_DIR, duration_s=125, upload_hf=True)
        print(json.dumps(rep, indent=2))
        return 0 if rep["status"] == "PASS" else 1

    if args.stage == "stage5":
        bp = OUT_DIR / "stage1" / args.game_id / "blueprint.json"
        proj_dir = OUT_DIR / "stage3" / args.game_id / "godot_project"
        s4_dir = OUT_DIR / "stage4" / args.game_id
        rep = run_stage5(args.game_id, bp, proj_dir, s4_dir, OUT_DIR, publish_release=True, upload_hf=True)
        print(json.dumps(rep, indent=2))
        return 0 if rep["status"] == "PASS" else 1

    logger.error("Unknown stage '%s'", args.stage)
    return 1


if __name__ == "__main__":
    sys.exit(main())
