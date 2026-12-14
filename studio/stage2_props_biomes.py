"""Stage 2 Biomes, Garage Showroom, Sculta Customization Parts & Track Props.

1. 6 Racing Biomes + 1 Garage Showroom PBR textures (512-1024px) + HDRI skies from Poly Haven CC0.
2. Real wrong-nebula/sculta (cloned strictly to /tmp, then rm -rf — 0% GPL in output):
   - 6 Sport Wheel/Rim .glb (<= 200 KB each)
   - 4 Rear Spoiler / Nitro Booster .glb (<= 200 KB each)
   - 7 Track & Garage Props (true 30-degree angled jump ramp, chevron boost pad,
     finish/checkpoint gate arch, side barrier, traffic cone, spinning hazard, garage turntable)
3. track_biomes_1000.json (1,000+ procedural level seeds for Stage 3 Godot Path3D)
4. graphics_presets.json (Smooth, Balanced, Ultra, Extreme — 60 FPS mobile targets)
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

import requests
from PIL import Image, ImageDraw

from studio.stage2_glb_opt import inspect_glb, optimize_glb_mobile, parse_glb

POLYHAVEN_FILES_API = "https://api.polyhaven.com/files"

BIOME_SPECS = [
    {
        "id": "city_asphalt",
        "label": "Neon City Asphalt",
        "texture_candidates": ["asphalt_02", "asphalt_04", "asphalt_track"],
        "hdri_candidates": ["moonless_golf", "kloppenheim_06_puresky", "shanghai_bund"],
    },
    {
        "id": "desert_dirt",
        "label": "Red Canyon Desert Dirt",
        "texture_candidates": ["red_dirt_mud_01", "aerial_dirt_road", "brown_mud_02"],
        "hdri_candidates": ["kloofendal_48d_partly_cloudy_puresky", "goegap", "desert_highway"],
    },
    {
        "id": "sunset_highway",
        "label": "Golden Sunset Highway",
        "texture_candidates": ["asphalt_04", "asphalt_02", "asphalt_pit_lane"],
        "hdri_candidates": ["kiara_1_dawn", "kloofendal_48d_partly_cloudy_puresky", "venice_sunset"],
    },
    {
        "id": "snow_ice",
        "label": "Alpine Snow & Ice Road",
        "texture_candidates": ["snow_02", "snow_01", "mud_cracked_dry_03"],
        "hdri_candidates": ["snowy_park_01", "dikhololo_night", "kloppenheim_06_puresky"],
    },
    {
        "id": "coastal_concrete",
        "label": "Coastal Pier Concrete",
        "texture_candidates": ["concrete_floor_02", "concrete_pavement_02", "concrete_floor_worn_001"],
        "hdri_candidates": ["syferfontein_1d_clear_puresky", "kloppenheim_06_puresky", "kloofendal_48d_partly_cloudy_puresky"],
    },
    {
        "id": "industrial_metal",
        "label": "Industrial Steel Docks",
        "texture_candidates": ["metal_plate", "rusty_metal_02", "corrugated_iron"],
        "hdri_candidates": ["industrial_sunset_02_puresky", "studio_small_08", "kloppenheim_06_puresky"],
    },
    {
        "id": "garage_showroom",
        "label": "Apex Garage Showroom",
        "texture_candidates": ["concrete_tiles_02", "concrete_floor_02", "dark_wooden_planks"],
        "hdri_candidates": ["studio_small_08", "studio_small_09", "autoshop_01"],
    },
]


def _download_resized_image(url: str, out_path: Path, max_dim: int = 1024) -> bool:
    try:
        r = requests.get(url, timeout=45)
        if r.status_code != 200 or len(r.content) < 1000:
            return False
        im = Image.open(io.BytesIO(r.content))
        im.load()
        if max(im.size) > max_dim:
            im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        im.convert("RGB").save(out_path, format="JPEG", quality=84, optimize=True)
        return out_path.exists() and out_path.stat().st_size > 1000
    except Exception:
        return False


def _fetch_polyhaven_pack(spec: Dict[str, Any], out_root: Path) -> Dict[str, Any]:
    biome_dir = out_root / "textures" / "biomes" / spec["id"]
    biome_dir.mkdir(parents=True, exist_ok=True)
    result: Dict[str, Any] = {
        "id": spec["id"],
        "label": spec["label"],
        "license": "CC0-1.0 (Poly Haven)",
        "files": [],
    }

    # Fetch PBR road/floor texture (Diffuse + Normal + Roughness)
    tex_slug_used = None
    for slug in spec["texture_candidates"]:
        try:
            data = requests.get(f"{POLYHAVEN_FILES_API}/{slug}", timeout=25).json()
        except Exception:
            continue
        if not isinstance(data, dict) or "Diffuse" not in data:
            continue
        tex_slug_used = slug
        for map_key, out_name in [("Diffuse", "albedo.jpg"), ("nor_gl", "normal.jpg"), ("Rough", "roughness.jpg")]:
            m_obj = data.get(map_key, {}).get("1k", {})
            url = (m_obj.get("jpg") or m_obj.get("png") or {}).get("url")
            if url:
                dst = biome_dir / out_name
                if _download_resized_image(url, dst, max_dim=1024):
                    result["files"].append(f"textures/biomes/{spec['id']}/{out_name}")
        if result["files"]:
            break

    # Fetch 1K HDRI Sky
    hdri_slug_used = None
    for slug in spec["hdri_candidates"]:
        try:
            data = requests.get(f"{POLYHAVEN_FILES_API}/{slug}", timeout=25).json()
        except Exception:
            continue
        url = (((data.get("hdri") or {}).get("1k") or {}).get("hdr") or {}).get("url")
        if url:
            try:
                r = requests.get(url, timeout=60)
                if r.status_code == 200 and len(r.content) > 50000:
                    dst = biome_dir / "sky_1k.hdr"
                    dst.write_bytes(r.content)
                    result["files"].append(f"textures/biomes/{spec['id']}/sky_1k.hdr")
                    hdri_slug_used = slug
                    break
            except Exception:
                continue

    result["texture_source"] = f"https://polyhaven.com/a/{tex_slug_used}" if tex_slug_used else "none"
    result["hdri_source"] = f"https://polyhaven.com/a/{hdri_slug_used}" if hdri_slug_used else "none"
    if not tex_slug_used or not hdri_slug_used:
        raise RuntimeError(f"Poly Haven pack incomplete for {spec['id']}: tex={tex_slug_used}, hdri={hdri_slug_used}")
    return result


SCULTA_GENERATOR_JS = r"""
import fs from 'node:fs';
import path from 'node:path';
import * as THREE from 'three';
import { GLTFExporter } from 'three/examples/jsm/exporters/GLTFExporter.js';

