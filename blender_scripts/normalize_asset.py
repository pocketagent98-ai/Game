"""Headless Blender 3D Asset Normalizer & Procedural Fallback Generator.

Usage:
    blender --background --python blender_scripts/normalize_asset.py -- \
        --input /path/to/raw.glb \
        --output /path/to/clean.glb \
        --category hero \
        --target-height 1.5 \
        --max-tris 12000 \
        --style neon_metallic
"""

from __future__ import annotations

import argparse
import importlib
import math
import os
import subprocess
import sys
from pathlib import Path

import bpy
from mathutils import Vector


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
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Normalize 3D asset for Godot 4.8")
    parser.add_argument("--input", type=str, default="", help="Input .glb/.gltf/.obj/.fbx path")
    parser.add_argument("--output", type=str, required=True, help="Output .glb path")
    parser.add_argument("--category", type=str, default="prop", choices=["hero", "prop", "env"])
    parser.add_argument("--target-height", type=float, default=1.6, help="Normalized height in meters")
    parser.add_argument("--max-tris", type=int, default=8000, help="Triangle budget for mobile 60 FPS")
    parser.add_argument("--style", type=str, default="stylized_pbr", help="Material preset")
    parser.add_argument("--procedural-kind", type=str, default="car", help="Fallback procedural shape")
    parser.add_argument("--primary-hex", type=str, default="#FF5722", help="Primary hex color")
    parser.add_argument("--accent-hex", type=str, default="#00E5FF", help="Accent emissive hex color")
    return parser.parse_args(argv)


def hex_to_rgba(hex_str: str) -> tuple[float, float, float, float]:
    h = hex_str.lstrip("#")
    if len(h) != 6:
        return (0.9, 0.35, 0.15, 1.0)
    r = int(h[0:2], 16) / 255.0
    g = int(h[2:4], 16) / 255.0
    b = int(h[4:6], 16) / 255.0
    return (r, g, b, 1.0)


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_pbr_material(
    name: str,
    base_rgba: tuple[float, float, float, float],
    metallic: float = 0.35,
    roughness: float = 0.28,
    emission_rgba: tuple[float, float, float, float] | None = None,
    emission_strength: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    if not mat.node_tree:
        mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = base_rgba
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        if emission_rgba and emission_strength > 0.0:
            if "Emission Color" in bsdf.inputs:
                bsdf.inputs["Emission Color"].default_value = emission_rgba
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def build_procedural_asset(kind: str, primary_hex: str, accent_hex: str) -> None:
    primary = hex_to_rgba(primary_hex)
    accent = hex_to_rgba(accent_hex)
    body_mat = make_pbr_material("StudioBodyMat", primary, metallic=0.65, roughness=0.22)
    dark_mat = make_pbr_material("StudioDarkMat", (0.08, 0.09, 0.11, 1.0), metallic=0.2, roughness=0.65)
    glow_mat = make_pbr_material(
        "StudioGlowMat",
        accent,
        metallic=0.1,
        roughness=0.15,
        emission_rgba=accent,
        emission_strength=3.5,
    )

    if kind == "car":
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, 0.45))
        chassis = bpy.context.active_object
        chassis.scale = (1.85, 4.1, 0.55)
        chassis.data.materials.append(body_mat)

        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.2, 0.92))
        cabin = bpy.context.active_object
        cabin.scale = (1.45, 2.0, 0.48)
        cabin.data.materials.append(dark_mat)

        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 1.85, 0.92))
        spoiler = bpy.context.active_object
        spoiler.scale = (1.75, 0.32, 0.08)
        spoiler.data.materials.append(glow_mat)

        for wx in (-0.95, 0.95):
            for wy in (-1.35, 1.35):
                bpy.ops.mesh.primitive_cylinder_add(
                    vertices=18,
                    radius=0.38,
                    depth=0.28,
                    rotation=(0.0, math.pi / 2.0, 0.0),
                    location=(wx, wy, 0.38),
                )
                wheel = bpy.context.active_object
                wheel.data.materials.append(dark_mat)
    elif kind == "character":
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=12, radius=0.28, location=(0, 0, 1.52))
        bpy.context.active_object.data.materials.append(body_mat)
        bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.32, depth=0.82, location=(0, 0, 0.92))
        bpy.context.active_object.data.materials.append(body_mat)
        bpy.ops.mesh.primitive_cube_add(size=0.18, location=(0, -0.26, 1.54))
        visor = bpy.context.active_object
        visor.scale = (1.6, 0.4, 0.6)
        visor.data.materials.append(glow_mat)
        for lx in (-0.15, 0.15):
            bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.11, depth=0.55, location=(lx, 0, 0.28))
            bpy.context.active_object.data.materials.append(dark_mat)
    elif kind == "arch":
        for sx in (-4.5, 4.5):
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(sx, 0, 2.5))
            pillar = bpy.context.active_object
            pillar.scale = (0.7, 0.7, 5.0)
            pillar.data.materials.append(dark_mat)
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 5.0))
        beam = bpy.context.active_object
        beam.scale = (9.8, 0.85, 0.65)
        beam.data.materials.append(glow_mat)
    else:
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.5))
        box = bpy.context.active_object
        box.data.materials.append(body_mat)
        bpy.ops.mesh.primitive_cube_add(size=1.02, location=(0, 0, 0.5))
        trim = bpy.context.active_object
        trim.scale = (1.02, 0.2, 1.02)
        trim.data.materials.append(glow_mat)


