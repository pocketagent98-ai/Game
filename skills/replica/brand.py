"""Replica Brand Generator (`skills/replica/brand.py`).

Generates a 100% original, trademark-clean game brand identity, studio name,
color palette, and Google Play Store metadata.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_BRAND: dict[str, Any] = {
    "game_title": "Nitro Surge: Track Rivals",
    "short_title": "Nitro Surge",
    "studio_name": "SK Velocity Forge",
    "package_id": "com.skgamestudio.nitrosurgetrackrivals",
    "tagline": "One-Thumb 3D Arcade Racing. Real Obstacles. Zero Mid-Race Ads.",
    "content_rating": "Everyone (PEGI 3 / ESRB E)",
    "palette": {
        "primary_accent": "#FF5722",
        "secondary_accent": "#00E5FF",
        "gold_reward": "#FFC107",
        "daylight_sky": "#1E88E5",
        "surface_dark": "#101622",
        "surface_card": "#1B2436",
        "text_primary": "#F8FAFC",
    },
    "forbidden_reference_terms": [
        "com.easygames.race",
        "race master 3d",
        "saygames",
        "easygames",
        "com.doodle.turboracing3d",
        "turbo driving racing",
        "doodle mobile",
        "doodlemobile",
        "turboracing3d",
    ],
}


def build_original_brand(game_id: str = "race_master_original", ref_package: str = "com.easygames.race") -> dict[str, Any]:
    """Return a 100% original trademark-clean brand dictionary for the target game_id."""
    brand = json.loads(json.dumps(DEFAULT_BRAND))
    clean_slug = "".join(ch for ch in game_id.lower() if ch.isalnum())
    brand["game_id"] = game_id
    brand["package_id"] = f"com.skgamestudio.{clean_slug or 'nitrosurge'}"
    forbidden = list(brand.get("forbidden_reference_terms") or [])
    if ref_package and ref_package.lower() not in [f.lower() for f in forbidden]:
        forbidden.append(ref_package.lower())
    brand["forbidden_reference_terms"] = forbidden
    return brand


def write_brand_identity(
    out_path: str | Path = "replica/brand.json",
    brand_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    brand = brand_override or DEFAULT_BRAND
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(brand, indent=2), encoding="utf-8")
    return brand