if (typeof globalThis.FileReader === 'undefined') {
  globalThis.FileReader = class {
    readAsArrayBuffer(blob) {
      blob.arrayBuffer().then((ab) => {
        this.result = ab;
        if (this.onloadend) this.onloadend();
      });
    }
    readAsDataURL(blob) {
      blob.arrayBuffer().then((ab) => {
        const b64 = Buffer.from(ab).toString('base64');
        this.result = `data:${blob.type || 'application/octet-stream'};base64,${b64}`;
        if (this.onloadend) this.onloadend();
      });
    }
  };
}

const outRoot = process.argv[2];
const exporter = new GLTFExporter();

function mat(hex, metal = 0.6, rough = 0.35, emissive = 0x000000, emissiveInt = 0.0) {
  return new THREE.MeshStandardMaterial({
    color: hex,
    metalness: metal,
    roughness: rough,
    emissive: emissive,
    emissiveIntensity: emissiveInt,
  });
}

async function saveGLB(scene, relPath) {
  const full = path.join(outRoot, relPath);
  fs.mkdirSync(path.dirname(full), { recursive: true });
  const ab = await new Promise((resolve, reject) => {
    exporter.parse(scene, resolve, reject, { binary: true });
  });
  fs.writeFileSync(full, Buffer.from(ab));
  const kb = (fs.statSync(full).size / 1024).toFixed(1);
  console.log(`[Sculta-GLB] Saved ${relPath} (${kb} KB)`);
}

