"""Sketchfab Data API v3 Fetcher for 20 Unbranded Racing Cars (4 Tiers x 5 Cars).

- Preserves the 3 already-approved cars (Saba V12 '95, Exterminator '00, APX '70)
- Fetches 17 more distinct unbranded sports/drift/super/hyper cars (CC-BY / CC0)
- Pre-Download Gemini Vision VLM Gate (>= 8.5/10, zero toy/cartoon/trademark brands)
- Passes every downloaded car through mobile GLB optimizer (<= 1.2 MB, <= 15k tris)
- Never prints or logs SKETCHFAB_API_TOKEN or GEMINI_API_KEY
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from studio.stage2_glb_opt import optimize_glb_mobile, write_glb

SKETCHFAB_API = "https://api.sketchfab.com/v3"

APPROVED_CARS = [
    {
        "uid": "3ab977050c334c13b6abb5de078b4957",
        "fallback_name": "Saba V12 '95",
        "tier": "tier3_supercar",
        "pre_vlm_score": 9.0,
    },
    {
        "uid": "857f048c4bbb40b4be4fb0b765a52116",
        "fallback_name": "Exterminator '00",
        "tier": "tier2_drift",
        "pre_vlm_score": 8.7,
    },
    {
        "uid": "28ef95f2c0ef41a697b90c071fd4b25c",
        "fallback_name": "APX '70",
        "tier": "tier1_street",
        "pre_vlm_score": 9.0,
    },
]

TIER_ORDER = [
    ("tier1_street", "car_street", 5),
    ("tier2_drift", "car_drift", 5),
    ("tier3_supercar", "car_super", 5),
    ("tier4_hypercar", "car_hyper", 5),
]

BANNED_KEYWORDS = {
    "ferrari", "lamborghini", "porsche", "bmw", "audi", "mercedes", "benz", "bugatti",
    "mclaren", "aston", "martin", "bentley", "rolls", "royce", "maserati", "pagani",
    "koenigsegg", "ford", "mustang", "chevrolet", "chevy", "camaro", "corvette", "dodge",
    "challenger", "charger", "viper", "tesla", "toyota", "supra", "nissan", "gtr", "skyline",
    "silvia", "honda", "nsx", "civic", "mazda", "rx7", "rx-7", "subaru", "impreza", "mitsubishi",
    "lancer", "evo", "volkswagen", "vw", "golf", "volvo", "jaguar", "lexus", "lfa", "acura",
    "infiniti", "hyundai", "kia", "alfa", "romeo", "fiat", "peugeot", "renault", "citroen",
    "cadillac", "jeep", "hummer", "chrysler", "pontiac", "plymouth", "lotus", "rimac", "hennessey",
    "shelby", "saleen", "amg", "brabus", "mansory", "f1", "formula 1", "nascar", "hotwheels",
    "lego", "minecraft", "voxel", "toy", "cartoon", "chibi", "toon", "pixel", "damaged",
    "wreck", "destroyed", "rust", "rusty", "abandoned", "burnt", "interior", "engine", "wheel",
    "tire", "rim", "truck", "bus", "van", "tank", "bike", "motorcycle", "boat", "plane",
    "helicopter", "train", "tractor", "ambulance", "police", "taxi", "pack", "collection", "set",
}

SEARCH_QUERIES = [
    "sports car",
    "supercar",
    "hypercar",
    "drift car",
    "muscle car",
    "gt car",
    "race car",
    "coupe car",
    "street car",
    "cyberpunk car",
    "futuristic car",
    "concept car",
    "rally car",
    "roadster",
    "low poly car",
    "racing car",
]


def _is_clean_unbranded_car(item: Dict[str, Any]) -> bool:
    name = (item.get("name") or "").lower()
    tags = " ".join((t.get("name") or "").lower() for t in item.get("tags", []))
    desc = (item.get("description") or "")[:300].lower()
    blob = f"{name} {tags}"
    for bad in BANNED_KEYWORDS:
        if re.search(rf"\b{re.escape(bad)}\b", blob):
            return False
    if any(w in desc for w in ("ferrari", "lamborghini", "porsche", "bmw", "mercedes", "bugatti")):
        return False
    faces = int(item.get("faceCount") or 0)
    if faces < 1500 or faces > 26000:
        return False
    return True


def _pick_thumbnail_url(item: Dict[str, Any]) -> Optional[str]:
    imgs = (item.get("thumbnails") or {}).get("images") or []
    if not imgs:
        return None
    imgs_sorted = sorted(imgs, key=lambda x: abs(int(x.get("width", 0)) - 720))
    return imgs_sorted[0].get("url")


def _sf_get(url: str, headers: Dict[str, str], params: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    for attempt in range(4):
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=30)
            if resp.status_code == 429:
                wait = min(20, 3 * (attempt + 1))
                time.sleep(wait)
                continue
            if resp.status_code == 200:
                return resp.json()
            return None
        except Exception:
            time.sleep(1.5)
    return None


def _gemini_vision_car_gate(thumb_url: str, title: str) -> Tuple[bool, float, str]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing for Pre-Download Vision Filter")
    r = requests.get(thumb_url, timeout=25)
    if r.status_code != 200 or len(r.content) < 1000:
        return False, 0.0, "thumbnail download failed"
    b64 = base64.b64encode(r.content).decode("ascii")
    mime = r.headers.get("Content-Type", "image/jpeg").split(";")[0]
    prompt = (
        f"Evaluate this 3D car model thumbnail (title: '{title}') for a sleek AAA mobile 3D racing game "
        f"(like Race Master 3D / Asphalt). Return STRICT JSON ONLY:\n"
        f'{{"pass": true/false, "score": 0.0-10.0, "tier": "tier1_street"|"tier2_drift"|"tier3_supercar"|"tier4_hypercar", "reason": "short"}}\n'
        f"REJECT (pass=false, score<8.0) if: blocky/voxel/toy/cartoon/chibi, wrecked/rusty, multiple cars in one scene, "
        f"truck/van/bus/SUV, visible real-world trademarked brand badge (Ferrari/Porsche/BMW/Audi/Lamborghini/etc), "
        f"or missing wheels/unfinished grey clay mesh.\n"
        f"APPROVE (pass=true, score>=8.5) ONLY if it is a single sleek, complete, aerodynamic racing/sports/muscle/super/hyper car with proper proportions and clean paint/materials."
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime, "data": b64}},
                ]
            }
        ],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    for attempt in range(4):
        try:
            resp = requests.post(url, json=payload, timeout=40)
            if resp.status_code == 429:
                time.sleep(3 * (attempt + 1))
                continue
            if resp.status_code != 200:
                time.sleep(1.5)
                continue
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
            score = float(parsed.get("score", 0.0))
            ok = bool(parsed.get("pass", False)) and score >= 8.5
            tier = str(parsed.get("tier", "tier2_drift"))
            if tier not in {"tier1_street", "tier2_drift", "tier3_supercar", "tier4_hypercar"}:
                tier = "tier2_drift"
            return ok, score, tier
        except Exception:
            time.sleep(1.5)
    return False, 0.0, "vlm_error"


def _pack_gltf_dir_to_glb(extract_dir: Path, out_glb: Path) -> bool:
    glbs = list(extract_dir.rglob("*.glb"))
    if glbs:
        shutil.copy2(glbs[0], out_glb)
        return True
    gltfs = list(extract_dir.rglob("*.gltf"))
    if not gltfs:
        return False
    gltf_path = gltfs[0]
    base_dir = gltf_path.parent
    gltf = json.loads(gltf_path.read_text(encoding="utf-8"))

    bin_data = bytearray()
    # Pack buffers
    buf_offsets: List[int] = []
    for buf in gltf.get("buffers", []):
        uri = buf.get("uri", "")
        if uri.startswith("data:"):
            raw = base64.b64decode(uri.split(",", 1)[1])
        else:
            raw = (base_dir / uri).read_bytes()
        while len(bin_data) % 4 != 0:
            bin_data.append(0)
        buf_offsets.append(len(bin_data))
        bin_data.extend(raw)

    for bv in gltf.get("bufferViews", []):
        bidx = int(bv.get("buffer", 0))
        bv["byteOffset"] = int(bv.get("byteOffset", 0)) + (buf_offsets[bidx] if bidx < len(buf_offsets) else 0)
        bv["buffer"] = 0

    # Embed external images into bufferViews
    bvs = gltf.setdefault("bufferViews", [])
    for img in gltf.get("images", []):
        uri = img.get("uri")
        if not uri:
            continue
        if uri.startswith("data:"):
            head, b64s = uri.split(",", 1)
            raw = base64.b64decode(b64s)
            mime = head.split(";")[0].replace("data:", "") or "image/png"
        else:
            p = base_dir / uri
            if not p.exists():
                continue
            raw = p.read_bytes()
            ext = p.suffix.lower()
            mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
        while len(bin_data) % 4 != 0:
            bin_data.append(0)
        off = len(bin_data)
        bin_data.extend(raw)
        bv_idx = len(bvs)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw)})
        img.pop("uri", None)
        img["bufferView"] = bv_idx
        img["mimeType"] = mime

    gltf["buffers"] = [{"byteLength": len(bin_data)}]
    write_glb(out_glb, gltf, bytes(bin_data))
    return out_glb.exists() and out_glb.stat().st_size > 2048


def _download_sketchfab_model(uid: str, headers: Dict[str, str], out_raw_glb: Path) -> bool:
    dl_info = _sf_get(f"{SKETCHFAB_API}/models/{uid}/download", headers)
    if not dl_info:
        return False
    dl_url = (dl_info.get("glb") or {}).get("url") or (dl_info.get("gltf") or {}).get("url")
    is_glb_direct = bool((dl_info.get("glb") or {}).get("url"))
    if not dl_url:
        return False

    tmp_dir = Path(tempfile.mkdtemp(prefix="sf_dl_"))
    try:
        r = requests.get(dl_url, timeout=120, stream=True)
        if r.status_code != 200:
            return False
        if is_glb_direct:
            out_raw_glb.parent.mkdir(parents=True, exist_ok=True)
            with out_raw_glb.open("wb") as f:
                for chunk in r.iter_content(65536):
                    f.write(chunk)
            return out_raw_glb.exists() and out_raw_glb.stat().st_size > 2048
        zpath = tmp_dir / "model.zip"
        with zpath.open("wb") as f:
            for chunk in r.iter_content(65536):
                f.write(chunk)
        ext_dir = tmp_dir / "extracted"
        with zipfile.ZipFile(zpath, "r") as zf:
            zf.extractall(ext_dir)
        return _pack_gltf_dir_to_glb(ext_dir, out_raw_glb)
    except Exception:
        return False
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def fetch_20_sketchfab_cars(cars_out_dir: Path, target_count: int = 20) -> List[Dict[str, Any]]:
    token = os.environ.get("SKETCHFAB_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("SKETCHFAB_API_TOKEN missing in environment")
    headers = {"Authorization": f"Token {token}"}

    selected: List[Dict[str, Any]] = []
    seen_uids = set()

    # Phase 1: Always preserve the 3 user-approved cars first
    print("[Sketchfab] Fetching 3 already-approved cars...", flush=True)
    for item in APPROVED_CARS:
        uid = item["uid"]
        meta = _sf_get(f"{SKETCHFAB_API}/models/{uid}", headers)
        time.sleep(0.35)
        if not meta:
            continue
        lic = (meta.get("license") or {}).get("slug", "by")
        author = (meta.get("user") or {}).get("displayName") or (meta.get("user") or {}).get("username") or "Sketchfab Artist"
        selected.append({
            "uid": uid,
            "name": meta.get("name") or item["fallback_name"],
            "author": author,
            "license": f"CC-{lic.upper()}" if lic != "cc0" else "CC0-1.0",
            "viewer_url": meta.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}",
            "vlm_score": item["pre_vlm_score"],
            "preferred_tier": item["tier"],
            "approved_carryover": True,
        })
        seen_uids.add(uid)

    # Phase 2: Search Sketchfab v3 across diverse car queries until we have 20 VLM-approved cars
    candidates: List[Dict[str, Any]] = []
    for q in SEARCH_QUERIES:
        if len(candidates) >= 90:
            break
        for lic_slug in ("by", "cc0"):
            params = {
                "type": "models",
                "q": q,
                "categories": "cars-vehicles",
                "downloadable": "true",
                "licenses": lic_slug,
                "max_face_count": 22000,
                "min_face_count": 1800,
                "sort_by": "-likeCount",
                "count": 24,
            }
            data = _sf_get(f"{SKETCHFAB_API}/search", headers, params=params)
            time.sleep(0.45)
            if not data:
                continue
            for res in data.get("results", []):
                uid = res.get("uid")
                if not uid or uid in seen_uids:
                    continue
                if not _is_clean_unbranded_car(res):
                    continue
                thumb = _pick_thumbnail_url(res)
                if not thumb:
                    continue
                seen_uids.add(uid)
                candidates.append({
                    "uid": uid,
                    "name": res.get("name", "Sports Car"),
                    "thumb": thumb,
                    "faces": int(res.get("faceCount") or 0),
                    "likes": int(res.get("likeCount") or 0),
                })

    print(f"[Sketchfab] Filtered clean candidates: {len(candidates)}. Running Pre-Download VLM Gate (>=8.5/10)...", flush=True)
    candidates.sort(key=lambda x: x["likes"], reverse=True)

    # VLM gate & authoritative license verify
    for cand in candidates:
        if len(selected) >= target_count + 4:  # small buffer in case a download fails
            break
        ok, score, tier = _gemini_vision_car_gate(cand["thumb"], cand["name"])
        time.sleep(0.4)
        if not ok:
            continue
        meta = _sf_get(f"{SKETCHFAB_API}/models/{cand['uid']}", headers)
        time.sleep(0.35)
        if not meta or not meta.get("isDownloadable"):
            continue
        lic_slug = ((meta.get("license") or {}).get("slug") or "").lower()
        if lic_slug not in ("by", "cc0"):
            continue
        author = (meta.get("user") or {}).get("displayName") or (meta.get("user") or {}).get("username") or "Sketchfab Artist"
        selected.append({
            "uid": cand["uid"],
            "name": meta.get("name") or cand["name"],
            "author": author,
            "license": "CC0-1.0" if lic_slug == "cc0" else "CC-BY-4.0",
            "viewer_url": meta.get("viewerUrl") or f"https://sketchfab.com/3d-models/{cand['uid']}",
            "vlm_score": score,
            "preferred_tier": tier,
            "approved_carryover": False,
        })
        print(f"  [VLM PASS] {score:.1f}/10 | {meta.get('name')} ({lic_slug}) -> {tier}", flush=True)

    # Phase 3: Download + Mobile GLB Optimize into 4 Tiers x 5 Cars
    tier_slots: Dict[str, List[Dict[str, Any]]] = {t: [] for t, _, _ in TIER_ORDER}
    final_cars: List[Dict[str, Any]] = []
    tmp_raw_dir = Path(tempfile.mkdtemp(prefix="sf_raw_cars_"))

    try:
        for car in selected:
            if len(final_cars) >= target_count:
                break
            pref_tier = car["preferred_tier"]
            assigned_tier = pref_tier if len(tier_slots[pref_tier]) < 5 else None
            if assigned_tier is None:
                for t_name, _, cap in TIER_ORDER:
                    if len(tier_slots[t_name]) < cap:
                        assigned_tier = t_name
                        break
            if assigned_tier is None:
                break

            tier_prefix = dict((t, p) for t, p, _ in TIER_ORDER)[assigned_tier]
            slot_num = len(tier_slots[assigned_tier]) + 1
            rel_path = f"models/cars/{assigned_tier}/{tier_prefix}_{slot_num:02d}.glb"
            raw_glb = tmp_raw_dir / f"{car['uid']}.glb"
            opt_glb = cars_out_dir.parent.parent / rel_path

            if not _download_sketchfab_model(car["uid"], headers, raw_glb):
                print(f"  [WARN] Download failed for {car['name']} ({car['uid']}), skipping", flush=True)
                continue
            time.sleep(0.5)

            opt_stats = optimize_glb_mobile(raw_glb, opt_glb, target_max_kb=1180.0, max_tris=15000)
            record = {
                "id": f"{tier_prefix}_{slot_num:02d}",
                "tier": assigned_tier,
                "file": rel_path,
                "name": car["name"],
                "author": car["author"],
                "license": car["license"],
                "uid": car["uid"],
                "viewer_url": car["viewer_url"],
                "vlm_score": car["vlm_score"],
                "raw_kb": opt_stats["raw_kb"],
                "opt_kb": opt_stats["opt_kb"],
                "raw_tris": opt_stats["raw_tris"],
                "opt_tris": opt_stats["opt_tris"],
                "optimization": opt_stats["applied_step"],
            }
            tier_slots[assigned_tier].append(record)
            final_cars.append(record)
            print(
                f"  [SAVED {len(final_cars):02d}/{target_count}] {record['id']} | {record['name']} | "
                f"{record['raw_kb']:.0f}KB -> {record['opt_kb']:.1f}KB | "
                f"{record['raw_tris']} -> {record['opt_tris']} tris",
                flush=True,
            )
    finally:
        shutil.rmtree(tmp_raw_dir, ignore_errors=True)

    if len(final_cars) < target_count:
        raise RuntimeError(f"Sketchfab fetched only {len(final_cars)}/{target_count} cars; ZERO FALLBACK policy enforces 20 real cars.")
    return final_cars
