"""SK Game Studio v6.0 — Stage 2 Orchestrator (`studio/stage2_assets.py`).

STRICT NO-CHEAT STAGE 2 LOCK:
- ZERO Kenney toy cars, ZERO blocky box-car fallbacks.
- ZERO sci-fi ambient drone BGM, ZERO robotic sine-wave chirp SFX.
- Cars: `studio.stage2_sketchfab` (Sketchfab Data API v3, `cc0`/`by`, 3k-25k faces, Pre-Download VLM >= 8.5/10).
- PBR & HDRI: Poly Haven CC0 1K Asphalt + Concrete PBR (<= 1024px) & 1K HDRI sky.
- Props: Real `wrong-nebula/sculta` strictly inside `/tmp` for track props only (<= 1,500 tris), then `rm -rf`.
- Audio: `studio.stage2_audio` (138 BPM BGM + realistic racing SFX, verified by Gemini Multimodal Audio Judge).
- Uploads & replaces `Kumarverma11/apex-drift-studio-vault/projects/<game_id>/stage2/` (`delete_patterns="*"`).
"""

from __future__ import annotations

import base64
import io
import json
import logging
import math
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib import parse as urlparse
from urllib import request as urlrequest

from studio.hf_vault import HFVaultV6
from studio.router import StudioRouterV6
from studio.stage2_audio import build_and_verify_racing_sfx_pack, generate_and_verify_racing_bgm
from studio.stage2_sketchfab import (
    CAR_VLM_MIN_SCORE,
    HERO_MAX_TRIS,
    MAX_TEXTURE_PX,
    SKETCHFAB_MAX_FACES,
    SKETCHFAB_MIN_FACES,
    download_sketchfab_supercars,
)

logger = logging.getLogger("studio.stage2_assets")

PROP_MAX_TRIS = 1500
PROP_VLM_MIN_SCORE = 8.0
USER_AGENT = "SKGameStudioV6/1.0 (https://github.com/pocketagent98-ai/Game)"
POLYHAVEN_API = "https://api.polyhaven.com"


def _http_get_bytes(url: str, timeout_s: float = 90.0, headers: dict[str, str] | None = None) -> bytes:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urlrequest.Request(url, headers=req_headers)
    with urlrequest.urlopen(req, timeout=timeout_s) as resp:
        return resp.read()


def _http_get_json(url: str, timeout_s: float = 45.0, headers: dict[str, str] | None = None) -> Any:
    return json.loads(_http_get_bytes(url, timeout_s=timeout_s, headers=headers).decode("utf-8"))


# ---------------------------------------------------------------------------
# 1. Stage 1 Real Inputs Loader (Hugging Face Vault)
# ---------------------------------------------------------------------------
def load_stage1_inputs_from_hf(game_id: str, out_dir: Path) -> dict[str, Any]:
    s1_dir = out_dir / "stage1" / game_id
    s1_dir.mkdir(parents=True, exist_ok=True)
    vault = HFVaultV6()
    required_files = ("blueprint.json", "assets_plan.json", "replica_report.json")
    loaded: dict[str, Any] = {}
    downloaded_from_hf: list[str] = []

    for fname in required_files:
        local_path = s1_dir / fname
        remote_path = f"projects/{game_id}/stage1/{fname}"
        if not local_path.is_file():
            ok = vault.download_file(remote_path, local_path)
            if not ok or not local_path.is_file():
                raise RuntimeError(
                    f"Missing required Stage 1 input '{remote_path}' in Hugging Face Vault ({vault.repo_id}). Run Stage 1 first."
                )
            downloaded_from_hf.append(fname)
        loaded[fname] = json.loads(local_path.read_text(encoding="utf-8"))

    logger.info("[Stage2] Loaded Stage 1 inputs for '%s' (downloaded_from_hf=%d): %s", game_id, len(downloaded_from_hf), list(loaded.keys()))
    return {
        "blueprint": loaded["blueprint.json"],
        "assets_plan": loaded["assets_plan.json"],
        "replica_report": loaded["replica_report.json"],
        "downloaded_from_hf": downloaded_from_hf,
    }


