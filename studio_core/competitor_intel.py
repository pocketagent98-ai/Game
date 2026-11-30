"""Stage 0 Orchestrator: Direct-APK Clean-Room Intelligence, A-to-Z Postmortem & HF Vault Backup.

Combines:
1. `skills/rea/apk_inspector.py` — Ephemeral metadata-only structural scan (auto-wiped in `finally:`).
2. `skills/replica/recon.py`, `reviews.py`, `brand.py` — Clean-room UX map, real Play Store reviews,
   original trademark-clean branding (`Apex Drift: Highway Legends`).
3. Writes `replica/rea_postmortem.json` and a comprehensive `replica/a_to_z_postmortem.md`
   detailing Ads placement/triggers, Car/Road/Drift/Nitro physics, Garage 5-level upgrade mechanics,
   IAP/Economy fairness, and 8-screen UX flow.
4. Syncs the clean-room A-to-Z postmortem to the user's private Hugging Face Dataset vault (`HF_TOKEN`).
5. Synthesizes `input/research.md` via Gemma 4 High Thinking (zero competitor trademarks).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from skills.rea.apk_inspector import run_ephemeral_inspection
from skills.replica.brand import write_brand_identity
from skills.replica.recon import write_recon
from skills.replica.reviews import synthesize_feedback_and_fixes
from studio_core.hf_sync import HFSyncManager
from studio_core.router import ModelRouter

logger = logging.getLogger("studio.competitor_intel")


def _write_a_to_z_postmortem(
    replica_dir: Path,
    brand: dict[str, Any],
    rea_summary: dict[str, Any],
    feedback_text: str,
    fixes_text: str,
) -> tuple[Path, Path]:
    """Write structured `replica/rea_postmortem.json` and human-readable `replica/a_to_z_postmortem.md`."""
    metrics = rea_summary.get("structural_metrics") or {}
    json_path = replica_dir / "rea_postmortem.json"
    md_path = replica_dir / "a_to_z_postmortem.md"

    postmortem_data = {
        "brand_title": brand["game_title"],
        "studio_name": brand["studio_name"],
        "package_id": brand["package_id"],
        "apk_analyzed": bool(rea_summary.get("apk_analyzed", False)),
        "structural_metrics": metrics,
        "clean_room_architecture": {
            "ads_strategy": {
                "mid_race_popups": False,
                "banner_during_race": False,
                "rewarded_placements": [
                    "Result Screen: 2x Coins Rewarded Ad (opt-in)",
                    "Garage Screen: 1-Race Free Test Drive for Collector Hypercars (opt-in)",
                    "Daily Spin / Free Fuel Refill (opt-in)",
                ],
                "remove_ads_iap": True,
            },
            "car_and_highway_mechanics": {
                "lanes": 3,
                "steering_modes": ["Touch Buttons", "Tilt", "Touch Drag"],
                "core_loops": [
                    "Near-Miss Combo Multiplier (+150 pts & Nitro charge)",
                    "Twin Exhaust Nitro Overdrive (FOV surge + speed burst)",
                    "4-Wheel Independent Shocker/Suspension Rig (`CarRigController.gd`)",
                    "Moving Multi-Lane AI Traffic with lane-safe spawning",
                ],
            },
            "garage_and_upgrade_mechanics": {
                "total_cars": 45,
                "coin_earnable_cars": 38,
                "collector_iap_hypercars": 7,
                "upgrade_categories": ["Top Speed", "Acceleration", "Handling", "Nitro", "Suspension"],
                "upgrade_levels_per_stat": 5,
                "customization": ["Paint", "Rims", "Spoiler", "Underglow", "Brake Calipers"],
                "turntable_3d_preview": True,
            },
            "iap_and_economy": {
                "offline_first_json_save": True,
                "zero_pay_to_win_wall": True,
                "starting_coins": 12500,
                "currencies": ["Coins (earnable offline)", "Gems (milestones/optional packs)"],
            },
        },
    }
    json_path.write_text(json.dumps(postmortem_data, indent=2), encoding="utf-8")

    md_content = f"""# A-to-Z Clean-Room Market & Technical Postmortem — {brand['game_title']}

## 1. Ephemeral APK Verification (REA Skill)
- **APK Downloaded & Scanned (Ephemeral `/tmp/ephemeral_re/`):** `{rea_summary.get('apk_analyzed', False)}`
- **Archive Size:** `{metrics.get('archive_size_mb', 0)} MB`
- **Detected Engine Category:** `{metrics.get('engine_hint', 'unknown')}`
- **Activity / Service Count:** `{metrics.get('activities_count', 0)}` activities / `{metrics.get('services_count', 0)}` services
- **Detected Ad SDK Categories:** `{', '.join(metrics.get('detected_ad_sdks', [])) or 'None / Public Recon'}`
- **Detected IAP / Billing SDKs:** `{', '.join(metrics.get('detected_iap_sdks', [])) or 'Google Play Billing'}`
- **Asset Footprint (Counts Only — Zero Assets Copied):** `{json.dumps(metrics.get('asset_counts', {}))}`
- **Clean-Room Wipe Status:** `/tmp/ephemeral_re/` permanently deleted immediately after metadata scan.

