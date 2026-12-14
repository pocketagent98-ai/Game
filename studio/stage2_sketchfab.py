"""SK Game Studio v6.0 — Sketchfab Data API v3 Supercar Fetcher & Pre-Download Gemini Vision Filter (`studio/stage2_sketchfab.py`).

ZERO Kenney toy cars, ZERO blocky fallbacks.
Searches Sketchfab Data API v3 (`categories=cars-vehicles`, `downloadable=true`, `cc0` & `by`, 3,000-25,000 faces),
filters out trademarked brands & toy/part models, gates thumbnails with Gemini Vision (>= 8.5/10),
verifies authoritative CC0/CC-BY license via `/v3/models/{uid}`, and downloads/packs >= 3 sleek supercars as `.glb`.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any
from urllib import parse as urlparse

from studio.router import StudioRouterV6

logger = logging.getLogger("studio.stage2_sketchfab")

SKETCHFAB_API_BASE = "https://api.sketchfab.com/v3"
SKETCHFAB_MIN_FACES = 3000
SKETCHFAB_MAX_FACES = 25000
HERO_MAX_TRIS = 30000
MAX_TEXTURE_PX = 1024
CAR_VLM_MIN_SCORE = 8.5

BANNED_TRADEMARK_BRANDS = (
    "ferrari", "lamborghini", "porsche", "bmw", "audi", "mercedes", "benz",
    "bugatti", "mclaren", "aston martin", "aston", "koenigsegg", "pagani",
    "corvette", "chevrolet", "chevy", "ford", "mustang", "camaro", "dodge",
    "challenger", "charger", "viper", "nissan", "gtr", "gt-r", "skyline",
    "toyota", "supra", "honda", "nsx", "civic", "subaru", "impreza", "mazda",
    "rx7", "rx-7", "rx8", "mitsubishi", "lancer", "evo", "volkswagen", "vw",
    "tesla", "maserati", "alfa romeo", "jaguar", "bentley", "rolls royce",
    "rolls-royce", "lotus", "lexus", "acura", "cadillac", "jeep", "fiat",
    "renault", "peugeot", "volvo", "hyundai", "kia", "pontiac", "plymouth",
    "delorean", "shelby", "hennessey", "rimac", "zenvo", "lykan",
    "de tomaso", "detomaso", "saleen", "noble", "spyker", "tvr", "gumpert",
    "pininfarina", "italdesign", "genesis", "infiniti", "suzuki", "datsun",
    "lancia", "opel", "vauxhall", "saab", "skoda", "chrysler", "buick",
    "lincoln", "caterham", "polestar", "lucid", "rivian", "fisker", "byd",
    "formula 1", "f1", "nascar", "indycar", "hot wheels", "hotwheels",
)

BANNED_TOY_OR_PART_TERMS = (
    "lego", "toy", "cartoon", "minecraft", "voxel", "roblox", "chibi",
    "blocky", "kenney", "pixel", "rc car", "miniature",
    "wreck", "rusty", "abandoned", "destroyed", "crashed", "burnt",
    "wheel only", "rim only", "tire only", "engine block",
    "chassis only", "steering wheel", "spoiler only",
    "truck", "bus", "tractor", "tank", "train", "boat", "plane", "helicopter",
    "bike", "motorcycle", "scooter", "van", "ambulance", "firetruck", "police",
)


def _match_banned_term(text: str, terms: tuple[str, ...]) -> str | None:
    low = " " + re.sub(r"[^a-z0-9]+", " ", text.lower()) + " "
    for term in terms:
        pat = " " + re.sub(r"[^a-z0-9]+", " ", term.lower()).strip() + " "
        if pat in low:
            return term
    return None


def _pick_best_thumbnail_url(model: dict[str, Any]) -> str:
    imgs = (model.get("thumbnails") or {}).get("images") or []
    if not imgs:
        return ""
    sorted_imgs = sorted(imgs, key=lambda x: abs(int(x.get("width", 0)) - 900))
    return str(sorted_imgs[0].get("url", ""))


def _judge_sketchfab_thumbnail(
    router: StudioRouterV6,
    model_name: str,
    face_count: int,
    thumb_path: Path,
) -> dict[str, Any]:
    """Pre-download Gemini Vision filter: STRICTLY reject toy/blocky/cartoon/LEGO (<= 3/10), approve only sleek supercars (>= 8.5/10)."""
    prompt = (
        f"You are an Art Director selecting sleek, realistic arcade supercars for a Race Master 3D-style mobile racing game.\n"
        f"Model title: '{model_name}' (reported faces: {face_count}).\n"
        "Inspect this Sketchfab 3D preview thumbnail strictly:\n"
        "- IMMEDIATELY REJECT (score <= 3.0, verdict='REJECT') if it is blocky, toy-like, cartoon, chibi, LEGO, voxel, Minecraft-style, "
        "crude flat-shaded primitive, damaged/rusty, untextured gray clay, only a single part (wheel/engine/interior), a truck/bus/bike, "
        "or clearly displays a real-world trademarked car brand logo (Ferrari, Lamborghini, Porsche, BMW, Audi, Mercedes, etc.).\n"
        "- APPROVE (score >= 8.5, verdict='PASS') ONLY if it is a complete, sleek, aerodynamic, realistic or high-detail arcade sports car / supercar / hypercar "
        "with proper sporty silhouette, clean tires/rims, painted bodywork, and game-ready visual quality.\n"
        "Return STRICT JSON ONLY:\n"
        '{"score": 8.8, "is_toy_or_blocky": false, "is_complete_supercar": true, "has_real_brand_logo": false, "verdict": "PASS", "notes": "1-sentence visual audit"}'
    )
    verdict_json, model_used = router.generate_vision_json(prompt, thumb_path, max_tokens=512)
    score = float(verdict_json.get("score", 0.0))
    is_toy = bool(verdict_json.get("is_toy_or_blocky", False))
    is_complete = bool(verdict_json.get("is_complete_supercar", False))
    has_brand = bool(verdict_json.get("has_real_brand_logo", False))
    verdict = str(verdict_json.get("verdict", "REJECT")).upper()
    passed = (not is_toy) and is_complete and (not has_brand) and score >= CAR_VLM_MIN_SCORE and verdict == "PASS"

    logger.info(
        "[Sketchfab Pre-VLM] '%s' (%d faces) -> score=%.2f/10 | toy=%s | complete=%s | brand=%s | verdict=%s | %s",
        model_name[:45],
        face_count,
        score,
        is_toy,
        is_complete,
        has_brand,
        "PASS" if passed else "REJECT",
        str(verdict_json.get("notes", ""))[:120],
    )
    return {
        "score": round(score, 2),
        "is_toy_or_blocky": is_toy,
        "is_complete_supercar": is_complete,
        "has_real_brand_logo": has_brand,
        "verdict": "PASS" if passed else "REJECT",
        "model_used": model_used,
        "notes": str(verdict_json.get("notes", "")),
        "passed": passed,
    }


def download_sketchfab_supercars(
    router: StudioRouterV6,
    dl_tmp: Path,
    assets_3d_dir: Path,
    previews_dir: Path,
) -> list[dict[str, Any]]:
    """Search Sketchfab Data API v3 (`categories=cars-vehicles`, `cc0`/`by`, 3k-25k faces), filter with Gemini Vision (>= 8.5/10), download >= 3 supercars as `.glb`.

    ZERO FALLBACK: Never falls back to Kenney toy cars or boxes; raises RuntimeError if < 3 supercars pass.
    """
    from studio.stage2_assets import (
        _http_get_bytes,
        _http_get_json,
        inspect_glb_metrics,
        pack_gltf_dir_to_glb,
        render_4view_glb_png,
    )

    token = os.environ.get("SKETCHFAB_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("SKETCHFAB_API_TOKEN missing in environment (ZERO fallback to Kenney allowed).")

    auth_headers = {"Authorization": f"Token {token}"}

    search_queries = [
        "supercar",
        "sports car",
        "hypercar",
        "concept car",
        "futuristic car",
        "race car",
        "cyberpunk car",
    ]

    candidates_by_uid: dict[str, dict[str, Any]] = {}
    for q in search_queries:
        for lic_param in ("cc0", "by"):
            params = urlparse.urlencode(
                {
                    "type": "models",
                    "q": q,
                    "categories": "cars-vehicles",
                    "downloadable": "true",
                    "licenses": lic_param,
                    "min_face_count": str(SKETCHFAB_MIN_FACES),
                    "max_face_count": str(SKETCHFAB_MAX_FACES),
                    "sort_by": "-likeCount",
                    "count": "24",
                }
            )
            url = f"{SKETCHFAB_API_BASE}/search?{params}"
            try:
                resp = _http_get_json(url, timeout_s=30.0, headers=auth_headers)
            except Exception as exc:
                logger.warning("[Sketchfab] Search failed for q='%s' (%s): %s", q, lic_param, str(exc)[:140])
                continue

            results = resp.get("results") or []
            kept_this_query = 0
            for m in results:
                uid = str(m.get("uid", "")).strip()
                if not uid or uid in candidates_by_uid:
                    continue
                if m.get("isDownloadable") is False:
                    continue

                raw_lic = m.get("license")
                if isinstance(raw_lic, dict):
                    lic_slug = str(raw_lic.get("slug") or lic_param).lower()
                    lic_label = str(raw_lic.get("label") or ("CC0 1.0" if lic_slug == "cc0" else "CC-BY 4.0"))
                elif isinstance(raw_lic, str) and raw_lic.strip():
                    lic_slug = raw_lic.strip().lower()
                    lic_label = "CC0 1.0" if lic_slug == "cc0" else "CC-BY 4.0"
                else:
                    lic_slug = lic_param
                    lic_label = "CC0 1.0" if lic_slug == "cc0" else "CC-BY 4.0"
                if lic_slug not in ("cc0", "by"):
                    continue

                faces = int(m.get("faceCount") or 0)
                if faces < SKETCHFAB_MIN_FACES or faces > SKETCHFAB_MAX_FACES:
                    continue

                name = str(m.get("name", ""))
                desc = str(m.get("description", ""))
                tags_str = " ".join(str(t.get("name", "")) for t in (m.get("tags") or []) if isinstance(t, dict))
                if _match_banned_term(f"{name} {tags_str} {desc[:250]}", BANNED_TRADEMARK_BRANDS):
                    continue
                if _match_banned_term(f"{name} {tags_str}", BANNED_TOY_OR_PART_TERMS):
                    continue

                thumb_url = _pick_best_thumbnail_url(m)
                if not thumb_url:
                    continue

                candidates_by_uid[uid] = {
                    "uid": uid,
                    "name": name,
                    "faces": faces,
                    "likes": int(m.get("likeCount") or 0),
                    "license_slug": lic_slug,
                    "license_label": lic_label,
                    "viewer_url": str(m.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}"),
                    "creator": str((m.get("user") or {}).get("displayName") or (m.get("user") or {}).get("username") or "Sketchfab Creator"),
                    "creator_url": str((m.get("user") or {}).get("profileUrl") or ""),
                    "thumb_url": thumb_url,
                }
                kept_this_query += 1
            logger.info("[Sketchfab] q='%s' lic=%s -> raw=%d, kept=%d (total=%d)", q, lic_param, len(results), kept_this_query, len(candidates_by_uid))
        if len(candidates_by_uid) >= 24:
            break

    sorted_cands = sorted(candidates_by_uid.values(), key=lambda c: c["likes"], reverse=True)
    logger.info("[Sketchfab] Collected %d clean unbranded car candidates (cars-vehicles, 3k-25k faces, CC0/CC-BY).", len(sorted_cands))
    if len(sorted_cands) < 3:
        raise RuntimeError(f"Sketchfab search returned only {len(sorted_cands)} clean unbranded car candidates (< 3 required; ZERO fallback).")

    slots = ["car_hero_racer", "car_rival_futuristic", "car_rival_sport"]
    approved_cars: list[dict[str, Any]] = []
    audited_count = 0
    max_to_audit = min(15, len(sorted_cands))

    for cand in sorted_cands[:max_to_audit]:
        if len(approved_cars) >= 3:
            break
        audited_count += 1
        uid = cand["uid"]
        thumb_path = dl_tmp / f"sf_thumb_{uid}.jpg"
        try:
            thumb_bytes = _http_get_bytes(cand["thumb_url"], timeout_s=30.0)
            if len(thumb_bytes) < 2000:
                continue
            thumb_path.write_bytes(thumb_bytes)
        except Exception as exc:
            logger.warning("[Sketchfab] Thumbnail download failed for %s: %s", uid, exc)
            continue

        try:
            vlm = _judge_sketchfab_thumbnail(router, cand["name"], cand["faces"], thumb_path)
        except Exception as exc:
            logger.warning("[Sketchfab] Pre-VLM failed for %s: %s", uid, exc)
            continue

        if not vlm["passed"]:
            continue

        try:
            detail = _http_get_json(f"{SKETCHFAB_API_BASE}/models/{uid}", timeout_s=20.0, headers=auth_headers)
            d_lic = detail.get("license")
            if isinstance(d_lic, dict) and d_lic.get("slug"):
                d_slug = str(d_lic["slug"]).lower()
                if d_slug not in ("cc0", "by"):
                    logger.warning("[Sketchfab] Rejecting '%s': authoritative license '%s' is not CC0/CC-BY", cand["name"], d_slug)
                    continue
                cand["license_slug"] = d_slug
                cand["license_label"] = str(d_lic.get("label") or ("CC0 1.0" if d_slug == "cc0" else "CC-BY 4.0"))
        except Exception as exc:
            logger.warning("[Sketchfab] Model detail lookup warning for %s: %s", uid, str(exc)[:100])

        slot_id = slots[len(approved_cars)]
        dest_glb = assets_3d_dir / f"{slot_id}.glb"
        try:
            dl_meta = _http_get_json(f"{SKETCHFAB_API_BASE}/models/{uid}/download", timeout_s=30.0, headers=auth_headers)
            glb_node = dl_meta.get("glb")
            gltf_node = dl_meta.get("gltf")

            if isinstance(glb_node, dict) and glb_node.get("url"):
                raw_glb = _http_get_bytes(str(glb_node["url"]), timeout_s=120.0)
                if len(raw_glb) < 20_000 or raw_glb[:4] != b"glTF":
                    raise RuntimeError(f"Invalid direct GLB download ({len(raw_glb)} bytes)")
                dest_glb.write_bytes(raw_glb)
            elif isinstance(gltf_node, dict) and gltf_node.get("url"):
                zip_bytes = _http_get_bytes(str(gltf_node["url"]), timeout_s=120.0)
                zpath = dl_tmp / f"sf_{uid}.zip"
                zpath.write_bytes(zip_bytes)
                extract_dir = dl_tmp / f"sf_extract_{uid}"
                extract_dir.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(zpath, "r") as zf:
                    zf.extractall(extract_dir)
                gltf_files = list(extract_dir.rglob("*.gltf"))
                glb_files = list(extract_dir.rglob("*.glb"))
                if glb_files:
                    shutil.copy2(glb_files[0], dest_glb)
                elif gltf_files:
                    pack_gltf_dir_to_glb(gltf_files[0], dest_glb, max_tex_px=MAX_TEXTURE_PX)
                else:
                    raise RuntimeError("Sketchfab archive had neither .gltf nor .glb")
            else:
                raise RuntimeError(f"Sketchfab download API returned no glb/gltf URL (keys={list(dl_meta.keys())})")

            metrics = inspect_glb_metrics(dest_glb)
            if metrics["triangles"] < SKETCHFAB_MIN_FACES or metrics["triangles"] > HERO_MAX_TRIS:
                logger.warning(
                    "[Sketchfab] Rejecting '%s' post-conversion: %d tris outside %d..%d",
                    cand["name"],
                    metrics["triangles"],
                    SKETCHFAB_MIN_FACES,
                    HERO_MAX_TRIS,
                )
                dest_glb.unlink(missing_ok=True)
                continue

            saved_thumb = previews_dir / f"sketchfab_thumb_{slot_id}.jpg"
            shutil.copy2(thumb_path, saved_thumb)
            preview_4view = previews_dir / f"4view_{slot_id}.png"
            view_info = render_4view_glb_png(dest_glb, preview_4view, title=f"{slot_id} ({cand['name'][:26]})")

            approved_cars.append(
                {
                    "id": slot_id,
                    "category": "hero_vehicle",
                    "file": f"assets_3d/{slot_id}.glb",
                    "model_name": cand["name"],
                    "sketchfab_uid": uid,
                    "creator": cand["creator"],
                    "creator_url": cand["creator_url"],
                    "source_name": f"Sketchfab ({cand['name']} by {cand['creator']})",
                    "source_url": cand["viewer_url"],
                    "license": cand["license_label"],
                    "license_slug": cand["license_slug"],
                    "triangles": metrics["triangles"],
                    "vertices": metrics["vertices"],
                    "sketchfab_reported_faces": cand["faces"],
                    "poly_limit": HERO_MAX_TRIS,
                    "poly_budget_pass": metrics["triangles"] <= HERO_MAX_TRIS,
                    "bytes": metrics["bytes"],
                    "sketchfab_thumbnail": f"previews_4view/{saved_thumb.name}",
                    "preview_4view": f"previews_4view/{preview_4view.name}",
                    "view_check": view_info,
                    "vlm_audit": vlm,
                }
            )
            logger.info(
                "[Sketchfab PASS] %s <- '%s' by %s (%s) | %d tris | %.2f MB | VLM=%.2f/10",
                slot_id,
                cand["name"],
                cand["creator"],
                cand["license_label"],
                metrics["triangles"],
                metrics["bytes"] / (1024.0 * 1024.0),
                vlm["score"],
            )
        except Exception as exc:
            logger.warning("[Sketchfab] Download/convert failed for '%s' (%s): %s", cand["name"], uid, str(exc)[:220])
            dest_glb.unlink(missing_ok=True)
            continue

    if len(approved_cars) < 3:
        raise RuntimeError(
            f"Sketchfab supercar gate FAILED: only {len(approved_cars)}/3 approved supercars (>= {CAR_VLM_MIN_SCORE}/10) "
            f"after auditing {audited_count} candidates. ZERO fallback to Kenney toy cars allowed."
        )

    return approved_cars