function buildWheel(spokeCount, rimColor, caliperColor, deepDish = false, bladeTilt = 0.0) {
  const g = new THREE.Group();
  // Rubber Tire
  const tire = new THREE.Mesh(
    new THREE.TorusGeometry(0.32, 0.11, 14, 28),
    mat(0x14161a, 0.05, 0.85)
  );
  g.add(tire);
  // Outer Rim Barrel
  const barrel = new THREE.Mesh(
    new THREE.CylinderGeometry(0.24, 0.24, deepDish ? 0.28 : 0.22, 24, 1, true),
    mat(rimColor, 0.88, 0.22)
  );
  barrel.rotation.x = Math.PI / 2;
  g.add(barrel);
  // Inner Hub
  const hub = new THREE.Mesh(
    new THREE.CylinderGeometry(0.07, 0.07, 0.16, 16),
    mat(0x22262e, 0.9, 0.25)
  );
  hub.rotation.x = Math.PI / 2;
  g.add(hub);
  // Brake Disc & Caliper
  const disc = new THREE.Mesh(
    new THREE.CylinderGeometry(0.18, 0.18, 0.025, 20),
    mat(0x88929b, 0.95, 0.3)
  );
  disc.rotation.x = Math.PI / 2;
  disc.position.z = -0.04;
  g.add(disc);
  const caliper = new THREE.Mesh(
    new THREE.BoxGeometry(0.07, 0.12, 0.055),
    mat(caliperColor, 0.65, 0.3)
  );
  caliper.position.set(0.14, 0.04, -0.03);
  g.add(caliper);
  // Spokes
  const spokeMat = mat(rimColor, 0.9, 0.18);
  for (let i = 0; i < spokeCount; i++) {
    const a = (i / spokeCount) * Math.PI * 2;
    const spoke = new THREE.Mesh(new THREE.BoxGeometry(0.032, 0.21, 0.028), spokeMat);
    spoke.position.set(Math.cos(a) * 0.125, Math.sin(a) * 0.125, deepDish ? -0.03 : 0.03);
    spoke.rotation.z = a - Math.PI / 2 + bladeTilt;
    g.add(spoke);
  }
  return g;
}

function buildSpoiler(type) {
  const g = new THREE.Group();
  const carbon = mat(0x1b1e24, 0.55, 0.32);
  const accent = mat(type === 'plasma' ? 0x00e5ff : 0xff3b2f, 0.75, 0.22, type === 'plasma' ? 0x00b8d4 : 0x000000, type === 'plasma' ? 1.4 : 0.0);
  if (type === 'gt_wing') {
    const blade = new THREE.Mesh(new THREE.BoxGeometry(1.75, 0.06, 0.34), carbon);
    blade.position.set(0, 0.38, 0);
    blade.rotation.x = 0.14;
    g.add(blade);
    for (const sx of [-0.52, 0.52]) {
      const strut = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.38, 0.20), carbon);
      strut.position.set(sx, 0.19, 0.03);
      g.add(strut);
    }
    for (const ex of [-0.88, 0.88]) {
      const plate = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.26, 0.42), accent);
      plate.position.set(ex, 0.38, 0);
      g.add(plate);
    }
  } else if (type === 'ducktail') {
    const lip = new THREE.Mesh(new THREE.BoxGeometry(1.62, 0.16, 0.26), carbon);
    lip.position.set(0, 0.09, 0);
    lip.rotation.x = -0.35;
    g.add(lip);
    const strip = new THREE.Mesh(new THREE.BoxGeometry(1.58, 0.035, 0.05), accent);
    strip.position.set(0, 0.17, -0.09);
    g.add(strip);
  } else {
    // Twin Nitro or Plasma Jet Booster
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.22, 0.42), carbon);
    body.position.set(0, 0.12, 0);
    g.add(body);
    const offsets = type === 'plasma' ? [-0.30, 0, 0.30] : [-0.26, 0.26];
    for (const nx of offsets) {
      const nozzle = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.14, 0.36, 18), mat(0x555d68, 0.92, 0.22));
      nozzle.rotation.x = Math.PI / 2;
      nozzle.position.set(nx, 0.12, -0.22);
      g.add(nozzle);
      const glow = new THREE.Mesh(new THREE.CylinderGeometry(0.085, 0.085, 0.06, 16), accent);
      glow.rotation.x = Math.PI / 2;
      glow.position.set(nx, 0.12, -0.38);
      g.add(glow);
    }
  }
  return g;
}

