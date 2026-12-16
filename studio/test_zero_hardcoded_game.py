"""SK Game Studio v7.0 — Mandatory Zero-Hardcode CI Guard (`studio/test_zero_hardcoded_game.py`).

Enforces the Iron Master Rule:
- ZERO lines of hardcoded GDScript (`.gd`) or Godot scene (`.tscn`) game code inside `studio/*.py`.
- ZERO legacy hardcoded racing generator modules left in `studio/`.
- ZERO hardcoded racing-specific game logic inside the v7.0 autonomous studio engine.

Run as the mandatory first step of every GitHub Actions workflow run:
    python3 studio/test_zero_hardcoded_game.py
Exits with code 0 on PASS, code 1 on FAIL.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUDIO_DIR = ROOT / "studio"

FORBIDDEN_LEGACY_FILES = (
    "stage3_godot_screens.py",
    "stage3_godot_autoloads.py",
    "stage3_godot_cars.py",
    "stage3_godot_track.py",
    "stage3_godot_race.py",
    "stage3_godot_gameplay.py",
)

# Assembled dynamically so this guard file does not trigger on itself if inspected raw
_GDSCRIPT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("gd_extends_node", re.compile(r"\b" + "extends" + r"\s+(?:Node|Node2D|Node3D|Control|CanvasLayer|CharacterBody2D|CharacterBody3D|RigidBody2D|RigidBody3D|Area2D|Area3D|Camera3D|MeshInstance3D)\b")),
    ("gd_func_lifecycle", re.compile(r"\b" + "func" + r"\s+_(?:ready|process|physics_process|input|unhandled_input|enter_tree)\s*\(")),
    ("gd_onready", re.compile(r"@" + "onready" + r"\s+var\b")),
    ("gd_export_var", re.compile(r"@" + "export" + r"\s+var\b")),
    ("tscn_header", re.compile(r"\[" + "gd_scene" + r"\s+")),
    ("tscn_ext_resource", re.compile(r"\[" + "ext_resource" + r"\s+")),
    ("tscn_sub_resource", re.compile(r"\[" + "sub_resource" + r"\s+")),
]

# Engine files that MUST remain 100% genre-agnostic (no hardcoded racing game logic)
AGNOSTIC_ENGINE_FILES = {
    "stage3_godot_dsh.py",
    "studio_orchestrator.py",
    "agent_tools.py",
    "dsh_runner.py",
    "ccgs_loader.py",
}

_RACING_HARDCODE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("hardcoded_racing_cars_catalog", re.compile(r"\b(?:car_01_apex|Apex GT-R|Vortex V12|Hyperion X)\b")),
    ("hardcoded_racing_paints", re.compile(r"\b(?:Crimson Flame|Electric Cobalt|Solar Gold|Midnight Carbon)\b")),
    ("hardcoded_racing_biomes_tuple", re.compile(r"\bcity_asphalt\b[\s\S]{0,120}\bdesert_dirt\b[\s\S]{0,120}\bsnow_ice\b")),
    ("hardcoded_racing_nitro_formula", re.compile(r"\b(?:nitro_boost_multiplier|drift_slip_angle|anti_flip_downforce)\b")),
]


def run_zero_hardcode_audit() -> dict:
    violations: list[dict[str, object]] = []

    # 1. Verify all legacy hardcoded racing generator files are permanently deleted
    present_legacy: list[str] = []
    for fn in FORBIDDEN_LEGACY_FILES:
        fp = STUDIO_DIR / fn
        if fp.exists():
            present_legacy.append(f"studio/{fn}")
            violations.append({
                "file": f"studio/{fn}",
                "line": 0,
                "rule": "forbidden_legacy_hardcoded_generator",
                "snippet": "Legacy hardcoded game generator file must be permanently deleted.",
            })

    # 2. Scan every studio/*.py file for hardcoded GDScript / TSCN
    py_files = sorted(STUDIO_DIR.rglob("*.py"))
    scanned_files: list[str] = []
    hardcoded_gd_lines = 0

    for py_path in py_files:
        if py_path.name == "test_zero_hardcoded_game.py":
            continue
        rel = py_path.relative_to(ROOT).as_posix()
        scanned_files.append(rel)
        text = py_path.read_text(encoding="utf-8", errors="replace")

        for idx, line in enumerate(text.splitlines(), start=1):
            for rule_name, rx in _GDSCRIPT_PATTERNS:
                if rx.search(line):
                    hardcoded_gd_lines += 1
                    violations.append({
                        "file": rel,
                        "line": idx,
                        "rule": rule_name,
                        "snippet": line.strip()[:140],
                    })

        if py_path.name in AGNOSTIC_ENGINE_FILES:
            for rule_name, rx in _RACING_HARDCODE_PATTERNS:
                m = rx.search(text)
                if m:
                    line_no = text[: m.start()].count("\n") + 1
                    violations.append({
                        "file": rel,
                        "line": line_no,
                        "rule": rule_name,
                        "snippet": m.group(0)[:140],
                    })

    passed = len(violations) == 0
    return {
        "gate": "zero_hardcoded_game_ci_guard",
        "status": "PASS" if passed else "FAIL",
        "scanned_py_files_count": len(scanned_files),
        "forbidden_legacy_files_present": present_legacy,
        "hardcoded_gd_lines": hardcoded_gd_lines,
        "violations_count": len(violations),
        "violations": violations[:40],
    }


def main() -> int:
    report = run_zero_hardcode_audit()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if report["status"] != "PASS":
        print(
            f"\n[ZERO-HARDCODE CI GUARD] RED FAIL: Found {report['violations_count']} violation(s) "
            f"(hardcoded_gd_lines={report['hardcoded_gd_lines']}, legacy_files={report['forbidden_legacy_files_present']}).",
            file=sys.stderr,
        )
        return 1
    print(
        f"\n[ZERO-HARDCODE CI GUARD] PASS: {report['scanned_py_files_count']} studio/*.py files verified — "
        f"0 hardcoded GDScript/TSCN lines, 0 legacy hardcoded generators.",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
