"""Stage 2 Road/Hazard Decals (5), 17 UI+Garage Icons, and 6-Level Upgrade Evolution System JSON.

Generates:
1. 5 Road/Hazard Decals (`textures/decals/`, 512x512 crisp supersampled transparent PNG):
   - road_lane_markings.png, finish_checkered.png, boost_chevron.png,
     hazard_oil_slick.png, hazard_black_ice.png
2. 17 UI + Garage Icons (`textures/ui/`, 256-512px crisp supersampled transparent PNG):
   HUD (10): icon_coin, icon_turbo_key, icon_nitro, icon_shield, icon_trophy,
             icon_lock, icon_ad_video, icon_flip_car, icon_settings, speedometer_dial
   Garage (7): icon_engine, icon_wheel, icon_spoiler, icon_armor, icon_paint,
               icon_pr_badge, icon_max_gold
3. `upgrade_evolution_system.json`:
   - 5 categories (engine, wheels, nitro, aero_spoiler, chassis_armor) x 6 levels (Lv 1–6 MAX)
   - Gameplay stat gains, exact mesh swaps, visual/color/VFX/audio evolution
   - Garage Upgrade Celebration Animation Spec
   - PR formula + 1,000-level & every 5th/10th Boss Battle recommended_pr curve
   - Fair earning hooks (0 forced mid-race ads)
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFilter


def _ss_canvas(size: int, scale: int = 2) -> Tuple[Image.Image, ImageDraw.ImageDraw, int]:
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img), s


def _finalize_ss(img: Image.Image, target_size: int, out_path: Path) -> Dict[str, Any]:
    out = img.resize((target_size, target_size), Image.Resampling.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.save(out_path, format="PNG", optimize=True)
    return {
        "name": out_path.stem,
        "file": str(out_path),
        "size_px": [target_size, target_size],
        "size_kb": round(out_path.stat().st_size / 1024.0, 1),
    }


def _draw_badge_base(draw: ImageDraw.ImageDraw, s: int, fill_c: Tuple[int, int, int, int], ring_c: Tuple[int, int, int, int]) -> None:
    pad = int(s * 0.08)
    draw.ellipse([pad, pad + int(s * 0.02), s - pad, s - pad + int(s * 0.02)], fill=(0, 0, 0, 110))
    draw.ellipse([pad, pad, s - pad, s - pad], fill=fill_c, outline=ring_c, width=max(4, s // 34))
    # Glossy top highlight arc
    draw.pieslice([pad + s // 14, pad + s // 18, s - pad - s // 14, s // 2], 190, 350, fill=(255, 255, 255, 42))


def build_5_road_decals(stage2_dir: Path) -> List[Dict[str, Any]]:
    decals_dir = stage2_dir / "textures" / "decals"
    decals_dir.mkdir(parents=True, exist_ok=True)
    results: List[Dict[str, Any]] = []

    # 1. road_lane_markings.png (512x512)
    img, d, s = _ss_canvas(512, 2)
    # Crisp outer double yellow/white lines + dashed center line
    d.rectangle([int(s * 0.06), 0, int(s * 0.095), s], fill=(255, 255, 255, 235))
    d.rectangle([int(s * 0.905), 0, int(s * 0.94), s], fill=(255, 255, 255, 235))
    for y in range(40, s, 260):
        d.rounded_rectangle([int(s * 0.48), y, int(s * 0.52), min(s - 20, y + 150)], radius=10, fill=(255, 214, 0, 240))
    results.append(_finalize_ss(img, 512, decals_dir / "road_lane_markings.png"))

    # 2. finish_checkered.png (512x512)
    img, d, s = _ss_canvas(512, 2)
    cols, rows = 8, 4
    cw, ch = s // cols, s // rows
    for r in range(rows):
        for c in range(cols):
            col = (248, 250, 255, 250) if (r + c) % 2 == 0 else (18, 20, 26, 250)
            d.rectangle([c * cw, r * ch, (c + 1) * cw, (r + 1) * ch], fill=col)
    d.rectangle([0, 0, s, 24], fill=(255, 23, 68, 255))
    d.rectangle([0, s - 24, s, s], fill=(255, 23, 68, 255))
    results.append(_finalize_ss(img, 512, decals_dir / "finish_checkered.png"))

    # 3. boost_chevron.png (512x512)
    img, d, s = _ss_canvas(512, 2)
    for offset_y in (0, 290, 580):
        pts = [
            (s // 2, 70 + offset_y),
            (s - 120, 260 + offset_y),
            (s - 120, 355 + offset_y),
            (s // 2, 165 + offset_y),
            (120, 355 + offset_y),
            (120, 260 + offset_y),
        ]
        d.polygon(pts, fill=(0, 230, 118, 245), outline=(180, 255, 235, 255))
    glow = img.filter(ImageFilter.GaussianBlur(radius=14))
    img = Image.alpha_composite(glow, img)
    results.append(_finalize_ss(img, 512, decals_dir / "boost_chevron.png"))

    # 4. hazard_oil_slick.png (512x512)
    img, d, s = _ss_canvas(512, 2)
    blobs = [
        (160, 190, 840, 820, (14, 16, 22, 225)),
        (260, 130, 740, 560, (24, 18, 42, 205)),
        (420, 380, 910, 790, (16, 28, 38, 210)),
        (290, 280, 620, 540, (90, 40, 160, 115)),
        (460, 440, 760, 670, (0, 180, 190, 110)),
        (360, 340, 560, 460, (220, 190, 40, 85)),
    ]
    for x0, y0, x1, y1, col in blobs:
        d.ellipse([x0, y0, x1, y1], fill=col)
    img = img.filter(ImageFilter.GaussianBlur(radius=8))
    results.append(_finalize_ss(img, 512, decals_dir / "hazard_oil_slick.png"))

    # 5. hazard_black_ice.png (512x512)
    img, d, s = _ss_canvas(512, 2)
    poly = [(180, 180), (540, 110), (880, 230), (920, 600), (760, 880), (340, 910), (110, 680), (130, 380)]
    d.polygon(poly, fill=(155, 225, 255, 165), outline=(225, 248, 255, 220))
    # Crystalline crack lines
    for p1, p2 in [((240, 300), (760, 720)), ((720, 220), (300, 780)), ((500, 180), (520, 820)), ((200, 520), (840, 480))]:
        d.line([p1, p2], fill=(240, 252, 255, 210), width=8)
    img = img.filter(ImageFilter.GaussianBlur(radius=3))
    results.append(_finalize_ss(img, 512, decals_dir / "hazard_black_ice.png"))

    for r in results:
        r["file"] = str(Path(r["file"]).relative_to(stage2_dir))
    return results


def build_17_ui_and_garage_icons(stage2_dir: Path) -> List[Dict[str, Any]]:
    ui_dir = stage2_dir / "textures" / "ui"
    ui_dir.mkdir(parents=True, exist_ok=True)
    results: List[Dict[str, Any]] = []

    # 1. icon_coin.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (255, 193, 7, 255), (255, 236, 150, 255))
    d.ellipse([s * 0.20, s * 0.20, s * 0.80, s * 0.80], fill=(245, 158, 11, 255), outline=(255, 224, 102, 255), width=8)
    d.polygon([(s * 0.5, s * 0.28), (s * 0.66, s * 0.5), (s * 0.5, s * 0.72), (s * 0.34, s * 0.5)], fill=(255, 243, 176, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_coin.png"))

    # 2. icon_turbo_key.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (26, 35, 58, 255), (0, 229, 255, 255))
    d.ellipse([s * 0.20, s * 0.30, s * 0.50, s * 0.60], outline=(255, 213, 79, 255), width=26)
    d.rectangle([s * 0.48, s * 0.41, s * 0.82, s * 0.50], fill=(255, 213, 79, 255))
    d.rectangle([s * 0.64, s * 0.50, s * 0.71, s * 0.62], fill=(255, 213, 79, 255))
    d.rectangle([s * 0.75, s * 0.50, s * 0.82, s * 0.65], fill=(255, 213, 79, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_turbo_key.png"))

    # 3. icon_nitro.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (12, 42, 78, 255), (0, 229, 255, 255))
    d.polygon([(s * 0.56, s * 0.16), (s * 0.28, s * 0.54), (s * 0.49, s * 0.54), (s * 0.42, s * 0.84), (s * 0.72, s * 0.45), (s * 0.52, s * 0.45)], fill=(0, 229, 255, 255), outline=(220, 250, 255, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_nitro.png"))

    # 4. icon_shield.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (14, 54, 42, 255), (0, 230, 118, 255))
    d.polygon([(s * 0.5, s * 0.18), (s * 0.78, s * 0.30), (s * 0.72, s * 0.64), (s * 0.5, s * 0.83), (s * 0.28, s * 0.64), (s * 0.22, s * 0.30)], fill=(0, 230, 118, 255), outline=(210, 255, 230, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_shield.png"))

    # 5. icon_trophy.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (46, 30, 12, 255), (255, 213, 79, 255))
    d.polygon([(s * 0.28, s * 0.24), (s * 0.72, s * 0.24), (s * 0.64, s * 0.58), (s * 0.36, s * 0.58)], fill=(255, 202, 40, 255))
    d.rectangle([s * 0.45, s * 0.58, s * 0.55, s * 0.72], fill=(255, 179, 0, 255))
    d.rounded_rectangle([s * 0.30, s * 0.72, s * 0.70, s * 0.82], radius=12, fill=(255, 213, 79, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_trophy.png"))

    # 6. icon_lock.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (42, 46, 56, 255), (176, 190, 197, 255))
    d.arc([s * 0.34, s * 0.20, s * 0.66, s * 0.54], 180, 360, fill=(220, 228, 236, 255), width=26)
    d.rounded_rectangle([s * 0.28, s * 0.44, s * 0.72, s * 0.78], radius=22, fill=(236, 240, 245, 255))
    d.ellipse([s * 0.45, s * 0.54, s * 0.55, s * 0.64], fill=(42, 46, 56, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_lock.png"))

    # 7. icon_ad_video.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (21, 101, 192, 255), (128, 216, 255, 255))
    d.rounded_rectangle([s * 0.22, s * 0.28, s * 0.78, s * 0.72], radius=24, fill=(255, 255, 255, 245))
    d.polygon([(s * 0.42, s * 0.38), (s * 0.64, s * 0.50), (s * 0.42, s * 0.62)], fill=(21, 101, 192, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_ad_video.png"))

    # 8. icon_flip_car.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (183, 28, 28, 255), (255, 138, 128, 255))
    d.arc([s * 0.22, s * 0.22, s * 0.78, s * 0.78], 40, 310, fill=(255, 255, 255, 255), width=26)
    d.polygon([(s * 0.70, s * 0.18), (s * 0.84, s * 0.38), (s * 0.60, s * 0.36)], fill=(255, 255, 255, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_flip_car.png"))

    # 9. icon_settings.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (38, 50, 56, 255), (176, 190, 197, 255))
    cx, cy = s // 2, s // 2
    for i in range(8):
        a = i * (math.pi / 4)
        tx, ty = cx + int(math.cos(a) * s * 0.26), cy + int(math.sin(a) * s * 0.26)
        d.ellipse([tx - 26, ty - 26, tx + 26, ty + 26], fill=(236, 240, 244, 255))
    d.ellipse([cx - s * 0.22, cy - s * 0.22, cx + s * 0.22, cy + s * 0.22], fill=(236, 240, 244, 255))
    d.ellipse([cx - s * 0.10, cy - s * 0.10, cx + s * 0.10, cy + s * 0.10], fill=(38, 50, 56, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_settings.png"))

    # 10. speedometer_dial.png (512x512 HUD dial)
    img, d, s = _ss_canvas(512, 2)
    pad = int(s * 0.06)
    d.ellipse([pad, pad, s - pad, s - pad], fill=(12, 16, 24, 215), outline=(0, 229, 255, 255), width=14)
    d.arc([pad + 26, pad + 26, s - pad - 26, s - pad - 26], 135, 360, fill=(0, 230, 118, 240), width=24)
    d.arc([pad + 26, pad + 26, s - pad - 26, s - pad - 26], 360, 405, fill=(255, 23, 68, 255), width=26)
    cx, cy = s // 2, s // 2
    for i in range(13):
        ang = math.radians(135 + i * 22.5)
        r1 = s * 0.34 if i % 2 == 0 else s * 0.37
        r2 = s * 0.42
        d.line([(cx + math.cos(ang) * r1, cy + math.sin(ang) * r1), (cx + math.cos(ang) * r2, cy + math.sin(ang) * r2)], fill=(240, 248, 255, 255), width=10 if i % 2 == 0 else 6)
    d.ellipse([cx - 32, cy - 32, cx + 32, cy + 32], fill=(255, 23, 68, 255), outline=(255, 255, 255, 255), width=8)
    results.append(_finalize_ss(img, 512, ui_dir / "speedometer_dial.png"))

    # --- Garage Icons (7) ---
    # 11. icon_engine.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (62, 24, 24, 255), (255, 82, 82, 255))
    d.rounded_rectangle([s * 0.24, s * 0.34, s * 0.76, s * 0.72], radius=22, fill=(255, 110, 64, 255))
    d.rectangle([s * 0.36, s * 0.22, s * 0.64, s * 0.34], fill=(255, 213, 79, 255))
    for rx in (0.34, 0.50, 0.66):
        d.rectangle([s * rx - 14, s * 0.42, s * rx + 14, s * 0.64], fill=(40, 18, 18, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_engine.png"))

    # 12. icon_wheel.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (24, 30, 42, 255), (0, 229, 255, 255))
    cx, cy = s // 2, s // 2
    d.ellipse([s * 0.18, s * 0.18, s * 0.82, s * 0.82], outline=(230, 238, 248, 255), width=32)
    for i in range(5):
        a = i * (2 * math.pi / 5) - math.pi / 2
        d.line([(cx, cy), (cx + math.cos(a) * s * 0.28, cy + math.sin(a) * s * 0.28)], fill=(0, 229, 255, 255), width=20)
    d.ellipse([cx - 26, cy - 26, cx + 26, cy + 26], fill=(255, 23, 68, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_wheel.png"))

    # 13. icon_spoiler.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (30, 20, 54, 255), (179, 136, 255, 255))
    d.polygon([(s * 0.16, s * 0.36), (s * 0.84, s * 0.30), (s * 0.80, s * 0.44), (s * 0.20, s * 0.48)], fill=(224, 232, 255, 255))
    d.rectangle([s * 0.32, s * 0.46, s * 0.40, s * 0.72], fill=(179, 136, 255, 255))
    d.rectangle([s * 0.60, s * 0.44, s * 0.68, s * 0.72], fill=(179, 136, 255, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_spoiler.png"))

    # 14. icon_armor.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (32, 46, 56, 255), (128, 203, 196, 255))
    d.polygon([(s * 0.5, s * 0.18), (s * 0.76, s * 0.32), (s * 0.76, s * 0.68), (s * 0.5, s * 0.82), (s * 0.24, s * 0.68), (s * 0.24, s * 0.32)], fill=(128, 203, 196, 255), outline=(230, 255, 250, 255))
    d.polygon([(s * 0.5, s * 0.30), (s * 0.64, s * 0.38), (s * 0.64, s * 0.62), (s * 0.5, s * 0.70), (s * 0.36, s * 0.62), (s * 0.36, s * 0.38)], fill=(32, 46, 56, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_armor.png"))

    # 15. icon_paint.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (46, 20, 48, 255), (255, 128, 171, 255))
    d.rounded_rectangle([s * 0.34, s * 0.38, s * 0.66, s * 0.80], radius=24, fill=(255, 64, 129, 255))
    d.rectangle([s * 0.42, s * 0.24, s * 0.58, s * 0.38], fill=(236, 240, 244, 255))
    for rx, ry in [(0.74, 0.26), (0.80, 0.34), (0.72, 0.38)]:
        d.ellipse([s * rx - 14, s * ry - 14, s * rx + 14, s * ry + 14], fill=(0, 229, 255, 235))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_paint.png"))

    # 16. icon_pr_badge.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (25, 32, 48, 255), (255, 213, 79, 255))
    d.polygon([(s * 0.50, s * 0.16), (s * 0.80, s * 0.50), (s * 0.50, s * 0.84), (s * 0.20, s * 0.50)], fill=(255, 179, 0, 255), outline=(255, 245, 180, 255))
    d.polygon([(s * 0.50, s * 0.28), (s * 0.68, s * 0.50), (s * 0.50, s * 0.72), (s * 0.32, s * 0.50)], fill=(25, 32, 48, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_pr_badge.png"))

    # 17. icon_max_gold.png
    img, d, s = _ss_canvas(256, 2)
    _draw_badge_base(d, s, (72, 46, 6, 255), (255, 215, 0, 255))
    # Crown silhouette
    d.polygon([(s * 0.20, s * 0.70), (s * 0.20, s * 0.36), (s * 0.36, s * 0.50), (s * 0.50, s * 0.24), (s * 0.64, s * 0.50), (s * 0.80, s * 0.36), (s * 0.80, s * 0.70)], fill=(255, 215, 0, 255), outline=(255, 250, 200, 255))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_max_gold.png"))

    # 18. icon_diamond.png (Stage 2.1 Rare Hard Currency — clean 256px transparent faceted gem)
    img, d, s = _ss_canvas(256, 2)
    # Soft outer cyan aura
    aura = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ad = ImageDraw.Draw(aura)
    ad.polygon([
        (s * 0.28, s * 0.18), (s * 0.72, s * 0.18),
        (s * 0.88, s * 0.40), (s * 0.50, s * 0.88),
        (s * 0.12, s * 0.40),
    ], fill=(0, 229, 255, 115))
    aura = aura.filter(ImageFilter.GaussianBlur(radius=18))
    img = Image.alpha_composite(img, aura)
    d = ImageDraw.Draw(img)
    # Crown & pavilion facets
    top_l, top_r = (s * 0.28, s * 0.18), (s * 0.72, s * 0.18)
    mid_ll, mid_l, mid_r, mid_rr = (s * 0.12, s * 0.40), (s * 0.35, s * 0.40), (s * 0.65, s * 0.40), (s * 0.88, s * 0.40)
    bot = (s * 0.50, s * 0.88)
    # Main facets with crisp studio shading
    d.polygon([top_l, top_r, mid_r, mid_l], fill=(165, 245, 255, 255))
    d.polygon([top_l, mid_l, mid_ll], fill=(77, 228, 255, 255))
    d.polygon([top_r, mid_rr, mid_r], fill=(38, 198, 255, 255))
    d.polygon([mid_ll, mid_l, bot], fill=(0, 176, 255, 255))
    d.polygon([mid_l, mid_r, bot], fill=(41, 212, 255, 255))
    d.polygon([mid_r, mid_rr, bot], fill=(0, 128, 224, 255))
    # Specular white sparkle highlight on upper-left crown
    d.polygon([(s * 0.31, s * 0.21), (s * 0.56, s * 0.21), (s * 0.48, s * 0.36), (s * 0.37, s * 0.36)], fill=(235, 253, 255, 235))
    # Crisp facet outlines
    facet_lines = [
        (top_l, top_r), (top_r, mid_rr), (mid_rr, bot), (bot, mid_ll), (mid_ll, top_l),
        (mid_ll, mid_rr), (top_l, mid_l), (top_r, mid_r), (mid_l, bot), (mid_r, bot),
    ]
    for p1, p2 in facet_lines:
        d.line([p1, p2], fill=(225, 252, 255, 230), width=5)
    # Tiny 4-point star sparkle
    sx, sy = int(s * 0.72), int(s * 0.24)
    d.polygon([(sx, sy - 24), (sx + 6, sy - 6), (sx + 24, sy), (sx + 6, sy + 6), (sx, sy + 24), (sx - 6, sy + 6), (sx - 24, sy), (sx - 6, sy - 6)], fill=(255, 255, 255, 245))
    results.append(_finalize_ss(img, 256, ui_dir / "icon_diamond.png"))

    for r in results:
        r["file"] = str(Path(r["file"]).relative_to(stage2_dir))
    return results


def write_upgrade_evolution_system(stage2_dir: Path) -> Path:
    """Write complete 5-category x 6-level upgrade evolution, animation spec, PR curve & fair earning hooks."""
    payload: Dict[str, Any] = {
        "schema": "sk_upgrade_evolution_system_v1",
        "game_title": "Nitro Surge: Track Rivals",
        "max_level_per_category": 6,
        "categories": {
            "engine": {
                "icon": "textures/ui/icon_engine.png",
                "stat_target": "top_speed_kmh & acceleration",
                "levels": [
                    {"level": 1, "name": "Stock Intake", "cost_coins": 0, "speed_bonus_kmh": 0, "accel_mult": 1.00, "pr_gain": 0, "vfx": "none", "sfx": "audio/sfx/engine_idle.wav", "color_accent": "#90A4AE"},
                    {"level": 2, "name": "Cold-Air Sport ECU", "cost_coins": 450, "speed_bonus_kmh": 12, "accel_mult": 1.07, "pr_gain": 18, "vfx": "warm_exhaust_puff", "sfx": "audio/sfx/engine_rev.wav", "color_accent": "#29B6F6"},
                    {"level": 3, "name": "Twin-Scroll Turbo", "cost_coins": 1200, "speed_bonus_kmh": 26, "accel_mult": 1.15, "pr_gain": 38, "vfx": "amber_backfire", "sfx": "audio/sfx/turbo_bov.wav", "color_accent": "#FFA726"},
                    {"level": 4, "name": "Forged V8 Supercharger", "cost_coins": 2600, "speed_bonus_kmh": 42, "accel_mult": 1.24, "pr_gain": 62, "vfx": "blue_shift_flames", "sfx": "audio/sfx/engine_high.wav", "color_accent": "#AB47BC"},
                    {"level": 5, "name": "Titanium Race Block", "cost_coins": 4800, "speed_bonus_kmh": 60, "accel_mult": 1.34, "pr_gain": 90, "vfx": "cyan_afterburner_pop", "sfx": "audio/sfx/engine_high.wav", "color_accent": "#00E5FF"},
                    {"level": 6, "name": "MAX Apex Hyper-Core", "cost_coins": 8500, "speed_bonus_kmh": 82, "accel_mult": 1.46, "pr_gain": 125, "vfx": "gold_plasma_overload", "sfx": "audio/sfx/upgrade_levelup_max.wav", "color_accent": "#FFD700"},
                ],
            },
            "wheels": {
                "icon": "textures/ui/icon_wheel.png",
                "stat_target": "grip & drift_control",
                "levels": [
                    {"level": 1, "name": "Matte Stock Alloy", "mesh": "models/wheels/wheel_lv1_matte_stock.glb", "cost_coins": 0, "grip_bonus": 0.00, "drift_stability": 1.00, "pr_gain": 0, "caliper_color": "#607D8B", "smoke_vfx": "light_grey_smoke"},
                    {"level": 2, "name": "Chrome 5-Spoke Sport", "mesh": "models/wheels/wheel_lv2_chrome_5spoke.glb", "cost_coins": 400, "grip_bonus": 0.08, "drift_stability": 1.08, "pr_gain": 16, "caliper_color": "#E53935", "smoke_vfx": "white_tire_smoke"},
                    {"level": 3, "name": "Gold JDM Multi-Spoke", "mesh": "models/wheels/wheel_lv3_gold_jdm_multispoke.glb", "cost_coins": 1100, "grip_bonus": 0.16, "drift_stability": 1.16, "pr_gain": 34, "caliper_color": "#FFB300", "smoke_vfx": "dense_drift_smoke"},
                    {"level": 4, "name": "Deep-Dish Red Sport", "mesh": "models/wheels/wheel_lv4_deepdish_redsport.glb", "cost_coins": 2400, "grip_bonus": 0.25, "drift_stability": 1.25, "pr_gain": 56, "caliper_color": "#FF1744", "smoke_vfx": "crimson_spark_drift"},
                    {"level": 5, "name": "Carbon Aero Turbine", "mesh": "models/wheels/wheel_lv5_carbon_turbine.glb", "cost_coins": 4400, "grip_bonus": 0.35, "drift_stability": 1.35, "pr_gain": 82, "caliper_color": "#00E5FF", "smoke_vfx": "cyan_trail_drift"},
                    {"level": 6, "name": "MAX Hyper Neon Cyber", "mesh": "models/wheels/wheel_lv6_hyper_neon_cyber.glb", "cost_coins": 7800, "grip_bonus": 0.48, "drift_stability": 1.48, "pr_gain": 115, "caliper_color": "#FFD700", "smoke_vfx": "neon_gold_hyper_trails"},
                ],
            },
            "nitro": {
                "icon": "textures/ui/icon_nitro.png",
                "stat_target": "boost_power & duration_s",
                "levels": [
                    {"level": 1, "name": "Stock Exhaust", "mesh": None, "cost_coins": 0, "boost_mult": 1.18, "duration_s": 2.0, "pr_gain": 0, "flame_color": "#FF9800", "sfx": "audio/sfx/nitro_ignite.wav"},
                    {"level": 2, "name": "Twin Chrome Nitro", "mesh": "models/parts/booster_twin_chrome.glb", "cost_coins": 500, "boost_mult": 1.24, "duration_s": 2.5, "pr_gain": 20, "flame_color": "#FF6D00", "sfx": "audio/sfx/nitro_ignite.wav"},
                    {"level": 3, "name": "Twin Chrome Stage-2", "mesh": "models/parts/booster_twin_chrome.glb", "cost_coins": 1350, "boost_mult": 1.30, "duration_s": 3.0, "pr_gain": 42, "flame_color": "#2979FF", "sfx": "audio/sfx/nitro_loop.wav"},
                    {"level": 4, "name": "Titanium Turbo Jet", "mesh": "models/parts/booster_titanium_turbo.glb", "cost_coins": 2900, "boost_mult": 1.38, "duration_s": 3.6, "pr_gain": 68, "flame_color": "#00B0FF", "sfx": "audio/sfx/turbo_bov.wav"},
                    {"level": 5, "name": "Plasma Overdrive", "mesh": "models/parts/booster_plasma_overdrive.glb", "cost_coins": 5200, "boost_mult": 1.46, "duration_s": 4.2, "pr_gain": 98, "flame_color": "#00E5FF", "sfx": "audio/sfx/nitro_ignite.wav"},
                    {"level": 6, "name": "MAX Nova Surge Core", "mesh": "models/parts/booster_plasma_overdrive.glb", "cost_coins": 9000, "boost_mult": 1.56, "duration_s": 5.0, "pr_gain": 135, "flame_color": "#E040FB", "sfx": "audio/voice/voice_nitro_surge.wav"},
                ],
            },
            "aero_spoiler": {
                "icon": "textures/ui/icon_spoiler.png",
                "stat_target": "downforce & ramp_stability",
                "levels": [
                    {"level": 1, "name": "Clean Trunk (Stock)", "mesh": None, "cost_coins": 0, "downforce": 1.00, "air_control": 1.00, "pr_gain": 0, "trail_vfx": "none"},
                    {"level": 2, "name": "Carbon Lip Ducktail", "mesh": "models/parts/spoiler_lv1_lip.glb", "cost_coins": 420, "downforce": 1.10, "air_control": 1.10, "pr_gain": 16, "trail_vfx": "subtle_wind_streak"},
                    {"level": 3, "name": "Sport Touring Wing", "mesh": "models/parts/spoiler_lv2_sport_wing.glb", "cost_coins": 1150, "downforce": 1.20, "air_control": 1.20, "pr_gain": 35, "trail_vfx": "wingtip_vortex_white"},
                    {"level": 4, "name": "Carbon GT Swan-Neck", "mesh": "models/parts/spoiler_lv3_carbon_gt.glb", "cost_coins": 2500, "downforce": 1.32, "air_control": 1.32, "pr_gain": 58, "trail_vfx": "wingtip_vortex_gold"},
                    {"level": 5, "name": "Active Hyper DRS Wing", "mesh": "models/parts/spoiler_lv4_active_hyper_wing.glb", "cost_coins": 4600, "downforce": 1.45, "air_control": 1.44, "pr_gain": 86, "trail_vfx": "neon_cyan_aero_ribbons"},
                    {"level": 6, "name": "MAX Apex Active Aero", "mesh": "models/parts/spoiler_lv4_active_hyper_wing.glb", "cost_coins": 8200, "downforce": 1.60, "air_control": 1.58, "pr_gain": 120, "trail_vfx": "hyper_gold_aero_ribbons"},
                ],
            },
            "chassis_armor": {
                "icon": "textures/ui/icon_armor.png",
                "stat_target": "impact_resistance & shield_duration",
                "levels": [
                    {"level": 1, "name": "Standard Unibody", "cost_coins": 0, "crash_speed_retention": 0.55, "shield_bonus_s": 0.0, "pr_gain": 0, "rim_glow": "none"},
                    {"level": 2, "name": "Reinforced Rollcage", "cost_coins": 380, "crash_speed_retention": 0.64, "shield_bonus_s": 0.5, "pr_gain": 15, "rim_glow": "#90A4AE"},
                    {"level": 3, "name": "Kevlar Bumper Guard", "cost_coins": 1050, "crash_speed_retention": 0.72, "shield_bonus_s": 1.0, "pr_gain": 32, "rim_glow": "#26A69A"},
                    {"level": 4, "name": "Carbon Monocoque", "cost_coins": 2300, "crash_speed_retention": 0.80, "shield_bonus_s": 1.6, "pr_gain": 54, "rim_glow": "#42A5F5"},
                    {"level": 5, "name": "Titanium Impact Frame", "cost_coins": 4200, "crash_speed_retention": 0.88, "shield_bonus_s": 2.3, "pr_gain": 80, "rim_glow": "#00E5FF"},
                    {"level": 6, "name": "MAX Aegis Hyper-Shell", "cost_coins": 7500, "crash_speed_retention": 0.94, "shield_bonus_s": 3.2, "pr_gain": 110, "rim_glow": "#FFD700"},
                ],
            },
        },
        "garage_upgrade_celebration_animation_spec": {
            "total_duration_s": 1.25,
            "camera_zoom_fov_delta": -7.5,
            "camera_orbit_punch_deg": 14.0,
            "car_suspension_bounce": {"drop_m": -0.09, "rebound_m": 0.14, "damping_oscillations": 2, "duration_s": 0.45},
            "part_swap_vfx": "golden_wrench_sparks + radial_shockwave_ring + upward_confetti_on_lv6_max",
            "pr_counter_rollup_s": 0.55,
            "audio_cues": {
                "standard_upgrade": "audio/sfx/upgrade_wrench.wav",
                "paint_change": "audio/sfx/paint_spray.wav",
                "max_lv6_upgrade": "audio/sfx/upgrade_levelup_max.wav",
            },
        },
        "pr_formula": {
            "formula": "base_tier_pr + engine.pr_gain + wheels.pr_gain + nitro.pr_gain + aero_spoiler.pr_gain + chassis_armor.pr_gain",
            "base_tier_pr": {"tier1_street": 120, "tier2_drift": 320, "tier3_supercar": 580, "tier4_hypercar": 900},
            "max_possible_pr_tier4": 1505,
            "level_curve_rule": "recommended_pr(level) = round(120 + (level - 1) * 3.8 + (45 if level % 10 == 0 else 20 if level % 5 == 0 else 0))",
            "boss_milestones_sample": [
                {"level": 5, "type": "mini_boss", "recommended_pr": 155},
                {"level": 10, "type": "boss_battle", "recommended_pr": 199},
                {"level": 50, "type": "boss_battle", "recommended_pr": 351},
                {"level": 100, "type": "boss_battle", "recommended_pr": 541},
                {"level": 250, "type": "tier2_gate_boss", "recommended_pr": 1111},
                {"level": 500, "type": "tier3_gate_boss", "recommended_pr": 2061},
                {"level": 1000, "type": "grand_apex_boss", "recommended_pr": 3961},
            ],
        },
        "fair_earning_hooks": {
            "forced_mid_race_ads": 0,
            "forced_interstitial_before_level": 5,
            "opt_in_rewarded_hooks": [
                {"id": "free_test_drive", "trigger": "garage_locked_car", "reward": "1-race Free Test Drive of next tier car", "icon": "textures/ui/icon_ad_video.png"},
                {"id": "upgrade_discount_30", "trigger": "garage_upgrade_button", "reward": "-30% coin cost on next upgrade", "icon": "textures/ui/icon_ad_video.png"},
                {"id": "post_race_2x_coins", "trigger": "finish_victory_screen", "reward": "2x Post-Race Coin Multiplier", "icon": "textures/ui/icon_coin.png"},
                {"id": "turbo_chest_every_3_wins", "trigger": "win_streak_3", "reward": "Free Turbo Chest (guaranteed coins + upgrade card, +1 extra key via optional ad)", "icon": "textures/ui/icon_turbo_key.png", "model": "models/pickups/prop_turbo_chest.glb"},
            ],
        },
    }
    out_path = stage2_dir / "upgrade_evolution_system.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path


def build_2_celebration_vfx_sprites(stage2_dir: Path) -> List[Dict[str, Any]]:
    """Stage 2.1 Finish-Line Celebration VFX Sprites (256x256 transparent RGBA PNG for Godot CPUParticles3D)."""
    vfx_dir = stage2_dir / "textures" / "vfx"
    vfx_dir.mkdir(parents=True, exist_ok=True)
    results: List[Dict[str, Any]] = []

    # 1. vfx_confetti_sheet.png (256x256, 2x2 sprite sheet of crisp vibrant confetti shapes)
    img, d, s = _ss_canvas(256, 2)  # 512x512 working canvas -> 256x256
    half = s // 2
    # Cell (0,0): Gold tilted ribbon rectangle
    d.polygon([(58, 92), (178, 52), (206, 134), (86, 174)], fill=(255, 215, 0, 255), outline=(255, 248, 200, 240))
    # Cell (1,0): Neon Cyan diamond pennant
    d.polygon([(half + 128, 36), (half + 216, 128), (half + 128, 220), (half + 40, 128)], fill=(0, 229, 255, 255), outline=(220, 252, 255, 240))
    # Cell (0,1): Magenta curved celebration streamer / star
    cx, cy = 128, half + 128
    star_pts = []
    for i in range(10):
        ang = math.radians(i * 36 - 90)
        rad = 92 if i % 2 == 0 else 44
        star_pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
    d.polygon(star_pts, fill=(255, 64, 129, 255), outline=(255, 224, 240, 240))
    # Cell (1,1): Electric Lime triangle / streamer
    d.polygon([(half + 54, half + 206), (half + 132, half + 44), (half + 214, half + 194)], fill=(0, 230, 118, 255), outline=(225, 255, 238, 240))
    results.append(_finalize_ss(img, 256, vfx_dir / "vfx_confetti_sheet.png"))

    # 2. vfx_firework_spark.png (256x256 radial glowing starburst for additive CPUParticles3D)
    img, d, s = _ss_canvas(256, 2)
    cx, cy = s // 2, s // 2
    # Outer warm golden-orange glow halo
    halo = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    hd.ellipse([cx - 175, cy - 175, cx + 175, cy + 175], fill=(255, 145, 0, 115))
    hd.ellipse([cx - 120, cy - 120, cx + 120, cy + 120], fill=(255, 215, 64, 170))
    halo = halo.filter(ImageFilter.GaussianBlur(radius=34))
    img = Image.alpha_composite(img, halo)
    # Crisp 8-ray starburst spikes
    rays = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rays)
    for i in range(8):
        ang = i * (math.pi / 4)
        length = 220 if i % 2 == 0 else 155
        half_w = 18 if i % 2 == 0 else 12
        perp = ang + math.pi / 2
        tip = (cx + math.cos(ang) * length, cy + math.sin(ang) * length)
        p1 = (cx + math.cos(perp) * half_w, cy + math.sin(perp) * half_w)
        p2 = (cx - math.cos(perp) * half_w, cy - math.sin(perp) * half_w)
        rd.polygon([p1, tip, p2], fill=(255, 245, 200, 240))
    rays_glow = rays.filter(ImageFilter.GaussianBlur(radius=8))
    img = Image.alpha_composite(img, rays_glow)
    img = Image.alpha_composite(img, rays)
    # Hot white core
    cd = ImageDraw.Draw(img)
    cd.ellipse([cx - 46, cy - 46, cx + 46, cy + 46], fill=(255, 255, 255, 255))
    results.append(_finalize_ss(img, 256, vfx_dir / "vfx_firework_spark.png"))

    for r in results:
        r["file"] = str(Path(r["file"]).relative_to(stage2_dir))
    return results


def write_dual_currency_economy(stage2_dir: Path) -> Path:
    """Stage 2.1 Dual-Currency Economy (Coins + Rare Diamonds replacing Turbo Keys), 100% synced with Stage 1 fairness_parity."""
    payload: Dict[str, Any] = {
        "schema": "sk_dual_currency_economy_v1",
        "game_title": "Nitro Surge: Track Rivals",
        "stage1_sync_sources": [
            "projects/race_master_original/stage1/garage_economy.json",
            "projects/race_master_original/stage1/monetization.json",
            "projects/race_master_original/stage1/progression.json",
        ],
        "fairness_parity": {
            "pay_to_win": False,
            "forced_mid_race_ads": 0,
            "offline_100_percent_earnable": True,
            "diamonds_replace_legacy_currency": "turbo_keys",
            "rewarded_ads_strictly_optional": True,
        },
        "currencies": {
            "coins": {
                "type": "soft_currency",
                "display_name": "Coins",
                "icon": "textures/ui/icon_coin.png",
                "pickup_model": "models/pickups/pickup_coin.glb",
                "sfx_pickup": "audio/sfx/coin_pickup.wav",
            },
            "diamonds": {
                "type": "rare_hard_currency",
                "display_name": "Diamonds",
                "replaces": "turbo_keys",
                "icon": "textures/ui/icon_diamond.png",
                "pickup_model": "models/pickups/pickup_diamond.glb",
                "sfx_pickup": "audio/sfx/diamond_pickup.wav",
            },
        },
        "combined_unlock_costs": {
            "cars": {
                "tier1_street": {
                    "currency_mode": "coins_only",
                    "coins_range": [0, 12000],
                    "diamonds_range": [0, 0],
                    "slots": [
                        {"id": "car_street_01", "coins": 0, "diamonds": 0},
                        {"id": "car_street_02", "coins": 2500, "diamonds": 0},
                        {"id": "car_street_03", "coins": 5000, "diamonds": 0},
                        {"id": "car_street_04", "coins": 8000, "diamonds": 0},
                        {"id": "car_street_05", "coins": 12000, "diamonds": 0},
                    ],
                },
                "tier2_drift": {
                    "currency_mode": "coins_only",
                    "coins_range": [18000, 38000],
                    "diamonds_range": [0, 0],
                    "slots": [
                        {"id": "car_drift_01", "coins": 18000, "diamonds": 0},
                        {"id": "car_drift_02", "coins": 22000, "diamonds": 0},
                        {"id": "car_drift_03", "coins": 27000, "diamonds": 0},
                        {"id": "car_drift_04", "coins": 32000, "diamonds": 0},
                        {"id": "car_drift_05", "coins": 38000, "diamonds": 0},
                    ],
                },
                "tier3_supercar": {
                    "currency_mode": "coins_plus_diamonds",
                    "coins_range": [50000, 75000],
                    "diamonds_range": [5, 9],
                    "slots": [
                        {"id": "car_super_01", "coins": 50000, "diamonds": 5},
                        {"id": "car_super_02", "coins": 56000, "diamonds": 6},
                        {"id": "car_super_03", "coins": 62000, "diamonds": 7},
                        {"id": "car_super_04", "coins": 68000, "diamonds": 8},
                        {"id": "car_super_05", "coins": 75000, "diamonds": 9},
                    ],
                },
                "tier4_hypercar": {
                    "currency_mode": "coins_plus_diamonds",
                    "coins_range": [85000, 120000],
                    "diamonds_range": [10, 15],
                    "slots": [
                        {"id": "car_hyper_01", "coins": 85000, "diamonds": 10},
                        {"id": "car_hyper_02", "coins": 94000, "diamonds": 11},
                        {"id": "car_hyper_03", "coins": 102000, "diamonds": 12},
                        {"id": "car_hyper_04", "coins": 110000, "diamonds": 14},
                        {"id": "car_hyper_05", "coins": 120000, "diamonds": 15},
                    ],
                },
            },
            "upgrades": {
                "lv1_to_lv4": {
                    "currency_mode": "coins_only",
                    "diamonds_cost": {"lv1": 0, "lv2": 0, "lv3": 0, "lv4": 0},
                },
                "lv5_to_lv6_max": {
                    "currency_mode": "coins_plus_diamonds",
                    "diamonds_cost": {"lv5": 2, "lv6": 4},
                    "note": "Combines existing upgrade_evolution_system.json coin costs with rare Diamonds for Lv 5–6 MAX",
                },
            },
            "premium_paints_and_underglow": {
                "catalog_ref": "paint_catalog.json",
                "standard_matte_gloss": "coins_only",
                "metallic_chrome_pearlescent_neon_underglow": "coins_plus_diamonds",
            },
            "special_racing_modes": [
                {
                    "id": "mode_drift_challenge",
                    "name": "Drift Challenge",
                    "currency_mode": "coins_plus_diamonds",
                    "unlock_coins": 15000,
                    "unlock_diamonds": 3,
                    "reward_multiplier": 1.35,
                },
                {
                    "id": "mode_boss_rush",
                    "name": "Boss Rush",
                    "currency_mode": "coins_plus_diamonds",
                    "unlock_coins": 30000,
                    "unlock_diamonds": 6,
                    "reward_multiplier": 1.60,
                },
                {
                    "id": "mode_night_neon_cup",
                    "name": "Night Neon Cup",
                    "currency_mode": "coins_plus_diamonds",
                    "unlock_coins": 45000,
                    "unlock_diamonds": 8,
                    "reward_multiplier": 1.85,
                },
            ],
        },
        "fair_rare_earning_sources": [
            {
                "id": "boss_showdown_win",
                "label": "Boss Showdown Victory",
                "diamonds_min": 1,
                "diamonds_max": 2,
                "offline_earnable": True,
                "frequency": "Every 5th/10th boss level",
            },
            {
                "id": "turbo_chest_every_3_wins",
                "label": "Turbo Chest (Every 3 Wins)",
                "diamonds_min": 1,
                "diamonds_max": 3,
                "offline_earnable": True,
                "model": "models/pickups/prop_turbo_chest.glb",
                "sfx": "audio/sfx/chest_open.wav",
            },
            {
                "id": "rare_track_diamond_spawn",
                "label": "Rare Track Pickup (pickup_diamond)",
                "diamonds_min": 1,
                "diamonds_max": 1,
                "offline_earnable": True,
                "spawn_chance_per_race": 0.28,
                "model": "models/pickups/pickup_diamond.glb",
                "sfx": "audio/sfx/diamond_pickup.wav",
            },
            {
                "id": "biome_3star_clear",
                "label": "3-Star Biome Clear Milestone",
                "diamonds_min": 5,
                "diamonds_max": 5,
                "offline_earnable": True,
                "frequency": "Once per biome mastery",
            },
            {
                "id": "optional_rewarded_ad",
                "label": "Optional Rewarded Ad Bonus",
                "diamonds_min": 1,
                "diamonds_max": 1,
                "offline_earnable": False,
                "strictly_optional": True,
                "daily_cap": 5,
                "icon": "textures/ui/icon_ad_video.png",
            },
        ],
        "finish_line_celebration_assets": {
            "confetti_vfx_sheet": "textures/vfx/vfx_confetti_sheet.png",
            "firework_spark_vfx": "textures/vfx/vfx_firework_spark.png",
            "fireworks_sfx": "audio/sfx/fireworks_celebration.wav",
            "victory_fanfare_sfx": "audio/sfx/victory_fanfare.wav",
        },
    }
    out_path = stage2_dir / "dual_currency_economy.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path


def write_paint_catalog(stage2_dir: Path) -> Path:
    """Stage 2.1 Godot StandardMaterial3D Paint & Underglow Catalog (16 presets across 6 finish tiers)."""
    presets: List[Dict[str, Any]] = [
        # --- Matte (3) — Coins Only ---
        {"id": "matte_stealth_graphite", "name": "Stealth Graphite Matte", "finish": "matte", "albedo_hex": "#263238", "metallic": 0.05, "roughness": 0.78, "clearcoat": 0.0, "clearcoat_roughness": 0.5, "emission_hex": None, "emission_energy": 0.0, "underglow_hex": None, "price_coins": 0, "price_diamonds": 0, "currency_mode": "coins_only"},
        {"id": "matte_crimson_tactical", "name": "Tactical Crimson Matte", "finish": "matte", "albedo_hex": "#B71C1C", "metallic": 0.05, "roughness": 0.75, "clearcoat": 0.0, "clearcoat_roughness": 0.5, "emission_hex": None, "emission_energy": 0.0, "underglow_hex": None, "price_coins": 1200, "price_diamonds": 0, "currency_mode": "coins_only"},
        {"id": "matte_desert_sand", "name": "Canyon Sand Matte", "finish": "matte", "albedo_hex": "#C8A97E", "metallic": 0.04, "roughness": 0.80, "clearcoat": 0.0, "clearcoat_roughness": 0.5, "emission_hex": None, "emission_energy": 0.0, "underglow_hex": None, "price_coins": 1500, "price_diamonds": 0, "currency_mode": "coins_only"},
        # --- Gloss (3) — Coins Only ---
        {"id": "gloss_apex_red", "name": "Apex Racing Red", "finish": "gloss", "albedo_hex": "#E53935", "metallic": 0.15, "roughness": 0.18, "clearcoat": 0.65, "clearcoat_roughness": 0.12, "emission_hex": None, "emission_energy": 0.0, "underglow_hex": None, "price_coins": 1800, "price_diamonds": 0, "currency_mode": "coins_only"},
        {"id": "gloss_nitro_yellow", "name": "Nitro Sunburst Yellow", "finish": "gloss", "albedo_hex": "#FFD600", "metallic": 0.12, "roughness": 0.16, "clearcoat": 0.70, "clearcoat_roughness": 0.10, "emission_hex": None, "emission_energy": 0.0, "underglow_hex": None, "price_coins": 2200, "price_diamonds": 0, "currency_mode": "coins_only"},
        {"id": "gloss_glacier_white", "name": "Glacier Pure White", "finish": "gloss", "albedo_hex": "#F5F7FA", "metallic": 0.10, "roughness": 0.15, "clearcoat": 0.72, "clearcoat_roughness": 0.10, "emission_hex": None, "emission_energy": 0.0, "underglow_hex": None, "price_coins": 2500, "price_diamonds": 0, "currency_mode": "coins_only"},
        # --- Metallic Clearcoat (3) — Coins + Diamonds ---
        {"id": "metallic_cobalt_surge", "name": "Cobalt Surge Metallic", "finish": "metallic_clearcoat", "albedo_hex": "#1565C0", "metallic": 0.82, "roughness": 0.22, "clearcoat": 1.0, "clearcoat_roughness": 0.06, "emission_hex": None, "emission_energy": 0.0, "underglow_hex": None, "price_coins": 6000, "price_diamonds": 1, "currency_mode": "coins_plus_diamonds"},
        {"id": "metallic_emerald_viper", "name": "Emerald Viper Metallic", "finish": "metallic_clearcoat", "albedo_hex": "#00897B", "metallic": 0.85, "roughness": 0.20, "clearcoat": 1.0, "clearcoat_roughness": 0.06, "emission_hex": None, "emission_energy": 0.0, "underglow_hex": None, "price_coins": 7500, "price_diamonds": 2, "currency_mode": "coins_plus_diamonds"},
        {"id": "metallic_solar_copper", "name": "Solar Copper Clearcoat", "finish": "metallic_clearcoat", "albedo_hex": "#E65100", "metallic": 0.88, "roughness": 0.19, "clearcoat": 1.0, "clearcoat_roughness": 0.05, "emission_hex": None, "emission_energy": 0.0, "underglow_hex": None, "price_coins": 8500, "price_diamonds": 2, "currency_mode": "coins_plus_diamonds"},
        # --- Chrome (2) — Coins + Diamonds ---
        {"id": "chrome_liquid_silver", "name": "Liquid Silver Chrome", "finish": "chrome", "albedo_hex": "#ECEFF1", "metallic": 1.00, "roughness": 0.06, "clearcoat": 1.0, "clearcoat_roughness": 0.03, "emission_hex": None, "emission_energy": 0.0, "underglow_hex": None, "price_coins": 14000, "price_diamonds": 3, "currency_mode": "coins_plus_diamonds"},
        {"id": "chrome_24k_gold", "name": "24K Champion Gold Chrome", "finish": "chrome", "albedo_hex": "#FFD700", "metallic": 1.00, "roughness": 0.07, "clearcoat": 1.0, "clearcoat_roughness": 0.03, "emission_hex": "#FFB300", "emission_energy": 0.12, "underglow_hex": "#FFD700", "price_coins": 22000, "price_diamonds": 5, "currency_mode": "coins_plus_diamonds"},
        # --- Pearlescent (2) — Coins + Diamonds ---
        {"id": "pearl_midnight_violet", "name": "Midnight Violet Pearl", "finish": "pearlescent", "albedo_hex": "#5E35B1", "metallic": 0.72, "roughness": 0.16, "clearcoat": 1.0, "clearcoat_roughness": 0.05, "emission_hex": "#7C4DFF", "emission_energy": 0.18, "underglow_hex": "#B388FF", "price_coins": 16000, "price_diamonds": 4, "currency_mode": "coins_plus_diamonds"},
        {"id": "pearl_aurora_teal", "name": "Aurora Teal Shift Pearl", "finish": "pearlescent", "albedo_hex": "#00ACC1", "metallic": 0.76, "roughness": 0.15, "clearcoat": 1.0, "clearcoat_roughness": 0.05, "emission_hex": "#18FFFF", "emission_energy": 0.20, "underglow_hex": "#00E5FF", "price_coins": 18000, "price_diamonds": 4, "currency_mode": "coins_plus_diamonds"},
        # --- Neon Underglow (3) — Coins + Diamonds ---
        {"id": "neon_cyber_cyan", "name": "Cyber Cyan + Neon Underglow", "finish": "neon_underglow", "albedo_hex": "#0D1B2A", "metallic": 0.78, "roughness": 0.16, "clearcoat": 1.0, "clearcoat_roughness": 0.04, "emission_hex": "#00E5FF", "emission_energy": 0.65, "underglow_hex": "#00E5FF", "price_coins": 24000, "price_diamonds": 5, "currency_mode": "coins_plus_diamonds"},
        {"id": "neon_hyper_magenta", "name": "Hyper Magenta + Neon Underglow", "finish": "neon_underglow", "albedo_hex": "#1A0B2E", "metallic": 0.80, "roughness": 0.15, "clearcoat": 1.0, "clearcoat_roughness": 0.04, "emission_hex": "#FF1744", "emission_energy": 0.70, "underglow_hex": "#FF4081", "price_coins": 26000, "price_diamonds": 6, "currency_mode": "coins_plus_diamonds"},
        {"id": "neon_plasma_lime", "name": "Plasma Lime + Neon Underglow", "finish": "neon_underglow", "albedo_hex": "#0B1F16", "metallic": 0.82, "roughness": 0.15, "clearcoat": 1.0, "clearcoat_roughness": 0.04, "emission_hex": "#00E676", "emission_energy": 0.72, "underglow_hex": "#00E676", "price_coins": 28000, "price_diamonds": 7, "currency_mode": "coins_plus_diamonds"},
    ]
    payload = {
        "schema": "sk_godot_paint_catalog_v1",
        "godot_material_class": "StandardMaterial3D",
        "preset_count": len(presets),
        "finish_categories": ["matte", "gloss", "metallic_clearcoat", "chrome", "pearlescent", "neon_underglow"],
        "sfx_apply_paint": "audio/sfx/paint_spray.wav",
        "presets": presets,
    }
    out_path = stage2_dir / "paint_catalog.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path