# ---------------------------------------------------------------------------
# 2. Binary glTF 2.0 (.glb) Parser, glTF->GLB Packer & Shaded 4-View Renderer
# ---------------------------------------------------------------------------
def _mat4_identity() -> list[float]:
    return [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def _mat4_mul(a: list[float], b: list[float]) -> list[float]:
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            out[col * 4 + row] = sum(a[k * 4 + row] * b[col * 4 + k] for k in range(4))
    return out


def _mat4_from_trs(t: list[float] | None, r: list[float] | None, s: list[float] | None) -> list[float]:
    tx, ty, tz = (t or [0.0, 0.0, 0.0])[:3]
    qx, qy, qz, qw = (r or [0.0, 0.0, 0.0, 1.0])[:4]
    sx, sy, sz = (s or [1.0, 1.0, 1.0])[:3]
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    return [
        (1.0 - 2.0 * (yy + zz)) * sx, (2.0 * (xy + wz)) * sx, (2.0 * (xz - wy)) * sx, 0.0,
        (2.0 * (xy - wz)) * sy, (1.0 - 2.0 * (xx + zz)) * sy, (2.0 * (yz + wx)) * sy, 0.0,
        (2.0 * (xz + wy)) * sz, (2.0 * (yz - wx)) * sz, (1.0 - 2.0 * (xx + yy)) * sz, 0.0,
        tx, ty, tz, 1.0,
    ]


def _transform_point(m: list[float], x: float, y: float, z: float) -> tuple[float, float, float]:
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


def _read_accessor(gltf: dict[str, Any], bin_data: bytes, acc_idx: int) -> list[Any]:
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    byte_offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    count = int(acc["count"])
    fmt_map = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
    num_comp_map = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
    fmt_ch, comp_size = fmt_map[int(acc["componentType"])]
    n_comp = num_comp_map[acc["type"]]
    stride = int(bv.get("byteStride") or (comp_size * n_comp))
    unpack_fmt = "<" + (fmt_ch * n_comp)

    out: list[Any] = []
    for i in range(count):
        vals = struct.unpack_from(unpack_fmt, bin_data, byte_offset + i * stride)
        out.append(vals[0] if n_comp == 1 else vals)
    return out


def pack_gltf_dir_to_glb(gltf_path: Path, out_glb: Path, max_tex_px: int = MAX_TEXTURE_PX) -> Path:
    """Pack a Sketchfab glTF directory (`scene.gltf` + `scene.bin` + `textures/*`) into a single mobile `.glb` (textures <= 1024px)."""
    from PIL import Image  # type: ignore

    base_dir = gltf_path.parent
    gltf = json.loads(gltf_path.read_text(encoding="utf-8"))

    bin_blob = bytearray()
    buf_offsets: list[int] = []
    for buf in gltf.get("buffers", []):
        while len(bin_blob) % 4 != 0:
            bin_blob.append(0)
        buf_offsets.append(len(bin_blob))
        uri = str(buf.get("uri", ""))
        if uri.startswith("data:"):
            raw = base64.b64decode(uri.split(",", 1)[1])
        elif uri:
            raw = (base_dir / urlparse.unquote(uri)).read_bytes()
        else:
            raw = b""
        bin_blob.extend(raw)

    buffer_views = gltf.setdefault("bufferViews", [])
    for bv in buffer_views:
        b_idx = int(bv.get("buffer", 0))
        bv["byteOffset"] = int(bv.get("byteOffset", 0)) + (buf_offsets[b_idx] if b_idx < len(buf_offsets) else 0)
        bv["buffer"] = 0

    for img_obj in gltf.get("images", []):
        uri = img_obj.get("uri")
        if not uri:
            continue
        if str(uri).startswith("data:"):
            header, b64_part = str(uri).split(",", 1)
            img_raw = base64.b64decode(b64_part)
            mime = header.split(";")[0].replace("data:", "") or "image/png"
        else:
            img_file = base_dir / urlparse.unquote(str(uri))
            if not img_file.is_file():
                continue
            img_raw = img_file.read_bytes()
            ext = img_file.suffix.lower()
            mime = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/webp" if ext == ".webp" else "image/png")

        try:
            with Image.open(io.BytesIO(img_raw)) as im:
                if max(im.size) > max_tex_px:
                    im.thumbnail((max_tex_px, max_tex_px), Image.Resampling.LANCZOS)
                    out_bio = io.BytesIO()
                    has_alpha = im.mode in ("RGBA", "LA") or ("transparency" in im.info)
                    if has_alpha:
                        im.save(out_bio, format="PNG", optimize=True)
                        mime = "image/png"
                    else:
                        im.convert("RGB").save(out_bio, format="JPEG", quality=86, optimize=True)
                        mime = "image/jpeg"
                    img_raw = out_bio.getvalue()
        except Exception:
            pass

        while len(bin_blob) % 4 != 0:
            bin_blob.append(0)
        off = len(bin_blob)
        bin_blob.extend(img_raw)
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": off, "byteLength": len(img_raw)})
        img_obj.pop("uri", None)
        img_obj["bufferView"] = bv_idx
        img_obj["mimeType"] = mime

    while len(bin_blob) % 4 != 0:
        bin_blob.append(0)
    gltf["buffers"] = [{"byteLength": len(bin_blob)}]

    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_blob)
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    with out_glb.open("wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, total_len))
        fh.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        fh.write(json_bytes)
        fh.write(struct.pack("<II", len(bin_blob), 0x004E4942))
        fh.write(bin_blob)
    return out_glb


def inspect_glb_metrics(glb_path: Path) -> dict[str, Any]:
    raw = glb_path.read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        raise ValueError(f"Invalid GLB header in {glb_path}")
    version, _total_len = struct.unpack_from("<II", raw, 4)
    chunk_len, chunk_type = struct.unpack_from("<II", raw, 12)
    if chunk_type != 0x4E4F534A:
        raise ValueError(f"Missing JSON chunk in {glb_path}")
    gltf = json.loads(raw[20 : 20 + chunk_len].decode("utf-8"))

    accessors = gltf.get("accessors", [])
    triangles, vertices = 0, 0
    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            pos_idx = prim.get("attributes", {}).get("POSITION")
            if pos_idx is not None and pos_idx < len(accessors):
                vertices += int(accessors[pos_idx].get("count", 0))
            idx_acc = prim.get("indices")
            if idx_acc is not None and idx_acc < len(accessors):
                triangles += int(accessors[idx_acc].get("count", 0)) // 3
            elif pos_idx is not None and pos_idx < len(accessors):
                triangles += int(accessors[pos_idx].get("count", 0)) // 3

    return {
        "valid_glb": True,
        "gltf_version": version,
        "bytes": len(raw),
        "vertices": vertices,
        "triangles": triangles,
        "meshes": len(gltf.get("meshes", [])),
    }


def extract_glb_geometry(glb_path: Path) -> list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], tuple[int, int, int]]]:
    raw = glb_path.read_bytes()
    if len(raw) < 28 or raw[:4] != b"glTF":
        raise ValueError(f"Invalid GLB: {glb_path}")
    json_len, json_type = struct.unpack_from("<II", raw, 12)
    if json_type != 0x4E4F534A:
        raise ValueError(f"Missing JSON chunk in {glb_path}")
    gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8"))

    bin_off = 20 + json_len
    bin_data = b""
    if bin_off + 8 <= len(raw):
        bin_len, bin_type = struct.unpack_from("<II", raw, bin_off)
        if bin_type == 0x004E4942:
            bin_data = raw[bin_off + 8 : bin_off + 8 + bin_len]

    materials = gltf.get("materials", [])
    meshes = gltf.get("meshes", [])
    nodes = gltf.get("nodes", [])

    def get_mat_rgb(mat_idx: int | None) -> tuple[int, int, int]:
        if mat_idx is None or mat_idx >= len(materials):
            return (175, 195, 220)
        cf = materials[mat_idx].get("pbrMetallicRoughness", {}).get("baseColorFactor")
        if isinstance(cf, list) and len(cf) >= 3:
            return (
                max(25, min(255, int(float(cf[0]) * 255))),
                max(25, min(255, int(float(cf[1]) * 255))),
                max(25, min(255, int(float(cf[2]) * 255))),
            )
        return (175, 195, 220)

    world_tris: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], tuple[int, int, int]]] = []

    def visit_node(node_idx: int, parent_mat: list[float]) -> None:
        node = nodes[node_idx]
        local_mat = [float(x) for x in node["matrix"]] if ("matrix" in node and len(node["matrix"]) == 16) else _mat4_from_trs(node.get("translation"), node.get("rotation"), node.get("scale"))
        world_mat = _mat4_mul(parent_mat, local_mat)
        mesh_idx = node.get("mesh")
        if mesh_idx is not None and mesh_idx < len(meshes):
            for prim in meshes[mesh_idx].get("primitives", []):
                pos_acc = prim.get("attributes", {}).get("POSITION")
                if pos_acc is None:
                    continue
                positions = _read_accessor(gltf, bin_data, pos_acc)
                rgb = get_mat_rgb(prim.get("material"))
                idx_acc = prim.get("indices")
                indices = _read_accessor(gltf, bin_data, idx_acc) if idx_acc is not None else list(range(len(positions)))
                for i in range(0, len(indices) - 2, 3):
                    a, b, c = indices[i], indices[i + 1], indices[i + 2]
                    if a < len(positions) and b < len(positions) and c < len(positions):
                        world_tris.append((_transform_point(world_mat, *positions[a]), _transform_point(world_mat, *positions[b]), _transform_point(world_mat, *positions[c]), rgb))
        for child in node.get("children", []):
            visit_node(int(child), world_mat)

    scenes = gltf.get("scenes", [])
    scene_idx = int(gltf.get("scene", 0))
    if scenes and scene_idx < len(scenes):
        for root_n in scenes[scene_idx].get("nodes", []):
            visit_node(int(root_n), _mat4_identity())
    elif nodes:
        for i in range(len(nodes)):
            visit_node(i, _mat4_identity())

    if not world_tris:
        raise ValueError(f"No renderable triangles extracted from {glb_path}")
    return world_tris


