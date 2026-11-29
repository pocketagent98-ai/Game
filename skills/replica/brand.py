"""Replica Brand Generator (`skills/replica/brand.py`).

Generates a 100% original, trademark-clean game brand identity, studio name,
color palette, and Google Play Store metadata.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_BRAND: dict[str, Any] = {
    "game_title": "Apex Drift: Highway Legends",
    "short_title": "Apex Drift",
    "studio_name": "Velocity Forge Studios",
    "package_id": "com.velocityforge.apexdrift",
    "tagline": "45 Supercars. Real Shocker Suspension. Zero Mid-Race Ads.",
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
        "com.doodle.turboracing3d",
        "turbo driving racing",
        "doodle mobile",
        "doodlemobile",
        "turboracing3d",
    ],
}


def write_brand_identity(out_path: str | Path = "replica/brand.json") -> dict[str, Any]:
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(DEFAULT_BRAND, indent=2), encoding="utf-8")
    return DEFAULT_BRAND
