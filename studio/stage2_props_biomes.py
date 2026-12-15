"""Stage 2 Biomes, High-Detail Parts/Spoilers/Boosters, Track Props, 7 Roadside Env Props & 4 Pickups.

1. 6 Racing Biomes + 1 Garage Showroom PBR textures (512-1024px) + HDRI skies from Poly Haven CC0.
2. High-Detail Sculta / Three.js GLB Exporter (cloned strictly to /tmp, then rm -rf — 0% GPL in output):
   - ZERO grey Sculta wheels (6 real Alloy Wheels now come from Sketchfab via stage2_wheels_rig.py!)
   - 4 High-Detail Spoilers (`models/parts/`, 350-1,500 tris):
     spoiler_lv1_lip.glb, spoiler_lv2_sport_wing.glb, spoiler_lv3_carbon_gt.glb, spoiler_lv4_active_hyper_wing.glb
   - 3 High-Detail Boosters (`models/parts/`, 350-1,500 tris):
     booster_twin_chrome.glb, booster_titanium_turbo.glb, booster_plasma_overdrive.glb
   - 7 Core Track & Garage Props (`models/props/`):
     prop_track_barrier.glb (high-detail Concrete+Neon Jersey Barrier 350-1,200 tris),
     prop_jump_ramp.glb (true 30-degree angled wedge), prop_boost_pad.glb, prop_finish_arch.glb,
     prop_obstacle_cone.glb, prop_obstacle_spinner.glb, garage_turntable.glb
   - 7 Roadside Env Props (`models/props/env/`, <= 250 KB, <= 2,000 tris):
     prop_neon_tunnel.glb, prop_palm_tree.glb, prop_pine_tree.glb, prop_canyon_rock.glb,
     prop_shipping_crate.glb, prop_streetlamp.glb, prop_led_billboard.glb
   - 4 3D Pickups (`models/pickups/`, <= 200 KB, <= 2,000 tris):
     pickup_coin.glb, pickup_nitro.glb, pickup_shield.glb, prop_turbo_chest.glb
3. track_biomes_1000.json + graphics_presets.json
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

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

function airfoilExtrude(width, chord, thickness, bevel = 0.014) {
  const s = new THREE.Shape();
  s.moveTo(-chord / 2, 0);
  s.quadraticCurveTo(-chord * 0.15, thickness, chord / 2, thickness * 0.12);
  s.lineTo(chord / 2, -thickness * 0.12);
  s.quadraticCurveTo(-chord * 0.1, -thickness * 0.25, -chord / 2, 0);
  const g = new THREE.ExtrudeGeometry(s, {
    depth: width,
    bevelEnabled: true,
    bevelThickness: bevel,
    bevelSize: bevel,
    bevelSegments: 2,
    curveSegments: 8,
  });
  g.translate(0, 0, -width / 2);
  g.rotateY(Math.PI / 2);
  return g;
}

// --- 4 High-Detail Spoilers (350-1,500 tris each) ---
function buildSpoilerLv1Lip() {
  const g = new THREE.Group();
  const carbon = mat(0x1c2028, 0.55, 0.30);
  const trim = mat(0xd5dce6, 0.85, 0.22);
  const lip = new THREE.Mesh(airfoilExtrude(1.58, 0.26, 0.11, 0.014), carbon);
  lip.position.set(0, 0.08, 0);
  lip.rotation.x = -0.28;
  g.add(lip);
  const gurney = new THREE.Mesh(new THREE.BoxGeometry(1.56, 0.032, 0.035), trim);
  gurney.position.set(0, 0.145, 0.11);
  g.add(gurney);
  for (const bx of [-0.55, 0, 0.55]) {
    const bolt = new THREE.Mesh(new THREE.CylinderGeometry(0.018, 0.018, 0.04, 10), trim);
    bolt.position.set(bx, 0.03, -0.04);
    g.add(bolt);
  }
  return g;
}

function buildSpoilerLv2SportWing() {
  const g = new THREE.Group();
  const body = mat(0x20252f, 0.65, 0.28);
  const red = mat(0xe53935, 0.75, 0.24);
  const wing = new THREE.Mesh(airfoilExtrude(1.68, 0.30, 0.08, 0.012), body);
  wing.position.set(0, 0.26, 0);
  wing.rotation.x = 0.12;
  g.add(wing);
  for (const sx of [-0.46, 0.46]) {
    const strut = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.05, 0.26, 10), body);
    strut.position.set(sx, 0.13, 0.02);
    strut.scale.set(0.65, 1, 2.2);
    g.add(strut);
    const foot = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.075, 0.03, 12), red);
    foot.position.set(sx, 0.015, 0.02);
    g.add(foot);
  }
  for (const ex of [-0.86, 0.86]) {
    const plate = new THREE.Mesh(new THREE.BoxGeometry(0.035, 0.22, 0.38), red);
    plate.position.set(ex, 0.26, 0.01);
    g.add(plate);
  }
  return g;
}

function buildSpoilerLv3CarbonGT() {
  const g = new THREE.Group();
  const carbon = mat(0x16191f, 0.60, 0.25);
  const gold = mat(0xffb300, 0.88, 0.22);
  const mainBlade = new THREE.Mesh(airfoilExtrude(1.82, 0.36, 0.085, 0.012), carbon);
  mainBlade.position.set(0, 0.42, 0);
  mainBlade.rotation.x = 0.16;
  g.add(mainBlade);
  const upperFlap = new THREE.Mesh(airfoilExtrude(1.78, 0.16, 0.045, 0.008), carbon);
  upperFlap.position.set(0, 0.50, 0.14);
  upperFlap.rotation.x = 0.28;
  g.add(upperFlap);
  for (const sx of [-0.52, 0.52]) {
    const pylon = new THREE.Mesh(new THREE.CylinderGeometry(0.028, 0.042, 0.44, 10), carbon);
    pylon.position.set(sx, 0.22, -0.02);
    pylon.scale.set(0.6, 1, 2.6);
    g.add(pylon);
    const swan = new THREE.Mesh(new THREE.TorusGeometry(0.09, 0.022, 8, 12, Math.PI), gold);
    swan.position.set(sx, 0.43, -0.04);
    swan.rotation.y = Math.PI / 2;
    g.add(swan);
  }
  for (const ex of [-0.93, 0.93]) {
    const plate = new THREE.Mesh(new THREE.BoxGeometry(0.035, 0.32, 0.48), carbon);
    plate.position.set(ex, 0.44, 0.03);
    g.add(plate);
    const trim = new THREE.Mesh(new THREE.BoxGeometry(0.042, 0.04, 0.46), gold);
    trim.position.set(ex, 0.58, 0.03);
    g.add(trim);
  }
  return g;
}

function buildSpoilerLv4ActiveHyper() {
  // Distinct gull-wing split-DRS active hypercar aero wing with central dorsal shark-fin & V-struts
  const g = new THREE.Group();
  const carbon = mat(0x12151c, 0.65, 0.22);
  const cyan = mat(0x00e5ff, 0.3, 0.15, 0x00e5ff, 1.9);
  const ti = mat(0x8899aa, 0.92, 0.20);

  // Split swept gull-wing left & right main blades (angled upward at dihedral)
  for (const side of [-1, 1]) {
    const halfBlade = new THREE.Mesh(airfoilExtrude(0.92, 0.40, 0.085, 0.012), carbon);
    halfBlade.position.set(side * 0.48, 0.50, 0.02);
    halfBlade.rotation.z = side * 0.14;
    halfBlade.rotation.y = side * -0.10;
    halfBlade.rotation.x = 0.18;
    g.add(halfBlade);

    // Split active DRS upper winglet flap
    const drsSplit = new THREE.Mesh(airfoilExtrude(0.84, 0.19, 0.042, 0.008), carbon);
    drsSplit.position.set(side * 0.50, 0.63, 0.17);
    drsSplit.rotation.z = side * 0.16;
    drsSplit.rotation.x = 0.36;
    g.add(drsSplit);

    // Angled V-hydraulic actuator strut
    const vStrut = new THREE.Mesh(new THREE.CylinderGeometry(0.026, 0.036, 0.54, 10), ti);
    vStrut.position.set(side * 0.28, 0.25, 0.0);
    vStrut.rotation.z = side * -0.34;
    g.add(vStrut);

    // Curved arched hypercar winglet tip (Torus arc, NOT flat box!)
    const arc = new THREE.Mesh(new THREE.TorusGeometry(0.20, 0.032, 8, 16, Math.PI * 1.1), carbon);
    arc.position.set(side * 0.96, 0.52, 0.06);
    arc.rotation.y = Math.PI / 2;
    arc.rotation.x = side * 0.18;
    g.add(arc);

    const tipGlow = new THREE.Mesh(new THREE.TorusGeometry(0.205, 0.014, 6, 14, Math.PI * 0.8), cyan);
    tipGlow.position.set(side * 0.98, 0.52, 0.08);
    tipGlow.rotation.y = Math.PI / 2;
    g.add(tipGlow);
  }

  // Central dorsal LMP1-style shark-fin spine
  const finShape = new THREE.Shape();
  finShape.moveTo(-0.34, 0.0);
  finShape.lineTo(0.26, 0.0);
  finShape.lineTo(0.22, 0.60);
  finShape.quadraticCurveTo(-0.08, 0.54, -0.34, 0.14);
  finShape.closePath();
  const finGeo = new THREE.ExtrudeGeometry(finShape, { depth: 0.04, bevelEnabled: true, bevelSize: 0.008, bevelThickness: 0.008, bevelSegments: 2 });
  finGeo.translate(0, 0, -0.02);
  finGeo.rotateY(Math.PI / 2);
  g.add(new THREE.Mesh(finGeo, carbon));

  const spineLed = new THREE.Mesh(new THREE.BoxGeometry(0.048, 0.36, 0.03), cyan);
  spineLed.position.set(0, 0.38, 0.24);
  g.add(spineLed);
  return g;
}

// --- 3 High-Detail Boosters (350-1,500 tris each) ---
function buildBooster(kind) {
  const g = new THREE.Group();
  const housingMat = mat(0x1b1f27, 0.65, 0.30);

  if (kind === 'chrome') {
    // 1. Classic Twin Round Chrome Exhaust Pipes with louvered heat-shield plate
    const chrome = mat(0xdce4ee, 0.96, 0.14);
    const orangeGlow = mat(0xff6d00, 0.2, 0.15, 0xff6d00, 1.9);
    const shield = new THREE.Mesh(new THREE.BoxGeometry(0.88, 0.18, 0.34), housingMat);
    shield.position.set(0, 0.11, 0.06);
    g.add(shield);
    for (const nx of [-0.24, 0.24]) {
      const pipe = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.13, 0.42, 20), chrome);
      pipe.rotation.x = Math.PI / 2;
      pipe.position.set(nx, 0.12, -0.20);
      g.add(pipe);
      const lip = new THREE.Mesh(new THREE.TorusGeometry(0.112, 0.018, 8, 20), orangeGlow);
      lip.position.set(nx, 0.12, -0.40);
      g.add(lip);
      const core = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.055, 0.12, 14), orangeGlow);
      core.rotation.x = Math.PI / 2;
      core.position.set(nx, 0.12, -0.36);
      g.add(core);
    }
    return g;
  }

  if (kind === 'titanium') {
    // 2. Distinct Quad Stacked Hexagonal Titanium Turbo Array + Central 5-Fin Diffuser + Twin Snail Volutes
    const ti = mat(0x7c8fa6, 0.92, 0.20);
    const burntBlue = mat(0x2979ff, 0.35, 0.18, 0x2979ff, 1.8);
    const diffuser = new THREE.Mesh(new THREE.BoxGeometry(1.06, 0.26, 0.40), housingMat);
    diffuser.position.set(0, 0.14, 0.08);
    g.add(diffuser);
    // 5 vertical aero diffuser fins
    for (let i = -2; i <= 2; i++) {
      const fin = new THREE.Mesh(new THREE.BoxGeometry(0.025, 0.28, 0.44), ti);
      fin.position.set(i * 0.18, 0.12, 0.06);
      g.add(fin);
    }
    // Quad staggered hexagonal titanium nozzles (6-sided faceted!)
    for (const [nx, ny] of [[-0.36, 0.08], [-0.20, 0.20], [0.20, 0.20], [0.36, 0.08]]) {
      const hex = new THREE.Mesh(new THREE.CylinderGeometry(0.078, 0.092, 0.34, 6), ti);
      hex.rotation.x = Math.PI / 2;
      hex.position.set(nx, ny, -0.22);
      g.add(hex);
      const ring = new THREE.Mesh(new THREE.CylinderGeometry(0.068, 0.068, 0.05, 6), burntBlue);
      ring.rotation.x = Math.PI / 2;
      ring.position.set(nx, ny, -0.39);
      g.add(ring);
    }
    // Twin turbocharger snail volutes mounted atop the manifold
    for (const tx of [-0.30, 0.30]) {
      const volute = new THREE.Mesh(new THREE.TorusGeometry(0.095, 0.042, 10, 16), ti);
      volute.position.set(tx, 0.30, 0.08);
      g.add(volute);
    }
    return g;
  }

  // 3. Triple Plasma Overdrive Thruster Cones + Magnetic Containment Coils
  const darkMetal = mat(0x222836, 0.85, 0.22);
  const cyanGlow = mat(0x00e5ff, 0.2, 0.15, 0x00e5ff, 2.0);
  const pod = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.22, 1.04, 12), housingMat);
  pod.rotation.z = Math.PI / 2;
  pod.position.set(0, 0.14, 0.06);
  g.add(pod);
  for (const nx of [-0.34, 0.0, 0.34]) {
    const cone = new THREE.Mesh(new THREE.ConeGeometry(0.135, 0.44, 16, 1, true), darkMetal);
    cone.rotation.x = -Math.PI / 2;
    cone.position.set(nx, 0.14, -0.22);
    g.add(cone);
    for (const cz of [-0.14, -0.28, -0.40]) {
      const coil = new THREE.Mesh(new THREE.TorusGeometry(0.125, 0.016, 8, 18), cyanGlow);
      coil.position.set(nx, 0.14, cz);
      g.add(coil);
    }
  }
  return g;
}

// --- High-Detail Concrete + Neon Road Barrier (400-1,200 tris) ---
function buildHighDetailTrackBarrier() {
  const g = new THREE.Group();
  const concrete = mat(0x78808a, 0.15, 0.82);
  const darkSteel = mat(0x22262e, 0.85, 0.35);
  const neonRed = mat(0xff1744, 0.2, 0.15, 0xff1744, 1.8);
  const neonWhite = mat(0xf0f4f8, 0.2, 0.2, 0xffffff, 0.7);

  // Chamfered Jersey Barrier cross-section extruded along X (length 4.0m)
  const s = new THREE.Shape();
  s.moveTo(-0.38, 0);
  s.lineTo(0.38, 0);
  s.lineTo(0.36, 0.20);
  s.lineTo(0.22, 0.42);
  s.lineTo(0.16, 0.96);
  s.lineTo(-0.16, 0.96);
  s.lineTo(-0.22, 0.42);
  s.lineTo(-0.36, 0.20);
  s.closePath();
  const extrude = new THREE.ExtrudeGeometry(s, {
    depth: 3.92,
    bevelEnabled: true,
    bevelThickness: 0.04,
    bevelSize: 0.03,
    bevelSegments: 2,
  });
  extrude.translate(0, 0, -1.96);
  extrude.rotateY(Math.PI / 2);
  g.add(new THREE.Mesh(extrude, concrete));

  // Dual steel anchor feet & top neon LED rail + reflector chevrons
  for (const fx of [-1.45, 0.0, 1.45]) {
    const foot = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.10, 0.92), darkSteel);
    foot.position.set(fx, 0.05, 0);
    g.add(foot);
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.055, 0.26, 10), darkSteel);
    post.position.set(fx, 1.09, 0);
    g.add(post);
  }
  const neonRail = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 3.85, 10), neonRed);
  neonRail.rotation.z = Math.PI / 2;
  neonRail.position.set(0, 1.18, 0);
  g.add(neonRail);
  for (let i = 0; i < 6; i++) {
    const stripe = new THREE.Mesh(new THREE.BoxGeometry(0.45, 0.16, 0.40), i % 2 === 0 ? neonRed : neonWhite);
    stripe.position.set(-1.5 + i * 0.6, 0.68, 0);
    g.add(stripe);
  }
  return g;
}

function buildTrue30DegRamp() {
  const g = new THREE.Group();
  const L = 8.0, H = 8.0 * Math.tan(Math.PI / 6), W = 5.4;
  const shape = new THREE.Shape();
  shape.moveTo(0, 0);
  shape.lineTo(L, 0);
  shape.lineTo(L, H);
  shape.closePath();
  const extrude = new THREE.ExtrudeGeometry(shape, { depth: W, bevelEnabled: false });
  extrude.translate(-L / 2, 0, -W / 2);
  extrude.rotateY(Math.PI / 2);
  g.add(new THREE.Mesh(extrude, mat(0x2b303a, 0.4, 0.65)));

  const slopeLen = Math.hypot(L, H);
  const curbMat = mat(0xffaa00, 0.3, 0.45, 0xff6600, 0.4);
  for (const sx of [-W / 2 + 0.14, W / 2 - 0.14]) {
    const curb = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.22, slopeLen), curbMat);
    curb.position.set(sx, H / 2 + 0.10, 0);
    curb.rotation.x = Math.PI / 6;
    g.add(curb);
  }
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

// --- 7 Roadside Environment Props (models/props/env/, <= 250 KB, <= 2,000 tris) ---
function buildNeonTunnel() {
  const g = new THREE.Group();
  const frame = mat(0x1c212b, 0.8, 0.35);
  const neon = mat(0x00e5ff, 0.2, 0.15, 0x00e5ff, 2.0);
  const mag = mat(0xff00aa, 0.2, 0.15, 0xff00aa, 1.8);
  for (const rz of [-4.0, 0.0, 4.0]) {
    const arch = new THREE.Mesh(new THREE.TorusGeometry(7.2, 0.38, 10, 24, Math.PI), frame);
    arch.position.set(0, 0, rz);
    g.add(arch);
    const tube = new THREE.Mesh(new THREE.TorusGeometry(6.75, 0.12, 8, 24, Math.PI), rz === 0 ? mag : neon);
    tube.position.set(0, 0, rz);
    g.add(tube);
  }
  for (const ang of [0.35, 1.0, Math.PI / 2, Math.PI - 1.0, Math.PI - 0.35]) {
    const beam = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.24, 8.6), frame);
    beam.position.set(Math.cos(ang) * 7.2, Math.sin(ang) * 7.2, 0);
    g.add(beam);
  }
  return g;
}

function buildPalmTree() {
  const g = new THREE.Group();
  const trunkMat = mat(0x6d4c3d, 0.05, 0.88);
  const leafMat = mat(0x2e7d32, 0.08, 0.65);
  for (let i = 0; i < 6; i++) {
    const seg = new THREE.Mesh(new THREE.CylinderGeometry(0.24 - i * 0.022, 0.28 - i * 0.022, 1.05, 10), trunkMat);
    seg.position.set(i * 0.14, 0.5 + i * 0.98, 0);
    seg.rotation.z = -0.07 * i;
    g.add(seg);
  }
  const topX = 0.78, topY = 6.0;
  for (let i = 0; i < 7; i++) {
    const a = (i / 7) * Math.PI * 2;
    const frond = new THREE.Mesh(new THREE.ConeGeometry(0.42, 2.8, 5), leafMat);
    frond.scale.set(1.0, 1.0, 0.22);
    frond.position.set(topX + Math.cos(a) * 1.15, topY - 0.25, Math.sin(a) * 1.15);
    frond.rotation.y = -a;
    frond.rotation.z = -1.15;
    g.add(frond);
  }
  return g;
}

function buildPineTree() {
  const g = new THREE.Group();
  const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.32, 1.6, 10), mat(0x4e342e, 0.05, 0.9));
  trunk.position.y = 0.8;
  g.add(trunk);
  const pineMat = mat(0x1b5e20, 0.05, 0.75);
  const snowMat = mat(0xeef5fc, 0.1, 0.6);
  for (let i = 0; i < 4; i++) {
    const r = 1.85 - i * 0.36;
    const cone = new THREE.Mesh(new THREE.ConeGeometry(r, 1.9, 10), pineMat);
    cone.position.y = 1.9 + i * 1.15;
    g.add(cone);
    const cap = new THREE.Mesh(new THREE.ConeGeometry(r * 0.62, 0.65, 10), snowMat);
    cap.position.y = 2.55 + i * 1.15;
    g.add(cap);
  }
  return g;
}

function buildCanyonRock() {
  const g = new THREE.Group();
  const redRock = mat(0xb85232, 0.08, 0.90);
  const darkRock = mat(0x8e3b24, 0.08, 0.92);
  const main = new THREE.Mesh(new THREE.DodecahedronGeometry(2.4, 1), redRock);
  main.scale.set(1.25, 1.65, 1.05);
  main.position.set(0, 2.2, 0);
  g.add(main);
  const side = new THREE.Mesh(new THREE.DodecahedronGeometry(1.4, 1), darkRock);
  side.scale.set(1.3, 0.95, 1.2);
  side.position.set(2.0, 1.0, 0.6);
  g.add(side);
  const spire = new THREE.Mesh(new THREE.ConeGeometry(1.3, 3.2, 7), redRock);
  spire.position.set(-1.3, 1.6, -0.7);
  g.add(spire);
  return g;
}

function buildShippingCrate() {
  const g = new THREE.Group();
  const body = new THREE.Mesh(new THREE.BoxGeometry(2.4, 2.5, 6.0), mat(0x1565c0, 0.45, 0.55));
  body.position.y = 1.25;
  g.add(body);
  const ribMat = mat(0x0d47a1, 0.55, 0.50);
  for (let z = -2.6; z <= 2.6; z += 0.52) {
    const ribL = new THREE.Mesh(new THREE.BoxGeometry(0.08, 2.25, 0.16), ribMat);
    ribL.position.set(-1.22, 1.25, z);
    g.add(ribL);
    const ribR = ribL.clone();
    ribR.position.x = 1.22;
    g.add(ribR);
  }
  const frameMat = mat(0x263238, 0.8, 0.35);
  for (const sy of [0.1, 2.45]) {
    const bar = new THREE.Mesh(new THREE.BoxGeometry(2.48, 0.14, 6.08), frameMat);
    bar.position.y = sy;
    g.add(bar);
  }
  return g;
}

function buildStreetlamp() {
  const g = new THREE.Group();
  const poleMat = mat(0x2a303b, 0.85, 0.3);
  const ledMat = mat(0xfff3c4, 0.1, 0.1, 0xffe082, 2.2);
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.28, 0.6, 12), poleMat);
  base.position.y = 0.3;
  g.add(base);
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.14, 6.8, 12), poleMat);
  pole.position.y = 3.7;
  g.add(pole);
  const arm = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.14, 0.16), poleMat);
  arm.position.set(1.0, 7.0, 0);
  arm.rotation.z = 0.08;
  g.add(arm);
  const head = new THREE.Mesh(new THREE.BoxGeometry(0.75, 0.14, 0.34), poleMat);
  head.position.set(2.05, 7.06, 0);
  g.add(head);
  const lamp = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.05, 0.24), ledMat);
  lamp.position.set(2.05, 6.97, 0);
  g.add(lamp);
  return g;
}

function buildLedBillboard() {
  const g = new THREE.Group();
  const steel = mat(0x222730, 0.85, 0.32);
  const screen = mat(0x0d1b2a, 0.2, 0.18, 0x00b0ff, 1.1);
  const border = mat(0xff1744, 0.3, 0.2, 0xff1744, 1.8);
  for (const px of [-2.4, 2.4]) {
    const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.22, 4.2, 10), steel);
    leg.position.set(px, 2.1, 0);
    g.add(leg);
  }
  const board = new THREE.Mesh(new THREE.BoxGeometry(7.2, 3.2, 0.32), steel);
  board.position.set(0, 5.2, 0);
  g.add(board);
  const face = new THREE.Mesh(new THREE.BoxGeometry(6.7, 2.7, 0.08), screen);
  face.position.set(0, 5.2, 0.18);
  g.add(face);
  const topTrim = new THREE.Mesh(new THREE.BoxGeometry(7.25, 0.14, 0.38), border);
  topTrim.position.set(0, 6.82, 0);
  g.add(topTrim);
  const botTrim = topTrim.clone();
  botTrim.position.y = 3.58;
  g.add(botTrim);
  return g;
}

// --- 4 3D Pickups (models/pickups/, <= 200 KB, <= 2,000 tris) ---
function buildPickupCoin() {
  const g = new THREE.Group();
  const gold = mat(0xffca28, 0.92, 0.18, 0xffa000, 0.35);
  const rim = mat(0xffe082, 0.96, 0.14, 0xffd54f, 0.45);
  const disc = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.55, 0.12, 24), gold);
  disc.rotation.x = Math.PI / 2;
  disc.position.y = 0.7;
  g.add(disc);
  const outer = new THREE.Mesh(new THREE.TorusGeometry(0.54, 0.065, 10, 24), rim);
  outer.position.y = 0.7;
  g.add(outer);
  const emblem = new THREE.Mesh(new THREE.OctahedronGeometry(0.24, 0), rim);
  emblem.scale.set(0.8, 1.2, 0.45);
  emblem.position.y = 0.7;
  g.add(emblem);
  return g;
}

function buildPickupNitro() {
  const g = new THREE.Group();
  const tankMat = mat(0x00b0ff, 0.82, 0.20, 0x0091ea, 0.45);
  const capMat = mat(0xdce4ee, 0.92, 0.18);
  const glow = mat(0x00e5ff, 0.2, 0.1, 0x00e5ff, 2.0);
  const cyl = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.24, 0.95, 20), tankMat);
  cyl.position.y = 0.75;
  g.add(cyl);
  const dome = new THREE.Mesh(new THREE.SphereGeometry(0.24, 16, 10), tankMat);
  dome.position.y = 1.22;
  g.add(dome);
  const valve = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.10, 0.22, 12), capMat);
  valve.position.y = 1.48;
  g.add(valve);
  const band = new THREE.Mesh(new THREE.TorusGeometry(0.25, 0.03, 8, 20), glow);
  band.rotation.x = Math.PI / 2;
  band.position.y = 0.82;
  g.add(band);
  g.rotation.z = -0.25;
  return g;
}

function buildPickupShield() {
  const g = new THREE.Group();
  const core = mat(0x00e676, 0.5, 0.2, 0x00e676, 1.3);
  const rim = mat(0xe0f7fa, 0.9, 0.18, 0x80deea, 0.6);
  const s = new THREE.Shape();
  s.moveTo(0, 0.65);
  s.lineTo(0.52, 0.42);
  s.lineTo(0.44, -0.18);
  s.lineTo(0, -0.62);
  s.lineTo(-0.44, -0.18);
  s.lineTo(-0.52, 0.42);
  s.closePath();
  const ext = new THREE.ExtrudeGeometry(s, { depth: 0.14, bevelEnabled: true, bevelSize: 0.03, bevelThickness: 0.03, bevelSegments: 2 });
  ext.translate(0, 0.78, -0.07);
  g.add(new THREE.Mesh(ext, core));
  const ring = new THREE.Mesh(new THREE.TorusGeometry(0.68, 0.035, 8, 24), rim);
  ring.position.y = 0.78;
  g.add(ring);
  return g;
}

function buildTurboChest() {
  const g = new THREE.Group();
  const baseMat = mat(0x1f2633, 0.7, 0.35);
  const goldMat = mat(0xffc107, 0.92, 0.20, 0xffa000, 0.35);
  const glow = mat(0x00e5ff, 0.2, 0.15, 0x00e5ff, 1.8);
  const body = new THREE.Mesh(new THREE.BoxGeometry(1.15, 0.56, 0.78), baseMat);
  body.position.y = 0.28;
  g.add(body);
  const lid = new THREE.Mesh(new THREE.CylinderGeometry(0.39, 0.39, 1.15, 16, 1, false, 0, Math.PI), baseMat);
  lid.rotation.z = Math.PI / 2;
  lid.rotation.x = Math.PI / 2;
  lid.position.y = 0.56;
  g.add(lid);
  for (const sx of [-0.46, 0.0, 0.46]) {
    const strap = new THREE.Mesh(new THREE.BoxGeometry(0.10, 0.96, 0.84), goldMat);
    strap.position.set(sx, 0.48, 0);
    g.add(strap);
  }
  const lock = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.26, 0.12), glow);
  lock.position.set(0, 0.52, 0.41);
  g.add(lock);
  return g;
}

function buildPickupDiamond() {
  // Multi-faceted brilliant-cut gleaming 3D Rare Diamond (<= 500 tris, <= 30 KB)
  const g = new THREE.Group();
  const facetMat = mat(0x64f4ff, 0.35, 0.08, 0x00c8ff, 0.85);
  const crownMat = mat(0xb8faff, 0.28, 0.05, 0x40e8ff, 1.05);
  const coreMat = mat(0xffffff, 0.10, 0.04, 0x80f0ff, 1.85);

  // Upper 8-sided faceted crown (flat table top + beveled girdle)
  const crown = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.50, 0.24, 8, 1), crownMat);
  crown.position.y = 0.74;
  g.add(crown);

  // Thin luminous girdle bevel ring
  const girdle = new THREE.Mesh(new THREE.CylinderGeometry(0.51, 0.51, 0.04, 8, 1), coreMat);
  girdle.position.y = 0.62;
  g.add(girdle);

  // Lower 8-sided pointed pavilion
  const pavilion = new THREE.Mesh(new THREE.ConeGeometry(0.50, 0.60, 8, 1), facetMat);
  pavilion.rotation.x = Math.PI;
  pavilion.position.y = 0.30;
  g.add(pavilion);

  // Inner faceted crystal core for brilliant depth
  const core = new THREE.Mesh(new THREE.OctahedronGeometry(0.22, 0), coreMat);
  core.position.y = 0.56;
  g.add(core);
  return g;
}

async function main() {
  const diamondOnly = process.argv.includes('--diamond-only');
  if (diamondOnly) {
    await saveGLB(buildPickupDiamond(), 'models/pickups/pickup_diamond.glb');
    return;
  }
  // 4 High-Detail Spoilers (models/parts/)
  await saveGLB(buildSpoilerLv1Lip(), 'models/parts/spoiler_lv1_lip.glb');
  await saveGLB(buildSpoilerLv2SportWing(), 'models/parts/spoiler_lv2_sport_wing.glb');
  await saveGLB(buildSpoilerLv3CarbonGT(), 'models/parts/spoiler_lv3_carbon_gt.glb');
  await saveGLB(buildSpoilerLv4ActiveHyper(), 'models/parts/spoiler_lv4_active_hyper_wing.glb');

  // 3 High-Detail Boosters (models/parts/)
  await saveGLB(buildBooster('chrome'), 'models/parts/booster_twin_chrome.glb');
  await saveGLB(buildBooster('titanium'), 'models/parts/booster_titanium_turbo.glb');
  await saveGLB(buildBooster('plasma'), 'models/parts/booster_plasma_overdrive.glb');

  // 7 Core Track & Garage Props (models/props/)
  await saveGLB(buildTrue30DegRamp(), 'models/props/prop_jump_ramp.glb');
  await saveGLB(buildBoostPad(), 'models/props/prop_boost_pad.glb');
  await saveGLB(buildFinishArch(), 'models/props/prop_finish_arch.glb');
  await saveGLB(buildHighDetailTrackBarrier(), 'models/props/prop_track_barrier.glb');
  await saveGLB(buildCone(), 'models/props/prop_obstacle_cone.glb');
  await saveGLB(buildSpinnerObstacle(), 'models/props/prop_obstacle_spinner.glb');
  await saveGLB(buildGarageTurntable(), 'models/props/garage_turntable.glb');

  // 7 Roadside Environment Props (models/props/env/)
  await saveGLB(buildNeonTunnel(), 'models/props/env/prop_neon_tunnel.glb');
  await saveGLB(buildPalmTree(), 'models/props/env/prop_palm_tree.glb');
  await saveGLB(buildPineTree(), 'models/props/env/prop_pine_tree.glb');
  await saveGLB(buildCanyonRock(), 'models/props/env/prop_canyon_rock.glb');
  await saveGLB(buildShippingCrate(), 'models/props/env/prop_shipping_crate.glb');
  await saveGLB(buildStreetlamp(), 'models/props/env/prop_streetlamp.glb');
  await saveGLB(buildLedBillboard(), 'models/props/env/prop_led_billboard.glb');

  // 4 3D Pickups (models/pickups/)
  await saveGLB(buildPickupCoin(), 'models/pickups/pickup_coin.glb');
  await saveGLB(buildPickupNitro(), 'models/pickups/pickup_nitro.glb');
  await saveGLB(buildPickupShield(), 'models/pickups/pickup_shield.glb');
  await saveGLB(buildTurboChest(), 'models/pickups/prop_turbo_chest.glb');
  await saveGLB(buildPickupDiamond(), 'models/pickups/pickup_diamond.glb');
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""


def _verify_ramp_angle_and_vlm(ramp_glb: Path, preview_png: Path) -> Dict[str, Any]:
    info = inspect_glb(ramp_glb)
    gltf, _ = parse_glb(ramp_glb)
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

    img = Image.new("RGB", (640, 320), (18, 22, 30))
    draw = ImageDraw.Draw(img)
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


def _run_sculta_parts_and_props(stage2_dir: Path, hf_cache_dir: Optional[Path] = None) -> Dict[str, Any]:
    tmp_sculta = Path(tempfile.mkdtemp(prefix="sculta_stage2_"))
    try:
        res = subprocess.run(
            ["git", "clone", "--depth", "1", "https://github.com/wrong-nebula/sculta.git", str(tmp_sculta / "sculta")],
            capture_output=True,
            text=True,
            timeout=90,
        )
        sculta_dir = tmp_sculta / "sculta"
        if res.returncode != 0 or not sculta_dir.exists():
            raise RuntimeError(f"Failed to clone wrong-nebula/sculta: {res.stderr[:200]}")

        npm_res = subprocess.run(
            ["npm", "install", "--no-audit", "--no-fund", "three"],
            cwd=str(sculta_dir),
            capture_output=True,
            text=True,
            timeout=120,
        )
        if npm_res.returncode != 0:
            raise RuntimeError(f"Sculta npm install failed: {npm_res.stderr[:250]}")

        existing_25 = [
            "models/parts/spoiler_lv1_lip.glb", "models/parts/spoiler_lv2_sport_wing.glb",
            "models/parts/spoiler_lv3_carbon_gt.glb", "models/parts/spoiler_lv4_active_hyper_wing.glb",
            "models/parts/booster_twin_chrome.glb", "models/parts/booster_titanium_turbo.glb",
            "models/parts/booster_plasma_overdrive.glb",
            "models/props/prop_jump_ramp.glb", "models/props/prop_boost_pad.glb",
            "models/props/prop_finish_arch.glb", "models/props/prop_track_barrier.glb",
            "models/props/prop_obstacle_cone.glb", "models/props/prop_obstacle_spinner.glb",
            "models/props/garage_turntable.glb",
            "models/props/env/prop_neon_tunnel.glb", "models/props/env/prop_palm_tree.glb",
            "models/props/env/prop_pine_tree.glb", "models/props/env/prop_canyon_rock.glb",
            "models/props/env/prop_shipping_crate.glb", "models/props/env/prop_streetlamp.glb",
            "models/props/env/prop_led_billboard.glb",
            "models/pickups/pickup_coin.glb", "models/pickups/pickup_nitro.glb",
            "models/pickups/pickup_shield.glb", "models/pickups/prop_turbo_chest.glb",
        ]
        reused_all_25 = False
        if hf_cache_dir and all((hf_cache_dir / rp).is_file() and (hf_cache_dir / rp).stat().st_size > 1024 for rp in existing_25):
            for rp in existing_25:
                dst = stage2_dir / rp
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(hf_cache_dir / rp, dst)
            reused_all_25 = True
            print("[Sculta HF-RESUME] Loaded all 25 existing Sculta GLBs from HF Cache -> generating ONLY pickup_diamond.glb via Sculta in /tmp!", flush=True)

        gen_js = sculta_dir / "generate_stage2_parts.mjs"
        gen_js.write_text(SCULTA_GENERATOR_JS, encoding="utf-8")
        node_cmd = ["node", str(gen_js), str(stage2_dir)] + (["--diamond-only"] if reused_all_25 else [])
        run_res = subprocess.run(
            node_cmd,
            cwd=str(sculta_dir),
            capture_output=True,
            text=True,
            timeout=120,
        )
        print(run_res.stdout, flush=True)
        if run_res.returncode != 0:
            raise RuntimeError(f"Sculta generator failed: {run_res.stderr[:300]}")
    finally:
        shutil.rmtree(tmp_sculta, ignore_errors=True)

    def _collect(folder: Path, max_kb: float = 245.0, max_tris: int = 2000) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for p in sorted(folder.glob("*.glb")):
            info = inspect_glb(p)
            if info["size_kb"] > max_kb or info["triangles"] > max_tris:
                optimize_glb_mobile(p, p, target_max_kb=max_kb, max_tris=max_tris, min_tex_px=512)
                info = inspect_glb(p)
            out.append({
                "name": p.stem,
                "file": str(p.relative_to(stage2_dir)),
                "size_kb": info["size_kb"],
                "tris": info["triangles"],
            })
        return out

    parts_list = _collect(stage2_dir / "models" / "parts", max_kb=245.0, max_tris=1800)
    # Verify all 4 spoilers & 3 boosters have 100% distinct geometry hashes (ZERO duplicate meshes!)
    part_hashes = {}
    for item in parts_list:
        h = hashlib.sha256((stage2_dir / item["file"]).read_bytes()).hexdigest()[:16]
        item["sha256_16"] = h
        if h in part_hashes:
            raise RuntimeError(f"Duplicate mesh detected in models/parts: {item['name']} matches {part_hashes[h]}")
        part_hashes[h] = item["name"]
    props_list = _collect(stage2_dir / "models" / "props", max_kb=245.0, max_tris=2000)
    env_props_list = _collect(stage2_dir / "models" / "props" / "env", max_kb=245.0, max_tris=2000)
    pickups_list = _collect(stage2_dir / "models" / "pickups", max_kb=195.0, max_tris=2000)
    dia_item = next((x for x in pickups_list if x["name"] == "pickup_diamond"), None)
    if not dia_item or dia_item["size_kb"] > 30.0 or dia_item["tris"] > 500:
        raise RuntimeError(f"pickup_diamond.glb failed <=30KB / <=500 tris gate: {dia_item}")

    ramp_check = _verify_ramp_angle_and_vlm(
        stage2_dir / "models" / "props" / "prop_jump_ramp.glb",
        stage2_dir / "previews" / "prop_jump_ramp_profile.png",
    )
    if not ramp_check["is_true_angled_ramp"]:
        raise RuntimeError(f"Jump ramp failed 30-deg angle check: {ramp_check}")

    return {
        "parts": parts_list,
        "props": props_list,
        "env_props": env_props_list,
        "pickups": pickups_list,
        "ramp_check": ramp_check,
        "sculta_tmp_cleaned": not tmp_sculta.exists(),
    }


def write_track_biomes_1000(stage2_dir: Path) -> Path:
    biome_ids = [b["id"] for b in BIOME_SPECS if b["id"] != "garage_showroom"]
    levels = []
    for lvl in range(1, 1001):
        biome = biome_ids[(lvl - 1) % len(biome_ids)]
        is_boss = (lvl % 10 == 0)
        is_mini_boss = (lvl % 5 == 0) and not is_boss
        tier = min(4, 1 + (lvl - 1) // 250)
        rec_pr = int(120 + (lvl - 1) * 3.8 + (45 if is_boss else (20 if is_mini_boss else 0)))
        levels.append({
            "level": lvl,
            "seed": 100000 + lvl * 7919,
            "biome": biome,
            "is_boss_race": is_boss,
            "is_mini_boss": is_mini_boss,
            "recommended_tier": tier,
            "recommended_pr": rec_pr,
            "track_length_m": min(2400, 750 + lvl * 2 + (300 if is_boss else 0)),
            "curvature": round(min(0.88, 0.22 + (lvl % 25) * 0.025 + (0.12 if is_boss else 0.0)), 3),
            "ramps": 2 + (lvl % 4),
            "boost_pads": 3 + (lvl % 5),
            "obstacles": min(14, 3 + lvl // 80 + (3 if is_boss else 0)),
            "ai_rivals": 1 if is_boss else min(5, 3 + (lvl // 150)),
            "reward_coins": 250 + lvl * 15 + (1000 if is_boss else 0),
        })
    payload = {
        "schema": "sk_track_biomes_1000_v2",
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
                "resolution_scale": 0.70, "shadow_atlas_size": 512, "directional_shadow_enabled": False,
                "clearcoat_enabled": False, "reflection_probes": False, "msaa_3d": 0,
                "max_particles": 40, "view_distance_m": 160, "target_fps": 60,
            },
            "Balanced": {
                "resolution_scale": 0.85, "shadow_atlas_size": 1024, "directional_shadow_enabled": True,
                "clearcoat_enabled": True, "reflection_probes": False, "msaa_3d": 2,
                "max_particles": 90, "view_distance_m": 240, "target_fps": 60,
            },
            "Ultra": {
                "resolution_scale": 1.00, "shadow_atlas_size": 2048, "directional_shadow_enabled": True,
                "clearcoat_enabled": True, "reflection_probes": True, "msaa_3d": 4,
                "max_particles": 160, "view_distance_m": 340, "target_fps": 60,
            },
            "Extreme": {
                "resolution_scale": 1.15, "shadow_atlas_size": 4096, "directional_shadow_enabled": True,
                "clearcoat_enabled": True, "reflection_probes": True, "msaa_3d": 4,
                "max_particles": 260, "view_distance_m": 480, "target_fps": 60,
            },
        },
    }
    out_path = stage2_dir / "graphics_presets.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path


def build_biomes_and_props(stage2_dir: Path, hf_cache_dir: Optional[Path] = None) -> Dict[str, Any]:
    print("[Biomes] Loading/Downloading 6 Racing Biomes + 1 Garage Showroom (Poly Haven CC0)...", flush=True)
    biomes_info = []
    cached_biomes_map = {}
    if hf_cache_dir and (hf_cache_dir / "stage2_manifest.json").is_file():
        try:
            m = json.loads((hf_cache_dir / "stage2_manifest.json").read_text(encoding="utf-8"))
            cached_biomes_map = {b["id"]: b for b in m.get("biomes", []) if isinstance(b, dict) and b.get("id")}
        except Exception:
            pass
    for spec in BIOME_SPECS:
        bid = spec["id"]
        req_files = ("albedo.jpg", "normal.jpg", "roughness.jpg", "sky_1k.hdr")
        c_dir = (hf_cache_dir / "textures" / "biomes" / bid) if hf_cache_dir else None
        if c_dir and all((c_dir / rf).is_file() and (c_dir / rf).stat().st_size > 4000 for rf in req_files):
            dst_dir = stage2_dir / "textures" / "biomes" / bid
            dst_dir.mkdir(parents=True, exist_ok=True)
            for rf in req_files:
                shutil.copy2(c_dir / rf, dst_dir / rf)
            cm = cached_biomes_map.get(bid, {})
            b = {
                "id": bid,
                "label": spec["label"],
                "license": "CC0-1.0 (Poly Haven)",
                "files": [f"textures/biomes/{bid}/{rf}" for rf in req_files],
                "texture_source": cm.get("texture_source", f"https://polyhaven.com/a/{spec['texture_candidates'][0]}"),
                "hdri_source": cm.get("hdri_source", f"https://polyhaven.com/a/{spec['hdri_candidates'][0]}"),
            }
            biomes_info.append(b)
            print(f"  [Biome HF-RESUME] {b['id']} -> {len(b['files'])} files", flush=True)
        else:
            b = _fetch_polyhaven_pack(spec, stage2_dir)
            biomes_info.append(b)
            print(f"  [Biome OK] {b['id']} -> {len(b['files'])} files", flush=True)

    print("[Sculta] Generating 4 Spoilers + 3 Boosters + 7 Track Props + 7 Roadside Env Props + 4 Pickups in /tmp...", flush=True)
    sculta_info = _run_sculta_parts_and_props(stage2_dir, hf_cache_dir=hf_cache_dir)

    write_track_biomes_1000(stage2_dir)
    write_graphics_presets(stage2_dir)

    return {
        "biomes": biomes_info,
        "parts": sculta_info["parts"],
        "props": sculta_info["props"],
        "env_props": sculta_info["env_props"],
        "pickups": sculta_info["pickups"],
        "ramp_check": sculta_info["ramp_check"],
        "sculta_tmp_cleaned": sculta_info["sculta_tmp_cleaned"],
        "track_biomes_1000": "track_biomes_1000.json",
        "graphics_presets": "graphics_presets.json",
    }
