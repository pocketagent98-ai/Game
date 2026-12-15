"""Mobile GLB Optimizer & 4-View Renderer for SK Game Studio Stage 2.

Upgraded Production Rules:
- Sharp >= 512px textures (NO blurry 256px/192px downscale!)
- Texture ladder: 1024px q82 -> 1024px q78 -> 768px q78 -> 512px q80 -> 512px q75
- Car target: 0.8–1.5 MB (target_max_kb=1500.0), <= 15,000 tris
- Includes clean Lambert-shaded 4-view GLB PNG renderer for Gemini Vision audits
"""

from __future__ import annotations

import io
import json
import math
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from PIL import Image, ImageDraw

GLB_MAGIC = 0x46546C67  # b"glTF"
CHUNK_JSON = 0x4E4F534A  # b"JSON"
CHUNK_BIN = 0x004E4942   # b"BIN\0"


def _pad4(data: bytes, pad_byte: bytes = b"\x00") -> bytes:
    rem = len(data) % 4
    return data if rem == 0 else data + pad_byte * (4 - rem)


def parse_glb(path: Path) -> Tuple[Dict[str, Any], bytes]:
    raw = path.read_bytes()
    if len(raw) < 20:
        raise ValueError(f"GLB too small: {path}")
    magic, version, _length = struct.unpack_from("<III", raw, 0)
    if magic != GLB_MAGIC or version != 2:
        raise ValueError(f"Invalid GLB header in {path}")
    offset = 12
    gltf_json: Dict[str, Any] = {}
    bin_chunk = b""
    while offset + 8 <= len(raw):
        chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
        offset += 8
        chunk_data = raw[offset : offset + chunk_len]
        offset += chunk_len
        if chunk_type == CHUNK_JSON:
            gltf_json = json.loads(chunk_data.decode("utf-8").strip("\x00 "))
        elif chunk_type == CHUNK_BIN:
            bin_chunk = chunk_data
    return gltf_json, bin_chunk


def write_glb(path: Path, gltf_json: Dict[str, Any], bin_chunk: bytes) -> None:
    bin_padded = _pad4(bin_chunk, b"\x00")
    if gltf_json.get("buffers"):
        gltf_json["buffers"][0]["byteLength"] = len(bin_padded)
        gltf_json["buffers"][0].pop("uri", None)
    json_bytes = _pad4(json.dumps(gltf_json, separators=(",", ":")).encode("utf-8"), b" ")
    total_len = 12 + 8 + len(json_bytes) + (8 + len(bin_padded) if bin_padded else 0)
    out = bytearray()
    out += struct.pack("<III", GLB_MAGIC, 2, total_len)
    out += struct.pack("<II", len(json_bytes), CHUNK_JSON)
    out += json_bytes
    if bin_padded:
        out += struct.pack("<II", len(bin_padded), CHUNK_BIN)
        out += bin_padded
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))


def count_glb_triangles(gltf_json: Dict[str, Any]) -> int:
    accessors = gltf_json.get("accessors", [])
    total = 0
    for mesh in gltf_json.get("meshes", []):
        for prim in mesh.get("primitives", []):
            mode = prim.get("mode", 4)
            if "indices" in prim and prim["indices"] < len(accessors):
                cnt = int(accessors[prim["indices"]].get("count", 0))
            else:
                pos_idx = prim.get("attributes", {}).get("POSITION")
                cnt = int(accessors[pos_idx].get("count", 0)) if pos_idx is not None and pos_idx < len(accessors) else 0
            if mode == 4:
                total += cnt // 3
            elif mode in (5, 6):
                total += max(0, cnt - 2)
    return total


def inspect_glb(path: Path) -> Dict[str, Any]:
    gltf_json, bin_chunk = parse_glb(path)
    size_bytes = path.stat().st_size
    max_tex_dim = 0
    bvs = gltf_json.get("bufferViews", [])
    for img in gltf_json.get("images", []):
        bv_idx = img.get("bufferView")
        if bv_idx is not None and bv_idx < len(bvs):
            bv = bvs[bv_idx]
            start = int(bv.get("byteOffset", 0))
            length = int(bv.get("byteLength", 0))
            try:
                with Image.open(io.BytesIO(bin_chunk[start : start + length])) as im:
                    max_tex_dim = max(max_tex_dim, max(im.size))
            except Exception:
                pass
    return {
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024.0, 1),
        "triangles": count_glb_triangles(gltf_json),
        "images": len(gltf_json.get("images", [])),
        "meshes": len(gltf_json.get("meshes", [])),
        "max_tex_px": max_tex_dim,
    }


