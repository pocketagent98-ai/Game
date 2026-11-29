# Mandatory Play Store 8-Screen App Shell (`common_app_shell`)

Every game produced by the Autonomous Godot 4.8 AI Game Studio MUST implement this exact 8-screen flow with consistent node names so the E2E Playtest Bot (`playtest_bots/e2e_flow_bot.gd`) can verify every transition and capture all 8 screenshots.

## Global Autoloads (Singletons)
1. `SaveManager` (`res://scripts/autoload/save_manager.gd`):
   - Offline-first JSON persistence at `user://save_data.json` with atomic write (`FileAccess.WRITE` + backup).
   - Stores: `coins`, `unlocked_items`, `selected_item`, `upgrade_levels`, `unlocked_level`, `best_scores`, `settings` (`music_vol`, `sfx_vol`, `graphics_quality`, `sensitivity`, `vibration`).
2. `SceneFlow` (`res://scripts/autoload/scene_flow.gd`):
   - Manages transitions across the 8 screens, exposes `current_screen_id: String`, emits `screen_changed(screen_id: String)`.
   - Handles Android back navigation (`NOTIFICATION_WM_GO_BACK_REQUEST`):
     - On `06_GameplayHUD`: opens `07_PauseOverlay`.
     - On `07_PauseOverlay`, `05_SettingsModal`, `04_GarageShopScreen`: returns to previous screen.
     - On `03_HomeScreen`: shows clean exit confirmation or quits safely.
3. `AudioManager` (`res://scripts/autoload/audio_manager.gd`):
   - Manages looping BGM (`AudioStreamPlayer`), pooled SFX players, announcer voice lines, and Godot 4.8 Theme Sound Items.

## Required 8 Screens & Canonical Node Names
1. **`01_SplashScreen`** (`res://scenes/ui/01_splash_screen.tscn`)
   - Animated studio emblem + game title (`Auto Font Sizing` enabled on `Label`), clean daylight/genre-matched palette (no flat generic purple AI gradients).
   - Auto-transitions to `02_LoadingScreen` after `1.5` seconds.
2. **`02_LoadingScreen`** (`res://scenes/ui/02_loading_screen.tscn`)
   - Uses `ResourceLoader.load_threaded_request()` to load `03_HomeScreen` asynchronously.
   - Displays `ProgressBar` (`LoadProgressBar`) and rotating gameplay tips (`TipLabel`).
3. **`03_HomeScreen`** (`res://scenes/ui/03_home_screen.tscn`)
   - Live 3D/animated showcase backdrop (turntable vehicle/character or animated board).
   - Required buttons (exact node names for E2E bot): `PlayButton`, `GarageButton`, `SettingsButton`, `LevelsButton`, `PrivacyButton`.
   - Top bar: `CoinsLabel`, `StatsLabel`, respecting `DisplayServer.get_display_safe_area()` notch padding.
4. **`04_GarageShopScreen`** (`res://scenes/ui/04_garage_shop_screen.tscn`)
   - Browse, unlock, equip, and upgrade vehicles, weapons, or skins strictly using offline coins (zero IAP/pay-to-win).
   - Required controls: `ItemListContainer`, `BuyOrEquipButton`, `UpgradeButton`, `BackButton`.
5. **`05_SettingsModal`** (`res://scenes/ui/05_settings_modal.tscn`)
   - Overlay modal with `MusicSlider`, `SfxSlider`, `GraphicsOption` (Low/Med/High), `SensitivitySlider`, `VibrationCheck`, `CloseSettingsButton`.
   - Applies audio bus dB and viewport scaling/shadow quality immediately and saves to `SaveManager`.
6. **`06_GameplayHUD`** (`res://scenes/ui/06_gameplay_hud.tscn`)
   - Safe-area padded HUD overlay over active gameplay scene.
   - Required controls: `PauseButton`, `ScoreLabel`, `TimerLabel` (or `HealthBar`), genre-appropriate mobile touch controls (thumb reach in bottom-left / bottom-right corners).
7. **`07_PauseOverlay`** (`res://scenes/ui/07_pause_overlay.tscn`)
   - `process_mode = PROCESS_MODE_WHEN_PAUSED`, sets `get_tree().paused = true` when visible.
   - Required buttons: `ResumeButton`, `RestartButton`, `PauseSettingsButton`, `HomeButton`.
8. **`08_ResultScreen`** (`res://scenes/ui/08_result_screen.tscn`)
   - Displays Victory/Game Over banner, 1–3 Star/Rank badge, animated coin reward count-up (`RewardCoinsLabel`).
   - Required buttons: `NextLevelButton`, `RetryButton`, `ResultHomeButton`.

## Godot 4.8 UI & Visual Standards
- Enable `Auto Font Sizing` on primary headers and HUD numbers so text never clips across 16:9, 20:9, and 4:3 viewports.
- Configure `Theme` with `Theme Sound Items` for button press/focus clicks.
- Use tactile 5-layer button styling (base shadow, rounded bevel, highlight rim, crisp icon/label, press-scale tween).
- All comments in `.gd` scripts MUST use `#` (never bare string literals).
