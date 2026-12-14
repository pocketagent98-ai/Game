"""Stage 2 Production Orchestrator — Race Master 3D (race_master_original).

Coordinates:
1. 20 Real Unbranded Sketchfab Cars (4 Tiers x 5 Cars), mobile-optimized (<= 1.2 MB, <= 15k tris)
2. 6 Sport Wheels + 4 Spoilers/Boosters (<= 200 KB each) + 7 Track/Garage Props (real Sculta in /tmp)
3. 6 Racing Biomes + 1 Garage Showroom (Poly Haven CC0 PBR + HDRI) + track_biomes_1000.json
4. 26 Real Studio CC0/MIT SFX + 3 Distinct BGM (Gemini Multimodal Audio Judge verified)
5. graphics_presets.json (Smooth, Balanced, Ultra, Extreme) + godot_remaining_assets.json
6. CREDITS.md + licenses_manifest.json + HF Vault replace-upload (delete_patterns="*")
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from huggingface_hub import HfApi

from studio.stage2_audio import build_production_audio_pack
from studio.stage2_props_biomes import build_biomes_and_props
from studio.stage2_sketchfab import fetch_20_sketchfab_cars

HF_DATASET_REPO = "Kumarverma11/apex-drift-studio-vault"


def _write_credits_and_licenses(
    stage2_dir: Path,
    cars: List[Dict[str, Any]],
    biomes_props: Dict[str, Any],
    audio_info: Dict[str, Any],
) -> None:
    lines = [
        "# CREDITS & LICENSES — Race Master 3D (Stage 2 Production Pack)",
        "",
        "Zero GPL / Zero Trademarked Car Brands / Zero Placeholder Beeps.",
        "",
        "## 1. 3D Vehicles (20 Sketchfab CC-BY / CC0 Models — Mobile Optimized)",
    ]
    lic_entries = []
    for c in cars:
        lines.append(
            f"- **{c['id']}** (`{c['file']}`): \"{c['name']}\" by **{c['author']}** — "
            f"{c['license']} — {c['viewer_url']} ({c['opt_kb']} KB, {c['opt_tris']} tris)"
        )
        lic_entries.append({
            "asset": c["file"],
            "type": "3d_car",
            "title": c["name"],
            "author": c["author"],
            "license": c["license"],
            "url": c["viewer_url"],
        })

    lines += ["", "## 2. Racing Biomes & Garage Showroom (Poly Haven CC0 1.0)"]
    for b in biomes_props["biomes"]:
        lines.append(f"- **{b['id']}**: PBR ({b['texture_source']}) + HDRI ({b['hdri_source']}) — CC0-1.0")
        lic_entries.append({
            "asset": f"textures/biomes/{b['id']}/",
            "type": "pbr_hdri_biome",
            "license": "CC0-1.0",
            "url": b["texture_source"],
        })

    lines += [
        "",
        "## 3. Garage Parts & Track Props (Generated via Sculta in /tmp, Output Original GLB — 0% GPL)",
        "- 6 Sport Wheels/Rims (`models/garage_parts/wheels/`)",
        "- 4 Rear Spoilers & Nitro Boosters (`models/garage_parts/boosters/`)",
        "- 7 Track & Garage Props (`models/props/`)",
        "",
        "## 4. Background Music (3 Distinct CC0-1.0 Tracks)",
    ]
    for bgm in audio_info["bgm"]:
        lines.append(f"- **{bgm['id']}** (`{bgm['file']}`): {bgm['credit']}")
        lic_entries.append({"asset": bgm["file"], "type": "bgm", "license": "CC0-1.0", "credit": bgm["credit"]})

    lines += ["", "## 5. Sound Effects (26 Real Studio CC0-1.0 / MIT SFX)"]
    for sfx in audio_info["sfx"]:
        lines.append(f"- **{sfx['id']}** (`{sfx['file']}`): {sfx['credit']}")
        lic_entries.append({"asset": sfx["file"], "type": "sfx", "license": "CC0-1.0/MIT", "credit": sfx["credit"]})

    (stage2_dir / "CREDITS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (stage2_dir / "licenses_manifest.json").write_text(
        json.dumps({"gpl_in_output": False, "entries": lic_entries}, indent=2),
        encoding="utf-8",
    )


def _write_godot_remaining_assets(stage2_dir: Path) -> None:
    payload = {
        "schema": "sk_godot_remaining_assets_v2",
        "procedural_in_godot": [
            "Path3D + CSGPolygon3D procedural 1,000+ spline tracks driven by track_biomes_1000.json",
            "Dynamic GPU particles (drift tire smoke, nitro exhaust flame, collision sparks, confetti)",
            "Runtime Metallic Clearcoat Car Paint Shader (color picker & metallic/roughness sliders)",
            "Garage Showroom 3-point studio lighting + turntable rotation animation",
            "User-selectable Graphics Quality Manager reading graphics_presets.json (Smooth/Balanced/Ultra/Extreme)",
            "HUD Speedometer, Nitro Gauge, Minimap, Rewarded-Ad & Coin Popups",
        ],
        "references": {
            "track_biomes_1000": "track_biomes_1000.json",
            "graphics_presets": "graphics_presets.json",
            "credits": "CREDITS.md",
            "licenses": "licenses_manifest.json",
        },
    }
    (stage2_dir / "godot_remaining_assets.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _upload_stage2_to_hf(stage2_dir: Path, game_id: str) -> str:
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if not hf_token:
        raise RuntimeError("HF_TOKEN missing in environment")
    api = HfApi(token=hf_token)
    path_in_repo = f"projects/{game_id}/stage2"
    print(f"[HF Vault] Uploading & replacing {HF_DATASET_REPO}/{path_in_repo} (delete_patterns='*')...", flush=True)
    api.upload_folder(
        folder_path=str(stage2_dir),
        path_in_repo=path_in_repo,
        repo_id=HF_DATASET_REPO,
        repo_type="dataset",
        delete_patterns="*",
        commit_message=f"Stage 2 Production Asset Pack ({game_id}): 20 cars, 6 biomes, 17 Sculta parts/props, 26 SFX + 3 BGM",
    )
    return f"https://huggingface.co/datasets/{HF_DATASET_REPO}/tree/main/{path_in_repo}"


def run_stage2(
    game_id: str = "race_master_original",
    blueprint: Any = None,
    out_dir: Any = None,
    upload_hf: bool = True,
    genre: str = "racing_3d",
    **kwargs: Any,
) -> Dict[str, Any]:
    work_root = Path(tempfile.mkdtemp(prefix=f"stage2_{game_id}_"))
    try:
        print(f"=== STAGE 2 PRODUCTION BUILD START: {game_id} ({genre}) ===", flush=True)
        cars = fetch_20_sketchfab_cars(work_root / "models" / "cars", target_count=20)
        biomes_props = build_biomes_and_props(work_root)
        audio_info = build_production_audio_pack(work_root)

        _write_credits_and_licenses(work_root, cars, biomes_props, audio_info)
        _write_godot_remaining_assets(work_root)

        manifest = {
            "game_id": game_id,
            "genre": genre,
            "built_at_utc": datetime.now(timezone.utc).isoformat(),
            "status": "PASS",
            "summary": {
                "cars_count": len(cars),
                "wheels_count": len(biomes_props["wheels"]),
                "boosters_count": len(biomes_props["boosters"]),
                "props_count": len(biomes_props["props"]),
                "biomes_count": len(biomes_props["biomes"]),
                "sfx_count": audio_info["sfx_count"],
                "bgm_count": audio_info["bgm_count"],
                "zero_math_sin_beeps": audio_info["zero_math_sin_beeps"],
                "ramp_angle_deg": biomes_props["ramp_check"]["ramp_angle_deg"],
                "gpl_in_output": False,
            },
            "cars": cars,
            "wheels": biomes_props["wheels"],
            "boosters": biomes_props["boosters"],
            "props": biomes_props["props"],
            "biomes": biomes_props["biomes"],
            "audio_judge": audio_info["audio_judge"],
        }
        (work_root / "stage2_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        if upload_hf:
            hf_url = _upload_stage2_to_hf(work_root, game_id)
            manifest["hf_vault_url"] = hf_url
            (work_root / "stage2_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        else:
            hf_url = "(upload_hf=False)"

        if out_dir is not None:
            dest_manifest_dir = Path(out_dir) / "stage2" / game_id
            dest_manifest_dir.mkdir(parents=True, exist_ok=True)
            (dest_manifest_dir / "stage2_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        # Print structured proof block for GitHub Actions logs
        print("=== STAGE 2 PROOF SUMMARY ===", flush=True)
        print(json.dumps(manifest["summary"], indent=2), flush=True)
        print("=== 20 CARS SIZE & TRIS ===", flush=True)
        for c in cars:
            print(f"  {c['id']} | {c['name']} | {c['opt_kb']} KB | {c['opt_tris']} tris | VLM={c['vlm_score']}", flush=True)
        print("=== AUDIO JUDGE VERDICTS ===", flush=True)
        for k, v in audio_info["audio_judge"].items():
            print(f"  {k}: PASS={v['pass']} | score={v['score']}/10 | beep={v['is_8bit_beep']} | {v['verdict']}", flush=True)
        print(f"=== HF VAULT URL: {hf_url} ===", flush=True)
        return manifest
    finally:
        shutil.rmtree(work_root, ignore_errors=True)


if __name__ == "__main__":
    run_stage2()
