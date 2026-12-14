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