def render_4view_glb_png(glb_path: Path, out_png: Path, title: str) -> dict[str, Any]:
    from PIL import Image, ImageDraw  # type: ignore

    tris = extract_glb_geometry(glb_path)
    xs = [p[0] for t in tris for p in t[:3]]
    ys = [p[1] for t in tris for p in t[:3]]
    zs = [p[2] for t in tris for p in t[:3]]
    cx, cy, cz = (min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5, (min(zs) + max(zs)) * 0.5
    span = max(0.01, max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)))

    W, H, half = 1024, 1024, 512
    scale = 360.0 / span
    img = Image.new("RGB", (W, H), (235, 240, 248))
    draw = ImageDraw.Draw(img)
    lx, ly, lz = 0.45, 0.78, 0.42
    llen = math.sqrt(lx * lx + ly * ly + lz * lz)
    lx, ly, lz = lx / llen, ly / llen, lz / llen

    def cam_iso(x: float, y: float, z: float) -> tuple[float, float, float]:
        cyw, syw = math.cos(0.66), math.sin(0.66)
        cpt, spt = math.cos(0.42), math.sin(0.42)
        rx = x * cyw - z * syw
        rz = x * syw + z * cyw
        return (rx, -(y * cpt - rz * spt), y * spt + rz * cpt)

    views = [
        ("FRONT", 0, 0, lambda x, y, z: (x, -y, z)),
        ("SIDE", half, 0, lambda x, y, z: (z, -y, -x)),
        ("BACK", 0, half, lambda x, y, z: (-x, -y, -z)),
        ("3/4 ISO", half, half, cam_iso),
    ]

    for label, ox, oy, proj in views:
        draw.rectangle([ox + 6, oy + 6, ox + half - 6, oy + half - 6], fill=(244, 247, 252), outline=(140, 155, 178), width=2)
        draw.text((ox + 18, oy + 14), f"{title} — {label}", fill=(30, 42, 62))
        render_list: list[tuple[float, list[tuple[float, float]], tuple[int, int, int], tuple[int, int, int]]] = []
        for pa, pb, pc, rgb in tris:
            ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
            vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
            if nlen > 1e-9:
                nx, ny, nz = nx / nlen, ny / nlen, nz / nlen
            shade = 0.38 + 0.62 * abs(nx * lx + ny * ly + nz * lz)
            p0 = proj(pa[0] - cx, pa[1] - cy, pa[2] - cz)
            p1 = proj(pb[0] - cx, pb[1] - cy, pb[2] - cz)
            p2 = proj(pc[0] - cx, pc[1] - cy, pc[2] - cz)
            pts = [
                (ox + half * 0.5 + p0[0] * scale, oy + half * 0.52 + p0[1] * scale),
                (ox + half * 0.5 + p1[0] * scale, oy + half * 0.52 + p1[1] * scale),
                (ox + half * 0.5 + p2[0] * scale, oy + half * 0.52 + p2[1] * scale),
            ]
            fill_c = (max(15, min(255, int(rgb[0] * shade))), max(15, min(255, int(rgb[1] * shade))), max(15, min(255, int(rgb[2] * shade))))
            edge_c = (max(10, int(fill_c[0] * 0.72)), max(10, int(fill_c[1] * 0.72)), max(10, int(fill_c[2] * 0.72)))
            render_list.append(((p0[2] + p1[2] + p2[2]) / 3.0, pts, fill_c, edge_c))
        render_list.sort(key=lambda item: item[0])
        for _d, pts, fill_c, edge_c in render_list:
            draw.polygon(pts, fill=fill_c, outline=edge_c)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, format="PNG")
    return {"rendered": True, "size_px": [W, H], "engine": "glb_lambert_4view_pillow", "bytes": out_png.stat().st_size}


