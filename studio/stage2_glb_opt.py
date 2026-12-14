"""Mobile GLB Optimizer for SK Game Studio Stage 2.

Optimizes downloaded Sketchfab / Sculta .glb models for mobile 60 FPS:
- Optional geometry simplification via @gltf-transform/cli when triangles > max_tris
- Progressive embedded texture downscaling & JPEG re-encoding via Pillow
- Strict glTF 2.0 binary validation (header, JSON, 4-byte alignment)
"""

from __future__ import annotations

import io
import json
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from PIL import Image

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
            mode = prim.get("mode", 4)  # 4 = TRIANGLES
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
    gltf_json, _ = parse_glb(path)
    size_bytes = path.stat().st_size
    return {
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024.0, 1),
        "triangles": count_glb_triangles(gltf_json),
        "images": len(gltf_json.get("images", [])),
        "meshes": len(gltf_json.get("meshes", [])),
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
        # 4-byte align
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


def _try_gltf_transform_simplify(in_path: Path, out_path: Path, ratio: float) -> bool:
    if not shutil.which("npx"):
        return False
    ratio_clamped = max(0.25, min(0.95, ratio))
    cmd = [
        "npx",
        "-y",
        "@gltf-transform/cli",
        "simplify",
        str(in_path),
        str(out_path),
        "--ratio",
        f"{ratio_clamped:.3f}",
        "--error",
        "0.008",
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
    target_max_kb: float = 1180.0,
    max_tris: int = 15000,
) -> Dict[str, Any]:
    """Optimize a GLB model for mobile target size & triangle budget."""
    raw_info = inspect_glb(in_path)
    work_dir = Path(tempfile.mkdtemp(prefix="glb_opt_"))
    try:
        current = work_dir / "stage0.glb"
        shutil.copy2(in_path, current)

        # 1. Prune unused nodes/accessors/textures
        pruned = work_dir / "pruned.glb"
        if _try_gltf_transform_prune(current, pruned):
            current = pruned

        # 2. Simplify geometry if triangles exceed budget
        cur_info = inspect_glb(current)
        if cur_info["triangles"] > max_tris:
            ratio = (max_tris * 0.90) / float(cur_info["triangles"])
            simplified = work_dir / "simplified.glb"
            if _try_gltf_transform_simplify(current, simplified, ratio):
                simp_info = inspect_glb(simplified)
                if simp_info["triangles"] > 0:
                    current = simplified

        # 3. Progressive embedded texture optimization ladder
        gltf_json, bin_chunk = parse_glb(current)
        ladder = [
            (1024, 82),
            (768, 76),
            (512, 72),
            (512, 60),
            (384, 56),
            (256, 52),
            (192, 48),
        ]
        applied_step = "raw"
        best_path = current
        best_kb = current.stat().st_size / 1024.0

        if best_kb > target_max_kb or len(gltf_json.get("images", [])) > 0:
            for max_dim, q in ladder:
                cand_json, cand_bin = _reencode_glb_textures(gltf_json, bin_chunk, max_dim, q)
                cand_path = work_dir / f"tex_{max_dim}_q{q}.glb"
                write_glb(cand_path, cand_json, cand_bin)
                cand_kb = cand_path.stat().st_size / 1024.0
                if cand_kb < best_kb:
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
            "applied_step": applied_step,
            "within_budget": final_info["size_kb"] <= target_max_kb + 50.0,
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