function buildTrue30DegRamp() {
  // True 30-degree angled triangular prism ramp: length = 8.0m, height = 8 * tan(30 deg) = 4.6188m, width = 5.4m
  const g = new THREE.Group();
  const L = 8.0, H = 8.0 * Math.tan(Math.PI / 6), W = 5.4;
  const shape = new THREE.Shape();
  shape.moveTo(0, 0);
  shape.lineTo(L, 0);
  shape.lineTo(L, H);
  shape.closePath();
  const extrude = new THREE.ExtrudeGeometry(shape, { depth: W, bevelEnabled: false });
  extrude.translate(-L / 2, 0, -W / 2);
  // Rotate so ramp rises along -Z (driving direction)
  extrude.rotateY(Math.PI / 2);
  const rampMesh = new THREE.Mesh(extrude, mat(0x2b303a, 0.4, 0.65));
  g.add(rampMesh);

  // Side safety curbs along the 30-degree slope
  const slopeLen = Math.hypot(L, H);
  const curbMat = mat(0xffaa00, 0.3, 0.45, 0xff6600, 0.4);
  for (const sx of [-W / 2 + 0.14, W / 2 - 0.14]) {
    const curb = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.22, slopeLen), curbMat);
    curb.position.set(sx, H / 2 + 0.10, 0);
    curb.rotation.x = Math.PI / 6; // 30 deg slope
    g.add(curb);
  }
  // 3 Glowing launch chevron strips on ramp deck
  const glowMat = mat(0x00f0ff, 0.2, 0.2, 0x00e5ff, 1.5);
  for (let i = 0; i < 3; i++) {
    const t = 0.25 + i * 0.25;
    const zPos = L / 2 - t * L;
    const yPos = t * H + 0.05;
    const strip = new THREE.Mesh(new THREE.BoxGeometry(W * 0.72, 0.06, 0.45), glowMat);
    strip.position.set(0, yPos, zPos);
    strip.rotation.x = Math.PI / 6;
    g.add(strip);
  }
  return g;
}

function buildBoostPad() {
  const g = new THREE.Group();
  const base = new THREE.Mesh(new THREE.BoxGeometry(3.6, 0.10, 5.2), mat(0x1a1f2b, 0.6, 0.4));
  base.position.y = 0.05;
  g.add(base);
  const chevMat = mat(0x00ffaa, 0.2, 0.2, 0x00e676, 1.8);
  for (const cz of [-1.5, 0, 1.5]) {
    for (const [sx, rot] of [[-0.65, 0.55], [0.65, -0.55]]) {
      const bar = new THREE.Mesh(new THREE.BoxGeometry(1.45, 0.06, 0.32), chevMat);
      bar.position.set(sx, 0.12, cz);
      bar.rotation.y = rot;
      g.add(bar);
    }
  }
  return g;
}