# ---------------------------------------------------------------------------
# 3. Real CC0 1K PBR Textures & HDRI Sky (Poly Haven Public API)
# ---------------------------------------------------------------------------
def _pick_polyhaven_asset(asset_type: str, categories: list[str], preferred_keywords: list[str]) -> tuple[str, dict[str, Any]]:
    for cat in categories:
        try:
            data = _http_get_json(f"{POLYHAVEN_API}/assets?t={asset_type}&c={cat}", timeout_s=30.0)
            if isinstance(data, dict) and data:
                for kw in preferred_keywords:
                    for aid, meta in data.items():
                        if kw in aid.lower():
                            return aid, meta
                first_id = next(iter(data.keys()))
                return first_id, data[first_id]
        except Exception as exc:
            logger.warning("[PolyHaven] Category query failed (%s/%s): %s", asset_type, cat, exc)
    raise RuntimeError(f"Poly Haven API returned no assets for type={asset_type} categories={categories}")


def _extract_map_1k_url(files_json: dict[str, Any], map_keys: list[str]) -> tuple[str, str]:
    for mk in map_keys:
        node = files_json.get(mk)
        if not isinstance(node, dict):
            continue
        res_node = node.get("1k")
        if not isinstance(res_node, dict):
            continue
        for fmt in ("jpg", "png"):
            fmt_node = res_node.get(fmt)
            if isinstance(fmt_node, dict) and fmt_node.get("url"):
                return str(fmt_node["url"]), fmt
    raise RuntimeError(f"Could not find 1k jpg/png URL for maps {map_keys}")


def download_polyhaven_1k_pbr_and_hdri(textures_dir: Path) -> list[dict[str, Any]]:
    from PIL import Image  # type: ignore

    textures_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []

    for slot_name, cats, keywords in [
        ("road_asphalt", ["asphalt", "road", "ground"], ["asphalt", "road", "tarmac"]),
        ("barrier_concrete", ["concrete", "metal"], ["concrete", "metal", "wall"]),
    ]:
        asset_id, _meta = _pick_polyhaven_asset("textures", cats, keywords)
        files_json = _http_get_json(f"{POLYHAVEN_API}/files/{asset_id}", timeout_s=30.0)
        slot_dir = textures_dir / slot_name
        slot_dir.mkdir(parents=True, exist_ok=True)

        downloaded_maps: dict[str, Any] = {}
        for map_role, keys in [("albedo", ["Diffuse", "diffuse", "albedo"]), ("normal", ["nor_gl", "Normal", "nor_dx"]), ("roughness", ["Rough", "rough", "arm"])]:
            url, ext = _extract_map_1k_url(files_json, keys)
            raw = _http_get_bytes(url, timeout_s=60.0)
            dest = slot_dir / f"{slot_name}_{map_role}_1k.{ext}"
            dest.write_bytes(raw)
            with Image.open(dest) as im:
                w, h = im.size
            if w > MAX_TEXTURE_PX or h > MAX_TEXTURE_PX:
                raise RuntimeError(f"Texture {dest.name} exceeded 1K mobile budget: {w}x{h} > {MAX_TEXTURE_PX}px!")
            downloaded_maps[map_role] = {"file": f"textures_pbr/{slot_name}/{dest.name}", "width": w, "height": h, "bytes": len(raw)}
            logger.info("[PolyHaven 1K PBR] %s/%s (%s) -> %dx%d (%.1f KB)", slot_name, map_role, asset_id, w, h, len(raw) / 1024.0)

        results.append({
            "id": slot_name,
            "type": "pbr_texture_set_1k",
            "polyhaven_id": asset_id,
            "source_name": f"Poly Haven CC0 ({asset_id})",
            "source_url": f"https://polyhaven.com/a/{asset_id}",
            "license": "CC0 1.0 Universal (Poly Haven)",
            "maps": downloaded_maps,
            "max_dimension_px": max(max(m["width"], m["height"]) for m in downloaded_maps.values()),
            "budget_pass": True,
        })

    hdri_id, _ = _pick_polyhaven_asset("hdris", ["skies", "outdoor", "day"], ["sky", "sun", "road", "clear"])
    hdri_files = _http_get_json(f"{POLYHAVEN_API}/files/{hdri_id}", timeout_s=30.0)
    hdri_1k = hdri_files.get("hdri", {}).get("1k", {})
    hdri_node = hdri_1k.get("hdr") or hdri_1k.get("exr")
    if not isinstance(hdri_node, dict) or not hdri_node.get("url"):
        raise RuntimeError(f"Poly Haven HDRI '{hdri_id}' missing 1k .hdr URL")
    hdri_ext = "hdr" if hdri_1k.get("hdr") else "exr"
    hdri_bytes = _http_get_bytes(str(hdri_node["url"]), timeout_s=60.0)
    if len(hdri_bytes) < 50_000:
        raise RuntimeError(f"Poly Haven HDRI '{hdri_id}' download too small ({len(hdri_bytes)} bytes)")
    hdri_dest = textures_dir / f"sky_racing_1k.{hdri_ext}"
    hdri_dest.write_bytes(hdri_bytes)
    logger.info("[PolyHaven 1K HDRI] %s -> %s (%.1f KB)", hdri_id, hdri_dest.name, len(hdri_bytes) / 1024.0)
    results.append({
        "id": "sky_racing_1k",
        "type": "hdri_sky_1k",
        "polyhaven_id": hdri_id,
        "source_name": f"Poly Haven CC0 HDRI ({hdri_id})",
        "source_url": f"https://polyhaven.com/a/{hdri_id}",
        "license": "CC0 1.0 Universal (Poly Haven)",
        "file": f"textures_pbr/{hdri_dest.name}",
        "bytes": len(hdri_bytes),
        "budget_pass": True,
    })
    return results


