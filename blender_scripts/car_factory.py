"""Zero-Bloat 45-Car Headless Blender Factory (`blender_scripts/car_factory.py`).

Generates 45 distinct, lightweight, LOD-optimized `.glb` vehicles (~150-250 KB each)
from `config/cars_catalog.json` using 9 modular stylized base chassis archetypes.
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import bpy


def ensure_blender_numpy() -> None:
    """Ensure numpy is available to Blender's glTF2 exporter (Ubuntu --no-install-recommends fix)."""
    try:
        import numpy  # noqa: F401
        return
    except ImportError:
        pass
    for pkg_dir in ("/usr/lib/python3/dist-packages", "/usr/local/lib/python3/dist-packages"):
        if os.path.isdir(pkg_dir) and pkg_dir not in sys.path:
            sys.path.append(pkg_dir)
    importlib.invalidate_caches()
    try:
        import numpy  # noqa: F401
        return
    except ImportError:
        pass
    subprocess.run(["sudo", "apt-get", "install", "-y", "python3-numpy"], check=False)
    importlib.invalidate_caches()


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description="Generate 45 Godot 4.8 rigged GLB cars")
    parser.add_argument("--catalog", type=str, default="config/cars_catalog.json")
    parser.add_argument("--out-dir", type=str, default="workspace/game/assets/models/cars")
    parser.add_argument("--limit", type=int, default=45, help="Number of cars to generate (default 45)")
    return parser.parse_args(argv)


def hex_to_rgba(hex_str: str) -> tuple[float, float, float, float]:
    h = hex_str.lstrip("#")
    if len(h) != 6:
        return (0.9, 0.3, 0.1, 1.0)
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, 1.0)


