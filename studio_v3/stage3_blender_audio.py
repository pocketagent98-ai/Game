"""Stage 3: Headless Blender 5.0 Sculpted 3D Asset Factory + PBR Texture Generator +
Lyria Original BGM + Gemini 3.8 Flash TTS (v1beta) + Crisp Tactile SFX.
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from studio_v3.router_v3 import StudioRouterV3

logger = logging.getLogger("studio_v3.stage3")

BLENDER_SCULPT_SCRIPT = r'''
import bpy
import bmesh
import math
import json
import sys
import traceback
from pathlib import Path
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
out_dir = Path(argv[0]) if argv else Path("stage3_outputs/models")
render_out = Path(argv[1]) if len(argv) > 1 else Path("stage3_outputs/car_render_preview.png")
out_dir.mkdir(parents=True, exist_ok=True)

CARS = [
    {"id": "car_01_vortex_gt", "name": "Vortex GT", "color": (0.88, 0.12, 0.16, 1.0), "accent": (0.12, 0.85, 1.0, 1.0), "spoiler_h": 0.32, "len": 4.55, "wid": 1.98},
    {"id": "car_02_cobalt_rs", "name": "Cobalt RS", "color": (0.04, 0.45, 0.92, 1.0), "accent": (1.0, 0.78, 0.10, 1.0), "spoiler_h": 0.28, "len": 4.45, "wid": 1.94},
    {"id": "car_03_solaris_v8", "name": "Solaris V8", "color": (0.98, 0.62, 0.04, 1.0), "accent": (0.10, 0.10, 0.12, 1.0), "spoiler_h": 0.36, "len": 4.65, "wid": 2.04},
    {"id": "car_04_emerald_apex", "name": "Emerald Apex", "color": (0.06, 0.76, 0.38, 1.0), "accent": (0.95, 0.98, 1.0, 1.0), "spoiler_h": 0.38, "len": 4.72, "wid": 2.06},
    {"id": "car_05_obsidian_x", "name": "Obsidian Hyper-X", "color": (0.12, 0.13, 0.18, 1.0), "accent": (1.0, 0.22, 0.08, 1.0), "spoiler_h": 0.42, "len": 4.82, "wid": 2.12},
    {"id": "car_06_traffic_sedan", "name": "Traffic Sedan", "color": (0.72, 0.75, 0.80, 1.0), "accent": (0.20, 0.22, 0.25, 1.0), "spoiler_h": 0.0, "len": 4.35, "wid": 1.86},
]

def make_mat(name, rgba, metallic=0.75, roughness=0.18, emission=None, em_strength=0.0):
    m = bpy.data.materials.new(name=name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        if "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = 0.8 if metallic > 0.5 else 0.0
        if emission and em_strength > 0:
            if "Emission Color" in bsdf.inputs:
                bsdf.inputs["Emission Color"].default_value = emission
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = em_strength
    return m

def add_lofted_mesh(name, stations, mat, bevel_w=0.07, subsurf_lvl=1):
    mesh = bpy.data.meshes.new(name + "_Mesh")
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()
    rings = []
    for y, wb, wt, zb, zt in stations:
        rings.append((
            bm.verts.new((-wb, y, zb)),
            bm.verts.new(( wb, y, zb)),
            bm.verts.new(( wt, y, zt)),
            bm.verts.new((-wt, y, zt)),
        ))
    bm.faces.new((rings[0][0], rings[0][3], rings[0][2], rings[0][1]))
    bm.faces.new((rings[-1][0], rings[-1][1], rings[-1][2], rings[-1][3]))
    for i in range(len(rings) - 1):
        r0, r1 = rings[i], rings[i + 1]
        for j in range(4):
            jn = (j + 1) % 4
            bm.faces.new((r0[j], r1[j], r1[jn], r0[jn]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()

    bev = obj.modifiers.new("Bevel", "BEVEL")
    bev.width = bevel_w
    bev.segments = 2
    if subsurf_lvl > 0:
        sub = obj.modifiers.new("Subsurf", "SUBSURF")
        sub.levels = subsurf_lvl
        sub.render_levels = subsurf_lvl
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    obj.data.materials.append(mat)
    return obj

def add_box(name, loc, scale, mat, parent, rot=(0.0, 0.0, 0.0)):
    mesh = bpy.data.meshes.new(name + "_Mesh")
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.to_mesh(mesh)
    bm.free()
    obj.location = loc
    obj.scale = scale
    obj.rotation_euler = rot
    obj.data.materials.append(mat)
    obj.parent = parent
    return obj

def add_cyl(name, loc, radius, depth, mat, parent, rot=(0.0, 0.0, 0.0), segs=24):
    mesh = bpy.data.meshes.new(name + "_Mesh")
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=radius, radius2=radius, depth=depth)
    bm.to_mesh(mesh)
    bm.free()
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    obj.location = loc
    obj.rotation_euler = rot
    obj.data.materials.append(mat)
    obj.parent = parent
    return obj

def build_car_scene(spec):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    body_mat = make_mat("BodyPaint", spec["color"], metallic=0.82, roughness=0.16)
    accent_mat = make_mat("Accent", spec["accent"], metallic=0.65, roughness=0.22)
    glass_mat = make_mat("Glass", (0.04, 0.07, 0.12, 1.0), metallic=0.15, roughness=0.06)
    trim_mat = make_mat("CarbonTrim", (0.08, 0.09, 0.11, 1.0), metallic=0.4, roughness=0.35)
    tire_mat = make_mat("Tire", (0.04, 0.04, 0.05, 1.0), metallic=0.05, roughness=0.85)
    rim_mat = make_mat("AlloyRim", (0.85, 0.88, 0.92, 1.0), metallic=0.95, roughness=0.15)
    hl_mat = make_mat("Headlight", (1.0, 0.98, 0.90, 1.0), emission=(1.0, 0.97, 0.88, 1.0), em_strength=5.0)
    tl_mat = make_mat("Taillight", (1.0, 0.08, 0.08, 1.0), emission=(1.0, 0.06, 0.06, 1.0), em_strength=5.5)

    root = bpy.data.objects.new("Root", None)
    bpy.context.collection.objects.link(root)

    hw = spec["wid"] * 0.5
    hl = spec["len"] * 0.5
    body_stations = [
        (-hl,        hw * 0.76, hw * 0.68, 0.24, 0.44),
        (-hl * 0.72, hw * 0.98, hw * 0.92, 0.22, 0.68),
        (-hl * 0.30, hw * 1.00, hw * 0.94, 0.22, 0.76),
        ( hl * 0.05, hw * 1.02, hw * 0.95, 0.22, 0.78),
        ( hl * 0.58, hw * 1.04, hw * 0.96, 0.24, 0.84),
        ( hl,        hw * 0.90, hw * 0.82, 0.28, 0.76),
    ]
    body = add_lofted_mesh("ChassisBody", body_stations, body_mat, bevel_w=0.08, subsurf_lvl=1)
    body.parent = root

    canopy_stations = [
        (-hl * 0.34, hw * 0.76, hw * 0.62, 0.72, 0.80),
        (-hl * 0.05, hw * 0.78, hw * 0.60, 0.74, 1.18),
        ( hl * 0.35, hw * 0.76, hw * 0.58, 0.76, 1.14),
        ( hl * 0.72, hw * 0.70, hw * 0.56, 0.76, 0.84),
    ]
    canopy = add_lofted_mesh("CabinCanopy", canopy_stations, glass_mat, bevel_w=0.04, subsurf_lvl=1)
    canopy.parent = body

    for sx in (-hw * 0.58, hw * 0.58):
        add_box("Headlight", (sx, -hl + 0.04, 0.44), (0.38, 0.14, 0.08), hl_mat, body)
    add_box("TaillightBar", (0.0, hl - 0.03, 0.62), (spec["wid"] * 0.80, 0.08, 0.09), tl_mat, body)
    add_box("FrontSplitter", (0.0, -hl - 0.03, 0.22), (spec["wid"] * 0.92, 0.26, 0.05), accent_mat, body)

    for ex in (-0.42, 0.42):
        add_cyl("Exhaust", (ex, hl + 0.02, 0.32), 0.07, 0.22, trim_mat, body, rot=(math.radians(90), 0, 0), segs=16)

    sh = spec["spoiler_h"]
    if sh > 0.01:
        add_box("SpoilerWing", (0.0, hl - 0.22, 0.78 + sh), (spec["wid"] * 0.96, 0.34, 0.05), trim_mat, body, rot=(math.radians(-8), 0, 0))
        for sx in (-hw * 0.45, hw * 0.45):
            add_box("SpoilerStrut", (sx, hl - 0.22, 0.78 + sh * 0.5), (0.05, 0.20, sh), accent_mat, body)

    wx = spec["wid"] * 0.49
    wy = spec["len"] * 0.31
    for wname, loc in [
        ("Wheel_FL", (-wx, -wy, 0.37)),
        ("Wheel_FR", ( wx, -wy, 0.37)),
        ("Wheel_RL", (-wx,  wy, 0.37)),
        ("Wheel_RR", ( wx,  wy, 0.37)),
    ]:
        pivot = bpy.data.objects.new(wname, None)
        pivot.location = loc
        bpy.context.collection.objects.link(pivot)
        pivot.parent = root
        add_cyl(wname + "_Tire", (0, 0, 0), 0.37, 0.28, tire_mat, pivot, rot=(0, math.radians(90), 0), segs=28)
        add_cyl(wname + "_Rim", (0, 0, 0), 0.25, 0.29, rim_mat, pivot, rot=(0, math.radians(90), 0), segs=20)
        add_box(wname + "_Caliper", (0, -0.10, 0.06), (0.14, 0.14, 0.18), accent_mat, pivot)

exported = []
for idx, spec in enumerate(CARS):
    build_car_scene(spec)
    out_glb = out_dir / f"{spec['id']}.glb"
    bpy.ops.export_scene.gltf(filepath=str(out_glb), export_format="GLB", export_apply=True)
    exported.append(str(out_glb))

    if idx == 0:
        try:
            scene = bpy.context.scene
            scene.render.engine = "CYCLES"
            scene.cycles.device = "CPU"
            scene.cycles.samples = 16
            scene.cycles.use_denoising = False
            scene.render.resolution_x = 960
            scene.render.resolution_y = 540
            scene.render.filepath = str(render_out)

            # Studio world + key/rim lighting + floor
            world = bpy.data.worlds.new("StudioWorld")
            scene.world = world
            world.use_nodes = True
            bg = world.node_tree.nodes.get("Background")
            if bg:
                bg.inputs["Color"].default_value = (0.08, 0.11, 0.18, 1.0)
                bg.inputs["Strength"].default_value = 1.2

            floor_mat = make_mat("StudioFloor", (0.12, 0.14, 0.18, 1.0), metallic=0.2, roughness=0.35)
            add_box("StudioFloor", (0, 0, -0.05), (18, 18, 0.1), floor_mat, None)

            for lname, lloc, energy, color in [
                ("KeyLight", (5.0, -6.0, 6.0), 1200.0, (1.0, 0.96, 0.90)),
                ("RimLight", (-5.5, 4.5, 4.5), 900.0, (0.35, 0.80, 1.0)),
            ]:
                ld = bpy.data.lights.new(lname, type="AREA")
                ld.energy = energy
                ld.size = 4.0
                ld.color = color
                lo = bpy.data.objects.new(lname, ld)
                lo.location = lloc
                lo.rotation_euler = (Vector((0, 0, 0.6)) - Vector(lloc)).to_track_quat('-Z', 'Y').to_euler()
                bpy.context.collection.objects.link(lo)

            cam_data = bpy.data.cameras.new("Cam")
            cam = bpy.data.objects.new("Cam", cam_data)
            bpy.context.collection.objects.link(cam)
            cam.location = (4.4, -5.4, 2.2)
            cam.rotation_euler = (Vector((0.0, 0.0, 0.65)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
            scene.camera = cam
            bpy.ops.render.render(write_still=True)
        except Exception:
            traceback.print_exc()

print("BLENDER_SCULPT_EXPORTED:" + json.dumps(exported))
'''


def _ensure_blender() -> str:
    found = shutil.which("blender")
    if found:
        return found
    logger.info("[Stage 3] Installing headless Blender via apt-get...")
    subprocess.run(["sudo", "apt-get", "update", "-y"], check=False, stdout=subprocess.DEVNULL)
    subprocess.run(
        ["sudo", "apt-get", "install", "-y", "--no-install-recommends", "blender"],
        check=False,
    )
    return shutil.which("blender") or "blender"


def _clone_3d_skill_repos(tmp_dir: Path) -> dict[str, bool]:
    tmp_dir.mkdir(parents=True, exist_ok=True)
    repos = {
        "blender_game_skills": "https://github.com/majidmanzarpour/blender-game-skills.git",
        "ai_3d_animator_skill": "https://github.com/matinsizen/ai-3d-animator-skill.git",
        "blender_cli": "https://github.com/renezander030/blender-cli.git",
    }
    status: dict[str, bool] = {}
    for key, url in repos.items():
        dest = tmp_dir / key
        try:
            proc = subprocess.run(["git", "clone", "--depth", "1", url, str(dest)], capture_output=True, text=True, timeout=60)
            status[key] = proc.returncode == 0 and dest.is_dir()
        except Exception:
            status[key] = False
    logger.info("[Stage 3] 3D Factory Skills status: %s", status)
    return status


def _generate_pbr_textures_and_icon(tex_dir: Path) -> list[str]:
    tex_dir.mkdir(parents=True, exist_ok=True)
    created: list[str] = []

    rng = np.random.default_rng(42)
    base = rng.normal(42, 7, (1024, 1024, 3)).clip(22, 68).astype(np.uint8)
    for cx in (220, 512, 804):
        base[:, max(0, cx - 55):min(1024, cx + 55), :] = (base[:, max(0, cx - 55):min(1024, cx + 55), :] * 0.84).astype(np.uint8)
    img_road = Image.fromarray(base, mode="RGB")
    draw = ImageDraw.Draw(img_road)
    draw.rectangle([28, 0, 48, 1024], fill=(235, 240, 248))
    draw.rectangle([976, 0, 996, 1024], fill=(235, 240, 248))
    for lx in (348, 676):
        for y in range(40, 1024, 170):
            draw.rectangle([lx - 9, y, lx + 9, min(1024, y + 95)], fill=(255, 204, 34))
    road_path = tex_dir / "highway_asphalt_1024.png"
    img_road.save(road_path)
    created.append(road_path.name)

    bldg = Image.new("RGB", (512, 1024), (20, 26, 42))
    bdraw = ImageDraw.Draw(bldg)
    for row in range(20, 1000, 44):
        for col in range(18, 494, 40):
            r_val = rng.random()
            if r_val < 0.55:
                win_col = (255, 224, 145) if rng.random() < 0.65 else (95, 215, 255)
            elif r_val < 0.78:
                win_col = (45, 58, 86)
            else:
                win_col = (26, 34, 52)
            bdraw.rectangle([col, row, col + 26, row + 28], fill=win_col)
    bldg_path = tex_dir / "city_building_facade.png"
    bldg.save(bldg_path)
    created.append(bldg_path.name)

    icon = Image.new("RGB", (512, 512), (12, 18, 34))
    idraw = ImageDraw.Draw(icon)
    for y in range(512):
        r = int(12 + (y / 512) * 32)
        g = int(18 + (y / 512) * 24)
        b = int(38 + (y / 512) * 62)
        idraw.line([(0, y), (512, y)], fill=(r, g, b))
    idraw.polygon([(60, 440), (220, 72), (310, 72), (150, 440)], fill=(235, 42, 48))
    idraw.polygon([(205, 440), (365, 72), (430, 72), (270, 440)], fill=(0, 210, 255))
    idraw.ellipse([146, 146, 366, 366], outline=(255, 215, 64), width=14)
    icon_path = tex_dir / "app_icon_512.png"
    icon.save(icon_path)
    created.append(icon_path.name)
    return created


def _write_wav(path: Path, samples: np.ndarray, sr: int = 22050) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _generate_crisp_tactile_sfx(sfx_dir: Path) -> list[str]:
    sr = 22050
    rng = np.random.default_rng(77)
    created: list[str] = []

    t = np.linspace(0, 0.72, int(sr * 0.72), endpoint=False)
    thump = 0.75 * np.sin(2 * math.pi * (115 * np.exp(-t * 14) + 32) * t) * np.exp(-t * 7.5)
    crunch = rng.normal(0, 0.55, len(t)) * np.exp(-t * 5.2) * (0.6 + 0.4 * np.sin(2 * math.pi * 65 * t))
    metallic = 0.28 * np.sin(2 * math.pi * (820 + 340 * np.sin(2 * math.pi * 24 * t)) * t) * np.exp(-t * 9.0)
    _write_wav(sfx_dir / "sfx_car_crash.wav", thump + crunch + metallic, sr)
    created.append("sfx_car_crash.wav")

    t = np.linspace(0, 2.0, int(sr * 2.0), endpoint=False)
    eng = (
        0.42 * np.sin(2 * math.pi * 78.0 * t)
        + 0.30 * np.sin(2 * math.pi * 156.0 * t)
        + 0.18 * np.sin(2 * math.pi * 234.0 * t)
        + 0.10 * np.sin(2 * math.pi * 312.0 * t)
    ) * (0.88 + 0.12 * np.sin(2 * math.pi * 14.0 * t))
    _write_wav(sfx_dir / "sfx_engine_loop.wav", eng, sr)
    created.append("sfx_engine_loop.wav")

    t = np.linspace(0, 0.65, int(sr * 0.65), endpoint=False)
    env = np.sin(math.pi * t / 0.65)
    whoosh = (rng.normal(0, 0.45, len(t)) + 0.35 * np.sin(2 * math.pi * (240 + 620 * t) * t)) * env
    _write_wav(sfx_dir / "sfx_turbo_whoosh.wav", whoosh, sr)
    created.append("sfx_turbo_whoosh.wav")

    t = np.linspace(0, 0.48, int(sr * 0.48), endpoint=False)
    screech = (0.42 * np.sin(2 * math.pi * (1480 + 190 * np.sin(22 * t)) * t) + rng.normal(0, 0.16, len(t))) * np.exp(-t * 3.2)
    _write_wav(sfx_dir / "sfx_tire_screech.wav", screech, sr)
    created.append("sfx_tire_screech.wav")

    t = np.linspace(0, 0.36, int(sr * 0.36), endpoint=False)
    doppler = np.sin(2 * math.pi * (520 - 290 * (t / 0.36)) * t) * np.sin(math.pi * t / 0.36) * 0.7
    _write_wav(sfx_dir / "sfx_near_miss_whoosh.wav", doppler, sr)
    created.append("sfx_near_miss_whoosh.wav")

    t = np.linspace(0, 0.30, int(sr * 0.30), endpoint=False)
    thud = np.sin(2 * math.pi * (110 * np.exp(-t * 16) + 36) * t) * np.exp(-t * 11)
    _write_wav(sfx_dir / "sfx_suspension_thud.wav", thud, sr)
    created.append("sfx_suspension_thud.wav")

    t = np.linspace(0, 0.22, int(sr * 0.22), endpoint=False)
    freq = np.where(t < 0.08, 1046.5, 1396.9)
    _write_wav(sfx_dir / "sfx_coin_pickup.wav", np.sin(2 * math.pi * freq * t) * np.exp(-t * 9.5), sr)
    created.append("sfx_coin_pickup.wav")

    t = np.linspace(0, 0.07, int(sr * 0.07), endpoint=False)
    _write_wav(sfx_dir / "sfx_ui_click.wav", np.sin(2 * math.pi * (1100 + 380 * np.exp(-t * 45)) * t) * np.exp(-t * 42), sr)
    created.append("sfx_ui_click.wav")

    t = np.linspace(0, 0.18, int(sr * 0.18), endpoint=False)
    _write_wav(sfx_dir / "sfx_countdown_beep.wav", 0.7 * np.sin(2 * math.pi * 880.0 * t) * np.exp(-t * 12), sr)
    created.append("sfx_countdown_beep.wav")
    return created


def run_stage3(out_dir: str | Path = "stage3_outputs", hf_repo: str = "") -> dict[str, Any]:
    out = Path(out_dir)
    models_dir = out / "models"
    tex_dir = out / "textures"
    bgm_dir = out / "audio" / "bgm"
    voice_dir = out / "audio" / "voice"
    sfx_dir = out / "audio" / "sfx"
    for d in (models_dir, tex_dir, bgm_dir, voice_dir, sfx_dir):
        d.mkdir(parents=True, exist_ok=True)

    router = StudioRouterV3()
    skills_tmp = Path("/tmp/stage3_3d_skills")
    skills_status = _clone_3d_skill_repos(skills_tmp)

    game_slug = "velocity_apex_world_circuit"
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    target_repo = hf_repo.strip() or os.environ.get("HF_DATASET_REPO", "").strip()
    if hf_token:
        try:
            from huggingface_hub import HfApi, hf_hub_download

            api = HfApi(token=hf_token)
            user = api.whoami().get("name", "user")
            target_repo = target_repo or f"{user}/apex-drift-studio-vault"
            ptr_local = hf_hub_download(repo_id=target_repo, filename="v3/latest_project.json", repo_type="dataset", token=hf_token)
            ptr = json.loads(Path(ptr_local).read_text(encoding="utf-8"))
            game_slug = str(ptr.get("game_slug", game_slug))
            logger.info("[Stage 3] Loaded active game_slug from HF Vault: %s", game_slug)
        except Exception as exc:
            logger.warning("[Stage 3] Using default game_slug (%s): %s", game_slug, exc)

    blender_bin = _ensure_blender()
    script_file = Path("/tmp/stage3_sculpt_cars.py")
    script_file.write_text(BLENDER_SCULPT_SCRIPT, encoding="utf-8")
    render_preview = out / "car_render_preview.png"
    proc = subprocess.run(
        [blender_bin, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_file), "--", str(models_dir), str(render_preview)],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if proc.returncode != 0:
        logger.warning("[Stage 3] Blender rc=%d stderr=%s stdout=%s", proc.returncode, proc.stderr[-600:], proc.stdout[-400:])
    glb_files = sorted(models_dir.glob("*.glb"))
    logger.info("[Stage 3] Blender exported %d sculpted .glb models | render_preview=%s", len(glb_files), render_preview.is_file())

    vision_qa: dict[str, Any] = {"status": "SKIPPED"}
    if render_preview.is_file():
        try:
            v_txt, v_model = router.generate(
                "vision_qa",
                "Inspect this 3D sports car studio render. Rate its silhouette, proportions, wheels, and overall visual quality from 1-10 in 2 crisp sentences.",
                image_paths=[render_preview],
                max_tokens=256,
            )
            vision_qa = {"status": "PASS", "model": v_model, "feedback": v_txt[:300]}
        except Exception as exc:
            vision_qa = {"status": "WARN", "error": str(exc)[:200]}

    textures_created = _generate_pbr_textures_and_icon(tex_dir)

    bgm_results: dict[str, Any] = {}
    for fname, bprompt in [
        ("bgm_menu_showroom.wav", "Sleek sunlit synthwave supercar showroom loop, 115 BPM, warm bass, instrumental only"),
        ("bgm_highway_race.wav", "High-energy arcade highway racing electro-rock loop, 134 BPM, driving beat, instrumental only"),
        ("bgm_night_drift.wav", "Neon cyber city night overdrive drift synth loop, 138 BPM, punchy drums, instrumental only"),
    ]:
        bgm_results[fname] = router.generate_music_lyria(bprompt, bgm_dir / fname, duration_s=10)

    tts_results: dict[str, Any] = {}
    for fname, line in [
        ("voice_321_go.wav", "Three! Two! One! GO!"),
        ("voice_near_miss.wav", "Near miss!"),
        ("voice_new_record.wav", "New record!"),
        ("voice_finish.wav", "Finish!"),
    ]:
        tts_results[fname] = router.generate_tts_v1beta(line, voice_dir / fname)

    sfx_created = _generate_crisp_tactile_sfx(sfx_dir)

    hf_sync: dict[str, Any] = {"status": "SKIPPED"}
    if hf_token and target_repo:
        try:
            from huggingface_hub import HfApi

            api = HfApi(token=hf_token)
            api.create_repo(repo_id=target_repo, repo_type="dataset", private=True, exist_ok=True)
            api.upload_folder(
                folder_path=str(out),
                path_in_repo=f"v3/games/{game_slug}/original_assets",
                repo_id=target_repo,
                repo_type="dataset",
            )
            hf_sync = {"status": "PASS", "repo": target_repo, "path": f"v3/games/{game_slug}/original_assets"}
        except Exception as exc:
            hf_sync = {"status": "FAIL", "error": str(exc)}

    shutil.rmtree(skills_tmp, ignore_errors=True)
    if script_file.exists():
        script_file.unlink(missing_ok=True)
    disk_free = round(shutil.disk_usage("/").free / (1024 ** 3), 2)

    summary = {
        "stage": "stage3_blender_audio",
        "status": "PASS" if len(glb_files) >= 5 and len(sfx_created) == 9 else "FAIL",
        "game_slug": game_slug,
        "skills_cloned": skills_status,
        "sculpted_glb_count": len(glb_files),
        "sculpted_glbs": [p.name for p in glb_files],
        "render_preview_created": render_preview.is_file(),
        "vision_qa": vision_qa,
        "textures_created": textures_created,
        "bgm_results": bgm_results,
        "tts_results": tts_results,
        "sfx_created": sfx_created,
        "hf_vault_sync": hf_sync,
        "disk_free_after_gb": disk_free,
    }
    (out / "stage3_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== STAGE 3 VERIFICATION SUMMARY ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary
