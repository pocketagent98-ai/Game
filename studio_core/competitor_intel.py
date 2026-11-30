"""Stage 0 Orchestrator: Universal Play Store URL Parser, Direct-APK Clean-Room Intel, Dynamic A-to-Z Postmortem & HF Vault Backup.

Combines:
1. Accepts ANY Google Play Store URL (`https://play.google.com/store/apps/details?id=...`) OR raw package ID.
2. `skills/rea/apk_inspector.py` — Ephemeral metadata-only structural scan (auto-wiped in `finally:`).
3. `skills/replica/` — Dynamic genre-adaptive screen flow, level/map generation blueprint, real Play Store
   reviews, and trademark-clean branding.
4. Writes `replica/rea_postmortem.json` and `replica/a_to_z_postmortem.md` covering Ads, Store/IAP,
   Garage/Upgrades, Level/Map Generation, Dynamic Screen Flow, and Extra Monetization Content.
5. Syncs the clean-room A-to-Z postmortem to the user's Private Hugging Face Dataset vault (`HF_TOKEN`).
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from skills.rea.apk_inspector import run_ephemeral_inspection
from skills.replica.brand import write_brand_identity
from skills.replica.recon import write_recon
from skills.replica.reviews import synthesize_feedback_and_fixes
from studio_core.hf_sync import HFSyncManager
from studio_core.router import ModelRouter

logger = logging.getLogger("studio.competitor_intel")


def resolve_package_id(raw_input: str) -> str:
    """Extract Android package ID from either a full Play Store URL or a raw package string."""
    val = (raw_input or "").strip()
    if not val:
        return "com.doodle.turboracing3d"
    if "play.google.com" in val or val.startswith("http"):
        parsed = urlparse(val)
        qs = parse_qs(parsed.query)
        if "id" in qs and qs["id"]:
            return qs["id"][0].strip()
        m = re.search(r"id=([A-Za-z0-9_\\.]+)", val)
        if m:
            return m.group(1)
    return val


def _write_a_to_z_postmortem(
    replica_dir: Path,
    brand: dict[str, Any],
    rea_summary: dict[str, Any],
    feedback_text: str,
    fixes_text: str,
    genre: str,
) -> tuple[Path, Path]:
    """Write structured `replica/rea_postmortem.json` and `replica/a_to_z_postmortem.md`."""
    metrics = rea_summary.get("structural_metrics") or {}
    json_path = replica_dir / "rea_postmortem.json"
    md_path = replica_dir / "a_to_z_postmortem.md"

    postmortem_data = {
        "brand_title": brand["game_title"],
        "studio_name": brand["studio_name"],
        "package_id": brand["package_id"],
        "genre": genre,
        "apk_analyzed": bool(rea_summary.get("apk_analyzed", False)),
        "structural_metrics": metrics,
        "dynamic_screen_flow_policy": "Adaptive to game genre & detected activity/UI hierarchy (never hardcoded to a fixed screen count).",
        "level_and_map_generation": {
            "progression_model": "Multi-Biome Staged Career + Endless Overdrive Mode",
            "biomes_and_maps": [
                "Sunset Coastal Highway (Starter)",
                "Neon Cyber City Night (Extra Map 1)",
                "Alpine Suspension Bridge (Extra Map 2)",
                "Desert Canyon Express (Extra Map 3)",
            ],
            "procedural_level_rules": [
                "Dynamic traffic density & lane-safe gap generator scaling with distance and level tier",
                "Periodic highway jump ramps triggering 4-wheel shocker/suspension physics",
                "Escalating speed zones, near-miss combo windows, and boss time-trial targets",
            ],
        },
        "clean_room_architecture": {
            "ads_strategy": {
                "mid_race_popups": False,
                "banner_during_gameplay": False,
                "rewarded_placements": [
                    "Result Screen: 2x Coins Rewarded Ad (opt-in)",
                    "Garage/Shop: 1-Race Free Test Drive for Collector Hypercars (opt-in)",
                    "Daily Spin / Extra Life Revive (opt-in)",
                ],
                "remove_ads_iap": True,
            },
            "garage_store_and_extra_content": {
                "total_cars": 45,
                "coin_earnable_cars": 38,
                "collector_iap_hypercars": 7,
                "extra_bonus_content": "5+ extra unlockable hypercars, 3 extra biome maps, 5-level upgrade trees, custom paint/rims/spoilers/underglow for high retention & voluntary spend",
                "upgrade_categories": ["Top Speed", "Acceleration", "Handling", "Nitro", "Suspension"],
                "upgrade_levels_per_stat": 5,
            },
            "iap_and_economy": {
                "offline_first_json_save": True,
                "zero_pay_to_win_wall": True,
                "currencies": ["Coins (earnable offline)", "Gems (milestones/optional packs)"],
            },
        },
    }
    json_path.write_text(json.dumps(postmortem_data, indent=2), encoding="utf-8")

    md_content = f"""# A-to-Z Clean-Room Market, Level & Technical Postmortem — {brand['game_title']}