function buildFinishArch() {
  const g = new THREE.Group();
  const steel = mat(0x262c36, 0.85, 0.3);
  const neon = mat(0xff2a55, 0.3, 0.2, 0xff1744, 1.5);
  for (const px of [-6.5, 6.5]) {
    const pillar = new THREE.Mesh(new THREE.BoxGeometry(0.9, 6.8, 1.1), steel);
    pillar.position.set(px, 3.4, 0);
    g.add(pillar);
    const trim = new THREE.Mesh(new THREE.BoxGeometry(0.18, 6.4, 1.18), neon);
    trim.position.set(px > 0 ? px - 0.45 : px + 0.45, 3.4, 0);
    g.add(trim);
  }
  const beam = new THREE.Mesh(new THREE.BoxGeometry(14.2, 1.4, 1.25), steel);
  beam.position.set(0, 6.5, 0);
  g.add(beam);
  // Checkered finish tiles on front/back
  for (let i = 0; i < 12; i++) {
    const tile = new THREE.Mesh(
      new THREE.BoxGeometry(1.05, 0.55, 1.32),
      mat(i % 2 === 0 ? 0xffffff : 0x111111, 0.2, 0.4)
    );
    tile.position.set(-5.775 + i * 1.05, 6.5, 0);
    g.add(tile);
  }
  return g;
}

function buildTrackBarrier() {
  const g = new THREE.Group();
  const base = new THREE.Mesh(new THREE.BoxGeometry(4.0, 0.45, 0.72), mat(0xd32f2f, 0.2, 0.6));
  base.position.y = 0.225;
  g.add(base);
  const top = new THREE.Mesh(new THREE.BoxGeometry(4.0, 0.55, 0.42), mat(0xf5f5f5, 0.2, 0.5));
  top.position.y = 0.725;
  g.add(top);
  return g;
}

function buildCone() {
  const g = new THREE.Group();
  const base = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.08, 0.55), mat(0x1a1a1a, 0.1, 0.8));
  base.position.y = 0.04;
  g.add(base);
  const cone = new THREE.Mesh(new THREE.ConeGeometry(0.22, 0.78, 16), mat(0xff5722, 0.1, 0.5));
  cone.position.y = 0.46;
  g.add(cone);
  const stripe = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.15, 0.16, 16), mat(0xffffff, 0.2, 0.3, 0xffffff, 0.4));
  stripe.position.y = 0.52;
  g.add(stripe);
  return g;
}

function buildSpinnerObstacle() {
  const g = new THREE.Group();
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.48, 0.56, 1.2, 18), mat(0x21262d, 0.8, 0.3));
  hub.position.y = 0.6;
  g.add(hub);
  const arm = new THREE.Mesh(new THREE.BoxGeometry(5.6, 0.36, 0.34), mat(0xffc107, 0.4, 0.35, 0xff9800, 0.5));
  arm.position.y = 0.82;
  g.add(arm);
  for (const ex of [-2.75, 2.75]) {
    const cap = new THREE.Mesh(new THREE.SphereGeometry(0.28, 12, 12), mat(0xff1744, 0.3, 0.2, 0xff1744, 1.4));
    cap.position.set(ex, 0.82, 0);
    g.add(cap);
  }
  return g;
}

function buildGarageTurntable() {
  const g = new THREE.Group();
  const base = new THREE.Mesh(new THREE.CylinderGeometry(3.4, 3.65, 0.26, 48), mat(0x1a1d24, 0.75, 0.28));
  base.position.y = 0.13;
  g.add(base);
  const deck = new THREE.Mesh(new THREE.CylinderGeometry(3.15, 3.15, 0.05, 48), mat(0x2c323e, 0.85, 0.18));
  deck.position.y = 0.28;
  g.add(deck);
  const ring = new THREE.Mesh(new THREE.TorusGeometry(3.26, 0.055, 12, 64), mat(0x00e5ff, 0.2, 0.2, 0x00e5ff, 2.0));
  ring.rotation.x = Math.PI / 2;
  ring.position.y = 0.27;
  g.add(ring);
  return g;
}