def _has_meaningful_alpha(img: Image.Image) -> bool:
    if img.mode not in ("RGBA", "LA", "PA"):
        return False
    rgba = img.convert("RGBA")
    alpha = rgba.getchannel("A")
    extrema = alpha.getextrema()
    return extrema is not None and extrema[0] < 245


def _reencode_glb_textures(
    gltf_json: Dict[str, Any],
    bin_chunk: bytes,
    max_dim: int,
    jpeg_quality: int,
) -> Tuple[Dict[str, Any], bytes]:
    images = gltf_json.get("images", [])
    bvs = gltf_json.get("bufferViews", [])
    if not images or not bvs:
        return gltf_json, bin_chunk

    new_json = json.loads(json.dumps(gltf_json))
    img_bv_indices = {img["bufferView"] for img in new_json.get("images", []) if "bufferView" in img}

    new_bin = bytearray()
    old_to_new_bv: Dict[int, Tuple[int, int]] = {}

    for idx, bv in enumerate(new_json.get("bufferViews", [])):
        if bv.get("buffer", 0) != 0:
            continue
        start = int(bv.get("byteOffset", 0))
        length = int(bv.get("byteLength", 0))
        slice_bytes = bin_chunk[start : start + length]
        if idx in img_bv_indices:
            try:
                im = Image.open(io.BytesIO(slice_bytes))
                im.load()
                if max(im.size) > max_dim:
                    im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                if _has_meaningful_alpha(im):
                    im.convert("RGBA").save(buf, format="PNG", optimize=True, compress_level=9)
                    new_mime = "image/png"
                else:
                    im.convert("RGB").save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
                    new_mime = "image/jpeg"
                encoded = buf.getvalue()
                if len(encoded) < len(slice_bytes) or max(im.size) <= max_dim:
                    slice_bytes = encoded
                    for img in new_json.get("images", []):
                        if img.get("bufferView") == idx:
                            img["mimeType"] = new_mime
            except Exception:
                pass
        while len(new_bin) % 4 != 0:
            new_bin.append(0)
        new_offset = len(new_bin)
        new_bin.extend(slice_bytes)
        old_to_new_bv[idx] = (new_offset, len(slice_bytes))

    for idx, (off, ln) in old_to_new_bv.items():
        new_json["bufferViews"][idx]["byteOffset"] = off
        new_json["bufferViews"][idx]["byteLength"] = ln

    if new_json.get("buffers"):
        new_json["buffers"][0]["byteLength"] = len(new_bin)
    return new_json, bytes(new_bin)


def _try_gltf_transform_weld(in_path: Path, out_path: Path) -> bool:
    if not shutil.which("npx"):
        return False
    cmd = ["npx", "-y", "@gltf-transform/cli", "weld", str(in_path), str(out_path)]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        return res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 2048
    except Exception:
        return False


def _try_gltf_transform_simplify(in_path: Path, out_path: Path, ratio: float, err_tol: str | None = None) -> bool:
    if not shutil.which("npx"):
        return False
    ratio_clamped = max(0.05, min(0.95, ratio))
    if err_tol is None:
        err_tol = "0.025" if ratio_clamped < 0.35 else "0.012"
    cmd = [
        "npx", "-y", "@gltf-transform/cli", "simplify",
        str(in_path), str(out_path),
        "--ratio", f"{ratio_clamped:.3f}",
        "--error", err_tol,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=110)
        return res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 2048
    except Exception:
        return False


def _try_gltf_transform_prune(in_path: Path, out_path: Path) -> bool:
    if not shutil.which("npx"):
        return False
    cmd = ["npx", "-y", "@gltf-transform/cli", "prune", str(in_path), str(out_path)]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 2048
    except Exception:
        return False


