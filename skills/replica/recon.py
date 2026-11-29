"""Replica Clean-Room Recon (`skills/replica/recon.py`).

Maps the abstract 8-screen Play Store navigation graph, UI widget hierarchy,
and offline-first JSON save-data schema for our next-gen 3D arcade racing game.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def build_clean_room_recon(genre: str = "racing_3d") -> dict[str, Any]:
    return {
        "genre": genre,
        "screen_flow": [
            {"id": "01_SplashScreen", "next": ["02_LoadingScreen"], "duration_s": 1.5},
            {"id": "02_LoadingScreen", "next": ["03_HomeScreen"], "async_loader": True},
            {
                "id": "03_HomeScreen",
                "widgets": [
                    "PlayButton",
                    "GarageButton",
                    "ModesButton",
                    "DailyRewardsButton",
                    "ShopButton",
                    "SettingsButton",
                    "PrivacyButton",
                    "CoinsLabel",
                    "GemsLabel",
                ],
                "backdrop": "Live 3D Rotating Showroom Turntable",
            },
            {
                "id": "04_GarageShopScreen",
                "widgets": [
                    "TierTabs",
                    "CarOrbitViewport",
                    "StatBars(Speed/Accel/Handling/Nitro/Suspension)",
                    "UpgradeButtons(5_Levels)",
                    "CustomizeTabs(Paint/Rims/Spoiler/Underglow/Calipers)",
                    "BuyOrEquipButton",
                    "TestDriveAdButton",
                    "BackButton",
                ],
            },
            {
                "id": "05_SettingsModal",
                "widgets": [
                    "MusicSlider",
                    "SfxSlider",
                    "GraphicsOption(Low/Med/High)",
                    "SteeringModeOption(Tilt/Buttons/TouchDrag)",
                    "SensitivitySlider",
                    "VibrationCheck",
                    "CloseSettingsButton",
                ],
            },
            {
                "id": "06_GameplayHUD",
                "widgets": [
                    "CountdownBanner(3-2-1-GO)",
                    "SpeedometerArc",
                    "NitroButton",
                    "BrakeDriftButton",
                    "SteerControls",
                    "NearMissComboPopup",
                    "PauseButton",
                ],
            },
            {
                "id": "07_PauseOverlay",
                "widgets": ["ResumeButton", "RestartButton", "PauseSettingsButton", "HomeButton"],
                "android_back_handled": True,
            },
            {
                "id": "08_ResultScreen",
                "widgets": [
                    "DistanceBonusRow",
                    "HighSpeedBonusRow",
                    "NearMissComboRow",
                    "AerialStuntRow",
                    "TotalCoinsLabel",
                    "DoubleCoinsRewardedAdButton",
                    "NextLevelButton",
                    "RetryButton",
                    "ResultHomeButton",
                ],
            },
        ],
        "offline_save_schema": {
            "version": 1,
            "coins": 1500,
            "gems": 25,
            "remove_ads_owned": False,
            "owned_cars": ["street_01_hatch_rs"],
            "equipped_car": "street_01_hatch_rs",
            "car_upgrades": {},
            "car_customization": {},
            "unlocked_levels": 1,
            "unlocked_maps": ["sunset_coastal_highway"],
            "best_endless_score": 0,
            "daily_reward_streak": 0,
            "settings": {
                "music_vol": 0.8,
                "sfx_vol": 0.9,
                "graphics_quality": "High",
                "steering_mode": "Buttons",
                "sensitivity": 0.65,
                "vibration": True,
            },
        },
    }


def write_recon(out_path: str | Path = "replica/recon.json", genre: str = "racing_3d") -> Path:
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_clean_room_recon(genre), indent=2), encoding="utf-8")
    return path
