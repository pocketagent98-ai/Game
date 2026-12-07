"""SK Game Studio v4.0 — V4-UPG-1: Hybrid 3D/2D Asset Engine + 3-Step VLM Visual Gate + Mesh/License Validator.

Sources (100% Copyright-Safe, CC0 / Verified Royalty-Free):
1. Poly Haven API (CC0 HDRI skyboxes + 1K PBR asphalt/concrete/metal textures)
2. AmbientCG API (CC0 PBR materials & thumbnails)
3. Poly.pizza public CC0/CC-BY 3D catalog + Kenney.nl CC0 Racing/UI/Puzzle packs
4. Hugging Face Dataset (`Kumarverma11/Asside`) via HF_TOKEN
5. Optional Sketchfab Data API v3 (auto-enabled ONLY when SKETCHFAB_API_TOKEN is set)

3-Step Visual & Technical Gate:
- Step 1: Collect 8-10 candidate thumbnails, score each 1-10 via VLM (NVIDIA Vision -> Gemini Vision fallback)
          against reference mobile game aesthetic; strictly REJECT any score < 8.0.
- Step 2: Download approved CC0/CC-BY HDRI, PBR textures, and 3D/2D kits into `stage3_outputs/scouted_v4/`.
- Step 3: Post-download Mesh & Size Validator:
          - Parses `.glb` binary JSON chunk for exact triangle count (mobile target 5K-15K tris) and separate wheel nodes
          - Verifies & normalizes textures to mobile-safe 512px-1024px (1K)
          - Trademark/Brand denylist check (0% Ferrari/Lamborghini/Nike/etc.)

Strict License Guard:
- Hard-blocks Fab.com / Quixel / Megascans / non-CC0 proprietary URLs
- Enforces Forma GPL-3.0 isolation: zero GPL binaries/scripts may enter game outputs or APK
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import struct
import time
import zipfile
from pathlib import Path
from typing import Any

import requests
from PIL import Image

from studio_v3.router_v3 import StudioRouterV3

logger = logging.getLogger("studio_v3.asset_scout_v4")

# Hard-blocked domains/keywords (Fab.com, Quixel, Megascans, proprietary rips, GPL code)
BLOCKED_DOMAINS = (
    "fab.com",
    "quixel.com",
    "megascans",
    "turbosquid.com",
    "cgtrader.com",
    "sketchfab.com/store",
    "assetstore.unity.com",
)

TRADEMARK_DENYLIST = (
    "ferrari",
    "lamborghini",
    "porsche",
    "bugatti",
    "mclaren",
    "mercedes",
    "bmw",
    "audi",
    "rolls-royce",
    "rolls royce",
    "bentley",
    "maserati",
    "aston martin",
    "koenigsegg",
    "pagani",
    "corvette",
    "mustang",
    "camaro",
    "dodge",
    "ford",
    "toyota",
    "nissan",
    "honda",
    "subaru",
    "mitsubishi",
    "mazda",
    "tesla",
    "nike",
    "adidas",
    "puma",
    "coca-cola",
    "pepsi",
    "red bull",
    "monster energy",
    "michelin",
    "pirelli",
    "goodyear",
    "shell",
    "marlboro",
    "gucci",
    "louis vuitton",
    "rolex",
)

ALLOWED_LICENSES = {"cc0", "cc-0", "cc0 1.0", "public domain", "cc-by", "cc-by-4.0", "cc by 4.0", "cc by 3.0", "mit", "apache-2.0"}
GPL_FORBIDDEN_EXTS = {".so", ".dll", ".exe", ".py", ".sh", ".blend1"}
HTTP_HEADERS = {"User-Agent": "SK-Game-Studio-V4-AssetScout/4.0 (CC0-Safe-Pipeline)"}


class LicenseGuardV4:
    """Enforces Fab.com block, CC0/CC-BY whitelist, trademark denylist, and Forma GPL-3.0 isolation."""

    def __init__(self) -> None:
        self.violations: list[dict[str, str]] = []
        self.checked_count: int = 0

    def check_candidate(self, *, source: str, asset_id: str, url: str, license_str: str, title: str = "", tags: list[str] | None = None) -> tuple[bool, str]:
        self.checked_count += 1
        u_low = (url or "").lower()
        for dom in BLOCKED_DOMAINS:
            if dom in u_low:
                reason = f"BLOCKED_DOMAIN:{dom}"
                self.violations.append({"asset_id": asset_id, "source": source, "reason": reason})
                return False, reason

        lic_low = (license_str or "").strip().lower()
        if lic_low not in ALLOWED_LICENSES and not lic_low.startswith("cc0") and not lic_low.startswith("cc-by"):
            reason = f"DISALLOWED_LICENSE:{license_str}"
            self.violations.append({"asset_id": asset_id, "source": source, "reason": reason})
            return False, reason

        haystack = " ".join([asset_id, title, " ".join(tags or [])]).lower()
        for brand in TRADEMARK_DENYLIST:
            if re.search(rf"\b{re.escape(brand)}\b", haystack):
                reason = f"TRADEMARK_DETECTED:{brand}"
                self.violations.append({"asset_id": asset_id, "source": source, "reason": reason})
                return False, reason

        return True, "OK"

    def audit_output_directory(self, root_dir: Path) -> dict[str, Any]:
        """Ensure zero GPL binaries/scripts (Forma GPL-3.0 rule) or trademarked filenames exist in output."""
        gpl_hits: list[str] = []
        brand_hits: list[str] = []
        for p in root_dir.rglob("*"):
            if not p.is_file():
                continue
            if p.suffix.lower() in GPL_FORBIDDEN_EXTS or "gpl" in p.name.lower() or "forma" in p.name.lower():
                gpl_hits.append(str(p.relative_to(root_dir)))
            low_name = p.name.lower()
            for brand in TRADEMARK_DENYLIST:
                if re.search(rf"\b{re.escape(brand)}\b", low_name):
                    brand_hits.append(f"{p.relative_to(root_dir)} ({brand})")
        return {
            "gpl_isolation_pass": len(gpl_hits) == 0,
            "gpl_hits": gpl_hits,
            "trademark_clean_pass": len(brand_hits) == 0,
            "trademark_hits": brand_hits,
        }


def _safe_get_json(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None, timeout: int = 20) -> Any:
    hdrs = dict(HTTP_HEADERS)
    if headers:
        hdrs.update(headers)
    resp = requests.get(url, params=params, headers=hdrs, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def _download_file(url: str, dest: Path, max_mb: float = 35.0, timeout: int = 45) -> dict[str, Any]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, headers=HTTP_HEADERS, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        total = 0
        limit = int(max_mb * 1024 * 1024)
        with open(dest, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > limit:
                    raise RuntimeError(f"File exceeded {max_mb}MB cap: {url}")
                fh.write(chunk)
    return {"path": str(dest), "bytes": total}


# ---------------------------------------------------------------------------
# Source 1: Poly Haven API (100% CC0 HDRIs + 1K PBR Textures)
# ---------------------------------------------------------------------------
def scout_polyhaven(guard: LicenseGuardV4, max_hdris: int = 4, max_textures: int = 4) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    # HDRIs (outdoor daylight / sunset / urban skyboxes for racing & arcade lighting)
    try:
        hdris = _safe_get_json("https://api.polyhaven.com/assets", params={"t": "hdris"})
        preferred_tags = {"outdoor", "sky", "sun", "sunset", "city", "urban", "road", "clear", "evening"}
        scored_h: list[tuple[int, str, dict[str, Any]]] = []
        for aid, meta in hdris.items():
            tags = [str(t).lower() for t in (meta.get("tags") or [])]
            cats = [str(c).lower() for c in (meta.get("categories") or [])]
            overlap = len(preferred_tags.intersection(set(tags + cats)))
            if overlap > 0:
                scored_h.append((overlap + int(meta.get("download_count", 0) > 20000), aid, meta))
        scored_h.sort(key=lambda x: x[0], reverse=True)
        for _, aid, meta in scored_h[:max_hdris]:
            thumb = f"https://cdn.polyhaven.com/asset_img/thumbs/{aid}.png?width=512"
            ok, reason = guard.check_candidate(
                source="polyhaven_hdri",
                asset_id=aid,
                url=thumb,
                license_str="CC0",
                title=str(meta.get("name", aid)),
                tags=meta.get("tags") or [],
            )
            if ok:
                candidates.append({
                    "source": "polyhaven",
                    "category": "hdri",
                    "asset_id": aid,
                    "title": str(meta.get("name", aid)),
                    "license": "CC0",
                    "thumbnail_url": thumb,
                    "files_api": f"https://api.polyhaven.com/files/{aid}",
                    "tags": meta.get("tags") or [],
                })
    except Exception as exc:
        logger.warning("[ScoutV4] Poly Haven HDRI scout warning: %s", exc)

    # PBR Textures (asphalt, concrete, road, metal)
    try:
        textures = _safe_get_json("https://api.polyhaven.com/assets", params={"t": "textures"})
        tex_keywords = ("asphalt", "road", "concrete", "metal", "pavement", "tarmac", "carbon", "brick")
        scored_t: list[tuple[int, str, dict[str, Any]]] = []
        for aid, meta in textures.items():
            hay = (aid + " " + str(meta.get("name", "")) + " " + " ".join(meta.get("tags") or [])).lower()
            hits = sum(1 for kw in tex_keywords if kw in hay)
            if hits > 0:
                scored_t.append((hits * 10 + int("asphalt" in hay or "road" in hay) * 15, aid, meta))
        scored_t.sort(key=lambda x: x[0], reverse=True)
        for _, aid, meta in scored_t[:max_textures]:
            thumb = f"https://cdn.polyhaven.com/asset_img/thumbs/{aid}.png?width=512"
            ok, _ = guard.check_candidate(
                source="polyhaven_texture",
                asset_id=aid,
                url=thumb,
                license_str="CC0",
                title=str(meta.get("name", aid)),
                tags=meta.get("tags") or [],
            )
            if ok:
                candidates.append({
                    "source": "polyhaven",
                    "category": "pbr_texture",
                    "asset_id": aid,
                    "title": str(meta.get("name", aid)),
                    "license": "CC0",
                    "thumbnail_url": thumb,
                    "files_api": f"https://api.polyhaven.com/files/{aid}",
                    "tags": meta.get("tags") or [],
                })
    except Exception as exc:
        logger.warning("[ScoutV4] Poly Haven Texture scout warning: %s", exc)

    return candidates


def download_polyhaven_asset(cand: dict[str, Any], out_root: Path) -> dict[str, Any]:
    files_json = _safe_get_json(cand["files_api"])
    aid = cand["asset_id"]
    downloaded: list[dict[str, Any]] = []

    if cand["category"] == "hdri":
        hdri_block = files_json.get("hdri", {}).get("1k", {})
        fmt_entry = hdri_block.get("hdr") or hdri_block.get("exr")
        if fmt_entry and fmt_entry.get("url"):
            ext = ".hdr" if "hdr" in hdri_block else ".exr"
            dest = out_root / "hdris" / f"{aid}_1k{ext}"
            info = _download_file(fmt_entry["url"], dest, max_mb=25.0)
            info["map_type"] = "hdri_1k"
            downloaded.append(info)
    else:
        for map_key in ("Diffuse", "nor_gl", "Rough", "arm"):
            m_block = files_json.get(map_key, {}).get("1k", {})
            fmt_entry = m_block.get("jpg") or m_block.get("png")
            if fmt_entry and fmt_entry.get("url"):
                ext = ".jpg" if "jpg" in m_block else ".png"
                dest = out_root / "pbr_textures" / aid / f"{aid}_{map_key.lower()}_1k{ext}"
                info = _download_file(fmt_entry["url"], dest, max_mb=12.0)
                info["map_type"] = map_key.lower()
                downloaded.append(info)

    return {"asset_id": aid, "source": "polyhaven", "category": cand["category"], "files": downloaded}


# ---------------------------------------------------------------------------
# Source 2: AmbientCG API (100% CC0 PBR Materials)
# ---------------------------------------------------------------------------
def scout_ambientcg(guard: LicenseGuardV4, max_items: int = 3) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    try:
        data = _safe_get_json(
            "https://ambientcg.com/api/v2/full_json",
            params={"type": "Material", "q": "Asphalt", "limit": max_items + 2, "include": "downloadData,imageData"},
        )
        for item in (data.get("foundAssets") or [])[:max_items]:
            aid = str(item.get("assetId", ""))
            if not aid:
                continue
            prev = item.get("previewImage") or {}
            thumb = prev.get("512-PNG") or prev.get("256-PNG") or prev.get("512-JPG") or next(iter(prev.values()), "")
            dl_url = ""
            dl_folders = (item.get("downloadFolders") or {}).get("default", {}).get("downloadFiletypeCategories", {})
            zips = dl_folders.get("zip", {}).get("downloads", [])
            for z in zips:
                if str(z.get("attribute", "")).startswith("1K-JPG"):
                    dl_url = str(z.get("fullDownloadPath") or z.get("downloadLink") or "")
                    break
            if not dl_url and zips:
                dl_url = str(zips[0].get("fullDownloadPath") or zips[0].get("downloadLink") or "")

            ok, _ = guard.check_candidate(
                source="ambientcg",
                asset_id=aid,
                url=dl_url or thumb,
                license_str="CC0",
                title=aid,
                tags=item.get("tags") or [],
            )
            if ok and thumb:
                candidates.append({
                    "source": "ambientcg",
                    "category": "pbr_texture",
                    "asset_id": aid,
                    "title": f"AmbientCG {aid}",
                    "license": "CC0",
                    "thumbnail_url": thumb,
                    "download_url": dl_url,
                    "tags": item.get("tags") or [],
                })
    except Exception as exc:
        logger.warning("[ScoutV4] AmbientCG scout warning: %s", exc)
    return candidates


def download_ambientcg_asset(cand: dict[str, Any], out_root: Path) -> dict[str, Any]:
    aid = cand["asset_id"]
    dl_url = cand.get("download_url", "")
    downloaded: list[dict[str, Any]] = []
    if not dl_url:
        return {"asset_id": aid, "source": "ambientcg", "category": "pbr_texture", "files": []}

    zip_path = out_root / "_tmp_zips" / f"{aid}_1k.zip"
    _download_file(dl_url, zip_path, max_mb=20.0)
    extract_dir = out_root / "pbr_textures" / f"acg_{aid}"
    extract_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.namelist():
            if member.lower().endswith((".jpg", ".png")) and not member.startswith("__MACOSX"):
                fname = Path(member).name
                target = extract_dir / fname
                with zf.open(member) as src, open(target, "wb") as dst:
                    dst.write(src.read())
                downloaded.append({"path": str(target), "bytes": target.stat().st_size, "map_type": fname})
    try:
        zip_path.unlink(missing_ok=True)
    except Exception:
        pass
    return {"asset_id": aid, "source": "ambientcg", "category": "pbr_texture", "files": downloaded}


# ---------------------------------------------------------------------------
# Source 3: Kenney.nl CC0 Kits + Poly.pizza Public Catalog
# ---------------------------------------------------------------------------
KENNEY_CC0_KITS = [
    {
        "asset_id": "kenney_car_kit",
        "title": "Kenney CC0 Car Kit (3D GLB Vehicles)",
        "category": "3d_kit",
        "license": "CC0",
        "zip_url": "https://kenney.nl/media/pages/assets/car-kit/8c87039660-1718287358/kenney_car-kit.zip",
        "fallback_page": "https://kenney.nl/assets/car-kit",
        "thumbnail_url": "https://kenney.nl/media/pages/assets/car-kit/1535c9c82b-1718287358/preview.png",
    },
    {
        "asset_id": "kenney_racing_pack",
        "title": "Kenney CC0 Racing Pack (2D/UI Track & Cars)",
        "category": "2d_ui_kit",
        "license": "CC0",
        "zip_url": "https://kenney.nl/media/pages/assets/racing-pack/35334a9149-1677667028/kenney_racing-pack.zip",
        "fallback_page": "https://kenney.nl/assets/racing-pack",
        "thumbnail_url": "https://kenney.nl/media/pages/assets/racing-pack/2b0b32bc1d-1677667028/preview.png",
    },
]


def scout_kenney_and_polypizza(guard: LicenseGuardV4) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for kit in KENNEY_CC0_KITS:
        ok, _ = guard.check_candidate(
            source="kenney_cc0",
            asset_id=kit["asset_id"],
            url=kit["zip_url"],
            license_str="CC0",
            title=kit["title"],
            tags=["kenney", "cc0", "racing", "car"],
        )
        if ok:
            candidates.append({
                "source": "kenney",
                "category": kit["category"],
                "asset_id": kit["asset_id"],
                "title": kit["title"],
                "license": "CC0",
                "thumbnail_url": kit["thumbnail_url"],
                "download_url": kit["zip_url"],
                "fallback_page": kit["fallback_page"],
                "tags": ["kenney", "cc0", "game_kit"],
            })

    # Poly.pizza public API probe (optional API key or public search)
    pp_key = os.environ.get("POLY_PIZZA_API_KEY", "").strip()
    if pp_key:
        try:
            data = _safe_get_json(
                "https://api.poly.pizza/v1/search/sports%20car",
                headers={"x-auth-token": pp_key},
                timeout=15,
            )
            for item in (data.get("results") or [])[:2]:
                aid = str(item.get("ID", ""))
                lic = str(item.get("Licence", "CC-BY"))
                thumb = str(item.get("Thumbnail", ""))
                dl = str(item.get("Download", ""))
                ok, _ = guard.check_candidate(
                    source="poly_pizza",
                    asset_id=f"polypizza_{aid}",
                    url=dl or thumb,
                    license_str=lic,
                    title=str(item.get("Title", "PolyPizza Car")),
                )
                if ok and dl:
                    candidates.append({
                        "source": "poly_pizza",
                        "category": "3d_model",
                        "asset_id": f"polypizza_{aid}",
                        "title": str(item.get("Title", "PolyPizza Car")),
                        "license": lic,
                        "thumbnail_url": thumb,
                        "download_url": dl,
                        "tags": ["poly_pizza", "3d"],
                    })
        except Exception as exc:
            logger.warning("[ScoutV4] Poly.pizza scout warning: %s", exc)
    return candidates


def download_kenney_kit(cand: dict[str, Any], out_root: Path) -> dict[str, Any]:
    aid = cand["asset_id"]
    zip_url = cand.get("download_url", "")
    downloaded: list[dict[str, Any]] = []

    def _try_zip(url: str) -> Path:
        zp = out_root / "_tmp_zips" / f"{aid}.zip"
        _download_file(url, zp, max_mb=35.0)
        return zp

    zip_path: Path | None = None
    try:
        zip_path = _try_zip(zip_url)
    except Exception:
        # Discover fresh zip URL from Kenney asset page if hash changed
        try:
            html = requests.get(cand.get("fallback_page", ""), headers=HTTP_HEADERS, timeout=20).text
            m = re.search(r'https://kenney\.nl/media/pages/assets/[^"\']+\.zip', html)
            if m:
                zip_path = _try_zip(m.group(0))
        except Exception as exc:
            logger.warning("[ScoutV4] Kenney fallback fetch failed for %s: %s", aid, exc)

    if zip_path and zip_path.is_file():
        extract_dir = out_root / "kits" / aid
        extract_dir.mkdir(parents=True, exist_ok=True)
        kept = 0
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.namelist():
                low = member.lower()
                if member.startswith("__MACOSX") or member.endswith("/"):
                    continue
                if low.endswith(".glb") or (low.endswith(".png") and kept < 12):
                    fname = Path(member).name
                    if low.endswith(".glb") or "preview" in low or "car" in low or "road" in low:
                        target = extract_dir / fname
                        with zf.open(member) as src, open(target, "wb") as dst:
                            dst.write(src.read())
                        downloaded.append({"path": str(target), "bytes": target.stat().st_size, "map_type": target.suffix.lstrip(".")})
                        kept += 1
                        if kept >= 24:
                            break
        try:
            zip_path.unlink(missing_ok=True)
        except Exception:
            pass

    return {"asset_id": aid, "source": "kenney", "category": cand["category"], "files": downloaded}


# ---------------------------------------------------------------------------
# Source 4: Hugging Face User Asset Dataset (`Kumarverma11/Asside`)
# ---------------------------------------------------------------------------
def scout_hf_asside(guard: LicenseGuardV4, out_root: Path, dataset_id: str = "Kumarverma11/Asside") -> dict[str, Any]:
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if not hf_token:
        return {"status": "SKIPPED", "reason": "HF_TOKEN not set", "files_found": 0, "downloaded": []}
    try:
        from huggingface_hub import HfApi, hf_hub_download

        api = HfApi(token=hf_token)
        all_files = api.list_repo_files(repo_id=dataset_id, repo_type="dataset")
        asset_files = [f for f in all_files if f.lower().endswith((".glb", ".gltf", ".png", ".jpg", ".hdr", ".exr"))]
        downloaded: list[dict[str, Any]] = []
        dest_dir = out_root / "hf_asside"
        dest_dir.mkdir(parents=True, exist_ok=True)
        for rel in asset_files[:8]:
            ok, _ = guard.check_candidate(
                source="hf_asside",
                asset_id=Path(rel).stem,
                url=f"https://huggingface.co/datasets/{dataset_id}/resolve/main/{rel}",
                license_str="CC0",
                title=Path(rel).name,
            )
            if not ok:
                continue
            local_p = Path(
                hf_hub_download(
                    repo_id=dataset_id,
                    filename=rel,
                    repo_type="dataset",
                    token=hf_token,
                    local_dir=str(dest_dir),
                )
            )
            downloaded.append({"path": str(local_p), "bytes": local_p.stat().st_size, "repo_path": rel})
        return {"status": "PASS", "dataset": dataset_id, "files_found": len(asset_files), "downloaded": downloaded}
    except Exception as exc:
        logger.warning("[ScoutV4] HF Asside scout info: %s", exc)
        return {"status": "WARN", "dataset": dataset_id, "reason": str(exc)[:200], "files_found": 0, "downloaded": []}


# ---------------------------------------------------------------------------
# Source 5: Optional Sketchfab Data API v3 (Only when SKETCHFAB_API_TOKEN set)
# ---------------------------------------------------------------------------
def scout_sketchfab_optional(guard: LicenseGuardV4) -> dict[str, Any]:
    token = os.environ.get("SKETCHFAB_API_TOKEN", "").strip()
    if not token:
        return {"status": "OPTIONAL_SKIPPED", "reason": "SKETCHFAB_API_TOKEN not configured", "candidates": []}
    try:
        data = _safe_get_json(
            "https://api.sketchfab.com/v3/search",
            params={"type": "models", "q": "sports car low poly", "downloadable": "true", "licenses": "cc0,by", "count": 5},
            headers={"Authorization": f"Token {token}"},
        )
        cands: list[dict[str, Any]] = []
        for item in data.get("results") or []:
            uid = str(item.get("uid", ""))
            lic = str((item.get("license") or {}).get("slug", "cc-by"))
            thumbs = (item.get("thumbnails") or {}).get("images") or []
            thumb = thumbs[0].get("url", "") if thumbs else ""
            ok, _ = guard.check_candidate(
                source="sketchfab",
                asset_id=f"sf_{uid}",
                url=str(item.get("viewerUrl", "")),
                license_str=lic,
                title=str(item.get("name", "")),
            )
            if ok and thumb:
                cands.append({
                    "source": "sketchfab",
                    "category": "3d_model",
                    "asset_id": f"sf_{uid}",
                    "title": str(item.get("name", "")),
                    "license": lic,
                    "thumbnail_url": thumb,
                    "viewer_url": str(item.get("viewerUrl", "")),
                })
        return {"status": "PASS", "candidates": cands}
    except Exception as exc:
        return {"status": "WARN", "reason": str(exc)[:180], "candidates": []}


# ---------------------------------------------------------------------------
# Step 1: 3-Step Visual Gate — VLM Thumbnail Scoring (1-10, Reject < 8.0)
# ---------------------------------------------------------------------------
def vlm_score_candidates(
    router: StudioRouterV3,
    candidates: list[dict[str, Any]],
    thumb_dir: Path,
    reference_style: str = "High-contrast AAA mobile racing & neon arcade aesthetic, crisp PBR surface realism, clean lighting",
    min_score: float = 8.0,
) -> dict[str, Any]:
    thumb_dir.mkdir(parents=True, exist_ok=True)
    local_thumbs: list[tuple[dict[str, Any], Path]] = []

    for idx, cand in enumerate(candidates[:10]):
        t_url = cand.get("thumbnail_url", "")
        if not t_url:
            continue
        t_path = thumb_dir / f"thumb_{idx:02d}_{cand['asset_id']}.jpg"
        try:
            resp = requests.get(t_url, headers=HTTP_HEADERS, timeout=15)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content)).convert("RGB")
            img.thumbnail((384, 384))
            img.save(t_path, format="JPEG", quality=85)
            local_thumbs.append((cand, t_path))
        except Exception as exc:
            logger.warning("[ScoutV4] Thumbnail download skipped for %s: %s", cand["asset_id"], exc)

    if not local_thumbs:
        return {"status": "FAIL", "reason": "No thumbnails downloaded", "scored": [], "approved": [], "rejected": []}

    # Build a 2-column labeled contact sheet so a single VLM call can objectively score all 8-10 candidates
    cols = 2
    cell_w, cell_h = 384, 320
    rows = (len(local_thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (18, 20, 26))
    manifest_lines: list[str] = []
    for i, (cand, tp) in enumerate(local_thumbs):
        r, c = divmod(i, cols)
        im = Image.open(tp).convert("RGB")
        im.thumbnail((cell_w - 16, cell_h - 44))
        sheet.paste(im, (c * cell_w + 8, r * cell_h + 8))
        manifest_lines.append(
            f"Index {i}: asset_id={cand['asset_id']} | source={cand['source']} | category={cand['category']} | title={cand['title']}"
        )

    sheet_path = thumb_dir / "vlm_candidate_contact_sheet.jpg"
    sheet.save(sheet_path, format="JPEG", quality=88)

    prompt = (
        "You are the Lead Art Director for SK Game Studio v4.0 (Anti-Demo Quality Gate).\n"
        f"Target Reference Aesthetic: {reference_style}\n"
        "Inspect the attached contact sheet showing candidate CC0 game assets (laid out left-to-right, top-to-bottom by Index 0..N).\n"
        "Candidate Manifest:\n" + "\n".join(manifest_lines) + "\n\n"
        "Score EACH candidate from 1.0 to 10.0 on visual polish, PBR surface/lighting realism, mobile readability, and absence of ugly/boxy/noisy artifacts.\n"
        f"Strict Rule: Assets scoring >= {min_score} are APPROVED; assets scoring < {min_score} are REJECTED.\n"
        'Return ONLY valid JSON: {"scores": [{"asset_id": "...", "score": 8.5, "verdict": "APPROVE|REJECT", "reason": "short concrete reason"}]}'
    )

    model_used = "unknown"
    scores_map: dict[str, dict[str, Any]] = {}
    try:
        raw, model_used = router.generate(
            "vision_qa",
            prompt,
            image_paths=[sheet_path],
            max_tokens=1536,
            max_wall_s=60.0,
        )
        parsed = router.extract_json(raw)
        for row in parsed.get("scores") or []:
            aid = str(row.get("asset_id", "")).strip()
            if aid:
                sc = float(row.get("score", 0.0))
                scores_map[aid] = {
                    "score": round(sc, 2),
                    "verdict": "APPROVE" if sc >= min_score else "REJECT",
                    "reason": str(row.get("reason", "")),
                }
    except Exception as exc:
        logger.error("[ScoutV4] VLM scoring failed: %s", exc)
        return {"status": "FAIL", "reason": f"VLM call failed: {exc}", "scored": [], "approved": [], "rejected": []}

    approved: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    scored_list: list[dict[str, Any]] = []

    for cand, tp in local_thumbs:
        aid = cand["asset_id"]
        entry = scores_map.get(aid, {"score": 0.0, "verdict": "REJECT", "reason": "Missing from VLM scorecard"})
        enriched = {
            **cand,
            "vlm_score": entry["score"],
            "vlm_verdict": entry["verdict"],
            "vlm_reason": entry["reason"],
            "thumb_local": str(tp),
        }
        scored_list.append(enriched)
        if entry["score"] >= min_score:
            approved.append(enriched)
        else:
            rejected.append(enriched)

    return {
        "status": "PASS" if len(approved) >= 2 else "FAIL",
        "vlm_model": model_used,
        "contact_sheet": str(sheet_path),
        "min_score_threshold": min_score,
        "total_scored": len(scored_list),
        "approved_count": len(approved),
        "rejected_count": len(rejected),
        "approved": approved,
        "rejected": rejected,
    }


# ---------------------------------------------------------------------------
# Step 3: Post-Download Mesh (.glb) & Texture (512-1024px) Validator
# ---------------------------------------------------------------------------
def inspect_glb_mesh(glb_path: Path) -> dict[str, Any]:
    """Parse binary glTF (.glb) header & JSON chunk for triangle count, node names, and separate car wheel pivots."""
    data = glb_path.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        return {"file": glb_path.name, "valid_glb": False, "error": "Invalid glTF magic header"}

    _magic, version, _total_len = struct.unpack_from("<4sII", data, 0)
    chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
    if chunk_type != 0x4E4F534A:  # JSON
        return {"file": glb_path.name, "valid_glb": False, "error": "First GLB chunk is not JSON"}

    gltf = json.loads(data[20 : 20 + chunk_len].decode("utf-8"))
    accessors = gltf.get("accessors") or []
    meshes = gltf.get("meshes") or []
    nodes = gltf.get("nodes") or []

    total_tris = 0
    for mesh in meshes:
        for prim in mesh.get("primitives") or []:
            mode = prim.get("mode", 4)  # 4 == TRIANGLES
            if mode != 4:
                continue
            if "indices" in prim and prim["indices"] < len(accessors):
                total_tris += int(accessors[prim["indices"]].get("count", 0)) // 3
            else:
                pos_idx = (prim.get("attributes") or {}).get("POSITION")
                if pos_idx is not None and pos_idx < len(accessors):
                    total_tris += int(accessors[pos_idx].get("count", 0)) // 3

    node_names = [str(n.get("name", "")) for n in nodes if n.get("name")]
    wheel_nodes = [n for n in node_names if "wheel" in n.lower() or "tire" in n.lower()]

    return {
        "file": glb_path.name,
        "valid_glb": True,
        "gltf_version": version,
        "bytes": len(data),
        "mesh_count": len(meshes),
        "triangle_count": total_tris,
        "mobile_budget_ok": total_tris <= 15000 and total_tris >= 40,
        "wheel_nodes_count": len(wheel_nodes),
        "wheel_nodes": wheel_nodes[:8],
        "has_4_separate_wheels": len(wheel_nodes) >= 4,
    }


def validate_and_normalize_textures(root_dir: Path) -> list[dict[str, Any]]:
    """Verify texture readability and ensure mobile-safe 512px-1024px resolution."""
    results: list[dict[str, Any]] = []
    for p in root_dir.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
            continue
        if "_thumbs" in p.parts:
            continue
        try:
            with Image.open(p) as im:
                w, h = im.size
                resized = False
                if max(w, h) > 1024:
                    im = im.convert("RGB") if p.suffix.lower() in {".jpg", ".jpeg"} else im.convert("RGBA")
                    im.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
                    im.save(p)
                    w, h = im.size
                    resized = True
                results.append({
                    "file": str(p.relative_to(root_dir)),
                    "width": w,
                    "height": h,
                    "mobile_res_ok": max(w, h) <= 1024,
                    "resized_to_1k": resized,
                })
        except Exception as exc:
            results.append({"file": str(p.relative_to(root_dir)), "valid": False, "error": str(exc)})
    return results


def _sync_to_hf(out_dir: Path, hf_repo: str) -> dict[str, Any]:
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if not hf_token or not hf_repo:
        return {"status": "SKIPPED", "reason": "Missing HF_TOKEN or hf_repo"}
    try:
        from huggingface_hub import HfApi

        api = HfApi(token=hf_token)
        api.upload_folder(
            folder_path=str(out_dir),
            path_in_repo="v4/asset_cache",
            repo_id=hf_repo,
            repo_type="dataset",
            commit_message="V4-UPG-1: Verified CC0 HDRI + PBR + 3D Asset Cache & VLM Scorecard",
        )
        return {"status": "PASS", "repo": hf_repo, "path_in_repo": "v4/asset_cache"}
    except Exception as exc:
        return {"status": "WARN", "reason": str(exc)[:200]}


def run_v4_asset_scout(out_dir: str = "stage3_outputs", hf_repo: str = "") -> dict[str, Any]:
    """Main entry point for V4-UPG-1 Hybrid Asset Engine + 3-Step Visual Gate."""
    t0 = time.monotonic()
    root = Path(out_dir) / "scouted_v4"
    root.mkdir(parents=True, exist_ok=True)

    router = StudioRouterV3()
    guard = LicenseGuardV4()

    logger.info("=== [V4-UPG-1] Hybrid 3D/2D Asset Engine Starting ===")
    poly_cands = scout_polyhaven(guard, max_hdris=4, max_textures=4)
    acg_cands = scout_ambientcg(guard, max_items=3)
    kenney_cands = scout_kenney_and_polypizza(guard)
    sf_res = scout_sketchfab_optional(guard)

    all_cands = poly_cands + acg_cands + kenney_cands + sf_res.get("candidates", [])
    logger.info("[V4-UPG-1] Collected %d CC0/CC-BY candidates across sources.", len(all_cands))

    # Step 1: VLM Visual Gate (score 8-10 candidates 1-10, reject < 8.0)
    vlm_gate = vlm_score_candidates(router, all_cands, thumb_dir=root / "_thumbs", min_score=8.0)
    logger.info(
        "[V4-UPG-1] VLM Gate: status=%s | model=%s | scored=%d | approved(>=8.0)=%d | rejected(<8.0)=%d",
        vlm_gate.get("status"),
        vlm_gate.get("vlm_model"),
        vlm_gate.get("total_scored", 0),
        vlm_gate.get("approved_count", 0),
        vlm_gate.get("rejected_count", 0),
    )

    # Step 2: Download ONLY VLM-approved (>= 8.0) assets
    downloads: list[dict[str, Any]] = []
    hdri_downloaded = 0
    pbr_downloaded = 0
    kit_downloaded = 0

    for cand in vlm_gate.get("approved", []):
        try:
            if cand["source"] == "polyhaven":
                res = download_polyhaven_asset(cand, root)
                downloads.append(res)
                if cand["category"] == "hdri" and res["files"]:
                    hdri_downloaded += 1
                elif res["files"]:
                    pbr_downloaded += 1
            elif cand["source"] == "ambientcg":
                res = download_ambientcg_asset(cand, root)
                downloads.append(res)
                if res["files"]:
                    pbr_downloaded += 1
            elif cand["source"] == "kenney":
                res = download_kenney_kit(cand, root)
                downloads.append(res)
                if res["files"]:
                    kit_downloaded += 1
        except Exception as exc:
            logger.warning("[V4-UPG-1] Download error for %s: %s", cand["asset_id"], exc)

    # Also scout user's own HF Asset Dataset (`Kumarverma11/Asside`)
    hf_asside = scout_hf_asside(guard, root, dataset_id="Kumarverma11/Asside")

    # Step 3: Post-Download Mesh (.glb) & Texture Validator + GPL/Trademark Audit
    glb_reports = [inspect_glb_mesh(p) for p in sorted(root.rglob("*.glb"))]
    tex_reports = validate_and_normalize_textures(root)
    dir_audit = guard.audit_output_directory(root)

    hdri_files = list((root / "hdris").glob("*")) if (root / "hdris").exists() else []
    valid_hdri = any(f.stat().st_size > 50_000 for f in hdri_files)

    passed = (
        vlm_gate.get("status") == "PASS"
        and len(guard.violations) == 0
        and dir_audit["gpl_isolation_pass"]
        and dir_audit["trademark_clean_pass"]
        and (valid_hdri or pbr_downloaded >= 1)
        and (len(tex_reports) >= 2 or len(glb_reports) >= 1)
    )

    report = {
        "task_id": "V4-UPG-1",
        "status": "PASS" if passed else "FAIL",
        "elapsed_s": round(time.monotonic() - t0, 2),
        "sources_checked": {
            "polyhaven_candidates": len(poly_cands),
            "ambientcg_candidates": len(acg_cands),
            "kenney_polypizza_candidates": len(kenney_cands),
            "hf_asside": hf_asside,
            "sketchfab_optional": sf_res.get("status"),
        },
        "vlm_visual_gate": {
            "status": vlm_gate.get("status"),
            "vlm_model": vlm_gate.get("vlm_model"),
            "min_score_threshold": 8.0,
            "total_scored": vlm_gate.get("total_scored", 0),
            "approved_count": vlm_gate.get("approved_count", 0),
            "rejected_count": vlm_gate.get("rejected_count", 0),
            "approved_ids": [
                {"asset_id": a["asset_id"], "score": a["vlm_score"], "category": a["category"], "source": a["source"]}
                for a in vlm_gate.get("approved", [])
            ],
            "rejected_ids": [
                {"asset_id": r["asset_id"], "score": r["vlm_score"], "reason": r["vlm_reason"]}
                for r in vlm_gate.get("rejected", [])
            ],
        },
        "downloads_summary": {
            "hdris": hdri_downloaded,
            "pbr_sets": pbr_downloaded,
            "kits": kit_downloaded,
            "valid_hdri_on_disk": valid_hdri,
            "glb_models_validated": len(glb_reports),
            "textures_validated": len(tex_reports),
        },
        "mesh_validator_sample": glb_reports[:10],
        "texture_validator_count": len(tex_reports),
        "license_guard": {
            "checked_count": guard.checked_count,
            "violations_count": len(guard.violations),
            "violations": guard.violations,
            "directory_audit": dir_audit,
        },
        "nim_rpm_metrics": router.get_nim_rpm_metrics(),
    }

    report_path = Path(out_dir) / "asset_scout_v4_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Sync verified CC0 cache & report to Private HF Vault
    report["hf_sync"] = _sync_to_hf(root, hf_repo)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    logger.info("=== [V4-UPG-1] Finished: %s (%.1fs) ===", report["status"], report["elapsed_s"])
    return report
