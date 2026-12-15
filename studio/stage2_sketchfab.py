"""Sketchfab Data API v3 Fetcher for 20 Sharp, Zero-Duplicate, Tier-Accurate Racing Cars.

Upgrades enforced:
1. Sharp >= 512px textures (NO tex_256px_q52); target 0.8–1.5 MB per car, STRICT <= 15,000 tris.
2. ZERO duplicates (strictly deduplicated by UID and normalized model name; Tiara GT '83 & Coupe '33 Hot Rod banned).
3. True Modern Tier 4 Hypercars: ZERO 1967–1991 retro/classic/hot-rod cars in Tier 4
   (Chapman '91, Tanner '72, carson annihilator street rod, Maureen '67 banned from Tier 4).
   Fetches modern aerodynamic unbranded Supercar/Hypercar .glb from Sketchfab API v3
   gated by Batch 4x3 Gemini Vision Contact-Sheet Filter (>= 8.8/10 for Tier 4, >= 8.0/10 for Tiers 1-3).
4. HF Smart Resume/Cache: reuses already-verified sharp (>=512px, <=15,000 tris) non-duplicate cars
   from Hugging Face Vault cache to cut run time to <10 minutes.
5. Never prints or logs SKETCHFAB_API_TOKEN or GEMINI_API_KEY.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from PIL import Image, ImageDraw

from studio.stage2_glb_opt import inspect_glb, optimize_glb_mobile, write_glb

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
    if faces < 1800 or faces > 95000:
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
                time.sleep(min(18, 3 * (attempt + 1)))
                continue
            if resp.status_code == 200:
                return resp.json()
            return None
        except Exception:
            time.sleep(1.2)
    return None


def _fetch_thumb_image(url: str) -> Optional[Image.Image]:
    try:
        r = requests.get(url, timeout=18)
        if r.status_code != 200 or len(r.content) < 800:
            return None
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        im.load()
        return im
    except Exception:
        return None


def _gemini_vision_car_gate_batch(
    batch: List[Dict[str, Any]],
    require_modern_hyper: bool = False,
) -> Dict[int, Tuple[bool, float, str, bool]]:
    """Evaluate up to 12 Sketchfab car thumbnails in ONE 4x3 numbered contact-sheet Gemini Vision call.

    Returns dict mapping 0-based index in `batch` -> (passed, score, tier, is_modern_hypercar).
    """
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing for Pre-Download Vision Filter")

    with ThreadPoolExecutor(max_workers=6) as ex:
        imgs = list(ex.map(lambda c: _fetch_thumb_image(c["thumb"]), batch))

    valid_slots: List[Tuple[int, Dict[str, Any], Image.Image]] = []
    for idx, (cand, im) in enumerate(zip(batch, imgs)):
        if im is not None:
            valid_slots.append((idx, cand, im))
    if not valid_slots:
        return {}

    cols, rows = 4, 3
    tw, th = 300, 220
    grid = Image.new("RGB", (cols * tw, rows * th), (18, 22, 30))
    draw = ImageDraw.Draw(grid)
    slot_lines: List[str] = []
    for slot_num, (orig_idx, cand, im) in enumerate(valid_slots, start=1):
        r_idx = (slot_num - 1) // cols
        c_idx = (slot_num - 1) % cols
        ox, oy = c_idx * tw, r_idx * th
        thumb = im.copy()
        thumb.thumbnail((tw - 12, th - 36), Image.Resampling.LANCZOS)
        grid.paste(thumb, (ox + (tw - thumb.width) // 2, oy + 28 + (th - 36 - thumb.height) // 2))
        draw.rectangle([ox + 2, oy + 2, ox + tw - 2, oy + th - 2], outline=(90, 110, 145), width=2)
        draw.rectangle([ox + 4, oy + 4, ox + tw - 4, oy + 26], fill=(26, 32, 46))
        draw.text((ox + 10, oy + 9), f"#{slot_num}: {cand['name'][:26]}", fill=(235, 245, 255))
        slot_lines.append(f"#{slot_num}: {cand['name']}")

    buf = io.BytesIO()
    grid.save(buf, format="JPEG", quality=82, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    extra_rule = (
        "CRITICAL HYPERCAR CHECK: Set is_modern_hypercar=true ONLY for sleek, ultra-modern or futuristic "
        "aerodynamic supercars/hypercars (low-slung wedge body, aggressive vents/diffuser, modern LED headlights, post-2015 design). "
        "Set is_modern_hypercar=false for ANY 1960s-1990s retro/classic/muscle/vintage/hot-rod car!\n"
        if require_modern_hyper
        else "Set is_modern_hypercar=true ONLY for sleek modern/futuristic post-2015 supercars or hypercars (NOT retro/classic/1960s-1990s).\n"
    )
    prompt = (
        f"Evaluate EVERY numbered 3D car thumbnail (#1 to #{len(valid_slots)}) in this 4x3 grid for a AAA mobile 3D racing game.\n"
        f"Titles:\n" + "\n".join(slot_lines) + "\n"
        f"{extra_rule}"
        f"Return STRICT JSON ONLY:\n"
        f'{{"items": [{{"slot": 1, "pass": true/false, "score": 0.0-10.0, "is_modern_hypercar": true/false, '
        f'"tier": "tier1_street"|"tier2_drift"|"tier3_supercar"|"tier4_hypercar"}}]}}\n'
        f"REJECT (pass=false, score<8.0) if: blocky/voxel/toy/cartoon/chibi, wrecked/rusty, multiple cars, "
        f"truck/van/bus/SUV, visible real-world trademarked brand badge (Ferrari/Porsche/BMW/Audi/Lamborghini/etc), "
        f"or missing wheels/unfinished grey clay mesh.\n"
        f"APPROVE (pass=true) ONLY if it is a single sleek, complete, aerodynamic car with clean paint/materials."
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": "image/jpeg", "data": b64}}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }

    min_score = 8.8 if require_modern_hyper else 8.0
    for model_name in ("gemini-2.5-flash", "gemini-2.5-flash-lite"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        for attempt in range(3):
            try:
                resp = requests.post(url, json=payload, timeout=50)
                if resp.status_code == 429:
                    time.sleep(2.5 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    time.sleep(1.0)
                    continue
                data = resp.json()
                parsed = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
                items = parsed.get("items") if isinstance(parsed, dict) else parsed
                if not isinstance(items, list):
                    continue
                out: Dict[int, Tuple[bool, float, str, bool]] = {}
                for row in items:
                    if not isinstance(row, dict):
                        continue
                    slot_num = int(row.get("slot") or 0)
                    if 1 <= slot_num <= len(valid_slots):
                        orig_idx = valid_slots[slot_num - 1][0]
                        score = float(row.get("score", 0.0))
                        is_mod = bool(row.get("is_modern_hypercar", False))
                        ok = bool(row.get("pass", False)) and score >= min_score
                        if require_modern_hyper and not is_mod:
                            ok = False
                        tier = str(row.get("tier", "tier2_drift"))
                        if tier not in {"tier1_street", "tier2_drift", "tier3_supercar", "tier4_hypercar"}:
                            tier = "tier4_hypercar" if is_mod else "tier2_drift"
                        if tier == "tier4_hypercar" and not is_mod:
                            tier = "tier2_drift"
                        out[orig_idx] = (ok, score, tier, is_mod)
                return out
            except Exception:
                time.sleep(1.2)
    return {}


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
                "max_face_count": 90000,
                "min_face_count": 1800,
                "sort_by": "-likeCount",
                "count": 24,
            }
            data = _sf_get(f"{SKETCHFAB_API}/search", headers, params=params)
            time.sleep(0.35)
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


def _resume_verified_cars_from_hf(
    hf_cache_dir: Optional[Path],
    cars_out_dir: Path,
    tier_slots: Dict[str, List[Dict[str, Any]]],
    final_cars: List[Dict[str, Any]],
    used_uids: set,
    seen_uids: set,
    seen_titles: set,
) -> int:
    if not hf_cache_dir or not (hf_cache_dir / "stage2_manifest.json").is_file():
        return 0
    try:
        manifest = json.loads((hf_cache_dir / "stage2_manifest.json").read_text(encoding="utf-8"))
    except Exception:
        return 0
    reused = 0
    tier_prefix_map = dict((t, p) for t, p, _ in TIER_ORDER)
    for c in manifest.get("cars", []):
        uid = c.get("uid")
        name = c.get("name", "")
        tier = c.get("tier")
        rel_src = c.get("file", "")
        if not uid or uid in used_uids or tier not in tier_slots or len(tier_slots[tier]) >= 5:
            continue
        tkey = _normalize_title_key(name)
        if not tkey or tkey in seen_titles:
            continue
        if any(b in name.lower() for b in BANNED_TITLE_SUBSTRINGS):
            continue
        if any(re.search(rf"\b{re.escape(bad)}\b", name.lower()) for bad in BANNED_KEYWORDS):
            continue
        if tier == "tier4_hypercar" and (not c.get("is_modern_hypercar") or _is_retro_or_classic(name)):
            continue
        src_glb = hf_cache_dir / rel_src
        if not src_glb.is_file() or src_glb.stat().st_size < 10000:
            continue
        try:
            info = inspect_glb(src_glb)
        except Exception:
            continue
        # Strict quality gate for HF cache reuse: sharp >=512px (or untextured vertex-colored), <=15,000 tris, <=1650 KB
        if info["triangles"] <= 0 or info["triangles"] > 15000 or info["size_kb"] > 1650.0:
            continue
        if info["images"] > 0 and info["max_tex_px"] < 512:
            continue

        slot_num = len(tier_slots[tier]) + 1
        prefix = tier_prefix_map[tier]
        rel_path = f"models/cars/{tier}/{prefix}_{slot_num:02d}.glb"
        dst_glb = cars_out_dir.parent.parent / rel_path
        dst_glb.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_glb, dst_glb)
        record = dict(c)
        record["id"] = f"{prefix}_{slot_num:02d}"
        record["file"] = rel_path
        record["opt_kb"] = info["size_kb"]
        record["opt_tris"] = info["triangles"]
        record["max_tex_px"] = info["max_tex_px"]
        tier_slots[tier].append(record)
        final_cars.append(record)
        used_uids.add(uid)
        seen_uids.add(uid)
        seen_titles.add(tkey)
        reused += 1
        print(
            f"  [HF-RESUME {len(final_cars):02d}/20] {record['id']} | {record['name']} | "
            f"{record['opt_kb']:.1f}KB | {record['opt_tris']} tris | tex={record['max_tex_px']}px",
            flush=True,
        )
    return reused


def fetch_20_sketchfab_cars(
    cars_out_dir: Path,
    target_count: int = 20,
    hf_cache_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    token = os.environ.get("SKETCHFAB_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("SKETCHFAB_API_TOKEN missing in environment")
    headers = {"Authorization": f"Token {token}"}

    seen_uids: set = set()
    seen_titles: set = set()
    used_uids: set = set()
    tier_slots: Dict[str, List[Dict[str, Any]]] = {t: [] for t, _, _ in TIER_ORDER}
    final_cars: List[Dict[str, Any]] = []

    # Phase 0: Smart HF Resume/Cache (reuse verified sharp >=512px, <=15k tris cars)
    reused = _resume_verified_cars_from_hf(
        hf_cache_dir, cars_out_dir, tier_slots, final_cars, used_uids, seen_uids, seen_titles
    )
    if reused:
        print(f"[Sketchfab] Smart HF Resume loaded {reused}/{target_count} verified cars!", flush=True)
    if len(final_cars) >= target_count and len(tier_slots["tier4_hypercar"]) >= 5:
        final_cars.sort(key=lambda x: (x["tier"], x["id"]))
        return final_cars

    need_hyper = max(0, 5 - len(tier_slots["tier4_hypercar"]))
    need_other = max(0, target_count - len(final_cars) - need_hyper)
    selected_hyper: List[Dict[str, Any]] = []
    selected_other: List[Dict[str, Any]] = []

    # Phase 1: Preserve 3 clean approved cars (Tier 1/2/3) if not already resumed
    if need_other > 0:
        print("[Sketchfab] Phase 1: Loading approved carryover cars...", flush=True)
        for item in APPROVED_CARS:
            uid = item["uid"]
            if uid in seen_uids:
                continue
            meta = _sf_get(f"{SKETCHFAB_API}/models/{uid}", headers)
            time.sleep(0.25)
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

    # Phase 2: Batch 4x3 VLM for Modern Tier 4 Hypercars (VLM >= 8.8/10)
    if need_hyper > 0:
        print(f"[Sketchfab] Phase 2: Batch 4x3 VLM searching {need_hyper} modern Hypercars (VLM >= 8.8/10)...", flush=True)
        hyper_cands = _search_candidates(HYPERCAR_QUERIES, headers, seen_uids, seen_titles, require_modern=True, cap=96)
        print(f"[Sketchfab] Modern hypercar candidates: {len(hyper_cands)}", flush=True)
        target_hyper_pool = need_hyper + 3  # small spare buffer in case any exceeds 15k tris
        for start in range(0, len(hyper_cands), 12):
            if len(selected_hyper) >= target_hyper_pool:
                break
            batch = hyper_cands[start : start + 12]
            verdicts = _gemini_vision_car_gate_batch(batch, require_modern_hyper=True)
            time.sleep(1.0)
            for idx, cand in enumerate(batch):
                if len(selected_hyper) >= target_hyper_pool:
                    break
                ok, score, _tier, is_mod = verdicts.get(idx, (False, 0.0, "tier2_drift", False))
                if not ok or not is_mod:
                    continue
                meta = _sf_get(f"{SKETCHFAB_API}/models/{cand['uid']}", headers)
                time.sleep(0.25)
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

        if len(selected_hyper) < need_hyper:
            raise RuntimeError(f"Only {len(selected_hyper)}/{need_hyper} modern Tier 4 hypercars passed VLM >= 8.8/10.")

    # Phase 3: Batch 4x3 VLM for Tiers 1-3 Street/Drift/Supercar (VLM >= 8.0/10)
    if need_other > 0:
        print(f"[Sketchfab] Phase 3: Batch 4x3 VLM searching {need_other} Street/Drift/Supercars (VLM >= 8.0/10)...", flush=True)
        gen_cands = _search_candidates(GENERAL_QUERIES, headers, seen_uids, seen_titles, require_modern=False, cap=144)
        print(f"[Sketchfab] Phase 3 general candidates: {len(gen_cands)}", flush=True)
        target_other_pool = need_other + 6  # buffer in case any model exceeds 15k tris after decimation
        for start in range(0, len(gen_cands), 12):
            if len(selected_other) >= target_other_pool:
                break
            batch = gen_cands[start : start + 12]
            verdicts = _gemini_vision_car_gate_batch(batch, require_modern_hyper=False)
            time.sleep(1.0)
            for idx, cand in enumerate(batch):
                if len(selected_other) >= target_other_pool:
                    break
                ok, score, tier, is_mod = verdicts.get(idx, (False, 0.0, "tier2_drift", False))
                if not ok:
                    continue
                meta = _sf_get(f"{SKETCHFAB_API}/models/{cand['uid']}", headers)
                time.sleep(0.25)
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

    # Phase 4: Download & optimize at sharp >= 512px (0.8-1.5 MB, STRICT <= 15,000 tris)
    tmp_raw_dir = Path(tempfile.mkdtemp(prefix="sf_raw_cars_"))
    tier_prefix_map = dict((t, p) for t, p, _ in TIER_ORDER)
    try:
        for car in selected_hyper:
            if len(tier_slots["tier4_hypercar"]) >= 5:
                if len(tier_slots["tier3_supercar"]) >= 5:
                    break
                assigned_tier = "tier3_supercar"
            else:
                assigned_tier = "tier4_hypercar"

            tier_prefix = tier_prefix_map[assigned_tier]
            slot_num = len(tier_slots[assigned_tier]) + 1
            rel_path = f"models/cars/{assigned_tier}/{tier_prefix}_{slot_num:02d}.glb"
            raw_glb = tmp_raw_dir / f"{car['uid']}.glb"
            opt_glb = cars_out_dir.parent.parent / rel_path

            if not download_sketchfab_model(car["uid"], headers, raw_glb):
                continue
            time.sleep(0.35)

            opt_stats = optimize_glb_mobile(raw_glb, opt_glb, target_max_kb=1500.0, max_tris=15000, min_tex_px=512)
            if opt_stats["opt_tris"] > 15000:
                print(f"  [SKIP >15k TRIS] {car['name']} stayed at {opt_stats['opt_tris']} tris after decimation", flush=True)
                opt_glb.unlink(missing_ok=True)
                continue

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

            tier_prefix = tier_prefix_map[assigned_tier]
            slot_num = len(tier_slots[assigned_tier]) + 1
            rel_path = f"models/cars/{assigned_tier}/{tier_prefix}_{slot_num:02d}.glb"
            raw_glb = tmp_raw_dir / f"{car['uid']}.glb"
            opt_glb = cars_out_dir.parent.parent / rel_path

            if not download_sketchfab_model(car["uid"], headers, raw_glb):
                continue
            time.sleep(0.35)

            opt_stats = optimize_glb_mobile(raw_glb, opt_glb, target_max_kb=1500.0, max_tris=15000, min_tex_px=512)
            if opt_stats["opt_tris"] > 15000:
                print(f"  [SKIP >15k TRIS] {car['name']} stayed at {opt_stats['opt_tris']} tris after decimation", flush=True)
                opt_glb.unlink(missing_ok=True)
                continue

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

    final_cars.sort(key=lambda x: (x["tier"], x["id"]))
    return final_cars
