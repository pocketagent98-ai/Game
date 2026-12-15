"""SK Game Studio v6.2 — Stage 3 Gameplay Scripts Façade."""

from __future__ import annotations

from pathlib import Path

from studio.stage3_godot_cars import write_car_assembler, write_garage_controller
from studio.stage3_godot_track import write_track_generator
from studio.stage3_godot_race import write_race_controller, write_celebration_vfx


def write_all_gameplay_scripts(proj_dir: Path) -> None:
    (proj_dir / "scripts").mkdir(parents=True, exist_ok=True)
    write_car_assembler(proj_dir)
    write_garage_controller(proj_dir)
    write_track_generator(proj_dir)
    write_race_controller(proj_dir)
    write_celebration_vfx(proj_dir)