## 2. Ads Mechanism (Where, When & How Ads Trigger)
- **Market Pain Point:** Aggressive mid-race interstitials and forced post-crash ads cause 1-star reviews.
- **Our Clean-Room Policy (`{brand['game_title']}`):**
  - **ZERO mid-race pop-ups** and **ZERO gameplay banners**.
  - **Opt-in Rewarded Ads ONLY:** (1) Result Screen `2x Coins`, (2) Garage `1-Race Free Test Drive` on Collector Hypercars, (3) Daily Bonus Spin.
  - **Remove Ads IAP** permanently disables any optional interstitials.

## 3. Core Highway & Car Mechanism
- 3-lane sunlit coastal & neon highway with continuous moving AI traffic.
- Responsive steering with chassis body-roll, twin nitro exhaust flames, FOV boost surge, and Near-Miss (`+150` combo) scoring.
- Real-time 4-wheel shocker/suspension animation (`CarRigController.gd`) on Blender-rigged `.glb` cars (`ChassisBody`, `Wheel_FL/FR/RL/RR`, `Exhaust_L/R`, `Spoiler`).

## 4. Garage & 5-Level Upgrade Mechanism
- Live 3D rotating showroom turntable for all **45 unique Blender-built cars** (`config/cars_catalog.json`).
- **5-Level Upgrades** per car (Speed, Acceleration, Handling, Nitro, Suspension) with immediate visual suspension bounce feedback and live stat bars.
- Customization tabs: Paint, Rims, Spoiler, Underglow, Brake Calipers.

## 5. In-App Purchase (IAP) & Fair Economy Mechanism
- **38 cars** 100% earnable with offline race coins (`SaveManager` local JSON persistence).
- **7 Collector Hypercars** with fair stat parity (zero pay-to-win wall) + free 1-race Test Drive.

## 6. Live Player Feedback Clusters (Replica Skill)
{feedback_text[:1800]}

## 7. Planned Engineering Upgrades (Replica Fixes)
{fixes_text[:1800]}
"""
    md_path.write_text(md_content, encoding="utf-8")
    logger.info("[CompetitorIntel] Wrote A-to-Z clean-room postmortem -> %s", md_path)
    return json_path, md_path


class CompetitorIntelOrchestrator:
    """Runs Stage 0 clean-room market intelligence, writes A-to-Z postmortem, syncs to HF, and updates `input/research.md`."""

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
        replica_dir = self.repo_root / "replica"
        replica_dir.mkdir(parents=True, exist_ok=True)

        # 1. Original trademark-clean brand + abstract 8-screen recon
        brand = write_brand_identity(replica_dir / "brand.json")
        recon_path = write_recon(replica_dir / "recon.json", genre=genre)

        # 2. Ephemeral Direct-APK metadata-only inspection (auto-wiped immediately)
        rea_summary: dict[str, Any] = {"apk_analyzed": False, "skipped": not run_direct_apk_re}
        if run_direct_apk_re:
            rea_summary = run_ephemeral_inspection(
                package_id=reference_package_id,
                target_apk_url=target_apk_url,
            )

        # 3. Real Play Store review clustering -> replica/feedback.md & replica/fixes.md
        review_paths = synthesize_feedback_and_fixes(
            router=self.router,
            package_id=reference_package_id,
            out_dir=replica_dir,
        )

        # 4. Write A-to-Z Clean-Room Postmortem
        feedback_text = review_paths["feedback"].read_text(encoding="utf-8")[:3500]
        fixes_text = review_paths["fixes"].read_text(encoding="utf-8")[:3500]
        postmortem_json, postmortem_md = _write_a_to_z_postmortem(
            replica_dir=replica_dir,
            brand=brand,
            rea_summary=rea_summary,
            feedback_text=feedback_text,
            fixes_text=fixes_text,
        )

        # 5. Synthesize / enrich `input/research.md` via Gemma 4 High Thinking (zero competitor trademarks)
        existing_research_path = self.repo_root / "input" / "research.md"
        existing_spec = existing_research_path.read_text(encoding="utf-8") if existing_research_path.is_file() else ""

        synth_prompt = (
            "You are a Principal AI Game Systems Architect.\n"
            f"Brand: {brand['game_title']} by {brand['studio_name']} ({brand['package_id']})\n"
            f"Abstract Structural Telemetry (from ephemeral scan): {json.dumps(rea_summary)}\n\n"
            f"Player Feedback Clusters:\n{feedback_text}\n\n"
            f"Planned Upgrades:\n{fixes_text}\n\n"
            "Merge these live market insights into our master clean-room `input/research.md` specification "
            "while preserving ALL 8 screens, the 45-car roster (38 coin-earnable + 7 exclusive collector hypercars), "
            "real-time 4-wheel shocker/suspension animation (`CarRigController.gd`), zero mid-race ads, "
            "and Godot 4.8 visual/audio features.\n"
            "STRICT RULE: Output ZERO competitor names, package IDs, or trademarks.\n\n"
            f"Baseline Specification:\n{existing_spec[:10000]}"
        )
        try:
            merged_md, model_used = self.router.generate_text(
                pool_name="chief_architect",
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
