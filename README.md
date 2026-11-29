# Autonomous Godot 4.8 Multi-Genre AI Game Studio

A production-grade, zero-cost **Autonomous AI Game Factory** targeting **Godot 4.8** and Android (APK/AAB), designed to run 100% on **GitHub Actions Free Runners (`ubuntu-latest`)** using `Xvfb` virtual display, Mesa software rendering, `ffmpeg`, Blender Headless CLI, local CPU vision filtering (`Mirage` by Cactus Compute), and a rate-limit-aware multi-model Gemini/Gemma API router.

> **Security & Public Repo Policy:** This repository is intentionally designed to run safely as a Public GitHub repository (for unlimited Actions minutes during testing). Zero API keys, tokens, keystores, or encryption keys are hardcoded or logged anywhere; all credentials load exclusively from GitHub Secrets and environment variables.

## Architecture Overview

1. **Dual-Input Entry (`input/prompt.txt` or `input/research.md`)**
   - `prompt` mode: runs Google Search-grounded Auto-Research (`gemini-2.5-flash`) before architecture.
   - `research` mode: skips web search and proceeds straight to Master Architecture (`gemini-4-hydrogen`).
2. **Smart Multi-Model API Router (`studio_core/router.py` + `config/models.json`)**
   - Per-model **RPM / TPM / RPD** tracking, pre-flight token estimation, rolling 60-second TPM sliding window, exponential backoff, round-robin balancing between `gemma-4-31b` and `gemma-4-26b` (hard 5,500 input token cap & 14,500 TPM budget per model), emergency escalation pool (`gemini-3.8-flash` / `3.6-flash` / `3-flash`), and hard blocklist enforcement.
   - Hybrid Async Live WebSocket client (`studio_core/live_client.py`) with strict 55K TPM throttle and transparent REST fallback.
3. **Fresh Code Shield (`studio_core/docs_rag.py`)**
   - Extracts live official XML API docs directly from the downloaded Godot 4.8 binary (`godot --doctool ./docs_xml --no-docbase`), embeds chunks via `gemini-embedding-2` (fallback `gemini-embedding-1`) into a local SQLite/NumPy vector index, injects only top 3–5 relevant class snippets per coding call, and gates every script via `godot --headless --check-only`.
4. **Mandatory Play Store 8-Screen App Shell & Multi-Genre Blueprints (`genre_blueprints/`)**
   - `common_app_shell`: Splash, Loading, Home, Garage/Shop, Settings, Gameplay HUD, Pause Overlay, Result Screen (offline JSON save, safe-area padding, Android back-button handling).
   - Genres: `racing_3d`, `puzzle_2d_3d`, `combat_tps_3d`, `endless_arcade`.
5. **Asset & Audio Pipeline (`studio_core/asset_pipeline.py` + `blender_scripts/normalize_asset.py`)**
   - Pulls permissive (`CC0`/`MIT`/`Apache-2.0`/`BSD`) `.glb` models and PBR textures from a configurable Hugging Face Dataset vault (`HF_DATASET_REPO`) with automatic procedural Blender fallback.
   - Normalizes scale, origin, `-Z` forward axis, stylized PBR materials, and mobile triangle budget in headless Blender.
   - Generates looping BGM (`lyria-realtime`), announcer lines (Gemini TTS pool), and procedural WAV/OGG SFX.
6. **Virtual Screen + E2E Playtest Bots + 3-Layer Vision QA (`studio_core/runner_env.py`, `playtest_bots/`, `studio_core/qa_vision.py`)**
   - Runs Godot 4.8 under `xvfb-run` + Mesa (`LIBGL_ALWAYS_SOFTWARE=1`) with Movie Maker (`--write-movie`) and `ffmpeg` transcoding to `qa_preview.mp4`.
   - `e2e_flow_bot.gd` drives all 8 screens and delegates live gameplay to genre-specific bots (`racing_bot.gd`, `puzzle_bot.gd`, `combat_bot.gd`, `arcade_bot.gd`), saving all 8 PNGs and `telemetry.json`.
   - 3-Layer QA Loop (max 4 rounds): Layer 1 (`Mirage` CPU smoke filter + PIL fallback) -> Layer 2 (`gemini-robotics-er-2-preview` 3D grounding & touch ergonomics) -> Layer 3 (`gemini-3.5-flash-lite` / `3.1-flash-lite` + `gemini-3.8-live` commercial rubric) gated by `gemini-decision-1` until both `gameplay_score >= 8.5` and `ui_ux_score >= 8.5`.
7. **Checkpointing, Pre-Export Cleanup & Android Export (`studio_core/exporter.py`)**
   - Stage checkpoints (`state/checkpoint.json`) support resuming via `resume_from_stage`.
   - Strips `playtest_bots/` and test autoloads before exporting Android APK/AAB (`ASTC 6x6`, offline permissions, optional AES-256 `GODOT_ENCRYPTION_KEY`, optional release keystore signing with debug APK fallback).

## Required & Optional GitHub Secrets

Go to **Settings -> Secrets and variables -> Actions -> New repository secret**:

| Secret Name | Required | Purpose |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | **Required** | Google AI Studio / Gemini API key for all routed models. |
| `HF_TOKEN` | Optional | Hugging Face read token for private/gated asset vaults. |
| `HF_DATASET_REPO` | Optional | Hugging Face dataset slug (e.g. `username/godot-cc0-assets`) for `.glb` / PBR assets. |
| `ANDROID_KEYSTORE_BASE64` | Optional | Base64-encoded `.keystore`/`.jks` for release APK/AAB signing (falls back to debug APK if omitted). |
| `ANDROID_KEYSTORE_PASS` | Optional | Password for the Android release keystore. |
| `ANDROID_KEY_ALIAS` | Optional | Key alias inside the Android release keystore. |
| `GODOT_ENCRYPTION_KEY` | Optional | 64-char hex AES-256 script encryption key for Godot export. |

## Quickstart

1. **Run the Environment Smoke Test first:**
   - Open the **Actions** tab -> select **Smoke Test Environment** (`smoke_test_env.yml`) -> click **Run workflow**.
   - Confirms Xvfb, Mesa OpenGL, Godot 4.8 binary, Movie Maker, `ffmpeg`, Blender Headless, `Mirage` (or PIL fallback), and Gemini API Router connectivity in ~3 minutes.
2. **Trigger Your First Game Build:**
   - Open the **Actions** tab -> select **Autonomous Godot 4.8 Game Studio** (`studio_factory.yml`) -> click **Run workflow**.
   - Choose `input_mode` (`prompt` or `research`), enter a `game_prompt` (or commit `input/research.md`), select `genre` (`auto` or a specific blueprint), set `godot_version` (`4.8-stable` or `4.8-rc1`), and run.
   - Download the exported **APK/AAB**, **Project ZIP**, **`qa_preview.mp4`**, **8 UI Screen PNGs**, and **`polish_report.md`** from the workflow run's Artifacts section.

## License

MIT License. See [LICENSE](LICENSE).