# ---------------------------------------------------------------------------
# 4. Real `wrong-nebula/sculta` Offline Track Props ONLY (strictly in /tmp)
# ---------------------------------------------------------------------------
def build_sculta_racing_props(sculta_tmp: Path, assets_3d_dir: Path, previews_dir: Path) -> list[dict[str, Any]]:
    sculta_bin = shutil.which("sculta")
    if not sculta_bin:
        raise RuntimeError("Real `sculta` binary not found in PATH (ZERO fallback allowed).")

    prop_scripts = [
        ("prop_neon_boost_pad", "Beveled low-profile street racing neon boost pad with recessed center emitter channel and dual side rails",
         'units("mm")\nbase = box(2400, 3200, 140) | bevel("vertical", 140, segs=2)\nchannel = box(1300, 2600, 120) | translate(0, 0, 70)\npad = base | cut(channel)\npad\n'),
        ("prop_beveled_ramp", "Stepped chamfered racing stunt launch pad with twin wheel-guide ridges and recessed anchor ports",
         'units("mm")\ndeck = box(2600, 3800, 320) | bevel("vertical", 120, segs=2)\nupper = box(2200, 2400, 260) | bevel("vertical", 90, segs=2) | translate(0, 500, 260)\ncrest = box(1800, 1200, 220) | bevel("vertical", 70, segs=2) | translate(0, 1000, 480)\nramp = deck | union(upper) | union(crest) | cut(cyl(180, 900))\nramp\n'),
        ("prop_track_arch_barrier", "Modular beveled street racing jersey barrier with recessed reflector slots and twin stabilizer feet",
         'units("mm")\nwall = box(2400, 620, 900) | bevel("vertical", 90, segs=2)\ncap = box(2300, 360, 220) | bevel("vertical", 60, segs=2) | translate(0, 0, 520)\nslot = box(1600, 700, 180) | translate(0, 0, 180)\nbarrier = wall | union(cap) | cut(slot)\nbarrier\n'),
    ]

    results: list[dict[str, Any]] = []
    for prop_id, desc, script_body in prop_scripts:
        pipe_file = sculta_tmp / f"{prop_id}.pipe"
        pipe_file.write_text(script_body, encoding="utf-8")
        out_glb = assets_3d_dir / f"{prop_id}.glb"
        native_png = previews_dir / f"sculta_native_{prop_id}.png"

        attempts: list[tuple[list[str], str | None]] = [
            ([sculta_bin, "eval", "--strict", "--out", str(out_glb), "--render", str(native_png)], script_body),
            ([sculta_bin, "eval", "--strict", "--out", str(out_glb), "--render", str(native_png), str(pipe_file)], None),
            ([sculta_bin, "eval", "--out", str(out_glb), "--render", str(native_png)], script_body),
            ([sculta_bin, "eval", "--out", str(out_glb), str(pipe_file)], None),
        ]

        succeeded_cmd, last_err = "", ""
        for cmd, stdin_data in attempts:
            out_glb.unlink(missing_ok=True)
            proc = subprocess.run(cmd, input=stdin_data, capture_output=True, text=True, timeout=45, check=False, cwd=str(sculta_tmp))
            if proc.returncode == 0 and out_glb.is_file() and out_glb.stat().st_size > 200:
                succeeded_cmd = " ".join(cmd[:6])
                break
            last_err = f"rc={proc.returncode} stderr={(proc.stderr or '').strip()[:260]}"

        if not succeeded_cmd or not out_glb.is_file():
            raise RuntimeError(f"Real `sculta` failed to export {prop_id}.glb: {last_err}")

        metrics = inspect_glb_metrics(out_glb)
        logger.info("[Sculta] %s | %d tris | %d verts | %.1f KB", prop_id, metrics["triangles"], metrics["vertices"], metrics["bytes"] / 1024.0)
        if metrics["triangles"] < 16 or metrics["triangles"] > PROP_MAX_TRIS:
            raise RuntimeError(f"Sculta prop {prop_id} failed triangle budget: {metrics['triangles']} tris")

        results.append({
            "id": prop_id,
            "category": "sculta_prop",
            "description": desc,
            "file": f"assets_3d/{prop_id}.glb",
            "source_name": "wrong-nebula/sculta (offline /tmp export)",
            "sculta_command": succeeded_cmd,
            "sculta_native_render": f"previews_4view/{native_png.name}" if native_png.is_file() and native_png.stat().st_size > 1000 else None,
            "license": "Original Studio Geometry (0% GPL binary/source in output)",
            "triangles": metrics["triangles"],
            "vertices": metrics["vertices"],
            "poly_limit": PROP_MAX_TRIS,
            "poly_budget_pass": metrics["triangles"] <= PROP_MAX_TRIS,
            "bytes": metrics["bytes"],
        })
    return results


def judge_prop_4view_with_vlm(router: StudioRouterV6, prop: dict[str, Any], preview_png: Path) -> dict[str, Any]:
    prompt = (
        f"You are a Lead 3D Technical Artist auditing a 4-view render of mobile racing track prop '{prop['id']}'.\n"
        f"Expected: {prop['description']}.\n"
        f"Triangle count: {prop['triangles']} (budget <= {prop['poly_limit']}).\n"
        "Reject if plain unmodeled cube, empty, or broken mesh. Score 8.0-10.0 for clean beveled/stepped hard-surface racing geometry.\n"
        'Return STRICT JSON ONLY: {"score": 9.0, "is_plain_box": false, "is_broken_mesh": false, "verdict": "PASS", "notes": "1-sentence audit"}'
    )
    v, model_used = router.generate_vision_json(prompt, preview_png, max_tokens=512)
    score = float(v.get("score", 0.0))
    is_box = bool(v.get("is_plain_box", False))
    is_broken = bool(v.get("is_broken_mesh", False))
    verdict = str(v.get("verdict", "REJECT")).upper()
    passed = (not is_box) and (not is_broken) and score >= PROP_VLM_MIN_SCORE and verdict == "PASS"
    logger.info("[Prop VLM] %s -> %.2f/10 | verdict=%s | %s", prop["id"], score, "PASS" if passed else "REJECT", str(v.get("notes", ""))[:120])
    return {"score": round(score, 2), "is_plain_box": is_box, "is_broken_mesh": is_broken, "verdict": "PASS" if passed else "REJECT", "model_used": model_used, "notes": str(v.get("notes", "")), "passed": passed}