def import_asset(input_path: Path) -> None:
    ext = input_path.suffix.lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(input_path))
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=str(input_path))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(input_path))
    else:
        raise ValueError(f"Unsupported 3D asset extension: {ext}")


def get_mesh_objects() -> list[bpy.types.Object]:
    return [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]


def normalize_meshes(target_height: float, max_tris: int, style: str, primary_hex: str, accent_hex: str) -> None:
    meshes = get_mesh_objects()
    if not meshes:
        raise RuntimeError("No mesh objects found in Blender scene.")

    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    min_v = Vector((float("inf"), float("inf"), float("inf")))
    max_v = Vector((float("-inf"), float("-inf"), float("-inf")))
    for obj in meshes:
        for corner in obj.bound_box:
            wc = obj.matrix_world @ Vector(corner)
            min_v.x = min(min_v.x, wc.x)
            min_v.y = min(min_v.y, wc.y)
            min_v.z = min(min_v.z, wc.z)
            max_v.x = max(max_v.x, wc.x)
            max_v.y = max(max_v.y, wc.y)
            max_v.z = max(max_v.z, wc.z)

    height = max(max_v.z - min_v.z, 1e-4)
    scale_factor = target_height / height
    center_x = (min_v.x + max_v.x) * 0.5
    center_y = (min_v.y + max_v.y) * 0.5
    bottom_z = min_v.z

    for obj in meshes:
        obj.location.x -= center_x
        obj.location.y -= center_y
        obj.location.z -= bottom_z
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=False)

    for obj in meshes:
        obj.scale = (scale_factor, scale_factor, scale_factor)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    fallback_mat = make_pbr_material(
        f"Studio_{style}",
        hex_to_rgba(primary_hex),
        metallic=0.55 if "metallic" in style else 0.25,
        roughness=0.25 if "metallic" in style else 0.45,
        emission_rgba=hex_to_rgba(accent_hex) if "neon" in style else None,
        emission_strength=0.4 if "neon" in style else 0.0,
    )
    total_tris = 0
    for obj in meshes:
        if len(obj.data.materials) == 0:
            obj.data.materials.append(fallback_mat)
        obj.data.calc_loop_triangles()
        total_tris += len(obj.data.loop_triangles)

    if total_tris > max_tris and total_tris > 0:
        ratio = max(0.12, min(0.95, max_tris / float(total_tris)))
        for obj in meshes:
            mod = obj.modifiers.new(name="StudioDecimate", type="DECIMATE")
            mod.ratio = ratio
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.modifier_apply(modifier=mod.name)


def export_glb(output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(output_path),
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        export_materials="EXPORT",
    )


def main() -> None:
    ensure_blender_numpy()
    args = parse_args()
    clear_scene()
    input_path = Path(args.input) if args.input else None
    if input_path and input_path.is_file():
        import_asset(input_path)
    else:
        build_procedural_asset(args.procedural_kind, args.primary_hex, args.accent_hex)

    normalize_meshes(
        target_height=args.target_height,
        max_tris=args.max_tris,
        style=args.style,
        primary_hex=args.primary_hex,
        accent_hex=args.accent_hex,
    )
    export_glb(Path(args.output))
    print(f"[normalize_asset] Exported clean GLB -> {os.path.abspath(args.output)}")


if __name__ == "__main__":
    main()