def optimize_glb_mobile(
    in_path: Path,
    out_path: Path,
    target_max_kb: float = 1500.0,
    max_tris: int = 15000,
    min_tex_px: int = 512,
) -> Dict[str, Any]:
    """Optimize a GLB model while strictly keeping textures sharp (>= min_tex_px, default 512px)."""
    raw_info = inspect_glb(in_path)
    work_dir = Path(tempfile.mkdtemp(prefix="glb_opt_"))
    try:
        current = work_dir / "stage0.glb"
        shutil.copy2(in_path, current)

        pruned = work_dir / "pruned.glb"
        if _try_gltf_transform_prune(current, pruned):
            current = pruned

        cur_info = inspect_glb(current)
        if cur_info["triangles"] > max_tris:
            welded = work_dir / "welded.glb"
            if _try_gltf_transform_weld(current, welded):
                current = welded
                cur_info = inspect_glb(current)
            for pass_idx, err_tol in enumerate(("0.015", "0.06", "0.22")):
                if cur_info["triangles"] <= max_tris:
                    break
                ratio = (max_tris * 0.88) / float(cur_info["triangles"])
                simplified = work_dir / f"simplified_{pass_idx}.glb"
                if _try_gltf_transform_simplify(current, simplified, ratio, err_tol=err_tol):
                    simp_info = inspect_glb(simplified)
                    if 0 < simp_info["triangles"] < cur_info["triangles"]:
                        current = simplified
                        cur_info = simp_info

        gltf_json, bin_chunk = parse_glb(current)
        # Strict sharp-texture ladder: NEVER drops below 512px!
        ladder = [
            (1024, 82),
            (1024, 78),
            (768, 78),
            (512, 80),
            (512, 75),
        ]
        ladder = [(d, q) for d, q in ladder if d >= min_tex_px]
        applied_step = "raw"
        best_path = current
        best_kb = current.stat().st_size / 1024.0

        if best_kb > target_max_kb or len(gltf_json.get("images", [])) > 0:
            for max_dim, q in ladder:
                cand_json, cand_bin = _reencode_glb_textures(gltf_json, bin_chunk, max_dim, q)
                cand_path = work_dir / f"tex_{max_dim}_q{q}.glb"
                write_glb(cand_path, cand_json, cand_bin)
                cand_kb = cand_path.stat().st_size / 1024.0
                if cand_kb < best_kb or applied_step == "raw":
                    best_path = cand_path
                    best_kb = cand_kb
                    applied_step = f"tex_{max_dim}px_q{q}"
                if best_kb <= target_max_kb:
                    break

        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(best_path, out_path)
        final_info = inspect_glb(out_path)
        return {
            "raw_kb": raw_info["size_kb"],
            "opt_kb": final_info["size_kb"],
            "raw_tris": raw_info["triangles"],
            "opt_tris": final_info["triangles"],
            "max_tex_px": final_info["max_tex_px"],
            "applied_step": applied_step,
            "within_budget": final_info["size_kb"] <= target_max_kb + 80.0,
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Lightweight Lambert-shaded 4-view GLB renderer (for Gemini Vision audits)
# ---------------------------------------------------------------------------
def _mat4_identity() -> List[float]:
    return [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def _mat4_mul(a: List[float], b: List[float]) -> List[float]:
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            out[col * 4 + row] = sum(a[k * 4 + row] * b[col * 4 + k] for k in range(4))
    return out


def _mat4_from_trs(t: Any, r: Any, s: Any) -> List[float]:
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


def _transform_point(m: List[float], x: float, y: float, z: float) -> Tuple[float, float, float]:
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


def read_glb_accessor(gltf: Dict[str, Any], bin_data: bytes, acc_idx: int) -> List[Any]:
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
    out: List[Any] = []
    for i in range(count):
        vals = struct.unpack_from(unpack_fmt, bin_data, byte_offset + i * stride)
        out.append(vals[0] if n_comp == 1 else vals)
    return out


def extract_glb_world_triangles(
    glb_path: Path,
    max_tris_sample: int = 4500,
) -> List[Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float], Tuple[int, int, int]]]:
    gltf, bin_data = parse_glb(glb_path)
    materials = gltf.get("materials", [])
    meshes = gltf.get("meshes", [])
    nodes = gltf.get("nodes", [])

    def get_mat_rgb(mat_idx: Any) -> Tuple[int, int, int]:
        if mat_idx is None or mat_idx >= len(materials):
            return (180, 195, 215)
        cf = materials[mat_idx].get("pbrMetallicRoughness", {}).get("baseColorFactor")
        if isinstance(cf, list) and len(cf) >= 3:
            return (
                max(28, min(255, int(float(cf[0]) * 255))),
                max(28, min(255, int(float(cf[1]) * 255))),
                max(28, min(255, int(float(cf[2]) * 255))),
            )
        return (180, 195, 215)

    world_tris: List[Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float], Tuple[int, int, int]]] = []

    def visit(nidx: int, pmat: List[float]) -> None:
        node = nodes[nidx]
        lmat = (
            [float(x) for x in node["matrix"]]
            if ("matrix" in node and len(node["matrix"]) == 16)
            else _mat4_from_trs(node.get("translation"), node.get("rotation"), node.get("scale"))
        )
        wmat = _mat4_mul(pmat, lmat)
        midx = node.get("mesh")
        if midx is not None and midx < len(meshes):
            for prim in meshes[midx].get("primitives", []):
                pos_acc = prim.get("attributes", {}).get("POSITION")
                if pos_acc is None:
                    continue
                positions = read_glb_accessor(gltf, bin_data, pos_acc)
                rgb = get_mat_rgb(prim.get("material"))
                idx_acc = prim.get("indices")
                indices = read_glb_accessor(gltf, bin_data, idx_acc) if idx_acc is not None else list(range(len(positions)))
                step = max(1, (len(indices) // 3) // max_tris_sample) * 3
                for i in range(0, len(indices) - 2, step):
                    a, b, c = indices[i], indices[i + 1], indices[i + 2]
                    if a < len(positions) and b < len(positions) and c < len(positions):
                        world_tris.append((
                            _transform_point(wmat, *positions[a]),
                            _transform_point(wmat, *positions[b]),
                            _transform_point(wmat, *positions[c]),
                            rgb,
                        ))
        for ch in node.get("children", []):
            visit(int(ch), wmat)

    scenes = gltf.get("scenes", [])
    sidx = int(gltf.get("scene", 0))
    if scenes and sidx < len(scenes):
        for rn in scenes[sidx].get("nodes", []):
            visit(int(rn), _mat4_identity())
    else:
        for i in range(len(nodes)):
            visit(i, _mat4_identity())
    return world_tris


def render_4view_glb_png(glb_path: Path, out_png: Path, title: str, size: int = 512) -> Path:
    tris = extract_glb_world_triangles(glb_path)
    if not tris:
        raise ValueError(f"No triangles in {glb_path}")
    xs = [p[0] for t in tris for p in t[:3]]
    ys = [p[1] for t in tris for p in t[:3]]
    zs = [p[2] for t in tris for p in t[:3]]
    cx, cy, cz = (min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5, (min(zs) + max(zs)) * 0.5
    span = max(0.001, max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)))

    half = size // 2
    scale = (half * 0.72) / span
    img = Image.new("RGB", (size, size), (22, 26, 36))
    draw = ImageDraw.Draw(img)
    lx, ly, lz = 0.45, 0.78, 0.42
    llen = math.sqrt(lx * lx + ly * ly + lz * lz)
    lx, ly, lz = lx / llen, ly / llen, lz / llen

    def cam_iso(x: float, y: float, z: float) -> Tuple[float, float, float]:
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
        draw.rectangle([ox + 3, oy + 3, ox + half - 3, oy + half - 3], fill=(32, 38, 52), outline=(85, 100, 128), width=1)
        draw.text((ox + 10, oy + 8), f"{title[:20]} - {label}", fill=(220, 232, 250))
        rlist: List[Tuple[float, List[Tuple[float, float]], Tuple[int, int, int]]] = []
        for pa, pb, pc, rgb in tris:
            ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
            vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
            if nlen > 1e-9:
                nx, ny, nz = nx / nlen, ny / nlen, nz / nlen
            shade = 0.35 + 0.65 * abs(nx * lx + ny * ly + nz * lz)
            p0 = proj(pa[0] - cx, pa[1] - cy, pa[2] - cz)
            p1 = proj(pb[0] - cx, pb[1] - cy, pb[2] - cz)
            p2 = proj(pc[0] - cx, pc[1] - cy, pc[2] - cz)
            pts = [
                (ox + half * 0.5 + p0[0] * scale, oy + half * 0.54 + p0[1] * scale),
                (ox + half * 0.5 + p1[0] * scale, oy + half * 0.54 + p1[1] * scale),
                (ox + half * 0.5 + p2[0] * scale, oy + half * 0.54 + p2[1] * scale),
            ]
            fc = (
                max(18, min(255, int(rgb[0] * shade))),
                max(18, min(255, int(rgb[1] * shade))),
                max(18, min(255, int(rgb[2] * shade))),
            )
            rlist.append(((p0[2] + p1[2] + p2[2]) / 3.0, pts, fc))
        rlist.sort(key=lambda it: it[0])
        for _d, pts, fc in rlist:
            draw.polygon(pts, fill=fc)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, format="PNG")
    return out_png