# ---------------------------------------------------------------------------
# 5. Credits & Stage 2 Master Runner
# ---------------------------------------------------------------------------
def _write_credits_md(stage_dir: Path, cars: list[dict[str, Any]], pbr_assets: list[dict[str, Any]], bgm_info: dict[str, Any], sfx_pack: list[dict[str, Any]]) -> None:
    lines = ["# Third-Party Asset Credits & Attribution (`race_master_original`)", "", "## 3D Vehicles (Sketchfab CC0 / CC-BY)", ""]
    for c in cars:
        lines.append(f"- **{c['id']}** — *[{c['model_name']}]({c['source_url']})* by **{c['creator']}** ({c['license']}) — `{c['triangles']:,} tris`")
    lines.extend(["", "## 1K PBR Textures & HDRI Sky (Poly Haven CC0)", ""])
    for p in pbr_assets:
        lines.append(f"- **{p['id']}** — *[{p['source_name']}]({p['source_url']})* ({p['license']})")
    lines.extend(["", "## Racing Soundtrack & SFX", "", f"- **bgm_main** — *[{bgm_info['model']}]({bgm_info.get('source_url', '')})* ({bgm_info['license']})"])
    for s in sfx_pack:
        lines.append(f"- **{s['id']}** — {s.get('source', 'SK Studio SFX')} ({s.get('license', 'CC0')})")
    lines.append("")
    (stage_dir / "CREDITS.md").write_text("\n".join(lines), encoding="utf-8")


