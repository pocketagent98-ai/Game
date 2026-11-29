"""Mandatory Pre-Export Clean-Room Compliance Sweep (`skills/replica/sweep.py`).

Scans the generated Godot 4.8 project (`workspace/game/`) before APK/AAB export
and FAILS the build if ANY forbidden reference trademark, package ID, or leaked
binary/proprietary artifact is detected.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_FORBIDDEN_STRINGS = [
    "com.doodle.turboracing3d",
    "turbo driving racing",
    "doodle mobile",
    "doodlemobile",
    "turboracing3d",
]

FORBIDDEN_EXTENSIONS = {".apk", ".xapk", ".dex", ".smali", ".keystore", ".jks"}
TEXT_EXTENSIONS = {".gd", ".tscn", ".tres", ".godot", ".cfg", ".json", ".md", ".txt", ".gdshader", ".yaml", ".yml"}


def run_compliance_sweep(
    game_dir: str | Path,
    extra_forbidden: list[str] | None = None,
) -> dict[str, Any]:
    root = Path(game_dir)
    forbidden = [s.lower() for s in (DEFAULT_FORBIDDEN_STRINGS + (extra_forbidden or []))]
    violations: list[dict[str, str]] = []
    scanned_files = 0

    if not root.exists():
        return {"passed": False, "scanned_files": 0, "violations": [{"file": str(root), "reason": "Directory missing"}]}

    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file():
            continue
        if ".godot" in file_path.parts:
            continue
        scanned_files += 1
        rel = file_path.relative_to(root).as_posix()

        if file_path.suffix.lower() in FORBIDDEN_EXTENSIONS:
            violations.append({"file": rel, "reason": f"Forbidden file extension: {file_path.suffix}"})
            continue

        if file_path.suffix.lower() in TEXT_EXTENSIONS:
            content_low = file_path.read_text(encoding="utf-8", errors="ignore").lower()
            for term in forbidden:
                if term in content_low:
                    violations.append({"file": rel, "reason": f"Matched forbidden reference term: '{term}'"})

        if "playtest_bots" in file_path.parts:
            violations.append({"file": rel, "reason": "playtest_bots/ was not stripped before export"})

    return {
        "passed": len(violations) == 0,
        "scanned_files": scanned_files,
        "violations": violations,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Clean-room compliance sweep before export")
    parser.add_argument("--game-dir", type=str, default="workspace/game")
    args = parser.parse_args()
    report = run_compliance_sweep(args.game_dir)
    print(json.dumps(report, indent=2))
    if not report["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