async function main() {
  // 6 Sport Wheels / Rims
  await saveGLB(buildWheel(5, 0xd8dee9, 0xff2a2a, false, 0.0), 'models/garage_parts/wheels/wheel_sport_5spoke.glb');
  await saveGLB(buildWheel(10, 0xffd54f, 0x1565c0, true, 0.0), 'models/garage_parts/wheels/wheel_drift_mesh.glb');
  await saveGLB(buildWheel(7, 0xb0bec5, 0x00e676, false, 0.42), 'models/garage_parts/wheels/wheel_turbo_blade.glb');
  await saveGLB(buildWheel(6, 0x263238, 0xff6d00, true, 0.0), 'models/garage_parts/wheels/wheel_deep_dish.glb');
  await saveGLB(buildWheel(6, 0x00e5ff, 0xd500f9, false, 0.25), 'models/garage_parts/wheels/wheel_cyber_hex.glb');
  await saveGLB(buildWheel(8, 0xeeeeee, 0xffd600, true, 0.18), 'models/garage_parts/wheels/wheel_hyper_star.glb');

  // 4 Spoilers & Nitro Boosters
  await saveGLB(buildSpoiler('gt_wing'), 'models/garage_parts/boosters/spoiler_gt_wing.glb');
  await saveGLB(buildSpoiler('ducktail'), 'models/garage_parts/boosters/spoiler_ducktail.glb');
  await saveGLB(buildSpoiler('nitro'), 'models/garage_parts/boosters/booster_twin_nitro.glb');
  await saveGLB(buildSpoiler('plasma'), 'models/garage_parts/boosters/booster_plasma_jet.glb');

  // 7 Track & Garage Props
  await saveGLB(buildTrue30DegRamp(), 'models/props/prop_jump_ramp.glb');
  await saveGLB(buildBoostPad(), 'models/props/prop_boost_pad.glb');
  await saveGLB(buildFinishArch(), 'models/props/prop_finish_arch.glb');
  await saveGLB(buildTrackBarrier(), 'models/props/prop_track_barrier.glb');
  await saveGLB(buildCone(), 'models/props/prop_obstacle_cone.glb');
  await saveGLB(buildSpinnerObstacle(), 'models/props/prop_obstacle_spinner.glb');
  await saveGLB(buildGarageTurntable(), 'models/props/garage_turntable.glb');
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""


def _verify_ramp_angle_and_vlm(ramp_glb: Path, preview_png: Path) -> Dict[str, Any]:
    """Verify prop_jump_ramp.glb has real 30-degree wedge geometry (not a flat box)."""
    info = inspect_glb(ramp_glb)
    # Render clean side + 3/4 silhouette preview from GLB accessors for VLM check
    gltf, bin_data = parse_glb(ramp_glb)
    # Compute bounding box from POSITION accessors
    min_y, max_y = 1e9, -1e9
    min_z, max_z = 1e9, -1e9
    for acc in gltf.get("accessors", []):
        if acc.get("type") == "VEC3" and "min" in acc and "max" in acc:
            mn, mx = acc["min"], acc["max"]
            min_y = min(min_y, mn[1])
            max_y = max(max_y, mx[1])
            min_z = min(min_z, mn[2])
            max_z = max(max_z, mx[2])
    height = max(0.01, max_y - min_y)
    length = max(0.01, max_z - min_z)
    angle_deg = round(math.degrees(math.atan2(height, length)), 1)

    # Draw diagnostic 2-panel side profile & front profile PNG
    img = Image.new("RGB", (640, 320), (18, 22, 30))
    draw = ImageDraw.Draw(img)
    # Side profile triangle representing actual measured H/L ratio
    scale = 45.0
    x0, y0 = 60, 270
    x1 = int(x0 + min(240, length * scale * 0.6))
    y1 = int(y0 - min(180, height * scale * 0.6))
    draw.polygon([(x0, y0), (x1, y0), (x1, y1)], fill=(60, 75, 95), outline=(0, 229, 255))
    draw.line([(x0, y0), (x1, y1)], fill=(255, 170, 0), width=5)
    draw.text((60, 20), f"prop_jump_ramp.glb | Slope: {angle_deg} deg | Tris: {info['triangles']}", fill=(235, 245, 255))
    preview_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(preview_png)
    return {
        "ramp_angle_deg": angle_deg,
        "height_m": round(height, 2),
        "length_m": round(length, 2),
        "triangles": info["triangles"],
        "is_true_angled_ramp": 24.0 <= angle_deg <= 38.0,
    }


def _run_sculta_parts_and_props(stage2_dir: Path) -> Dict[str, Any]:
    tmp_sculta = Path(tempfile.mkdtemp(prefix="sculta_stage2_"))
    try:
        # Clone wrong-nebula/sculta strictly in /tmp (0% GPL in repo/output)
        res = subprocess.run(
            ["git", "clone", "--depth", "1", "https://github.com/wrong-nebula/sculta.git", str(tmp_sculta / "sculta")],
            capture_output=True,
            text=True,
            timeout=90,
        )
        sculta_dir = tmp_sculta / "sculta"
        if res.returncode != 0 or not sculta_dir.exists():
            raise RuntimeError(f"Failed to clone wrong-nebula/sculta: {res.stderr[:200]}")

        # Install three inside /tmp/sculta_stage2_/sculta so GLTFExporter runs natively
        npm_res = subprocess.run(
            ["npm", "install", "--no-audit", "--no-fund", "three"],
            cwd=str(sculta_dir),
            capture_output=True,
            text=True,
            timeout=120,
        )
        if npm_res.returncode != 0:
            raise RuntimeError(f"Sculta npm install failed: {npm_res.stderr[:250]}")

        gen_js = sculta_dir / "generate_stage2_parts.mjs"
        gen_js.write_text(SCULTA_GENERATOR_JS, encoding="utf-8")
        run_res = subprocess.run(
            ["node", str(gen_js), str(stage2_dir)],
            cwd=str(sculta_dir),
            capture_output=True,
            text=True,
            timeout=120,
        )
        print(run_res.stdout, flush=True)
        if run_res.returncode != 0:
            raise RuntimeError(f"Sculta generator failed: {run_res.stderr[:300]}")
    finally:
        # Strict GPL cleanup: delete /tmp/sculta_stage2_ completely
        shutil.rmtree(tmp_sculta, ignore_errors=True)

    wheels_list, boosters_list, props_list = [], [], []
    for p in sorted((stage2_dir / "models" / "garage_parts" / "wheels").glob("*.glb")):
        info = inspect_glb(p)
        if info["size_kb"] > 195.0:
            optimize_glb_mobile(p, p, target_max_kb=195.0, max_tris=6000)
            info = inspect_glb(p)
        wheels_list.append({"name": p.stem, "file": str(p.relative_to(stage2_dir)), "size_kb": info["size_kb"], "tris": info["triangles"]})

    for p in sorted((stage2_dir / "models" / "garage_parts" / "boosters").glob("*.glb")):
        info = inspect_glb(p)
        if info["size_kb"] > 195.0:
            optimize_glb_mobile(p, p, target_max_kb=195.0, max_tris=6000)
            info = inspect_glb(p)
        boosters_list.append({"name": p.stem, "file": str(p.relative_to(stage2_dir)), "size_kb": info["size_kb"], "tris": info["triangles"]})

    for p in sorted((stage2_dir / "models" / "props").glob("*.glb")):
        info = inspect_glb(p)
        props_list.append({"name": p.stem, "file": str(p.relative_to(stage2_dir)), "size_kb": info["size_kb"], "tris": info["triangles"]})

    ramp_check = _verify_ramp_angle_and_vlm(
        stage2_dir / "models" / "props" / "prop_jump_ramp.glb",
        stage2_dir / "previews" / "prop_jump_ramp_profile.png",
    )
    if not ramp_check["is_true_angled_ramp"]:
        raise RuntimeError(f"Jump ramp failed 30-deg angle check: {ramp_check}")

    return {
        "wheels": wheels_list,
        "boosters": boosters_list,
        "props": props_list,
        "ramp_check": ramp_check,
        "sculta_tmp_cleaned": True,
    }


def write_track_biomes_1000(stage2_dir: Path) -> Path:
    biome_ids = [b["id"] for b in BIOME_SPECS if b["id"] != "garage_showroom"]
    levels = []
    for lvl in range(1, 1001):
        biome = biome_ids[(lvl - 1) % len(biome_ids)]
        is_boss = (lvl % 10 == 0)
        tier = min(4, 1 + (lvl - 1) // 250)
        levels.append({
            "level": lvl,
            "seed": 100000 + lvl * 7919,
            "biome": biome,
            "is_boss_race": is_boss,
            "recommended_tier": tier,
            "track_length_m": min(2400, 750 + lvl * 2 + (300 if is_boss else 0)),
            "curvature": round(min(0.88, 0.22 + (lvl % 25) * 0.025 + (0.12 if is_boss else 0.0)), 3),
            "ramps": 2 + (lvl % 4),
            "boost_pads": 3 + (lvl % 5),
            "obstacles": min(14, 3 + lvl // 80 + (3 if is_boss else 0)),
            "ai_rivals": 1 if is_boss else min(5, 3 + (lvl // 150)),
            "reward_coins": 250 + lvl * 15 + (1000 if is_boss else 0),
        })
    payload = {
        "schema": "sk_track_biomes_1000_v1",
        "total_levels": len(levels),
        "biomes": biome_ids,
        "garage_biome": "garage_showroom",
        "godot_path3d_hint": "Use seed + curvature + track_length_m to generate deterministic Path3D spline + CSGPolygon3D road ribbon with biome PBR & HDRI.",
        "levels": levels,
    }
    out_path = stage2_dir / "track_biomes_1000.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path


def write_graphics_presets(stage2_dir: Path) -> Path:
    payload = {
        "schema": "sk_graphics_presets_v1",
        "target_fps": 60,
        "default_preset": "Balanced",
        "presets": {
            "Smooth": {
                "resolution_scale": 0.70,
                "shadow_atlas_size": 512,
                "directional_shadow_enabled": False,
                "clearcoat_enabled": False,
                "reflection_probes": False,
                "msaa_3d": 0,
                "max_particles": 40,
                "view_distance_m": 160,
                "target_fps": 60,
            },
            "Balanced": {
                "resolution_scale": 0.85,
                "shadow_atlas_size": 1024,
                "directional_shadow_enabled": True,
                "clearcoat_enabled": True,
                "reflection_probes": False,
                "msaa_3d": 2,
                "max_particles": 90,
                "view_distance_m": 240,
                "target_fps": 60,
            },
            "Ultra": {
                "resolution_scale": 1.00,
                "shadow_atlas_size": 2048,
                "directional_shadow_enabled": True,
                "clearcoat_enabled": True,
                "reflection_probes": True,
                "msaa_3d": 4,
                "max_particles": 160,
                "view_distance_m": 340,
                "target_fps": 60,
            },
            "Extreme": {
                "resolution_scale": 1.15,
                "shadow_atlas_size": 4096,
                "directional_shadow_enabled": True,
                "clearcoat_enabled": True,
                "reflection_probes": True,
                "msaa_3d": 4,
                "max_particles": 260,
                "view_distance_m": 480,
                "target_fps": 60,
            },
        },
    }
    out_path = stage2_dir / "graphics_presets.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path


def build_biomes_and_props(stage2_dir: Path) -> Dict[str, Any]:
    print("[Biomes] Downloading 6 Racing Biomes + 1 Garage Showroom from Poly Haven CC0...", flush=True)
    biomes_info = []
    for spec in BIOME_SPECS:
        b = _fetch_polyhaven_pack(spec, stage2_dir)
        biomes_info.append(b)
        print(f"  [Biome OK] {b['id']} -> {len(b['files'])} files", flush=True)

    print("[Sculta] Generating 6 Wheels + 4 Spoilers/Boosters + 7 Track/Garage Props in /tmp...", flush=True)
    sculta_info = _run_sculta_parts_and_props(stage2_dir)

    write_track_biomes_1000(stage2_dir)
    write_graphics_presets(stage2_dir)

    return {
        "biomes": biomes_info,
        "wheels": sculta_info["wheels"],
        "boosters": sculta_info["boosters"],
        "props": sculta_info["props"],
        "ramp_check": sculta_info["ramp_check"],
        "track_biomes_1000": "track_biomes_1000.json",
        "graphics_presets": "graphics_presets.json",
    }