def run_stage2(game_id: str, blueprint_path: Path | None, out_dir: Path, *, upload_hf: bool = True) -> dict[str, Any]:
    s1_inputs = load_stage1_inputs_from_hf(game_id, out_dir)
    blueprint = s1_inputs["blueprint"]

    stage_dir = out_dir / "stage2" / game_id
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    assets_3d_dir, textures_dir, previews_dir, audio_dir = (
        stage_dir / "assets_3d",
        stage_dir / "textures_pbr",
        stage_dir / "previews_4view",
        stage_dir / "audio",
    )
    for d in (assets_3d_dir, textures_dir, previews_dir, audio_dir):
        d.mkdir(parents=True, exist_ok=True)

    sculta_tmp = Path(tempfile.mkdtemp(prefix=f"sk_v6_sculta_{game_id}_"))
    dl_tmp = Path(tempfile.mkdtemp(prefix=f"sk_stage2_dl_{game_id}_"))
    router = StudioRouterV6()

    try:
        logger.info("[Stage2] 1/6 Searching & VLM-filtering sleek supercars on Sketchfab Data API v3...")
        sketchfab_cars = download_sketchfab_supercars(router, dl_tmp, assets_3d_dir, previews_dir)

        logger.info("[Stage2] 2/6 Downloading real CC0 1K PBR textures & HDRI sky (Poly Haven)...")
        pbr_assets = download_polyhaven_1k_pbr_and_hdri(textures_dir)

        logger.info("[Stage2] 3/6 Exporting >= 3 custom racing track props via real `wrong-nebula/sculta` CLI...")
        sculta_props = build_sculta_racing_props(sculta_tmp, assets_3d_dir, previews_dir)

        logger.info("[Stage2] 4/6 Rendering 4-view PNGs & VLM-gating Sculta track props...")
        vlm_rejected: list[str] = []
        for prop in sculta_props:
            glb_file = stage_dir / prop["file"]
            preview_png = previews_dir / f"4view_{prop['id']}.png"
            prop["preview_4view"] = f"previews_4view/{preview_png.name}"
            prop["view_check"] = render_4view_glb_png(glb_file, preview_png, title=prop["id"])
            vlm = judge_prop_4view_with_vlm(router, prop, preview_png)
            prop["vlm_audit"] = vlm
            if not vlm["passed"]:
                vlm_rejected.append(f"{prop['id']} ({vlm['score']}/10)")
        if vlm_rejected:
            raise RuntimeError(f"Sculta prop VLM gate REJECTED: {vlm_rejected}")

        logger.info("[Stage2] 5/6 Generating & Audio-Judging 138 BPM racing BGM and realistic SFX pack...")
        bgm_info = generate_and_verify_racing_bgm(router, audio_dir, dl_tmp, bpm=138)
        sfx_pack = build_and_verify_racing_sfx_pack(router, audio_dir, dl_tmp)

        godot_remaining = {
            "game_id": game_id,
            "genre": blueprint.get("genre", "racing_3d"),
            "engine_target": "Godot 4.8 (gl_compatibility)",
            "godot_native_items": [
                {"id": "wheel_rotation_steering_rig", "type": "Node3D/MeshInstance3D Script", "rule": "Spin all 4 wheels proportional to forward velocity + front-wheel steering yaw up to +/-28 deg."},
                {"id": "drift_smoke_vfx", "type": "CPUParticles3D", "rule": "Pooled rear-tire drift smoke puffs triggered when lateral slip angle > 12 deg."},
                {"id": "nitro_flame_speedlines_shader", "type": "ShaderMaterial", "rule": "Dual exhaust nitro flame cones + screen-edge speedlines & FOV kick during boost."},
                {"id": "spline_road_generator", "type": "Path3D + Procedural ArrayMesh", "rule": "Smooth banked racing track ribbon mapped with Poly Haven 1K road_asphalt PBR set."},
                {"id": "hdri_world_environment", "type": "WorldEnvironment + PanoramaSkyMaterial", "rule": "Load textures_pbr/sky_racing_1k.hdr + 1 DirectionalLight3D (NO SSAO/SSR for 60 FPS mobile)."},
                {"id": "responsive_racing_hud", "type": "CanvasLayer/Control", "rule": "One-thumb drag steering + speedometer, lap counter, nitro bar, safe-area 16:9 & 20:9."},
            ],
        }
        (stage_dir / "godot_remaining_assets.json").write_text(json.dumps(godot_remaining, indent=2), encoding="utf-8")

        licenses_entries: list[dict[str, Any]] = []
        for c in sketchfab_cars:
            licenses_entries.append({"asset": c["file"], "model_name": c["model_name"], "creator": c["creator"], "source": c["source_url"], "license": c["license"], "verified": True})
        for p in sculta_props:
            licenses_entries.append({"asset": p["file"], "source": p["source_name"], "license": p["license"], "verified": True})
        for p in pbr_assets:
            licenses_entries.append({"asset": p["id"], "source": p["source_url"], "license": p["license"], "verified": True})
        licenses_entries.append({"asset": bgm_info["mp3_file"], "source": bgm_info.get("source_url", bgm_info["engine"]), "license": bgm_info["license"], "verified": True})
        for s in sfx_pack:
            licenses_entries.append({"asset": s["file"], "source": s.get("source", "SK Studio SFX"), "license": s.get("license", "CC0"), "verified": True})

        (stage_dir / "licenses_manifest.json").write_text(
            json.dumps({"gpl_binaries_in_output": 0, "gpl_source_in_output": 0, "kenney_toy_cars_used": 0, "assets": licenses_entries}, indent=2),
            encoding="utf-8",
        )
        _write_credits_md(stage_dir, sketchfab_cars, pbr_assets, bgm_info, sfx_pack)

        stage2_manifest: dict[str, Any] = {
            "stage": "stage2",
            "status": "PASS",
            "game_id": game_id,
            "kenney_toy_cars_removed": True,
            "stage1_inputs_loaded": list(s1_inputs["downloaded_from_hf"]),
            "mobile_budget": {
                "sketchfab_face_range": [SKETCHFAB_MIN_FACES, SKETCHFAB_MAX_FACES],
                "hero_max_triangles": HERO_MAX_TRIS,
                "prop_max_triangles": PROP_MAX_TRIS,
                "max_texture_px": MAX_TEXTURE_PX,
                "car_vlm_min_score": CAR_VLM_MIN_SCORE,
                "all_vlm_passed": True,
                "all_audio_judges_passed": True,
            },
            "sketchfab_supercars": sketchfab_cars,
            "sculta_props": sculta_props,
            "pbr_textures_and_hdri": pbr_assets,
            "bgm": bgm_info,
            "sfx_pack": sfx_pack,
            "gpl_binaries_in_output": 0,
            "credits_file": "CREDITS.md",
            "godot_remaining_assets_file": "godot_remaining_assets.json",
            "licenses_manifest_file": "licenses_manifest.json",
        }
        (stage_dir / "stage2_manifest.json").write_text(json.dumps(stage2_manifest, indent=2), encoding="utf-8")

        logger.info("[Stage2] 6/6 Uploading & replacing Stage 2 verified outputs on HF Vault projects/%s/stage2/...", game_id)
        hf_result: dict[str, Any] = {"uploaded": False, "skipped": not upload_hf}
        if upload_hf:
            vault = HFVaultV6()
            hf_result = vault.upload_folder(
                stage_dir,
                f"projects/{game_id}/stage2",
                f"stage2({game_id}): replace toy cars/drone with Sketchfab VLM>=8.5 supercars & Audio-Judged 138 BPM BGM/SFX",
                delete_patterns="*",
            )
            if not hf_result.get("uploaded"):
                raise RuntimeError(f"HF Vault upload failed for Stage 2: {hf_result}")
            uploaded_file_count = sum(1 for f in stage_dir.rglob("*") if f.is_file())
            hf_result["files_uploaded"] = uploaded_file_count
            logger.info("[Stage2 HF] Replaced & uploaded %d files to %s/projects/%s/stage2", uploaded_file_count, hf_result.get("repo_id", ""), game_id)
        stage2_manifest["hf_checkpoint"] = hf_result
        (stage_dir / "stage2_manifest.json").write_text(json.dumps(stage2_manifest, indent=2), encoding="utf-8")

    finally:
        shutil.rmtree(sculta_tmp, ignore_errors=True)
        shutil.rmtree(dl_tmp, ignore_errors=True)
        logger.info("[Stage2 Cleanup] /tmp wiped: sculta_deleted=%s | dl_deleted=%s", not sculta_tmp.exists(), not dl_tmp.exists())

    stage2_manifest["tmp_cleanup_verified"] = (not sculta_tmp.exists()) and (not dl_tmp.exists())
    return stage2_manifest