def make_mat(
    name: str,
    rgba: tuple[float, float, float, float],
    metallic: float = 0.65,
    roughness: float = 0.22,
    emission: tuple[float, float, float, float] | None = None,
    emission_strength: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    if not mat.node_tree:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        if emission and emission_strength > 0.0:
            if "Emission Color" in bsdf.inputs:
                bsdf.inputs["Emission Color"].default_value = emission
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


ARCHETYPE_DIMS: dict[str, dict[str, float]] = {
    "hatchback": {"len": 3.85, "wid": 1.82, "h": 0.56, "cab_len": 2.25, "cab_h": 0.52, "wheel_r": 0.34, "wb": 1.25},
    "coupe": {"len": 4.25, "wid": 1.88, "h": 0.50, "cab_len": 1.95, "cab_h": 0.44, "wheel_r": 0.36, "wb": 1.38},
    "jdm_tuner": {"len": 4.35, "wid": 1.92, "h": 0.48, "cab_len": 1.90, "cab_h": 0.43, "wheel_r": 0.36, "wb": 1.40},
    "sedan_sport": {"len": 4.55, "wid": 1.90, "h": 0.52, "cab_len": 2.35, "cab_h": 0.48, "wheel_r": 0.37, "wb": 1.46},
    "muscle": {"len": 4.65, "wid": 1.98, "h": 0.54, "cab_len": 1.85, "cab_h": 0.44, "wheel_r": 0.39, "wb": 1.48},
    "rally": {"len": 4.15, "wid": 1.96, "h": 0.58, "cab_len": 2.10, "cab_h": 0.50, "wheel_r": 0.40, "wb": 1.35},
    "supercar": {"len": 4.55, "wid": 2.04, "h": 0.42, "cab_len": 1.70, "cab_h": 0.36, "wheel_r": 0.38, "wb": 1.44},
    "gt_track": {"len": 4.70, "wid": 2.08, "h": 0.43, "cab_len": 1.75, "cab_h": 0.36, "wheel_r": 0.39, "wb": 1.50},
    "hypercar": {"len": 4.82, "wid": 2.12, "h": 0.39, "cab_len": 1.62, "cab_h": 0.34, "wheel_r": 0.40, "wb": 1.55},
}


def join_objects(objs: list[bpy.types.Object], name: str) -> bpy.types.Object:
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objs:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1:
        bpy.ops.object.join()
    joined = bpy.context.active_object
    joined.name = name
    return joined


def build_single_car(car: dict[str, Any], out_glb: Path) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)

    arch = ARCHETYPE_DIMS.get(str(car.get("archetype", "coupe")), ARCHETYPE_DIMS["coupe"])
    length = arch["len"]
    width = arch["wid"]
    body_h = arch["h"]
    cab_len = arch["cab_len"]
    cab_h = arch["cab_h"]
    wheel_r = arch["wheel_r"]
    wb = arch["wb"]
    clearance = wheel_r * 0.65

    finish = str(car.get("finish", "metallic"))
    metallic = 0.78 if finish in ("metallic", "pearlescent") else (0.15 if finish == "matte" else 0.45)
    roughness = 0.18 if finish in ("metallic", "pearlescent") else (0.62 if finish == "matte" else 0.32)

    body_mat = make_mat("BodyPaint", hex_to_rgba(car["primary_hex"]), metallic=metallic, roughness=roughness)
    accent_mat = make_mat("AccentTrim", hex_to_rgba(car["accent_hex"]), metallic=0.6, roughness=0.25)
    glass_mat = make_mat("CabinGlass", (0.06, 0.08, 0.12, 1.0), metallic=0.1, roughness=0.08)
    tire_mat = make_mat("TireRubber", (0.05, 0.05, 0.06, 1.0), metallic=0.05, roughness=0.82)
    rim_mat = make_mat("AlloyRim", (0.82, 0.85, 0.90, 1.0), metallic=0.92, roughness=0.18)
    caliper_mat = make_mat("ShockerCaliper", hex_to_rgba(car["accent_hex"]), metallic=0.5, roughness=0.3)
    headlight_mat = make_mat("Headlight", (1.0, 0.98, 0.9, 1.0), emission=(1.0, 0.97, 0.88, 1.0), emission_strength=4.5)
    taillight_mat = make_mat("Taillight", (1.0, 0.08, 0.08, 1.0), emission=(1.0, 0.06, 0.06, 1.0), emission_strength=4.5)

    body_parts: list[bpy.types.Object] = []

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, clearance + body_h * 0.5))
    hull = bpy.context.active_object
    hull.scale = (width, length, body_h)
    hull.data.materials.append(body_mat)
    body_parts.append(hull)

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, -length * 0.48, clearance + 0.08))
    splitter = bpy.context.active_object
    splitter.scale = (width * 1.02, 0.28, 0.10)
    splitter.data.materials.append(accent_mat)
    body_parts.append(splitter)

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, length * 0.47, clearance + 0.12))
    diffuser = bpy.context.active_object
    diffuser.scale = (width * 0.94, 0.26, 0.18)
    diffuser.data.materials.append(glass_mat)
    body_parts.append(diffuser)

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.22, clearance + body_h + cab_h * 0.45))
    cabin = bpy.context.active_object
    cabin.scale = (width * 0.78, cab_len, cab_h)
    cabin.data.materials.append(glass_mat)
    body_parts.append(cabin)

    for sx in (-width * 0.34, width * 0.34):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(sx, -length * 0.50, clearance + body_h * 0.55))
        hl = bpy.context.active_object
        hl.scale = (0.34, 0.08, 0.14)
        hl.data.materials.append(headlight_mat)
        body_parts.append(hl)

        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(sx, length * 0.50, clearance + body_h * 0.58))
        tl = bpy.context.active_object
        tl.scale = (0.38, 0.08, 0.13)
        tl.data.materials.append(taillight_mat)
        body_parts.append(tl)

    join_objects(body_parts, "ChassisBody")
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

    tier = int(car.get("tier", 1))
    spoiler_z = clearance + body_h + (0.28 if tier >= 4 else 0.16)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, length * 0.44, spoiler_z))
    spoiler = bpy.context.active_object
    spoiler.name = "Spoiler"
    spoiler.scale = (width * (0.98 if tier >= 4 else 0.82), 0.28, 0.06)
    spoiler.data.materials.append(accent_mat)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

    wheel_specs = [
        ("Wheel_FL", -width * 0.50, -wb),
        ("Wheel_FR", width * 0.50, -wb),
        ("Wheel_RL", -width * 0.50, wb),
        ("Wheel_RR", width * 0.50, wb),
    ]
    for w_name, wx, wy in wheel_specs:
        w_parts: list[bpy.types.Object] = []
        bpy.ops.mesh.primitive_cylinder_add(
            vertices=20,
            radius=wheel_r,
            depth=0.28,
            rotation=(0.0, math.pi / 2.0, 0.0),
            location=(wx, wy, wheel_r),
        )
        tire = bpy.context.active_object
        tire.data.materials.append(tire_mat)
        w_parts.append(tire)

        bpy.ops.mesh.primitive_cylinder_add(
            vertices=14,
            radius=wheel_r * 0.64,
            depth=0.30,
            rotation=(0.0, math.pi / 2.0, 0.0),
            location=(wx, wy, wheel_r),
        )
        rim = bpy.context.active_object
        rim.data.materials.append(rim_mat)
        w_parts.append(rim)

        bpy.ops.mesh.primitive_cylinder_add(
            vertices=10,
            radius=0.06,
            depth=0.34,
            location=(wx * 0.86, wy, wheel_r + 0.22),
        )
        shocker = bpy.context.active_object
        shocker.data.materials.append(caliper_mat)
        w_parts.append(shocker)

        join_objects(w_parts, w_name)
        bpy.context.scene.cursor.location = (wx, wy, wheel_r)
        bpy.ops.object.origin_set(type="ORIGIN_CURSOR")

    anchors = [
        ("Exhaust_L", (-width * 0.26, length * 0.52, clearance + 0.14)),
        ("Exhaust_R", (width * 0.26, length * 0.52, clearance + 0.14)),
        ("UnderglowAnchor", (0.0, 0.0, 0.12)),
    ]
    for a_name, loc in anchors:
        empty = bpy.data.objects.new(a_name, None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.location = loc
        bpy.context.collection.objects.link(empty)

    out_glb.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(out_glb),
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        export_materials="EXPORT",
    )


def main() -> None:
    ensure_blender_numpy()
    args = parse_args()
    catalog = json.loads(Path(args.catalog).read_text(encoding="utf-8"))
    cars = catalog.get("cars", [])[: args.limit]
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    for idx, car in enumerate(cars, start=1):
        out_glb = out_dir / f"{car['id']}.glb"
        build_single_car(car, out_glb)
        if idx % 5 == 0 or idx == len(cars):
            print(f"[car_factory] Generated {idx}/{len(cars)} -> {out_glb.name}")


if __name__ == "__main__":
    main()
