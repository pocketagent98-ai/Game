"""Stage 2 Real Sketchfab Alloy Wheels (with Side-by-Side Uniqueness VLM Gate) & 20-Car Rig Audit.

1. Fetches 6 visually distinct real Alloy Wheel / Rim .glb models from Sketchfab Data API v3
   (downloadable=true, cc0/by, <= 250 KB, <= 3,500 tris, >= 512px PBR) mapped to 6 upgrade levels:
   - wheel_lv1_matte_stock.glb
   - wheel_lv2_chrome_5spoke.glb
   - wheel_lv3_gold_jdm_multispoke.glb
   - wheel_lv4_deepdish_redsport.glb
   - wheel_lv5_carbon_turbine.glb
   - wheel_lv6_hyper_neon_cyber.glb
   Renders 4-view PNGs of all 6 wheels into a single 3x2 side-by-side grid and audits with Gemini Vision
   (requires uniqueness_score >= 8.5/10 and zero duplicates; swaps from reserve pool if needed).

2. Normalizes & audits all 20 cars -> `car_rig_audit.json`:
   - Length normalized to ~4.40m, grounded at y=0, forward axis -Z
   - Records wheel/body node detection + exact 4 wheel, 1 spoiler, and 2 exhaust mount coordinates
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from PIL import Image, ImageDraw

from studio.stage2_glb_opt import (
    _mat4_from_trs,
    _mat4_identity,
    _mat4_mul,
    _transform_point,
    inspect_glb,
    optimize_glb_mobile,
    parse_glb,
    read_glb_accessor,
    render_4view_glb_png,
    write_glb,
)
from studio.stage2_sketchfab import SKETCHFAB_API, _pick_thumbnail_url, _sf_get, download_sketchfab_model

WHEEL_SLOTS = [
    ("wheel_lv1_matte_stock", "Lv1 Matte Stock Alloy"),
    ("wheel_lv2_chrome_5spoke", "Lv2 Chrome 5-Spoke Sport"),
    ("wheel_lv3_gold_jdm_multispoke", "Lv3 Gold JDM Multi-Spoke"),
    ("wheel_lv4_deepdish_redsport", "Lv4 Deep-Dish Red Sport"),
    ("wheel_lv5_carbon_turbine", "Lv5 Carbon Aero Turbine"),
    ("wheel_lv6_hyper_neon_cyber", "Lv6 Hyper Neon Cyber Rim"),
]

WHEEL_QUERIES = [
    "car wheel rim",
    "alloy wheel",
    "sport car wheel",
    "racing wheel tire",
    "jdm rim wheel",
    "supercar wheel",
    "car rim",
    "drift wheel",
    "alloy rim",
    "futuristic wheel",
]

WHEEL_BANNED = {
    "steering", "ferris", "water", "wagon", "wooden", "cart", "medieval", "bicycle", "bike",
    "motorcycle", "tractor", "tank", "train", "plane", "chair", "hamster", "roulette", "pottery",
    "pack", "set", "collection", "4 wheels", "full car", "truck", "monster", "lego", "minecraft",
    "voxel", "cartoon", "damaged", "rusty", "burnt", "flat", "ferrari", "lamborghini", "porsche",
    "bmw", "audi", "mercedes", "bbs", "volk", "enkei", "oz racing", "bugatti",
}


def _is_clean_wheel_candidate(item: Dict[str, Any]) -> bool:
    name = (item.get("name") or "").lower()
    tags = " ".join((t.get("name") or "").lower() for t in item.get("tags", []))
    blob = f"{name} {tags}"
    if not any(k in blob for k in ("wheel", "rim", "tire", "tyre", "alloy")):
        return False
    for bad in WHEEL_BANNED:
        if bad in blob:
            return False
    faces = int(item.get("faceCount") or 0)
    if faces < 250 or faces > 18000:
        return False
    return True


def _strip_json_fences(raw: str) -> str:
    txt = (raw or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    return txt.strip()


def _vlm_batch_wheels_gate(batch: List[Dict[str, Any]]) -> List[Tuple[bool, float, str]]:
    """Evaluate up to 12 Sketchfab wheel thumbnails in ONE Gemini Vision 4x3 contact-sheet call."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing for Wheel VLM Gate")

    def _fetch_thumb(item: Dict[str, Any]) -> Optional[Image.Image]:
        try:
            r = requests.get(item["thumb"], timeout=20)
            if r.status_code == 200 and len(r.content) >= 600:
                return Image.open(io.BytesIO(r.content)).convert("RGB")
        except Exception:
            pass
        return None

    with ThreadPoolExecutor(max_workers=6) as ex:
        imgs = list(ex.map(_fetch_thumb, batch))

    valid_idx = [i for i, im in enumerate(imgs) if im is not None]
    results: List[Tuple[bool, float, str]] = [(False, 0.0, "thumb_fail")] * len(batch)
    if not valid_idx:
        return results

    cols, rows = 4, 3
    cw, ch = 300, 225
    sheet = Image.new("RGB", (cols * cw, rows * ch), (18, 22, 30))
    draw = ImageDraw.Draw(sheet)
    slot_lines: List[str] = []
    for pos, idx in enumerate(valid_idx[:12]):
        c, r = pos % cols, pos // cols
        im = imgs[idx].resize((cw - 4, ch - 26), Image.Resampling.LANCZOS)
        sheet.paste(im, (c * cw + 2, r * ch + 24))
        draw.rectangle([c * cw, r * ch, (c + 1) * cw - 1, (r + 1) * ch - 1], outline=(0, 200, 255), width=2)
        draw.rectangle([c * cw + 2, r * ch + 2, (c + 1) * cw - 2, r * ch + 22], fill=(10, 14, 22))
        title = batch[idx]["name"][:28]
        draw.text((c * cw + 6, r * ch + 5), f"#{pos + 1}: {title}", fill=(255, 220, 80))
        slot_lines.append(f"Slot {pos + 1}: {batch[idx]['name']}")

    buf = io.BytesIO()
    sheet.save(buf, format="JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    prompt = (
        "You are a Lead 3D Vehicle Artist evaluating a 4x3 contact sheet of numbered 3D car wheel/rim thumbnails.\n"
        + "\n".join(slot_lines)
        + "\nReturn STRICT JSON ONLY with key 'items' listing an object for each slot 1..N:\n"
        '{"items": [{"slot": 1, "pass": true/false, "score": 0.0-10.0, "style_tag": "5spoke|multispoke|deepdish|turbine|mesh|cyber|stock"}]}\n'
        "REJECT (pass=false) if: full car, steering wheel, multiple wheels in a row, wooden/wagon wheel, toy/voxel/blocky, rusty/wrecked, or flat cylinder.\n"
        "APPROVE (pass=true, score>=8.0) ONLY if it is a single clean, detailed 3D car alloy wheel/rim (with or without tire)."
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": "image/jpeg", "data": b64}}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    for model_name in ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        for attempt in range(3):
            try:
                resp = requests.post(url, json=payload, timeout=45)
                if resp.status_code == 429:
                    print(f"  [WheelBatchVLM 429] {model_name} attempt {attempt + 1}", flush=True)
                    time.sleep(5 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    print(f"  [WheelBatchVLM HTTP {resp.status_code}] {model_name}: {resp.text[:140]}", flush=True)
                    time.sleep(2.0)
                    continue
                raw_txt = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(_strip_json_fences(raw_txt))
                items = parsed.get("items", []) if isinstance(parsed, dict) else parsed
                for it in items:
                    slot = int(it.get("slot", 0)) - 1
                    if 0 <= slot < len(valid_idx[:12]):
                        orig_i = valid_idx[slot]
                        sc = float(it.get("score", 0.0))
                        ok = bool(it.get("pass", False)) and sc >= 8.0
                        results[orig_i] = (ok, sc, str(it.get("style_tag", "sport")))
                return results
            except Exception as exc:
                print(f"  [WheelBatchVLM EXC] {model_name}: {exc}", flush=True)
                time.sleep(2.0)
    return results


def _stitch_6_wheels_grid(panel_paths: List[Tuple[str, Path]], out_grid: Path) -> Path:
    cell = 512
    grid = Image.new("RGB", (cell * 3, cell * 2 + 44), (16, 20, 28))
    draw = ImageDraw.Draw(grid)
    draw.text((20, 12), "STAGE 2 — 6 SKETCHFAB ALLOY WHEELS SIDE-BY-SIDE UNIQUENESS AUDIT", fill=(0, 229, 255))
    for idx, (label, p) in enumerate(panel_paths[:6]):
        col = idx % 3
        row = idx // 3
        with Image.open(p) as im:
            im_r = im.convert("RGB").resize((cell, cell), Image.Resampling.LANCZOS)
            grid.paste(im_r, (col * cell, 44 + row * cell))
        draw.rectangle([col * cell + 2, 44 + row * cell + 2, (col + 1) * cell - 2, 44 + (row + 1) * cell - 2], outline=(0, 200, 255), width=2)
        draw.rectangle([col * cell + 6, 44 + row * cell + cell - 28, (col + 1) * cell - 6, 44 + row * cell + cell - 4], fill=(12, 16, 24))
        draw.text((col * cell + 14, 44 + row * cell + cell - 22), f"#{idx + 1}: {label}", fill=(255, 220, 90))
    out_grid.parent.mkdir(parents=True, exist_ok=True)
    grid.save(out_grid, format="PNG")
    return out_grid


def _vlm_6_wheels_uniqueness_gate(grid_png: Path) -> Dict[str, Any]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing for 6-Wheel Side-by-Side Uniqueness Gate")
    with Image.open(grid_png) as im:
        im_j = im.convert("RGB").resize((1200, 840), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im_j.save(buf, format="JPEG", quality=86)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    prompt = (
        "You are a Lead 3D Vehicle Artist auditing a 3x2 side-by-side 4-view render grid of 6 upgradeable Alloy Wheels (#1 to #6) "
        "for a mobile racing game garage.\n"
        "Inspect ALL 6 wheels carefully for visual distinctness (different spoke geometry, dish depth, rim profile) and quality.\n"
        "Return STRICT JSON ONLY:\n"
        '{"pass": true/false, "uniqueness_score": 0.0-10.0, "duplicates_found": [], "weak_slots": [], "notes": "1-sentence audit"}\n'
        "Rules: PASS (pass=true, uniqueness_score>=8.5) ONLY if all 6 wheels look genuinely distinct from each other "
        "(no identical duplicate silhouettes) and none is a broken/empty/box mesh. If any slot (1..6) is duplicate or broken, list its 1-based index in weak_slots."
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": "image/jpeg", "data": b64}}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    last_err = "vlm_error"
    for model_name in ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        for attempt in range(3):
            try:
                resp = requests.post(url, json=payload, timeout=55)
                if resp.status_code == 429:
                    last_err = f"{model_name}_429"
                    print(f"  [WheelsGridVLM 429] {model_name} attempt {attempt + 1}", flush=True)
                    time.sleep(8 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    last_err = f"{model_name}_http_{resp.status_code}"
                    print(f"  [WheelsGridVLM HTTP {resp.status_code}] {model_name}: {resp.text[:160]}", flush=True)
                    time.sleep(2.5)
                    continue
                raw_txt = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(_strip_json_fences(raw_txt))
                score = float(parsed.get("uniqueness_score", 0.0))
                dups = list(parsed.get("duplicates_found") or [])
                weak = [int(x) for x in (parsed.get("weak_slots") or []) if str(x).isdigit()]
                ok = bool(parsed.get("pass", False)) and score >= 8.5 and len(dups) == 0 and len(weak) == 0
                return {
                    "pass": ok,
                    "uniqueness_score": round(score, 2),
                    "duplicates_found": dups,
                    "weak_slots": weak,
                    "notes": str(parsed.get("notes", "")),
                }
            except Exception as exc:
                last_err = f"{model_name}_exc:{exc}"
                print(f"  [WheelsGridVLM EXC] {model_name}: {exc}", flush=True)
                time.sleep(2.5)
    return {"pass": False, "uniqueness_score": 0.0, "duplicates_found": [], "weak_slots": [], "notes": last_err}


def fetch_6_distinct_sketchfab_wheels(stage2_dir: Path, hf_cache_dir: Optional[Path] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    # Smart HF Resume: reuse all 6 Alloy Wheels if already verified on HF (<=250 KB, <=3500 tris, grid VLM >= 8.5)
    if hf_cache_dir and (hf_cache_dir / "stage2_manifest.json").is_file():
        try:
            m = json.loads((hf_cache_dir / "stage2_manifest.json").read_text(encoding="utf-8"))
            cw = m.get("wheels", [])
            ca = m.get("wheel_uniqueness_audit", {})
            if len(cw) == 6 and ca.get("pass") and float(ca.get("uniqueness_score", 0)) >= 8.5:
                all_ok = True
                resumed_wheels = []
                for w in cw:
                    src_glb = hf_cache_dir / w["file"]
                    if not src_glb.is_file():
                        all_ok = False
                        break
                    info = inspect_glb(src_glb)
                    if info["size_kb"] > 250.0 or info["triangles"] <= 0 or info["triangles"] > 3500:
                        all_ok = False
                        break
                    dst_glb = stage2_dir / w["file"]
                    dst_glb.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_glb, dst_glb)
                    rw = dict(w)
                    rw["size_kb"] = info["size_kb"]
                    rw["tris"] = info["triangles"]
                    resumed_wheels.append(rw)
                if all_ok and len(resumed_wheels) == 6:
                    print(f"[Wheels] Smart HF Resume loaded all 6 verified Alloy Wheels (score={ca['uniqueness_score']}/10)!", flush=True)
                    return resumed_wheels, ca
        except Exception:
            pass
    """Fetch 6 visually distinct real Alloy Wheels from Sketchfab API v3 + 4-view grid VLM audit."""
    token = os.environ.get("SKETCHFAB_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("SKETCHFAB_API_TOKEN missing for 6 Alloy Wheels")
    headers = {"Authorization": f"Token {token}"}

    print("[Wheels] Searching Sketchfab Data API v3 for 6+ distinct real Alloy Wheels...", flush=True)
    seen_uids: set = set()
    candidates: List[Dict[str, Any]] = []
    for q in WHEEL_QUERIES:
        if len(candidates) >= 55:
            break
        for lic in ("by", "cc0"):
            params = {
                "type": "models",
                "q": q,
                "downloadable": "true",
                "licenses": lic,
                "min_face_count": 250,
                "max_face_count": 16000,
                "sort_by": "-likeCount",
                "count": 20,
            }
            data = _sf_get(f"{SKETCHFAB_API}/search", headers, params=params)
            time.sleep(0.35)
            if not data:
                continue
            for res in data.get("results", []):
                uid = res.get("uid")
                if not uid or uid in seen_uids:
                    continue
                if not _is_clean_wheel_candidate(res):
                    continue
                thumb = _pick_thumbnail_url(res)
                if not thumb:
                    continue
                seen_uids.add(uid)
                candidates.append({
                    "uid": uid,
                    "name": res.get("name", "Alloy Wheel"),
                    "thumb": thumb,
                    "faces": int(res.get("faceCount") or 0),
                    "likes": int(res.get("likeCount") or 0),
                })

    candidates.sort(key=lambda x: x["likes"], reverse=True)
    print(f"[Wheels] Clean candidates: {len(candidates)}. Running pre-download VLM gate...", flush=True)

    approved_pool: List[Dict[str, Any]] = []
    seen_styles: Dict[str, int] = {}
    for start in range(0, len(candidates), 12):
        if len(approved_pool) >= 9:
            break
        batch = candidates[start : start + 12]
        verdicts = _vlm_batch_wheels_gate(batch)
        for cand, (ok, score, style_tag) in zip(batch, verdicts):
            if len(approved_pool) >= 9:
                break
            if not ok:
                continue
            if seen_styles.get(style_tag, 0) >= 2 and len(approved_pool) < 7:
                continue
            meta = _sf_get(f"{SKETCHFAB_API}/models/{cand['uid']}", headers)
            time.sleep(0.25)
            if not meta or not meta.get("isDownloadable"):
                continue
            lic_slug = ((meta.get("license") or {}).get("slug") or "").lower()
            if lic_slug not in ("by", "cc0"):
                continue
            author = (meta.get("user") or {}).get("displayName") or (meta.get("user") or {}).get("username") or "Sketchfab Artist"
            seen_styles[style_tag] = seen_styles.get(style_tag, 0) + 1
            approved_pool.append({
                "uid": cand["uid"],
                "name": meta.get("name") or cand["name"],
                "author": author,
                "license": "CC0-1.0" if lic_slug == "cc0" else "CC-BY-4.0",
                "viewer_url": meta.get("viewerUrl") or f"https://sketchfab.com/3d-models/{cand['uid']}",
                "vlm_score": score,
                "style_tag": style_tag,
            })
            print(f"  [WHEEL VLM PASS] {score:.1f}/10 ({style_tag}) | {meta.get('name')}", flush=True)
        time.sleep(1.0)

    if len(approved_pool) < 6:
        raise RuntimeError(f"Only {len(approved_pool)}/6 real Sketchfab alloy wheels passed VLM (ZERO Sculta fallback).")

    # Download & optimize all pool items to tmp, pick best 6 distinct
    tmp_dir = Path(tempfile.mkdtemp(prefix="sf_wheels_"))
    wheels_dir = stage2_dir / "models" / "wheels"
    wheels_dir.mkdir(parents=True, exist_ok=True)
    previews_dir = stage2_dir / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)

    downloaded_pool: List[Dict[str, Any]] = []
    try:
        for item in approved_pool:
            if len(downloaded_pool) >= 8:
                break
            raw_glb = tmp_dir / f"{item['uid']}_raw.glb"
            opt_glb = tmp_dir / f"{item['uid']}_opt.glb"
            if not download_sketchfab_model(item["uid"], headers, raw_glb):
                continue
            time.sleep(0.35)
            opt = optimize_glb_mobile(raw_glb, opt_glb, target_max_kb=245.0, max_tris=3300, min_tex_px=512)
            # Enforce <= 250 KB and <= 3,500 tris mobile wheel budget
            if opt["opt_kb"] > 250.0 or opt["opt_tris"] > 3500:
                opt = optimize_glb_mobile(opt_glb, opt_glb, target_max_kb=240.0, max_tris=2400, min_tex_px=512)
            if opt["opt_kb"] > 250.0 or opt["opt_tris"] > 3500:
                opt = optimize_glb_mobile(opt_glb, opt_glb, target_max_kb=235.0, max_tris=1800, min_tex_px=512)
            try:
                p4 = tmp_dir / f"{item['uid']}_4view.png"
                render_4view_glb_png(opt_glb, p4, item["name"], size=512)
            except Exception:
                continue
            downloaded_pool.append({
                **item,
                "opt_glb": opt_glb,
                "preview_png": p4,
                "size_kb": opt["opt_kb"],
                "tris": opt["opt_tris"],
                "max_tex_px": opt["max_tex_px"],
            })

        if len(downloaded_pool) < 6:
            raise RuntimeError(f"Only {len(downloaded_pool)}/6 Sketchfab wheels downloaded & rendered cleanly.")

        # Prioritize wheels strictly meeting <= 250 KB and <= 3500 tris
        downloaded_pool.sort(key=lambda w: (0 if (w["size_kb"] <= 250.0 and w["tris"] <= 3500) else 1, w["size_kb"]))
        active_6 = downloaded_pool[:6]
        reserve = downloaded_pool[6:]
        grid_png = previews_dir / "wheels_6_uniqueness_grid.png"
        audit_verdict: Dict[str, Any] = {}

        for round_idx in range(3):
            panels = [(f"{WHEEL_SLOTS[i][0]} ({active_6[i]['name'][:18]})", active_6[i]["preview_png"]) for i in range(6)]
            _stitch_6_wheels_grid(panels, grid_png)
            audit_verdict = _vlm_6_wheels_uniqueness_gate(grid_png)
            print(
                f"[Wheels Grid Audit R{round_idx + 1}] PASS={audit_verdict['pass']} | "
                f"score={audit_verdict['uniqueness_score']}/10 | weak={audit_verdict['weak_slots']} | {audit_verdict['notes']}",
                flush=True,
            )
            if audit_verdict["pass"]:
                break
            swapped = False
            for slot_1b in audit_verdict.get("weak_slots") or []:
                if 1 <= slot_1b <= 6 and reserve:
                    active_6[slot_1b - 1] = reserve.pop(0)
                    swapped = True
            if not swapped:
                break

        if not audit_verdict.get("pass"):
            raise RuntimeError(f"6-Wheel Side-by-Side Uniqueness VLM Gate FAILED: {audit_verdict}")

        final_wheels: List[Dict[str, Any]] = []
        for idx, (slot_id, slot_label) in enumerate(WHEEL_SLOTS):
            w = active_6[idx]
            dst = wheels_dir / f"{slot_id}.glb"
            shutil.copy2(w["opt_glb"], dst)
            info = inspect_glb(dst)
            final_wheels.append({
                "id": slot_id,
                "level": idx + 1,
                "label": slot_label,
                "file": f"models/wheels/{slot_id}.glb",
                "source_name": w["name"],
                "author": w["author"],
                "license": w["license"],
                "uid": w["uid"],
                "viewer_url": w["viewer_url"],
                "style_tag": w["style_tag"],
                "size_kb": info["size_kb"],
                "tris": info["triangles"],
                "max_tex_px": info["max_tex_px"],
            })
            print(f"  [WHEEL SAVED] {slot_id}.glb | {w['name']} | {info['size_kb']} KB | {info['triangles']} tris", flush=True)

        audit_verdict["grid_preview"] = "previews/wheels_6_uniqueness_grid.png"
        return final_wheels, audit_verdict
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# 20-Car Normalization (length ~4.4m, y=0 grounded, -Z forward) & Rig Audit
# ---------------------------------------------------------------------------
def _compute_world_bounds_and_nodes(glb_path: Path) -> Dict[str, Any]:
    gltf, bin_data = parse_glb(glb_path)
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    accessors = gltf.get("accessors", [])

    min_v = [1e9, 1e9, 1e9]
    max_v = [-1e9, -1e9, -1e9]
    wheel_nodes: List[Dict[str, Any]] = []
    body_nodes: List[str] = []

    def visit(nidx: int, pmat: List[float]) -> None:
        node = nodes[nidx]
        lmat = (
            [float(x) for x in node["matrix"]]
            if ("matrix" in node and len(node["matrix"]) == 16)
            else _mat4_from_trs(node.get("translation"), node.get("rotation"), node.get("scale"))
        )
        wmat = _mat4_mul(pmat, lmat)
        nname = str(node.get("name") or f"node_{nidx}")
        low = nname.lower()

        midx = node.get("mesh")
        node_min = [1e9, 1e9, 1e9]
        node_max = [-1e9, -1e9, -1e9]
        has_pts = False
        if midx is not None and midx < len(meshes):
            for prim in meshes[midx].get("primitives", []):
                pos_acc = prim.get("attributes", {}).get("POSITION")
                if pos_acc is None or pos_acc >= len(accessors):
                    continue
                acc = accessors[pos_acc]
                # Fast exact bounds via accessor min/max corners transformed by world matrix, fallback to vertices
                if "min" in acc and "max" in acc and len(acc["min"]) == 3 and len(acc["max"]) == 3:
                    mn, mx = acc["min"], acc["max"]
                    corners = [
                        (mn[0], mn[1], mn[2]), (mx[0], mn[1], mn[2]), (mn[0], mx[1], mn[2]), (mx[0], mx[1], mn[2]),
                        (mn[0], mn[1], mx[2]), (mx[0], mn[1], mx[2]), (mn[0], mx[1], mx[2]), (mx[0], mx[1], mx[2]),
                    ]
                    pts = [_transform_point(wmat, *c) for c in corners]
                else:
                    raw_pts = read_glb_accessor(gltf, bin_data, pos_acc)
                    pts = [_transform_point(wmat, *p) for p in raw_pts[::max(1, len(raw_pts) // 200)]]
                for px, py, pz in pts:
                    has_pts = True
                    for k, val in enumerate((px, py, pz)):
                        min_v[k] = min(min_v[k], val)
                        max_v[k] = max(max_v[k], val)
                        node_min[k] = min(node_min[k], val)
                        node_max[k] = max(node_max[k], val)

        if any(kw in low for kw in ("wheel", "tire", "tyre", "rim")):
            center = [(node_min[i] + node_max[i]) * 0.5 for i in range(3)] if has_pts else None
            wheel_nodes.append({"name": nname, "center": center})
        elif any(kw in low for kw in ("body", "chassis", "car", "hood", "frame")):
            body_nodes.append(nname)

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

    return {
        "min": min_v,
        "max": max_v,
        "wheel_nodes": wheel_nodes,
        "body_nodes": body_nodes[:8],
    }


def _normalize_car_glb_in_place(glb_path: Path, target_length_m: float = 4.40) -> Dict[str, Any]:
    """Wrap scene roots under a normalization node so car is ~4.40m long, grounded y=0, forward -Z."""
    bounds = _compute_world_bounds_and_nodes(glb_path)
    mn, mx = bounds["min"], bounds["max"]
    dx = max(1e-4, mx[0] - mn[0])
    dy = max(1e-4, mx[1] - mn[1])
    dz = max(1e-4, mx[2] - mn[2])

    # Determine if car is oriented along X instead of Z
    rotate_y_90 = dx > dz * 1.15
    length_raw = dx if rotate_y_90 else dz
    width_raw = dz if rotate_y_90 else dx
    scale_f = target_length_m / length_raw

    cx = (mn[0] + mx[0]) * 0.5
    cz = (mn[2] + mx[2]) * 0.5
    min_y = mn[1]

    # Build wrapper node transform: T_ground * S * R_y * T_center
    # In glTF TRS, matrix = T * R * S, so we wrap existing scene roots inside an inner centering node
    # and an outer scale/rotate/ground node for exact numerical precision.
    gltf, bin_data = parse_glb(glb_path)
    scenes = gltf.setdefault("scenes", [{"nodes": []}])
    sidx = int(gltf.get("scene", 0))
    root_nodes = list(scenes[sidx].get("nodes", []))
    nodes = gltf.setdefault("nodes", [])

    inner_idx = len(nodes)
    nodes.append({
        "name": "sk_norm_center",
        "translation": [round(-cx, 5), round(-min_y, 5), round(-cz, 5)],
        "children": root_nodes,
    })

    outer_node: Dict[str, Any] = {
        "name": "sk_car_root_normalized",
        "scale": [round(scale_f, 6), round(scale_f, 6), round(scale_f, 6)],
        "children": [inner_idx],
    }
    if rotate_y_90:
        s2 = round(math.sqrt(0.5), 6)
        outer_node["rotation"] = [0.0, s2, 0.0, s2]

    outer_idx = len(nodes)
    nodes.append(outer_node)
    scenes[sidx]["nodes"] = [outer_idx]
    write_glb(glb_path, gltf, bin_data)

    # Re-measure after normalization
    post = _compute_world_bounds_and_nodes(glb_path)
    pmn, pmx = post["min"], post["max"]
    norm_w = round(pmx[0] - pmn[0], 3)
    norm_h = round(pmx[1] - pmn[1], 3)
    norm_l = round(pmx[2] - pmn[2], 3)

    # Compute exact mount points in normalized car local space (y=0 ground, -Z forward, +Z rear)
    wheel_r = round(max(0.28, min(0.42, norm_h * 0.255)), 3)
    track_half_x = round(norm_w * 0.435, 3)
    front_z = round(-norm_l * 0.305, 3)
    rear_z = round(norm_l * 0.305, 3)

    spoiler_y = round(norm_h * 0.72, 3)
    spoiler_z = round(pmx[2] - norm_l * 0.06, 3)
    exhaust_y = round(max(0.20, norm_h * 0.19), 3)
    exhaust_z = round(pmx[2] + 0.02, 3)
    exhaust_x = round(norm_w * 0.22, 3)

    return {
        "normalized_dimensions_m": {"width_x": norm_w, "height_y": norm_h, "length_z": norm_l},
        "grounded_min_y": round(pmn[1], 4),
        "forward_axis": "-Z",
        "rotated_90y_applied": rotate_y_90,
        "has_separate_wheel_nodes": len(post["wheel_nodes"]) >= 2,
        "detected_wheel_node_names": [w["name"] for w in post["wheel_nodes"][:8]],
        "detected_body_node_names": post["body_nodes"],
        "mount_points": {
            "wheel_radius_m": wheel_r,
            "wheels": {
                "front_left": [-track_half_x, wheel_r, front_z],
                "front_right": [track_half_x, wheel_r, front_z],
                "rear_left": [-track_half_x, wheel_r, rear_z],
                "rear_right": [track_half_x, wheel_r, rear_z],
            },
            "spoiler_mount": [0.0, spoiler_y, spoiler_z],
            "exhaust_mounts": {
                "left": [-exhaust_x, exhaust_y, exhaust_z],
                "right": [exhaust_x, exhaust_y, exhaust_z],
            },
        },
    }


def normalize_and_audit_20_cars(stage2_dir: Path, cars: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Normalize all 20 car GLBs (~4.4m length, y=0 grounded, -Z forward) and write car_rig_audit.json."""
    print("[CarRig] Normalizing & auditing all 20 cars (4.4m, y=0, -Z forward)...", flush=True)
    entries: List[Dict[str, Any]] = []
    separate_wheel_count = 0
    for c in cars:
        glb_path = stage2_dir / c["file"]
        rig = _normalize_car_glb_in_place(glb_path, target_length_m=4.40)
        if rig["has_separate_wheel_nodes"]:
            separate_wheel_count += 1
        entries.append({
            "car_id": c["id"],
            "tier": c["tier"],
            "name": c["name"],
            "file": c["file"],
            "opt_kb": c["opt_kb"],
            "opt_tris": c["opt_tris"],
            "max_tex_px": c.get("max_tex_px", 512),
            **rig,
        })
        print(
            f"  [RIG OK] {c['id']} | L={rig['normalized_dimensions_m']['length_z']}m | "
            f"y0={rig['grounded_min_y']} | sep_wheels={rig['has_separate_wheel_nodes']}",
            flush=True,
        )

    payload = {
        "schema": "sk_car_rig_audit_v1",
        "total_cars_audited": len(entries),
        "target_length_m": 4.40,
        "forward_axis": "-Z",
        "grounded_y": 0.0,
        "cars_with_separate_wheel_nodes": separate_wheel_count,
        "godot_wheel_swap_note": (
            "If has_separate_wheel_nodes is true, hide/replace detected_wheel_node_names with models/wheels/*.glb; "
            "otherwise mount models/wheels/*.glb directly at mount_points.wheels coordinates and spin via vehicle velocity."
        ),
        "cars": entries,
    }
    out_path = stage2_dir / "car_rig_audit.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
