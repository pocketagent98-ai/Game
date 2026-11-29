# Master Clean-Room Game Design & Engineering Blueprint
## Title: **Apex Drift: Highway Legends**
- **Studio:** Velocity Forge Studios
- **Package ID:** `com.velocityforge.apexdrift`
- **Target Engine:** Godot 4.8 (GL Compatibility + ASTC 6x6 + Mobile 60 FPS)
- **Content Rating:** Everyone (PEGI 3 / ESRB E — strictly family-friendly, zero profanity, zero vulgarity, zero deceptive ads)
- **Architecture:** 100% Offline-First (Local JSON Save `user://save_data.json`, zero external DB dependency, modular Billing/Ads bridge with graceful offline fallback).

---

## A. Exact 8-Screen Play Store User Journey
1. **`01_SplashScreen` (`res://scenes/ui/01_splash_screen.tscn`)**
   - Velocity Forge Studios animated emblem + subtle engine-rev SFX, 1.5s auto-fade to Loading Screen.
2. **`02_LoadingScreen` (`res://scenes/ui/02_loading_screen.tscn`)**
   - Uses `ResourceLoader.load_threaded_request()` to preload the 3D Showroom and active car, with animated `LoadProgressBar` and rotating pro driving tips (`TipLabel`).
3. **`03_HomeScreen` (`res://scenes/ui/03_home_screen.tscn`)**
   - **Interactive 3D Showroom:** Rotating turntable displaying the currently equipped car under dynamic studio rim-lighting with Screen-Space Contact Shadows.
   - **Controls:** Prominent `PlayButton`, `GarageButton` ("45 Cars"), `ModesButton`, `DailyRewardsButton`, `ShopButton` (Coins/IAP), `SettingsButton`, `PrivacyButton`, plus safe-area padded `CoinsLabel` / `GemsLabel` HUD.
4. **`04_GarageShopScreen` (`res://scenes/ui/04_garage_shop_screen.tscn`)**
   - Loads all 45 vehicles from `res://data/cars_catalog.json` organized across 5 Tier tabs (Street, Sport/JDM, Muscle & Rally, Exotic Supercars, Collector Hypercars).
   - 3D orbit touch camera, 5 stat bars (`Top Speed`, `Acceleration`, `Handling`, `Nitro`, `Suspension/Stability`), 5-level stat upgrades, Visual Customization (`Paint` Metallic/Matte/Carbon/Pearlescent, `Rims`, `Spoilers`, `Neon Underglow`, `Brake Calipers`), `BuyOrEquipButton`, and **"Free 1-Race Test Drive (Watch Ad)"** (`TestDriveAdButton`) on locked IAP/Hypercars.
5. **`05_SettingsModal` (`res://scenes/ui/05_settings_modal.tscn`)**
   - `MusicSlider`, `SfxSlider`, `GraphicsOption` (Low/Med/High), `SteeringModeOption` (Tilt / Left-Right Buttons / Smooth Touch Drag), `SensitivitySlider`, `VibrationCheck`, `CloseSettingsButton`.
6. **`06_GameplayHUD` (`res://scenes/ui/06_gameplay_hud.tscn`)**
   - Pre-race camera swoop + `3 - 2 - 1 - GO!` announcer countdown.
   - Safe-area padded HUD: Speedometer/RPM arc, `NitroButton`, `BrakeDriftButton`, selectable steering controls, Near-Miss & Aerial Stunt combo popups (`Auto Font Sizing`), and `PauseButton`.
   - **4 Game Modes & 5 Environments:**
     - Modes: Career Missions, Endless Traffic Highway, Time Attack, Boss/Rival Sprint.
     - Maps: Sunset Coastal Highway, Neon Cyber City Night, Red Canyon Desert, Alpine Tunnel Expressway, Sky-Bridge Stunt Highway.
7. **`07_PauseOverlay` (`res://scenes/ui/07_pause_overlay.tscn`)**
   - `ResumeButton`, `RestartButton`, `PauseSettingsButton`, `HomeButton`, plus proper Android `NOTIFICATION_WM_GO_BACK_REQUEST` handling.
8. **`08_ResultScreen` (`res://scenes/ui/08_result_screen.tscn`)**
   - Animated reward breakdown: Base Distance + High-Speed Bonus + Near-Miss Combo + Aerial Stunts = Total Coins.
   - Optional player-initiated **"2x Coins (Watch Rewarded Ad)"** button, plus `NextLevelButton`, `RetryButton`, `GarageUpgradeButton`, `ResultHomeButton`.

---

