"""Sketchfab Data API v3 Fetcher for 20 Sharp, Zero-Duplicate, Tier-Accurate Racing Cars.

Upgrades enforced:
1. Sharp >= 512px textures (NO tex_256px_q52); target 0.8–1.5 MB per car, <= 15,000 tris.
2. ZERO duplicates (strictly deduplicated by UID and normalized model name; Tiara GT '83 & Coupe '33 Hot Rod banned).
3. True Modern Tier 4 Hypercars: ZERO 1967–1991 retro/classic/hot-rod cars in Tier 4
   (Chapman '91, Tanner '72, carson annihilator street rod, Maureen '67 banned from Tier 4).
   Fetches brand-new modern aerodynamic unbranded Supercar/Hypercar .glb from Sketchfab API v3
   gated by Gemini Vision >= 8.8/10 for Tier 4.
4. Never prints or logs SKETCHFAB_API_TOKEN or GEMINI_API_KEY.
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

# Approved non-duplicate carryover cars (re-downloaded & re-optimized at sharp >=512px)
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
    "tomaso", "delorean", "dmc", "oldsmobile", "lykan", "lancia", "stratos", "quadra", "2077",
    "lego", "minecraft", "voxel", "toy", "cartoon", "chibi", "toon", "pixel", "damaged",
    "wreck", "destroyed", "rust", "rusty", "abandoned", "burnt", "interior", "engine", "wheel",
    "tire", "rim", "truck", "bus", "van", "tank", "bike", "motorcycle", "boat", "plane",
    "helicopter", "train", "tractor", "ambulance", "police", "taxi", "pack", "collection", "set",
}

# Explicitly banned duplicate / retro-wrong-tier names from Run #20
BANNED_TITLE_SUBSTRINGS = (
    "tiara gt",
    "coupe '33",
    "hot rod",
    "chapman '91",
    "tanner '72",
    "carson annihilator",
    "maureen '67",
)

RETRO_YEAR_RE = re.compile(r"(?:'[3-9]\d\b|\b19[3-9]\d\b|classic|vintage|retro|oldtimer|hot\s*rod|antique)")

HYPERCAR_QUERIES = [
    "futuristic sports car",
    "hypercar",
    "hypercar concept",
    "sci fi car",
    "sci fi supercar",
    "modern supercar",
    "supercar",
    "concept car",
    "cyberpunk car",
    "cyberpunk supercar",
    "aerodynamic concept car",
    "gt prototype race car",
    "electric hypercar",
    "futuristic racing car",
    "exotic supercar",
    "racing supercar",
    "future sports car",
    "prototype racing car",
]

GENERAL_QUERIES = [
    "sports car",
    "supercar",
    "drift car",
    "gt car",
    "race car",
    "coupe sports car",
    "street racing car",
    "muscle car",
    "roadster sports car",
    "concept car",
    "rally car",
    "low poly sports car",
    "game ready car",
    "jdm car",
    "tuner car",
    "arcade racing car",
    "racing coupe",
    "track car",
    "drift coupe",
    "stock car",
    "gt3 car",
    "speedster car",
    "modern coupe",
    "street car",
    "sport coupe",
]


def _normalize_title_key(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()
    cleaned = re.sub(r"\b(v\d+|3d|model|free|low\s*poly|game\s*ready|car)\b", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _is_retro_or_classic(name: str, tags: str = "") -> bool:
    blob = f"{name} {tags}".lower()
    return bool(RETRO_YEAR_RE.search(blob))


def _is_clean_unbranded_car(item: Dict[str, Any], require_modern: bool = False) -> bool:
    name = (item.get("name") or "").lower()
    tags = " ".join((t.get("name") or "").lower() for t in item.get("tags", []))
    desc = (item.get("description") or "")[:300].lower()
    blob = f"{name} {tags}"

    for bad_sub in BANNED_TITLE_SUBSTRINGS:
        if bad_sub in name:
            return False
    for bad in BANNED_KEYWORDS:
        if re.search(rf"\b{re.escape(bad)}\b", blob):
            return False
    if any(w in desc for w in ("ferrari", "lamborghini", "porsche", "bmw", "mercedes", "bugatti", "lancia", "delorean", "tomaso")):
        return False
    if require_modern and _is_retro_or_classic(name, tags):
        return False
    faces = int(item.get("faceCount") or 0)
    if faces < 1800 or faces > 125000:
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
                time.sleep(min(20, 3 * (attempt + 1)))
                continue
            if resp.status_code == 200:
                return resp.json()
            return None
        except Exception:
            time.sleep(1.5)
    return None


def _gemini_vision_car_gate(
    thumb_url: str,
    title: str,
    require_modern_hyper: bool = False,
) -> Tuple[bool, float, str, bool]:
    """Returns (passed, score, tier, is_modern_hypercar)."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing for Pre-Download Vision Filter")
    r = requests.get(thumb_url, timeout=25)
    if r.status_code != 200 or len(r.content) < 1000:
        return False, 0.0, "tier2_drift", False
    b64 = base64.b64encode(r.content).decode("ascii")
    mime = r.headers.get("Content-Type", "image/jpeg").split(";")[0]
    extra_rule = (
        "CRITICAL HYPERCAR CHECK: Set is_modern_hypercar=true ONLY if it is a sleek, ultra-modern or futuristic "
        "aerodynamic supercar/hypercar (low-slung wedge body, aggressive vents/diffuser, modern LED headlights, post-2015 design). "
        "Set is_modern_hypercar=false for ANY 1960s-1990s retro/classic/muscle/vintage/hot-rod car!\n"
        if require_modern_hyper
        else "Set is_modern_hypercar=true ONLY if it is a sleek modern/futuristic post-2015 supercar or hypercar (NOT retro/classic/1960s-1990s).\n"
    )
    prompt = (
        f"Evaluate this 3D car model thumbnail (title: '{title}') for a AAA mobile 3D racing game (like Race Master 3D / Asphalt).\n"
        f"{extra_rule}"
        f"Return STRICT JSON ONLY:\n"
        f'{{"pass": true/false, "score": 0.0-10.0, "is_modern_hypercar": true/false, '
        f'"tier": "tier1_street"|"tier2_drift"|"tier3_supercar"|"tier4_hypercar", "reason": "short"}}\n'
        f"REJECT (pass=false, score<8.0) if: blocky/voxel/toy/cartoon/chibi, wrecked/rusty, multiple cars, "
        f"truck/van/bus/SUV, visible real-world trademarked brand badge (Ferrari/Porsche/BMW/Audi/Lamborghini/etc), "
        f"or missing wheels/unfinished grey clay mesh.\n"
        f"APPROVE (pass=true) ONLY if it is a single sleek, complete, aerodynamic car with clean paint/materials."
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": mime, "data": b64}}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    models = ("gemini-2.5-flash", "gemini-2.5-flash-lite")
    for model_name in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        for attempt in range(3):
            try:
                resp = requests.post(url, json=payload, timeout=40)
                if resp.status_code == 429:
                    time.sleep(2.5 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    time.sleep(1.0)
                    continue
                data = resp.json()
                parsed = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
                score = float(parsed.get("score", 0.0))
                is_mod_hyper = bool(parsed.get("is_modern_hypercar", False))
                min_score = 8.8 if require_modern_hyper else 8.0
                ok = bool(parsed.get("pass", False)) and score >= min_score
                if require_modern_hyper and not is_mod_hyper:
                    ok = False
                tier = str(parsed.get("tier", "tier2_drift"))
                if tier not in {"tier1_street", "tier2_drift", "tier3_supercar", "tier4_hypercar"}:
                    tier = "tier4_hypercar" if is_mod_hyper else "tier2_drift"
                if tier == "tier4_hypercar" and not is_mod_hyper:
                    tier = "tier2_drift"
                return ok, score, tier, is_mod_hyper
            except Exception:
                time.sleep(1.0)
    return False, 0.0, "tier2_drift", False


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


def download_sketchfab_model(uid: str, headers: Dict[str, str], out_raw_glb: Path) -> bool:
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


def _search_candidates(
    queries: List[str],
    headers: Dict[str, str],
    seen_uids: set,
    seen_titles: set,
    require_modern: bool,
    cap: int,
) -> List[Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []
    for q in queries:
        if len(candidates) >= cap:
            break
        for lic_slug in ("by", "cc0"):
            params = {
                "type": "models",
                "q": q,
                "downloadable": "true",
                "licenses": lic_slug,
                "max_face_count": 120000,
                "min_face_count": 1800,
                "sort_by": "-likeCount",
                "count": 24,
            }
            data = _sf_get(f"{SKETCHFAB_API}/search", headers, params=params)
            time.sleep(0.4)
            if not data:
                continue
            for res in data.get("results", []):
                uid = res.get("uid")
                name = res.get("name", "Sports Car")
                tkey = _normalize_title_key(name)
                if not uid or uid in seen_uids or not tkey or tkey in seen_titles:
                    continue
                if not _is_clean_unbranded_car(res, require_modern=require_modern):
                    continue
                thumb = _pick_thumbnail_url(res)
                if not thumb:
                    continue
                seen_uids.add(uid)
                seen_titles.add(tkey)
                candidates.append({
                    "uid": uid,
                    "name": name,
                    "thumb": thumb,
                    "faces": int(res.get("faceCount") or 0),
                    "likes": int(res.get("likeCount") or 0),
                })
    candidates.sort(key=lambda x: x["likes"], reverse=True)
    return candidates


def fetch_20_sketchfab_cars(cars_out_dir: Path, target_count: int = 20) -> List[Dict[str, Any]]:
    token = os.environ.get("SKETCHFAB_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("SKETCHFAB_API_TOKEN missing in environment")
    headers = {"Authorization": f"Token {token}"}

    seen_uids: set = set()
    seen_titles: set = set()
    selected_hyper: List[Dict[str, Any]] = []
    selected_other: List[Dict[str, Any]] = []

    # Phase 1: Preserve 3 clean approved cars (Tier 1/2/3)
    print("[Sketchfab] Phase 1: Loading 3 approved carryover cars...", flush=True)
    for item in APPROVED_CARS:
        uid = item["uid"]
        meta = _sf_get(f"{SKETCHFAB_API}/models/{uid}", headers)
        time.sleep(0.3)
        if not meta:
            continue
        name = meta.get("name") or item["fallback_name"]
        lic = (meta.get("license") or {}).get("slug", "by")
        author = (meta.get("user") or {}).get("displayName") or (meta.get("user") or {}).get("username") or "Sketchfab Artist"
        selected_other.append({
            "uid": uid,
            "name": name,
            "author": author,
            "license": f"CC-{lic.upper()}" if lic != "cc0" else "CC0-1.0",
            "viewer_url": meta.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}",
            "vlm_score": item["pre_vlm_score"],
            "preferred_tier": item["tier"],
            "is_modern_hypercar": False,
        })
        seen_uids.add(uid)
        seen_titles.add(_normalize_title_key(name))

    # Phase 2: Strictly fetch 5 brand-new MODERN aerodynamic Hypercars (VLM >= 8.8/10) for Tier 4
    print("[Sketchfab] Phase 2: Searching modern aerodynamic unbranded Hypercars (VLM >= 8.8/10)...", flush=True)
    hyper_cands = _search_candidates(HYPERCAR_QUERIES, headers, seen_uids, seen_titles, require_modern=True, cap=140)
    print(f"[Sketchfab] Modern hypercar candidates: {len(hyper_cands)}", flush=True)
    for cand in hyper_cands:
        if len(selected_hyper) >= 5:
            break
        ok, score, _tier, is_mod = _gemini_vision_car_gate(cand["thumb"], cand["name"], require_modern_hyper=True)
        time.sleep(0.8)
        if not ok or not is_mod:
            continue
        meta = _sf_get(f"{SKETCHFAB_API}/models/{cand['uid']}", headers)
        time.sleep(0.3)
        if not meta or not meta.get("isDownloadable"):
            continue
        lic_slug = ((meta.get("license") or {}).get("slug") or "").lower()
        if lic_slug not in ("by", "cc0"):
            continue
        author = (meta.get("user") or {}).get("displayName") or (meta.get("user") or {}).get("username") or "Sketchfab Artist"
        selected_hyper.append({
            "uid": cand["uid"],
            "name": meta.get("name") or cand["name"],
            "author": author,
            "license": "CC0-1.0" if lic_slug == "cc0" else "CC-BY-4.0",
            "viewer_url": meta.get("viewerUrl") or f"https://sketchfab.com/3d-models/{cand['uid']}",
            "vlm_score": score,
            "preferred_tier": "tier4_hypercar",
            "is_modern_hypercar": True,
        })
        print(f"  [HYPER PASS] {score:.1f}/10 | {meta.get('name')} ({lic_slug})", flush=True)

    if len(selected_hyper) < 5:
        raise RuntimeError(f"Only {len(selected_hyper)}/5 modern Tier 4 hypercars passed VLM >= 8.8/10 (ZERO retro fallback).")

    # Phase 3: Fill Tiers 1-3 (15 slots total across street/drift/supercar + 1 spare) with 0 duplicates
    print("[Sketchfab] Phase 3: Searching clean unbranded Street/Drift/Supercar candidates (VLM >= 8.0/10)...", flush=True)
    gen_cands = _search_candidates(GENERAL_QUERIES, headers, seen_uids, seen_titles, require_modern=False, cap=200)
    print(f"[Sketchfab] Phase 3 general candidates: {len(gen_cands)}", flush=True)
    for cand in gen_cands:
        if len(selected_other) >= 16:
            break
        ok, score, tier, is_mod = _gemini_vision_car_gate(cand["thumb"], cand["name"], require_modern_hyper=False)
        time.sleep(0.8)
        if not ok:
            continue
        meta = _sf_get(f"{SKETCHFAB_API}/models/{cand['uid']}", headers)
        time.sleep(0.3)
        if not meta or not meta.get("isDownloadable"):
            continue
        lic_slug = ((meta.get("license") or {}).get("slug") or "").lower()
        if lic_slug not in ("by", "cc0"):
            continue
        author = (meta.get("user") or {}).get("displayName") or (meta.get("user") or {}).get("username") or "Sketchfab Artist"
        if tier == "tier4_hypercar":
            tier = "tier3_supercar"
        selected_other.append({
            "uid": cand["uid"],
            "name": meta.get("name") or cand["name"],
            "author": author,
            "license": "CC0-1.0" if lic_slug == "cc0" else "CC-BY-4.0",
            "viewer_url": meta.get("viewerUrl") or f"https://sketchfab.com/3d-models/{cand['uid']}",
            "vlm_score": score,
            "preferred_tier": tier,
            "is_modern_hypercar": is_mod,
        })
        print(f"  [CAR PASS] {score:.1f}/10 | {meta.get('name')} ({lic_slug}) -> {tier}", flush=True)

    # Phase 4: Download & optimize at sharp >= 512px (0.8-1.5 MB, <= 15,000 tris)
    tier_slots: Dict[str, List[Dict[str, Any]]] = {t: [] for t, _, _ in TIER_ORDER}
    final_cars: List[Dict[str, Any]] = []
    used_uids: set = set()
    tmp_raw_dir = Path(tempfile.mkdtemp(prefix="sf_raw_cars_"))

    try:
        # First fill Tier 4 strictly with modern hypercars
        for car in selected_hyper:
            if len(tier_slots["tier4_hypercar"]) >= 5:
                # Extra modern hypercars can boost tier3_supercar!
                if len(tier_slots["tier3_supercar"]) >= 5:
                    break
                assigned_tier = "tier3_supercar"
            else:
                assigned_tier = "tier4_hypercar"

            tier_prefix = dict((t, p) for t, p, _ in TIER_ORDER)[assigned_tier]
            slot_num = len(tier_slots[assigned_tier]) + 1
            rel_path = f"models/cars/{assigned_tier}/{tier_prefix}_{slot_num:02d}.glb"
            raw_glb = tmp_raw_dir / f"{car['uid']}.glb"
            opt_glb = cars_out_dir.parent.parent / rel_path

            if not download_sketchfab_model(car["uid"], headers, raw_glb):
                continue
            time.sleep(0.45)

            opt_stats = optimize_glb_mobile(raw_glb, opt_glb, target_max_kb=1500.0, max_tris=15000, min_tex_px=512)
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
                "is_modern_hypercar": True,
                "raw_kb": opt_stats["raw_kb"],
                "opt_kb": opt_stats["opt_kb"],
                "raw_tris": opt_stats["raw_tris"],
                "opt_tris": opt_stats["opt_tris"],
                "max_tex_px": opt_stats["max_tex_px"],
                "optimization": opt_stats["applied_step"],
            }
            tier_slots[assigned_tier].append(record)
            final_cars.append(record)
            used_uids.add(car["uid"])
            print(
                f"  [SAVED {len(final_cars):02d}/{target_count}] {record['id']} | {record['name']} | "
                f"{record['opt_kb']:.1f}KB | {record['opt_tris']} tris | tex={record['optimization']}",
                flush=True,
            )

        # Next fill Tiers 1, 2, 3
        for car in selected_other:
            if len(final_cars) >= target_count:
                break
            if car["uid"] in used_uids:
                continue
            pref_tier = car["preferred_tier"]
            if pref_tier == "tier4_hypercar":
                pref_tier = "tier3_supercar"
            assigned_tier = pref_tier if len(tier_slots[pref_tier]) < 5 else None
            if assigned_tier is None:
                for t_name, _, cap in TIER_ORDER[:3]:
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

            if not download_sketchfab_model(car["uid"], headers, raw_glb):
                continue
            time.sleep(0.45)

            opt_stats = optimize_glb_mobile(raw_glb, opt_glb, target_max_kb=1500.0, max_tris=15000, min_tex_px=512)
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
                "is_modern_hypercar": car.get("is_modern_hypercar", False),
                "raw_kb": opt_stats["raw_kb"],
                "opt_kb": opt_stats["opt_kb"],
                "raw_tris": opt_stats["raw_tris"],
                "opt_tris": opt_stats["opt_tris"],
                "max_tex_px": opt_stats["max_tex_px"],
                "optimization": opt_stats["applied_step"],
            }
            tier_slots[assigned_tier].append(record)
            final_cars.append(record)
            used_uids.add(car["uid"])
            print(
                f"  [SAVED {len(final_cars):02d}/{target_count}] {record['id']} | {record['name']} | "
                f"{record['opt_kb']:.1f}KB | {record['opt_tris']} tris | tex={record['optimization']}",
                flush=True,
            )
    finally:
        shutil.rmtree(tmp_raw_dir, ignore_errors=True)

    if len(tier_slots["tier4_hypercar"]) < 5 or len(final_cars) < target_count:
        raise RuntimeError(
            f"Car roster incomplete: total={len(final_cars)}/{target_count}, "
            f"tier4_hypercar={len(tier_slots['tier4_hypercar'])}/5 (ZERO FALLBACK)."
        )

    # Sort cleanly by tier & slot id
    final_cars.sort(key=lambda x: (x["tier"], x["id"]))
    return final_cars