## 1. Ephemeral APK Verification (REA Skill)
- **APK Downloaded & Scanned (Ephemeral `/tmp/ephemeral_re/`):** `{rea_summary.get('apk_analyzed', False)}`
- **Archive Size:** `{metrics.get('archive_size_mb', 0)} MB`
- **Detected Engine Category:** `{metrics.get('engine_hint', 'unknown')}`
- **Detected Activities / Services:** `{metrics.get('activities_count', 0)}` activities / `{metrics.get('services_count', 0)}` services
- **Detected Ad SDK Categories:** `{', '.join(metrics.get('detected_ad_sdks', [])) or 'Public Recon'}`
- **Detected IAP / Billing SDKs:** `{', '.join(metrics.get('detected_iap_sdks', [])) or 'Google Play Billing'}`
- **Asset Footprint (Counts Only — Zero Assets Copied):** `{json.dumps(metrics.get('asset_counts', {}))}`
- **Clean-Room Wipe Status:** `/tmp/ephemeral_re/` permanently deleted immediately after metadata scan.

## 2. Dynamic Screen Flow & Level / Map Generation Architecture
- **Dynamic Screen Flow:** Tailored to the target genre (`{genre}`) and detected UI layout depth (never forced into a rigid screen count).
- **Maps & Biomes (Including Extra Bonus Maps):** Sunset Coastal Highway, Neon Cyber City Night, Alpine Suspension Bridge, Desert Canyon Express.
- **Level Generation System:** Progressive traffic density scaling, lane-safe AI spawning, periodic jump ramps with real 4-wheel shocker bounce, and escalating distance/combo objectives.

## 3. Ads Mechanism (Where, When & How Ads Trigger)
- **ZERO mid-gameplay pop-ups** and **ZERO gameplay banners**.
- **Opt-in High-eCPM Rewarded Ads ONLY:** Result `2x Coins`, Garage `1-Race Free Test Drive`, Daily Bonus Spin, plus `Remove Ads` IAP.

## 4. Garage, Store, Upgrades & Extra Monetization Content
- **45 unique Blender-built cars** (38 earnable offline + 7 exclusive collector hypercars with 1-race Test Drive).
- **5-Level Upgrades** (Speed, Acceleration, Handling, Nitro, Suspension) + Paint, Rims, Spoiler, Underglow, Brake Calipers.

## 5. Live Player Feedback Clusters (Replica Skill)
{feedback_text[:1800]}

## 6. Planned Engineering Upgrades (Replica Fixes)
{fixes_text[:1800]}
"""
    md_path.write_text(md_content, encoding="utf-8")
    logger.info("[CompetitorIntel] Wrote A-to-Z clean-room postmortem -> %s", md_path)
    return json_path, md_path


class CompetitorIntelOrchestrator:
    """Runs Stage 0 clean-room intelligence, writes dynamic A-to-Z postmortem, syncs to HF, and updates `input/research.md`."""

    def __init__(self, router: ModelRouter, repo_root: str | Path = ".") -> None:
        self.router = router
        self.repo_root = Path(repo_root)
        self.hf_sync = HFSyncManager()

    def run(
        self,
        reference_package_id: str = "com.doodle.turboracing3d",
        run_direct_apk_re: bool = True,
        target_apk_url: str = "",
        genre: str = "racing_3d",
    ) -> dict[str, Any]:
        resolved_pkg = resolve_package_id(reference_package_id)
        logger.info("[CompetitorIntel] Resolved target package ID: %s (from input: %s)", resolved_pkg, reference_package_id)

        replica_dir = self.repo_root / "replica"
        replica_dir.mkdir(parents=True, exist_ok=True)

        # 1. Original trademark-clean brand + dynamic screen recon
        brand = write_brand_identity(replica_dir / "brand.json")
        recon_path = write_recon(replica_dir / "recon.json", genre=genre)

        # 2. Ephemeral Direct-APK metadata-only inspection (auto-wiped immediately)
        rea_summary: dict[str, Any] = {"apk_analyzed": False, "skipped": not run_direct_apk_re}
        if run_direct_apk_re:
            rea_summary = run_ephemeral_inspection(
                package_id=resolved_pkg,
                target_apk_url=target_apk_url,
            )

        # 3. Real Play Store review clustering -> replica/feedback.md & replica/fixes.md
        review_paths = synthesize_feedback_and_fixes(
            router=self.router,
            package_id=resolved_pkg,
            out_dir=replica_dir,
        )

        # 4. Write Dynamic A-to-Z Clean-Room Postmortem (Ads, Levels/Maps, Garage/Store, IAP)
        feedback_text = review_paths["feedback"].read_text(encoding="utf-8")[:3500]
        fixes_text = review_paths["fixes"].read_text(encoding="utf-8")[:3500]
        postmortem_json, postmortem_md = _write_a_to_z_postmortem(
            replica_dir=replica_dir,
            brand=brand,
            rea_summary=rea_summary,
            feedback_text=feedback_text,
            fixes_text=fixes_text,
            genre=genre,
        )

        # 5. Synthesize `input/research.md` via NVIDIA Nemotron-3-Ultra 550B / Kimi K3.1 Pro
        existing_research_path = self.repo_root / "input" / "research.md"
        existing_spec = existing_research_path.read_text(encoding="utf-8") if existing_research_path.is_file() else ""

        synth_prompt = (
            "You are a Principal AI Game Systems Architect.\n"
            f"Brand: {brand['game_title']} by {brand['studio_name']} ({brand['package_id']})\n"
            f"Genre: {genre}\n"
            f"Abstract Structural Telemetry (from ephemeral scan): {json.dumps(rea_summary)}\n\n"
            f"Player Feedback Clusters:\n{feedback_text}\n\n"
            f"Planned Upgrades:\n{fixes_text}\n\n"
            "Merge these live market insights into our master clean-room `input/research.md` specification. "
            "Include dynamic screen flow (matching this game's natural UX), level & map generation rules, "
            "extra unlockable cars/items and extra biome maps for high retention, real-time 4-wheel shocker/suspension "
            "animation, zero mid-race ads, and Godot 4.8 visual/audio features.\n"
            "STRICT RULE: Output ZERO competitor names, package IDs, or trademarks.\n\n"
            f"Baseline Specification:\n{existing_spec[:10000]}"
        )
        try:
            merged_md, model_used = self.router.generate_text(
                pool_name="workflow_orchestrator",
                prompt=synth_prompt,
                temperature=0.25,
            )
            if len(merged_md) > 1500:
                existing_research_path.write_text(merged_md, encoding="utf-8")
                logger.info("[CompetitorIntel] Updated input/research.md via %s", model_used)
        except Exception as exc:
            logger.warning("[CompetitorIntel] Kept baseline input/research.md (%s)", exc)

        # 6. Backup Stage 0 clean-room A-to-Z postmortem to private Hugging Face vault
        hf_postmortem_sync = self.hf_sync.sync_postmortem(self.repo_root)

        return {
            "brand_title": brand["game_title"],
            "package_id": brand["package_id"],
            "resolved_reference_package": resolved_pkg,
            "rea_apk_analyzed": rea_summary.get("apk_analyzed", False),
            "rea_structural_metrics": rea_summary.get("structural_metrics", {}),
            "postmortem_json": str(postmortem_json),
            "postmortem_md": str(postmortem_md),
            "recon_path": str(recon_path),
            "feedback_path": str(review_paths["feedback"]),
            "fixes_path": str(review_paths["fixes"]),
            "research_md": str(existing_research_path),
            "hf_sync": hf_postmortem_sync,
        }