## B. Advanced Car Physics & Real-Time "Shocker" (Suspension) Rig (`CarRigController.gd`)
- **Arcade Highway Physics (`res://scripts/racing/arcade_car.gd`):**
  - Snappy lane switching, responsive drift slip angle, nitro speed surge, traffic near-miss detection (`Area3D`), and forgiving aerial ramp-jump stabilization.
- **Real-Time 4-Wheel Shocker / Suspension Rig (`res://scripts/racing/car_rig_controller.gd`):**
  - Binds directly to the standardized `.glb` child nodes exported by `blender_scripts/car_factory.py`: `ChassisBody`, `Wheel_FL`, `Wheel_FR`, `Wheel_RL`, `Wheel_RR`, `Exhaust_L`, `Exhaust_R`, `Spoiler`, `UnderglowAnchor`.
  - Independent 4-wheel spring-damper raycast suspension (`cast_motion_into` zero-allocation queries + `RigidBody3D.get_velocity_at_position()` telemetry).
  - Visible dynamic chassis animations:
    1. **Landing shocker compression & damped rebound bounce** after aerial ramp jumps (triggers `sfx_shocker_land.wav` + micro camera thump).
    2. **Acceleration rear squat** on launch and Nitro activation.
    3. **Hard-braking nose dive** when pressing Brake/Drift.
    4. **High-speed cornering/drift body roll** proportional to lateral G-force.
    5. **Front-wheel steering yaw** (`Wheel_FL`/`Wheel_FR`) and **speed-linked 4-wheel spin**.
  - Dynamic chase `Camera3D` with spring lag, Nitro FOV expansion (`72 -> 86 deg`), ramp-jump elevation framing, and micro screen-shake.

---

## C. 45-Car Roster & Balanced Coin + IAP Economy (`MonetizationManager.gd`)
- **45 Unique Vehicles across 5 Tiers (`config/cars_catalog.json`):**
  - Tier 1 Street (9 Cars), Tier 2 Sport/JDM (10 Cars), Tier 3 Muscle & Rally (9 Cars), Tier 4 Exotic Supercars (10 Cars), Tier 5 Collector Hypercars (7 Cars).
- **Fairness & Monetization Rules:**
  - **38 Cars Earnable via Offline Coins & Career Progression**, supported by 5-stage upgrades and visual customization coin sinks.
  - **7 Exclusive Collector Hypercars via IAP / VIP Bundles** (plus Coin Packs, Starter Bundle, Remove Ads).
  - **Zero Pay-to-Win Parity:** Fully upgraded top Tier-4 coin cars (`Apex Legend GT-One`) match Tier-5 IAP hypercars in core performance so free players complete 100% of career levels fairly.
  - **Organic Conversion:** Optional **"Free 1-Race Test Drive (Rewarded Ad)"** on locked IAP hypercars.
  - **STRICTLY ZERO Mid-Race Pop-Up Ads:** Interstitials are strictly capped to gentle post-race intervals (disabled if Remove Ads is owned); Rewarded Ads (2x Coins, Free Revive, Free Test Drive) are 100% player-initiated.
  - **Offline-Safe Modular Bridge (`res://scripts/autoload/monetization_manager.gd`):** Clean interface ready for Google Play Billing / AdMob / Unity Ads with deterministic offline simulation so the game never crashes offline.

---

## D. Godot 4.8 Visual Polish & Original Audio Pipeline
- **Visual Leap:** `Trail3D` dual nitro exhaust ribbons, Screen-Space Contact Shadows (SSCS), Compatibility Renderer `Decal` tire skid marks, ACES Tonemapping + Bloom/Glow + Atmospheric Fog, Dynamic Time-of-Day presets, `ASTC 6x6` texture compression, `Auto Font Sizing`, and `Theme Sound Items`.
- **Zero-Bloat 45-Car Factory:** `blender_scripts/car_factory.py` generates all 45 rigged `.glb` cars (~150-250 KB each) with exact wheel/shocker/exhaust/spoiler nodes.
- **Original Audio (`studio_core/asset_pipeline.py`):**
  - 3 Looping BGM tracks (`Lyria Realtime` + seamless synth fallback): `bgm_garage_synth.wav`, `bgm_highway_electro.wav`, `bgm_night_overdrive.wav`.
  - 5 Announcer TTS lines (Gemini TTS Pool): `"3, 2, 1, GO!"`, `"TURBO BOOST!"`, `"AIR STUNT!"`, `"NEW SUPERCAR UNLOCKED!"`, `"VICTORY!"`.
  - Dynamic Procedural SFX: `sfx_engine_loop.wav` (AudioBus pitch-modulated), `sfx_turbo_whoosh.wav`, `sfx_shocker_land.wav`, `sfx_tire_screech.wav`, `sfx_near_miss.wav`, `sfx_coin.wav`, `sfx_ui_click.wav`.
