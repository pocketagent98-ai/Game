"""SK Game Studio v7.0 — Genre-Agnostic Autonomous Multi-Agent Orchestrator (`studio/studio_orchestrator.py`).

100% Zero-Hardcode Studio Engine:
- Phase A (Producer / Game Director): Reads `data/blueprint.json`, `data/reference_video_study.json`,
  and `data/stage2_master_bridge.json` -> emits `production_plan.json` (modular work packages,
  CCGS specialist assignments, max 3 Godot skills/module, acceptance tests).
- Phase B (Specialist Execution via `dsh` + CCGS + Tool Belt): Executes each planned module
  sequentially using real `Donchitos/Claude-Code-Game-Studios` `.md` personas + max 3 Godot-only
  skills + sandboxed `AgentToolBelt` (`write_file`, `patch_file`, `inspect_glb_bounds`,
  `godot_mcp_inspect`, `run_godot_import`, `run_godot_smoke`), enforcing 0 Godot errors before handover.
- Phase C (Visual QA & Self-Healing Loop): Captures 4 real 1280x720 PNGs under Xvfb, sends ALL 4
  images to Gemini Multimodal Vision Critic (ZERO fake fallback score) -> emits `bug_tickets.json`
  -> routes each ticket back to its responsible CCGS specialist -> patches & re-verifies
  (up to 5 rounds until score >= 8.5/10 and 0 critical visual bugs).
- Writes mandatory proof logs: `production_plan.json`, `agent_transcript.json`, `bug_tickets_history.json`.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib import request as urlrequest

from studio.agent_tools import REQUIRED_AUDIT_SCREENSHOTS, AgentToolBelt
from studio.ccgs_loader import CCGSLoader
from studio.dsh_runner import DSHRunnerV7
from studio.router import GEMINI_API_BASE, StudioRouterV6, safe_extract_json
from studio.skills_router import SkillsRouterV6

logger = logging.getLogger("studio.orchestrator")

VISUAL_QA_TARGET_SCORE = 8.5
MAX_VISUAL_HEAL_ROUNDS = 10
MAX_SMOKE_HEAL_ROUNDS = 2

# Non-negotiable runtime contract between any generated Godot 4.8 game and the CI test harness
RUNTIME_INTERFACE_CONTRACT = """
MANDATORY GODOT 4.8 MOBILE STUDIO INTERFACE CONTRACT (apply to ANY game genre):
1. Engine & Mobile 60 FPS Lock:
   - `project.godot`: MUST use exact Godot 4.8 INI format (NO spaces around `=`, NO `[project]` section, NO `[rendering/renderer]` or `[window/size]` sections!):
     * Top-level line BEFORE any `[section]`: `config_version=5`
     * `[application]` -> `config/name="..."` and `run/main_scene="res://..."` (NOT `main_scene=`)
     * `[display]` -> `window/size/viewport_width=1280`, `window/size/viewport_height=720`, `window/stretch/mode="canvas_items"`, `window/stretch/aspect="expand"`
     * `[rendering]` -> `renderer/rendering_method="gl_compatibility"` and `renderer/rendering_method.mobile="gl_compatibility"`
     * `[autoload]` -> each autoload declared ONCE with leading `*`, e.g. `SaveManager="*res://scripts/autoloads/save_manager.gd"` (no duplicate keys!).
   - `export_presets.cfg`: MUST use Godot 4.8 `[preset.0]` (`name="Android"`, `platform="Android"`) and `[preset.0.options]` (`architectures/arm64-v8a=true`, `architectures/armeabi-v7a=false`). NEVER use `[export_presets]` or `[export_preset/Android]`!
   - ZERO `BoxMesh` anywhere in `.gd` OR `.tscn` files — load real `.glb` 3D assets from `res://assets/models/`!
   - ZERO runtime `queue_free()` in active gameplay loops (use visibility toggle / object pooling).
   - Disable heavy post-FX (`ssao_enabled = false`, `ssr_enabled = false`, `sdfgi_enabled = false`).
   - Use `MultiMeshInstance3D` for repeated environment props; keep estimated draw calls < 100.
   - Include 5 Autoloads in `scripts/autoloads/`: `save_manager.gd`, `locale_manager.gd`, `audio_manager.gd`, `economy_manager.gd`, `graphics_manager.gd`. NEVER declare `class_name <AutoloadName>` inside an autoload script (Godot 4.8 rejects it as hiding the autoload singleton!).
   - Support English (`en`) and Hindi (`hi`) via `OS.get_environment("SK_LOCALE")`.
   - SINGLE AUTHORITATIVE MAIN SCENE: Put `run/main_scene="res://scenes/main.tscn"` in `project.godot`. NEVER create a separate stub `scenes/main_menu.tscn`!
   - `.tscn` format lock: NEVER declare Node types (`Node3D`, `Camera3D`, `DirectionalLight3D`, `WorldEnvironment`, `CanvasLayer`, `Control`, `AudioStreamPlayer3D`) as `sub_resource` entries — they MUST be `node` entries! NEVER pass a `res://` path string into `ExtResource(...)` (always reference the declared external resource ID), and NEVER reference an undeclared `ExtResource` or `SubResource` ID! Put `instance=ExtResource("<id>")` on the `node` HEADER line (WITHOUT `type=...`, NEVER as a body property line `instance = ExtResource(...)` which creates an empty invisible node!). Use `type="Sky"` wrapping `ProceduralSkyMaterial` via `sky_material =`, and set BOTH `background_mode = 2` AND `sky = SubResource("<sky_id>")` on `Environment` (NEVER assign `ProceduralSkyMaterial` or `sky_material` directly to `Environment`, and NEVER use Godot 3 `ProceduralSky` or `background_sky`). Put `groups=["..."]` on the node header line (never as a body property). Attach `main_controller.gd` ONCE strictly via `script = ExtResource("<id>")` (NEVER `main_controller = ExtResource(...)`) and wire `screen_builder` explicitly!
   - GDScript 2.0 (Godot 4.8) syntax locks:
     * `class_name` MUST ONLY appear unindented at the very top of a `.gd` file (NEVER inside a class body, after var/const/func, or in an inner class, and NEVER equal to an autoload singleton name).
     * NEVER use Python booleans/null (`True`, `False`, `None`) — use lowercase `true`, `false`, `null`.
     * NEVER define a method named `tr()` (overrides native `Object.tr()` and fails to parse); use `translate_key()` or `t()`.
     * NEVER call `RenderingServer.viewport_set_shadow_atlas_size()` or non-existent `RenderingServer.environment_use_sky_fog`; configure shadow atlas via `get_viewport().positional_shadow_atlas_size` and sky/fog directly on `WorldEnvironment.environment`.
     * `Viewport`/`Window` has NO `get_environment()` or `.environment` property — look up the `WorldEnvironment` node (`get_tree().current_scene.find_child("WorldEnvironment", true, false)`) and update `.environment` on it.
     * `Label`/`Button` has NO `.font` property and `FontFile` has NO `.size` property — use `add_theme_font_override("font", ...)` and `add_theme_font_size_override("font_size", px)`.
     * Use `get_viewport().get_texture().get_image()` (NEVER Godot 3 `.get_data()`).
     * `AudioStreamPlayer` has NO `.loop` property — set loop on the stream (`stream.loop = true` for `AudioStreamOggVorbis` / `loop_mode` for `AudioStreamWAV`).
     * `.glb`/`.gltf` AS `PackedScene` (NEVER `type="Mesh"`!): Imported `.glb`/`.gltf` files are `PackedScene` resources, NEVER `Mesh`/`ArrayMesh`! Attach them via `type="PackedScene"` + `instance=ExtResource(...)` on a `Node3D`, OR `load("res://...glb").instantiate()` + `add_child()` in GDScript (NEVER `MeshInstance3D.mesh = glb`, which renders invisible!). Always instance at least ONE real hero `.glb` + PBR ground/environment right inside `scenes/main.tscn` (or `main_controller.gd _ready()`).
     * Godot 4.8 `Camera3D` looks along **`-Z`**! NEVER place `Camera3D` at negative Z (e.g. `z = -6.0`) with identity `Basis()` — it faces AWAY from the hero at `(0,0,0)`! Always place it at positive `+Z` (e.g. `Vector3(0, 2.2, 6.5)`) AND call `camera_3d.look_at(hero_pos, Vector3.UP)` after adding to the tree (and update camera framing distinctly for Home, Upgrade, Gameplay, and Result states!).
     * `MainController` MUST define `func set_screen_state(state_name: String) -> void:` accepting `"home"`, `"upgrade"`, `"gameplay"`, `"victory"` (case-insensitive) so `AuditRunner` switches BOTH 3D camera framing and UI overlay cleanly!
     * `Node.find_child("MainController", true, false)` does NOT return the root node itself! In `AuditRunner`, check `if scene.name == "MainController" or scene.has_method("set_screen_state"): return scene` FIRST before calling `find_child()` or checking BOTH `"MainController"` and `"main_controller"` groups.
     * `Control` Anchor/Offset Lock: On `FULL_RECT` (`anchors_preset = 15`), ALL 4 offsets MUST stay `0.0` (NEVER put negative offsets on `FULL_RECT`!). Only when calling `set_anchors_preset(Control.PRESET_BOTTOM_WIDE)` set a negative `offset_top` AND `offset_bottom`, and only on `PRESET_RIGHT_WIDE`/`PRESET_TOP_RIGHT` set a negative `offset_left` (or use `set_anchors_and_offsets_preset()`).
     * 3D Visual Craft & PBR Material Lock (ALL genres): NEVER overwrite every mesh inside an imported `.glb` with one flat solid monochrome color — preserve embedded PBR textures (glass, tires, lights, chrome, details). NEVER spawn extra floating wheel/part `.glb` meshes at guessed offsets when the hero `.glb` is already complete! Use `inspect_glb_bounds` or keep the clean complete hero silhouette. Ground/world planes MUST use rich tiled PBR textures from `res://assets/textures/` (`uv1_scale` tiled, KEEP `albedo_color = Color.WHITE` whenever `albedo_texture` is assigned so you NEVER double-darken roads/ground into pitch black! Keep rendered `mean_luma` balanced at `50–155` — NEVER dark void `< 28` and NEVER blown-out white `> 185`!), resting cleanly at `y = 0.0` directly under the hero (NEVER leave `scripts/world/*` unattached or float the hero over an empty sky void!). Place scenery props (`MultiMeshInstance3D`, arches, trees, barriers, lamps) IN FRONT of the camera (`z < 0`) and flanking the path/arena (NEVER behind the camera!). Use vibrant dusk/golden-hour/daylight lighting (`sky_top_color` luminance >= 0.25, warm bright `sky_horizon_color`, `ambient_light_energy = 0.85–1.15`, `DirectionalLight3D.light_energy = 1.3–1.8`, `tonemap_mode = Environment.TONE_MAPPER_ACES` or `FILMIC`). Frame heroes with a low dynamic 3/4 or chase camera angle showing both the hero AND rich horizon/track/props (NEVER a steep top-down view of a blank floor!).
     * UI & Camera Composition Lock (ALL 4 states): `scenes/main.tscn` (or `main_controller.gd` `_ready()`) MUST create active `WorldEnvironment` (with `ProceduralSkyMaterial`), `DirectionalLight3D`, and active `Camera3D` (`current = true`). MUTUALLY EXCLUSIVE SCREENS: On every state transition, hide ALL non-active screen panels so UI labels from Home/Garage/HUD/Result NEVER stack or overlap! `build_all_screens()` MUST be idempotent (`if _built: return; _built = true`) and called ONCE (never double-built in both `screen_builder._ready()` and `main_controller._ready()`!). NEVER set dark `.modulate` on a parent `Control`/`Panel` container (in Godot 4 `modulate` multiplies ALL child text to invisible black!) — keep `modulate = Color.WHITE` and style backgrounds via `Panel`/`PanelContainer` + `StyleBoxFlat.bg_color`! NEVER assign `.anchors_preset = ...` at runtime in `.gd` — AND ALWAYS call `parent.add_child(node)` FIRST **before** calling `node.set_anchors_and_offsets_preset(...)` (calling presets on an unparented Control in Godot 4 collapses it to `(0,0)` top-left!). Prefer `MarginContainer`, `CenterContainer`, `VBoxContainer`, `HBoxContainer`! NEVER use `%UniqueNode` (`get_node_or_null("%Ground")`) unless `unique_name_in_owner = true` exists in `.tscn`! Wire REAL `res://assets/textures/` PBR maps (`albedo`/`normal`/`roughness`), HDRIs, decals, UI icons, and VFX sheets — never leave `@export` textures `null`! HIGH CONTRAST & READABLE TEXT: ALWAYS use bright light text (`Color(0.96, 0.97, 1.0)`) with subtle dark shadow/outline inside dark translucent `StyleBoxFlat` panels (`Color(0.05, 0.08, 0.14, 0.82)` with rounded corners & accent border) — NEVER dark text on dark panels! `LocaleManager.t(key)` MUST return real human-readable English/Hindi words matching EVERY exact key used by UI scripts (NEVER raw keys like `"UI_PLAY"` or `"UI_GARAGE"`!). (a) Home Showcase frames the real 3D hero clearly in the center with a legible dark-glass title banner at TOP and styled buttons anchored at BOTTOM (NEVER overlapping the title or covering the 3D hero!); (b) Upgrade/Shop uses a strict non-overlapping split layout (left 60% open 3D hero viewport, right 40% high-contrast styled panel with stat bars, price/currency, upgrade buttons — zero white-on-white unreadable text!); (c) Live Gameplay keeps the center viewport unobstructed with compact dark-glass corner HUD (speed/score top-left, nitro/controls bottom-right!) and real lit textured ground/environment + props + hero; (d) Victory/Result uses a full-screen dark translucent dimmer behind a centered (`CenterContainer`) high-contrast styled card + colorful alpha-billboard celebratory particles + unclipped hero framing.
     * NEVER call `set_input_as_handled()` directly on `self`/Node (use `get_viewport().set_input_as_handled()`).
     * NEVER call a Signal like a function (e.g. `ready()`); use `await ready` or connect signals properly.
     * In `SK_SCREENSHOT_AUDIT=1`: Register `AuditRunner="*res://scripts/autoloads/audit_runner.gd"` strictly under `[autoload]` in `project.godot` (NEVER under `[export_presets]`!). `AuditRunner` MUST read `OS.get_environment("SK_SCREENSHOT_DIR")` (NEVER hardcode `user://screenshots`!), locate `MainController` lazily/safely (checking `current_scene` itself FIRST, then `find_child("MainController", true, false)`, then case-insensitive group lookup — NEVER calling `get_tree().quit(1)` in `_ready()` before `current_scene` finishes loading!). All 4 PNGs MUST be VISUALLY DISTINCT (different 3D camera/scene + different UI overlay for Home, Upgrade/Shop, Live Gameplay, and Victory/Result), awaiting >= 12 `process_frame` ticks after each state transition before calling `save_png()`. State 3 (`03_race_gameplay.png`) MUST show unobstructed active mid-action gameplay with NO result/defeat/pause popup; State 4 (`04_finish_celebration.png`) MUST explicitly showcase the VICTORY celebration state (1st place / level cleared, positive earned rewards, celebration particles) — NEVER a Defeat screen.
     * Any `CPUParticles3D` draw-pass mesh MUST use a colored/textured `StandardMaterial3D` with `transparency = BaseMaterial3D.TRANSPARENCY_ALPHA` and `billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES` (never opaque untextured white quads blocking the camera).
     * Ensure `MultiMeshInstance3D` is actively instantiated in the environment generator for repeated scenery props.
2. Automated CI Verification Hooks (MUST work cleanly under Xvfb software OpenGL):
   - When `OS.get_environment("SK_SMOKE_TEST") == "1"`: boot cleanly, run brief autoplay, compute REAL non-zero `cold_start_ms` (`Time.get_ticks_msec()`) and REAL non-zero `estimated_draw_calls` (`clampi(int(RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_DRAW_CALLS_IN_FRAME)), 1, 99)` — NEVER hardcoded `0`!), and print ONE single-line JSON (`JSON.stringify(telemetry)` with NO `"\t"` indent arg!):
     `SK_TELEMETRY_JSON:{"cold_start_ms":..., "locale":"en|hi", "avg_fps":..., "track":{"estimated_draw_calls":...}, "audio":{"bgm_loaded":...,"sfx_loaded":...,"voice_loaded":...}, "boxmesh_hero_count":0, ...}`
   - When `OS.get_environment("SK_SCREENSHOT_AUDIT") == "1"`: deterministically visit all 4 core states
     (1: Home/Main Showcase -> `01_home_showroom.png`, 2: Upgrade/Customization/Shop -> `02_garage_upgrade.png`,
      3: Active Live Gameplay -> `03_race_gameplay.png`, 4: Victory/Celebration Result -> `04_finish_celebration.png`),
     wait >= 12 rendered frames per state, save each 1280x720 PNG into `OS.get_environment("SK_SCREENSHOT_DIR")`,
     print single-line `SK_TELEMETRY_JSON:{...}`, and call `get_tree().quit(0)`.
   - When `OS.get_environment("SK_WALKTHROUGH") == "1"`: run continuous autonomous live demo cycling through
     Home -> Shop/Upgrade -> Active Gameplay with audible BGM/SFX -> Victory Celebration -> Next Level for 140+ seconds.
"""


def _summarize_json_file(path: Path, max_chars: int = 4500) -> str:
    if not path.is_file():
        return "{}"
    txt = path.read_text(encoding="utf-8", errors="replace")
    if len(txt) <= max_chars:
        return txt
    return txt[:max_chars] + "\n... [truncated; use read_file on res://data/" + path.name + " for full details]"


def _summarize_assets_tree(proj_dir: Path, max_per_group: int = 0) -> str:
    """Compact UNTRUNCATED directory-grouped manifest of all .glb/.gltf models, assets/textures/** maps, and audio counts."""
    assets_root = proj_dir / "assets"
    if not assets_root.is_dir():
        return "(assets/ directory empty)"
    groups: dict[str, list[str]] = {}
    audio_groups: dict[str, int] = {}
    for fp in sorted(assets_root.rglob("*")):
        if not fp.is_file() or fp.suffix.lower() == ".import":
            continue
        rel_assets = fp.relative_to(assets_root)
        parts = rel_assets.parts
        top = parts[0] if parts else ""
        ext = fp.suffix.lower()
        if top == "audio":
            grp = "/".join(parts[:2]) if len(parts) >= 2 else "audio"
            audio_groups[grp] = audio_groups.get(grp, 0) + 1
            continue
        # Skip extracted embedded textures living inside assets/models/** (keep only .glb/.gltf there!)
        if top == "models" and ext not in (".glb", ".gltf"):
            continue
        dir_key = rel_assets.parent.as_posix()
        groups.setdefault(dir_key, []).append(fp.name)
    lines: list[str] = []
    for grp in sorted(groups):
        items = groups[grp]
        if max_per_group and max_per_group > 0 and len(items) > max_per_group:
            shown = items[:max_per_group]
            extra = f" ... (+{len(items) - max_per_group} more)"
        else:
            shown = items
            extra = ""
        lines.append(f"- res://assets/{grp}/ ({len(items)}): " + ", ".join(shown) + extra)
    for agrp in sorted(audio_groups):
        lines.append(f"- res://assets/{agrp}/ ({audio_groups[agrp]} audio files)")
    return "\n".join(lines) if lines else "(no asset files found)"


class StudioOrchestratorV7:
    """Autonomous 3-Phase Multi-Agent Game Studio Orchestrator (v7.0)."""

    def __init__(
        self,
        *,
        router: StudioRouterV6 | None = None,
        ccgs: CCGSLoader | None = None,
        skills_router: SkillsRouterV6 | None = None,
        dsh_runner: DSHRunnerV7 | None = None,
    ) -> None:
        self.router = router or StudioRouterV6()
        self.ccgs = ccgs or CCGSLoader()
        self.skills_router = skills_router or SkillsRouterV6(router=self.router)
        self.dsh = dsh_runner or DSHRunnerV7(router=self.router)

    def _compose_specialist_system_prompt(
        self,
        specialist_key: str,
        task_desc: str,
        genre: str,
        explicit_ccgs_files: list[str] | None = None,
    ) -> dict[str, Any]:
        """Combine real CCGS `.md` persona + max 3 Godot-only skills from SkillsRouterV6."""
        ccgs_pack = self.ccgs.build_specialist_prompt(
            specialist_key,
            explicit_files=explicit_ccgs_files,
            include_godot_ref=True,
            max_chars_per_file=2000,
        )
        skill_ctx = self.skills_router.build_agent_context(
            role_id=ccgs_pack["skill_role_id"],
            task_description=task_desc,
            genre=genre,
            max_skills=3,
            max_skill_chars=1800,
            use_llm=False,
        )
        combined = (
            ccgs_pack["system_prompt"]
            + "\n\n"
            + skill_ctx["system_prompt"]
            + "\n\n"
            + RUNTIME_INTERFACE_CONTRACT
        )
        return {
            "specialist_key": specialist_key,
            "ccgs_files": ccgs_pack["loaded_ccgs_files"],
            "selected_skills": skill_ctx["selected_skills"],
            "system_prompt": combined,
        }

    # ── Phase A: Autonomous Producer / Game Director Planning ────────────────

    def _run_phase_a_planning(
        self,
        tool_belt: AgentToolBelt,
        stage_dir: Path,
        blueprint: dict[str, Any],
    ) -> dict[str, Any]:
        """Producer + Creative Director reads Stage 1/2 data and emits genre-agnostic `production_plan.json`."""
        genre = str(blueprint.get("genre", "action_3d"))
        title = str(blueprint.get("title", blueprint.get("game_id", "Untitled Game")))

        data_dir = tool_belt.proj_dir / "data"
        bp_summary = _summarize_json_file(data_dir / "blueprint.json", 3200)
        vs_summary = _summarize_json_file(data_dir / "reference_video_study.json", 2600)
        bridge_summary = _summarize_json_file(data_dir / "stage2_master_bridge.json", 4200)
        assets_listing = tool_belt.list_files("assets", max_entries=180)
        assets_tree = _summarize_assets_tree(tool_belt.proj_dir, max_per_group=0)

        spec = self._compose_specialist_system_prompt(
            "producer",
            f"Create a modular Godot 4.8 production plan for {title} ({genre}) using all verified Stage 2 assets.",
            genre,
        )

        prompt = (
            f"You are the Studio Producer & Creative Director planning a 100% autonomous Godot 4.8 build.\n"
            f"Game Title: {title}\nGenre: {genre}\n\n"
            f"=== blueprint.json ===\n{bp_summary}\n\n"
            f"=== reference_video_study.json ===\n{vs_summary}\n\n"
            f"=== stage2_master_bridge.json ===\n{bridge_summary}\n\n"
            f"=== Verified Assets ({assets_listing.get('count', 0)} total, grouped) ===\n{assets_tree}\n\n"
            "Design a clean, modular 4-module production plan so our specialist agents build the entire game cleanly:\n"
            "1. Module 1 (`system_architect`): `project.godot` (MUST set `window/size/viewport_width=1280`, `window/size/viewport_height=720`, `window/stretch/mode=\"canvas_items\"`, `window/stretch/aspect=\"expand\"`, `renderer/rendering_method=\"gl_compatibility\"`, `renderer/rendering_method.mobile=\"gl_compatibility\"`), `export_presets.cfg`, all 5 autoloads "
            "(`save_manager.gd`, `locale_manager.gd`, `audio_manager.gd`, `economy_manager.gd`, `graphics_manager.gd`) PLUS a dedicated `AuditRunner` autoload (`scripts/autoloads/audit_runner.gd`) that automatically reads `SK_SCREENSHOT_AUDIT=1` & `SK_SCREENSHOT_DIR` on startup, switches cleanly through all 4 game states (Home, Upgrade/Shop, Active Gameplay, Result/Finish), saves exact 1280x720 PNGs (`01_home_showroom.png`, `02_garage_upgrade.png`, `03_race_gameplay.png`, `04_finish_celebration.png`), prints `SK_TELEMETRY_JSON:{...}`, and calls `get_tree().quit(0)`!\n"
            "2. Module 2 (`tech_vfx_artist`): 3D asset loader/assembler using real `.glb` bounds via `inspect_glb_bounds`, "
            "environment/world generator with PBR textures + HDRI + `MultiMeshInstance3D` + celebration VFX.\n"
            "3. Module 3 (`gameplay_engineer`): Core gameplay controller, physics/controls, AI/opponents, object pooling, "
            "progression, and automated `SK_SMOKE_TEST` / `SK_SCREENSHOT_AUDIT` / `SK_WALKTHROUGH` drivers.\n"
            "4. Module 4 (`ui_ux_audio`): Keep target file count lean (4–6 cohesive files, e.g., `scenes/main.tscn`, `scripts/main_controller.gd`, `scripts/ui/screen_builder.gd`, `CREDITS.md`) so the specialist builds polished UI screens (Home, Upgrade/Shop, Settings with CREDITS.md, HUD, Pause, Victory/Result) cleanly in 2–3 batches without truncating JSON.\n\n"
            "Return STRICT JSON ONLY:\n"
            "{\n"
            '  "game_title": "...",\n'
            '  "genre": "...",\n'
            '  "architecture_summary": "...",\n'
            '  "modules": [\n'
            '    {\n'
            '      "id": "mod_1_core",\n'
            '      "name": "...",\n'
            '      "specialist_key": "system_architect|tech_vfx_artist|gameplay_engineer|ui_ux_audio",\n'
            '      "ccgs_files": ["technical-director.md", "godot-specialist.md"],\n'
            '      "target_files": ["project.godot", "..."],\n'
            '      "requirements": ["..."],\n'
            '      "acceptance_tests": ["..."]\n'
            '    }\n'
            '  ]\n'
            "}"
        )

        plan_raw, model_used = self.router.generate_decision(
            prompt,
            system_instruction=spec["system_prompt"][:5000],
            max_tokens=3072,
            expect_json=True,
        )
        if not isinstance(plan_raw, dict) or not isinstance(plan_raw.get("modules"), list) or not plan_raw["modules"]:
            raise RuntimeError(f"Phase A Producer returned invalid production_plan.json: {str(plan_raw)[:300]}")

        plan_raw["planner_model"] = model_used
        plan_raw["planner_ccgs_files"] = spec["ccgs_files"]
        plan_raw["planner_skills"] = spec["selected_skills"]

        plan_path = stage_dir / "production_plan.json"
        plan_path.write_text(json.dumps(plan_raw, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.info("[Phase A] Saved production_plan.json (%d modules, model=%s)", len(plan_raw["modules"]), model_used)
        return plan_raw

    # ── Phase B: Specialist Execution + Godot Import/Smoke Gate ──────────────

    def _run_phase_b_execution(
        self,
        tool_belt: AgentToolBelt,
        plan: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute every planned module via CCGS Specialist + Tool Belt, then verify Godot import & smoke."""
        genre = str(plan.get("genre", "action_3d"))
        title = str(plan.get("game_title", "Untitled Game"))
        module_results: list[dict[str, Any]] = []
        data_dir = tool_belt.proj_dir / "data"
        bridge_compact = _summarize_json_file(data_dir / "stage2_master_bridge.json", 3200)
        bp_compact = _summarize_json_file(data_dir / "blueprint.json", 1800)
        assets_tree = _summarize_assets_tree(tool_belt.proj_dir, max_per_group=0)

        for mod in plan.get("modules", []):
            mod_id = str(mod.get("id", "module"))
            mod_name = str(mod.get("name", mod_id))
            spec_key = str(mod.get("specialist_key", "gameplay_engineer"))
            ccgs_files = mod.get("ccgs_files") if isinstance(mod.get("ccgs_files"), list) else None
            targets = mod.get("target_files") or []
            reqs = mod.get("requirements") or []
            tests = mod.get("acceptance_tests") or []

            spec = self._compose_specialist_system_prompt(
                spec_key,
                f"{mod_name}: " + " ".join(str(r) for r in reqs[:4]),
                genre,
                explicit_ccgs_files=ccgs_files,
            )

            existing = tool_belt.list_files(".", max_entries=160)
            existing_code = [f for f in existing.get("files", []) if not f.startswith("assets/")]
            is_last_mod = (mod == plan.get("modules", [])[-1])
            integration_note = (
                "\n5. CRITICAL FINAL INTEGRATION CHECK: Read `project.godot` and the configured `run/main_scene` — "
                "NEVER leave a placeholder label or empty dark/blue screen! Ensure the main scene instantiates and renders "
                "the live 3D environment (`WorldEnvironment` with `ProceduralSkyMaterial` + `DirectionalLight3D` + active `Camera3D` + real `.glb` models + PBR ground/environment) "
                "and full styled UI HUD for ALL 4 states (`HOME`, `UPGRADE/SHOP`, `GAMEPLAY`, `RESULT/FINISH`), and verify "
                "`AuditRunner` switches between all 4 distinct visual states (waiting >= 12 rendered frames per state) before capturing each 1280x720 PNG."
                if is_last_mod else ""
            )
            task_prompt = (
                f"Execute Module `{mod_id}` ({mod_name}) for `{title}` ({genre}).\n\n"
                f"Target files to create/complete: {json.dumps(targets)}\n"
                f"Requirements:\n- " + "\n- ".join(str(r) for r in reqs) + "\n\n"
                f"Acceptance Tests:\n- " + "\n- ".join(str(t) for t in tests) + "\n\n"
                f"Existing code/data files: {json.dumps(existing_code[:80])}\n\n"
                f"=== Available Verified Assets (res://assets/, grouped) ===\n{assets_tree}\n\n"
                f"=== stage2_master_bridge.json (excerpt) ===\n{bridge_compact}\n\n"
                f"=== blueprint.json (excerpt) ===\n{bp_compact}\n\n"
                "EFFICIENCY & QUALITY INSTRUCTIONS:\n"
                "1. DO NOT call `list_files` on `assets/` AND DO NOT spend Turns 1–3 reading `data/*.json` files — their excerpts and the grouped asset tree are ALREADY provided above! Start writing code on Turn 1 or Turn 2!\n"
                "2. Use `write_file` (1–2 files per turn) or `write_files_batch` with AT MOST 2 files per call so tool-call JSON is NEVER truncated by max_tokens.\n"
                "3. If working with 3D `.glb` models, call `inspect_glb_bounds` on at most 1 representative `.glb` file.\n"
                "4. Write complete, production-grade Godot 4.8 GDScript 2.0 files (ZERO `BoxMesh` in `.gd` or `.tscn`, ZERO `queue_free()` in gameplay loops, strict typed GDScript, lowercase `true`/`false`/`null`, `class_name` only at top, no `func tr(`, no `RenderingServer.viewport_set_shadow_atlas_size()`, NO Node types under `[sub_resource]` in `.tscn`, keep `ScreenBuilder`/UI root INSIDE `CanvasLayer` full-rect, call `add_child(node)` BEFORE `set_anchors_and_offsets_preset()`, NEVER set dark `.modulate` on parent UI panels, guard `build_all_screens()` with `if _built: return`, keep `albedo_color = Color.WHITE` when `albedo_texture` is set, and use vibrant sky + `ambient_light_energy = 0.85–1.15` + `DirectionalLight3D = 1.3–1.8`).\n"
                "5. Do NOT call `run_godot_import` inside modules 1–3 (full import/smoke runs automatically after module 4). Once ALL target files are actually written, reply with DONE."
                + integration_note
            )

            logger.info("[Phase B] Starting %s via %s (skills=%s)", mod_id, spec["ccgs_files"], spec["selected_skills"])
            sess = self.dsh.run_agent_session(
                session_name=f"phase_b_{mod_id}",
                specialist_label=",".join(spec["ccgs_files"]),
                system_prompt=spec["system_prompt"],
                task_prompt=task_prompt,
                tool_belt=tool_belt,
                max_turns=12,
                prefer_nim=(not is_last_mod),
                require_write=True,
            )
            missing_targets = [
                str(t) for t in targets
                if isinstance(t, str) and t.strip()
                and not (tool_belt.proj_dir / t.strip().removeprefix("res://").lstrip("/")).is_file()
            ]
            if not sess.get("files_written") or missing_targets:
                logger.warning(
                    "[Phase B] %s incomplete (written=%d, missing=%s) — running focused completion pass!",
                    mod_id,
                    len(sess.get("files_written") or []),
                    missing_targets[:8],
                )
                todo_list = missing_targets if missing_targets else list(targets)
                retry_prompt = (
                    f"COMPLETION PASS for `{mod_id}` ({mod_name}).\n"
                    f"The following target files are STILL MISSING on disk — write them NOW using `write_file` (1–2 files per turn, do NOT read `data/` again!):\n"
                    f"{json.dumps(todo_list)}\n\n"
                    f"Assets (grouped):\n{assets_tree}\n\n"
                    f"Requirements:\n- " + "\n- ".join(str(r) for r in reqs) + "\n\n"
                    "Start Turn 1 by calling `write_file` on the first missing file. Keep scripts concise, strictly typed Godot 4.8 GDScript 2.0 (include `MultiMeshInstance3D` for repeated environment props in the world/track generator!)."
                )
                retry_sess = self.dsh.run_agent_session(
                    session_name=f"phase_b_{mod_id}_complete",
                    specialist_label=",".join(spec["ccgs_files"]),
                    system_prompt=spec["system_prompt"],
                    task_prompt=retry_prompt,
                    tool_belt=tool_belt,
                    max_turns=10,
                    prefer_nim=(not is_last_mod),
                    require_write=True,
                    skip_models=list(sess.get("models_used") or []) if not sess.get("files_written") else None,
                )
                for fp in retry_sess.get("files_written") or []:
                    if fp not in sess.setdefault("files_written", []):
                        sess["files_written"].append(fp)
            module_results.append({
                "module_id": mod_id,
                "specialist_key": spec_key,
                "ccgs_files": spec["ccgs_files"],
                "selected_skills": spec["selected_skills"],
                "status": sess.get("status"),
                "files_written": sess.get("files_written", []),
                "models_used": sess.get("models_used", []),
                "turns": len(sess.get("turns", [])),
            })

        # Post-build Godot 4.8 Headless Import + Smoke Test + Self-Healing Loop (0 errors)
        import_res = tool_belt.run_godot_import()
        smoke_res = tool_belt.run_godot_smoke(frames=120) if import_res.get("ok") else {
            "ok": False,
            "errors": import_res.get("errors", []),
            "log_tail": import_res.get("log_tail", ""),
        }

        smoke_heal_rounds = 0
        while not smoke_res.get("ok") and smoke_heal_rounds < MAX_SMOKE_HEAL_ROUNDS:
            smoke_heal_rounds += 1
            errs = smoke_res.get("errors") or [smoke_res.get("log_tail", "Godot smoke failed")[-500:]]
            logger.warning("[Phase B Smoke Heal %d/%d] Fixing %d Godot errors...", smoke_heal_rounds, MAX_SMOKE_HEAL_ROUNDS, len(errs))
            heal_spec = self._compose_specialist_system_prompt(
                "gameplay_engineer",
                "Fix Godot 4.8 GDScript parse/runtime errors cleanly with 0 errors and valid telemetry.",
                genre,
            )
            heal_prompt = (
                f"Godot 4.8 headless import/smoke test failed on `{title}`.\n"
                f"Errors:\n" + "\n".join(str(e) for e in errs[:15]) + "\n\n"
                f"Log tail:\n{smoke_res.get('log_tail', '')[-1200:]}\n\n"
                "Use `read_file` on the failing scripts, fix every parse/type/runtime error via `patch_file` or `write_file` "
                "MINIMALLY (NEVER strip rich 3D scenes, models, lighting, or styled UI screens down to bare stub label/button layouts!), "
                "then call `run_godot_import` and `run_godot_smoke` to confirm 0 errors."
            )
            self.dsh.run_agent_session(
                session_name=f"phase_b_smoke_heal_{smoke_heal_rounds}",
                specialist_label=",".join(heal_spec["ccgs_files"]),
                system_prompt=heal_spec["system_prompt"],
                task_prompt=heal_prompt,
                tool_belt=tool_belt,
                max_turns=10,
                prefer_nim=False,
                require_write=True,
            )
            import_res = tool_belt.run_godot_import()
            smoke_res = tool_belt.run_godot_smoke(frames=120) if import_res.get("ok") else {
                "ok": False,
                "errors": import_res.get("errors", []),
                "log_tail": import_res.get("log_tail", ""),
            }

        return {
            "modules": module_results,
            "godot_import_ok": bool(import_res.get("ok")),
            "godot_smoke_ok": bool(smoke_res.get("ok")),
            "smoke_heal_rounds": smoke_heal_rounds,
            "smoke_errors": smoke_res.get("errors", []),
            "telemetry": smoke_res.get("telemetry", {}),
        }

    # ── Phase C: Gemini Multimodal Visual Critic + Self-Healing Loop ─────────

    def _judge_4_screenshots_multimodal(
        self,
        screenshots_dir: Path,
        plan: dict[str, Any],
        round_idx: int,
        project_files: list[str] | None = None,
    ) -> dict[str, Any]:
        """Send all 4 rendered 1280x720 PNGs to Gemini Vision Critic (ZERO fake fallback score)."""
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            return {
                "round": round_idx,
                "overall_score": 0.0,
                "critical_bug_count": 1,
                "judge_model": "none",
                "error": "GEMINI_API_KEY missing — honest FAIL (zero fake fallback)",
                "tickets": [],
            }

        qa_spec = self.ccgs.build_specialist_prompt("qa_critic", include_godot_ref=False, max_chars_per_file=1400)
        parts: list[dict[str, Any]] = []
        attached: list[str] = []

        for fn in REQUIRED_AUDIT_SCREENSHOTS:
            fp = screenshots_dir / fn
            if fp.is_file() and fp.stat().st_size >= 4096:
                parts.append({"text": f"Screenshot `{fn}`:"})
                parts.append({
                    "inline_data": {
                        "mime_type": "image/png",
                        "data": base64.b64encode(fp.read_bytes()).decode("ascii"),
                    }
                })
                attached.append(fn)

        if len(attached) < 4:
            return {
                "round": round_idx,
                "overall_score": 0.0,
                "critical_bug_count": 4 - len(attached),
                "judge_model": "precheck",
                "error": f"Only {len(attached)}/4 screenshots rendered",
                "tickets": [
                    {
                        "id": f"R{round_idx}_MISSING_SS",
                        "severity": "critical",
                        "screen": "all",
                        "responsible_specialist": "ui_ux_audio",
                        "target_file": "scripts/main_controller.gd",
                        "issue": f"Missing audit screenshots; only found {attached}.",
                        "fix_instruction": "Ensure SK_SCREENSHOT_AUDIT=1 saves all 4 1280x720 PNGs into SK_SCREENSHOT_DIR before quitting.",
                    }
                ],
            }

        code_files = [f for f in (project_files or []) if f.endswith((".gd", ".tscn", "project.godot"))][:80]

        def _ground_ticket_paths(verdict_obj: dict[str, Any]) -> dict[str, Any]:
            if not code_files or not isinstance(verdict_obj.get("tickets"), list):
                return verdict_obj
            valid_set = set(code_files)
            fallback_file = next((f for f in code_files if f.endswith(".gd") and "main" in f.lower()), code_files[0])
            for tk in verdict_obj["tickets"]:
                if not isinstance(tk, dict):
                    continue
                tf = str(tk.get("target_file") or "").strip()
                if tf not in valid_set:
                    tk["reported_target_file"] = tf
                    tk["target_file"] = fallback_file
                    tk["target_file_note"] = "Original path did not exist; mapped to an existing project file. Inspect real code_files list."
            return verdict_obj

        prompt = (
            f"You are an HONEST, strict AAA Mobile Game Visual QA Critic auditing Round {round_idx} "
            f"for `{plan.get('game_title', 'Game')}` ({plan.get('genre', '3d')}).\n"
            f"Actual project code/scene files: {json.dumps(code_files)}\n"
            "EVERY ticket MUST set `target_file` to a non-empty exact path from that list (NEVER invent filenames)!\n"
            "Inspect all 4 real rendered 1280x720 screenshots carefully.\n"
            "Check for:\n"
            "- Floating or misaligned 3D objects, detached parts, Z-fighting, or BoxMesh primitives\n"
            "- Black/empty screens, broken lighting, missing PBR textures, or clipped cameras\n"
            "- Overlapping/unreadable UI text, crowded HUD blocking gameplay, or broken proportions\n"
            "- Missing visual polish, weak framing, or unconvincing celebration/result screen\n"
            "- Godot 4.8 camera convention: -Z is forward, rotation_degrees.x = 0 is horizontal toward the horizon, -5 to -18 is a low rear/3-quarter view, and -60 to -90 is steep top-down — NEVER suggest -60 to -75 for a 3D chase or showroom camera!\n"
            "HARD HONEST SCORE CAPS (NEVER VIOLATE):\n"
            "- If ANY screenshot lacks visible UI text/buttons/HUD, OR shows the hero floating on a plain untextured empty sky/brown void with NO road/floor/props/track geometry, `overall_score` MUST be <= 3.0 and `critical_bug_count` MUST be >= 2!\n"
            "- Award >= 8.5 ONLY when ALL 4 screenshots show: (a) textured 3D road/ground + visible environment props/barriers/lighting, (b) intact hero 3D model seated cleanly on the ground with PBR materials, (c) mutually-exclusive, high-contrast styled UI panels & human-readable labels (zero raw UI_* keys), and (d) distinct Home, Upgrade split-layout, active Gameplay HUD, and Victory celebration framing.\n\n"
            "Return STRICT JSON ONLY:\n"
            "{\n"
            '  "overall_score": <float 0.0-10.0>,\n'
            '  "per_screen_scores": {"01_home_showroom.png": <float>, "02_garage_upgrade.png": <float>, "03_race_gameplay.png": <float>, "04_finish_celebration.png": <float>},\n'
            '  "critical_bug_count": <int>,\n'
            '  "verdict_summary": "<honest critique>",\n'
            '  "tickets": [\n'
            '    {\n'
            '      "id": "BUG-1",\n'
            '      "severity": "critical|major|minor",\n'
            '      "screen": "01_home_showroom.png|...",\n'
            '      "responsible_specialist": "tech_vfx_artist|gameplay_engineer|ui_ux_audio|system_architect",\n'
            '      "target_file": "scripts/...",\n'
            '      "issue": "<exact visual defect seen>",\n'
            '      "fix_instruction": "<concrete Godot 4.8 code fix>"\n'
            '    }\n'
            '  ]\n'
            "}"
        )
        parts.append({"text": prompt})

        last_err = ""
        nim_key = os.environ.get("NVIDIA_API_KEY", "").strip()
        for attempt in range(2):
            for model in ("gemini-3-flash-preview", "gemini-2.5-flash", "gemini-4-hydrogen", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"):
                try:
                    self.dsh._wait_gemini_gap()
                    url = f"{GEMINI_API_BASE}/{model}:generateContent?key={api_key}"
                    payload = {
                        "contents": [{"role": "user", "parts": parts}],
                        "systemInstruction": {"parts": [{"text": qa_spec["system_prompt"][:3000]}]},
                        "generationConfig": {"temperature": 0.15, "maxOutputTokens": 2048, "thinkingConfig": {"thinkingBudget": 0}},
                    }
                    req = urlrequest.Request(
                        url,
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urlrequest.urlopen(req, timeout=120) as resp:
                        body = json.loads(resp.read().decode("utf-8"))
                    resp_parts = body["candidates"][0]["content"]["parts"]
                    raw = "\n".join(p.get("text", "") for p in resp_parts if isinstance(p, dict))
                    parsed = safe_extract_json(raw)
                    if isinstance(parsed, dict) and "overall_score" in parsed:
                        parsed["round"] = round_idx
                        parsed["overall_score"] = round(float(parsed["overall_score"]), 2)
                        parsed["critical_bug_count"] = int(parsed.get("critical_bug_count", 0))
                        parsed["judge_model"] = f"gemini:{model}"
                        return _ground_ticket_paths(parsed)
                except Exception as exc:
                    last_err = f"{model}: {exc}"
                    logger.warning("[Phase C Vision Critic] attempt %d %s failed: %s", attempt + 1, model, last_err)
                    time.sleep(2.0)

            # Honest Multimodal Vision Fallback via NVIDIA NIM (30 RPM free tier) when Gemini hits 429/503
            if nim_key:
                nim_content: list[dict[str, Any]] = []
                for fn in attached:
                    fp = screenshots_dir / fn
                    b64 = base64.b64encode(fp.read_bytes()).decode("ascii")
                    nim_content.append({"type": "text", "text": f"Screenshot `{fn}`:"})
                    nim_content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
                nim_content.append({"type": "text", "text": prompt})
                for vmodel in ("nvidia/nemotron-3.5-super-vl-120b-a12b",):
                    try:
                        self.dsh._wait_nim_gap()
                        nim_payload = {
                            "model": vmodel,
                            "messages": [
                                {"role": "system", "content": qa_spec["system_prompt"][:2500]},
                                {"role": "user", "content": nim_content},
                            ],
                            "temperature": 0.15,
                            "max_tokens": 2048,
                            "chat_template_kwargs": {"enable_thinking": False},
                        }
                        nim_req = urlrequest.Request(
                            "https://integrate.api.nvidia.com/v1/chat/completions",
                            data=json.dumps(nim_payload).encode("utf-8"),
                            headers={
                                "Content-Type": "application/json",
                                "Authorization": f"Bearer {nim_key}",
                            },
                            method="POST",
                        )
                        with urlrequest.urlopen(nim_req, timeout=150) as resp:
                            body = json.loads(resp.read().decode("utf-8"))
                        raw = str(body["choices"][0]["message"].get("content") or "")
                        parsed = safe_extract_json(raw)
                        if isinstance(parsed, dict) and "overall_score" in parsed:
                            parsed["round"] = round_idx
                            parsed["overall_score"] = round(float(parsed["overall_score"]), 2)
                            parsed["critical_bug_count"] = int(parsed.get("critical_bug_count", 0))
                            parsed["judge_model"] = f"nim:{vmodel}"
                            logger.info("[Phase C Vision Critic] Scored cleanly via nim:%s (%.2f/10)", vmodel, parsed["overall_score"])
                            return _ground_ticket_paths(parsed)
                    except Exception as exc:
                        last_err = f"nim:{vmodel}: {exc}"
                        logger.warning("[Phase C Vision Critic] attempt %d nim:%s failed: %s", attempt + 1, vmodel, last_err)
                        time.sleep(2.0)

            if attempt == 0:
                logger.warning("[Phase C Vision Critic] Transient 429/503 across all critics — backing off 20s before retry...")
                time.sleep(20.0)

        return {
            "round": round_idx,
            "overall_score": 0.0,
            "critical_bug_count": 1,
            "judge_model": "failed",
            "error": f"Gemini Vision Critic failed (zero fake fallback): {last_err}",
            "tickets": [],
        }

    def _run_phase_c_visual_qa_loop(
        self,
        tool_belt: AgentToolBelt,
        stage_dir: Path,
        plan: dict[str, Any],
        max_rounds: int = MAX_VISUAL_HEAL_ROUNDS,
    ) -> dict[str, Any]:
        """Capture 4 PNGs -> Gemini Multimodal Vision Critic -> route bug tickets -> patch -> re-verify (up to 7 rounds)."""
        genre = str(plan.get("genre", "action_3d"))
        history: list[dict[str, Any]] = []
        last_audit: dict[str, Any] = {}
        last_verdict: dict[str, Any] = {}
        best_rank: tuple[int, int, int, int, float] = (-1, -1, -1, -999, -1.0)
        best_score = -1.0
        best_audit: dict[str, Any] = {}
        best_verdict: dict[str, Any] = {}
        snap_root = Path(tempfile.mkdtemp(prefix="sk_phase_c_best_"))
        assets_tree = _summarize_assets_tree(tool_belt.proj_dir, max_per_group=0)

        def _save_best_snapshot() -> None:
            for sub_name in ("code", "shots"):
                dst = snap_root / sub_name
                if dst.exists():
                    shutil.rmtree(dst)
                dst.mkdir(parents=True, exist_ok=True)
            for fp in tool_belt.proj_dir.rglob("*"):
                if not fp.is_file():
                    continue
                rel = fp.relative_to(tool_belt.proj_dir)
                if rel.parts and rel.parts[0] in (".godot", "assets", "data"):
                    continue
                out_fp = snap_root / "code" / rel
                out_fp.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(fp, out_fp)
            for fn in REQUIRED_AUDIT_SCREENSHOTS:
                sfp = tool_belt.screenshots_dir / fn
                if sfp.is_file():
                    shutil.copy2(sfp, snap_root / "shots" / fn)

        def _restore_best_snapshot() -> None:
            code_snap = snap_root / "code"
            if code_snap.is_dir():
                for fp in list(tool_belt.proj_dir.rglob("*")):
                    if not fp.is_file():
                        continue
                    rel = fp.relative_to(tool_belt.proj_dir)
                    if rel.parts and rel.parts[0] in (".godot", "assets", "data"):
                        continue
                    fp.unlink(missing_ok=True)
                for fp in code_snap.rglob("*"):
                    if fp.is_file():
                        rel = fp.relative_to(code_snap)
                        dst = tool_belt.proj_dir / rel
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(fp, dst)
            shots_snap = snap_root / "shots"
            if shots_snap.is_dir():
                for fn in REQUIRED_AUDIT_SCREENSHOTS:
                    sfp = shots_snap / fn
                    if sfp.is_file():
                        shutil.copy2(sfp, tool_belt.screenshots_dir / fn)

        try:
          for rnd in range(1, max_rounds + 1):
            logger.info("[Phase C Round %d/%d] Capturing 4 visual audit PNGs...", rnd, max_rounds)
            last_audit = tool_belt.capture_visual_audit()
            all_files = sorted(
                p.relative_to(tool_belt.proj_dir).as_posix()
                for p in tool_belt.proj_dir.rglob("*")
                if p.is_file() and ".godot" not in p.parts
            )
            code_files = [f for f in all_files if f.endswith((".gd", ".tscn", "project.godot"))][:80]
            scene_warnings = list(last_audit.get("scene_warnings") or [])
            if not last_audit.get("all_valid") or not last_audit.get("all_distinct", True):
                issues_summary = list(last_audit.get("errors") or [])[:4] + scene_warnings[:4]
                m_err_file = re.search(r"res://([A-Za-z0-9_./-]+\.(?:gd|tscn))", " ".join(issues_summary))
                blank_target = m_err_file.group(1) if (m_err_file and m_err_file.group(1) in code_files) else ("scenes/main.tscn" if "scenes/main.tscn" in code_files else (code_files[0] if code_files else "project.godot"))
                last_verdict = {
                    "round": rnd,
                    "overall_score": 0.0,
                    "per_screen_scores": {fn: 0.0 for fn in REQUIRED_AUDIT_SCREENSHOTS},
                    "critical_bug_count": 4,
                    "judge_model": "precheck",
                    "verdict_summary": "Precheck FAIL (blank/flat/missing 1280x720 screenshots — Vision API skipped honestly): " + "; ".join(issues_summary)[:400],
                    "tickets": [{
                        "id": f"R{rnd}_BLANK_OR_MISSING_SS",
                        "severity": "critical",
                        "screen": "all",
                        "responsible_specialist": "system_architect",
                        "target_file": blank_target,
                        "issue": "; ".join(issues_summary)[:500] or "One or more audit PNGs are blank/flat or missing.",
                        "fix_instruction": "Fix every scene_warning and Godot error first: ensure single scenes/main.tscn with WorldEnvironment + DirectionalLight3D + active Camera3D + single MainController wired to ScreenBuilder, and robust AuditRunner lookup.",
                    }],
                }
            else:
                last_verdict = self._judge_4_screenshots_multimodal(
                    tool_belt.screenshots_dir, plan, rnd, project_files=code_files
                )
            history.append({
                "round": rnd,
                "capture_ok": bool(last_audit.get("all_valid")),
                "capture_errors": last_audit.get("errors", [])[:6],
                "scene_warnings": scene_warnings[:8],
                "verdict": last_verdict,
            })

            score = float(last_verdict.get("overall_score", 0.0))
            crit = int(last_verdict.get("critical_bug_count", 1))
            logger.info("[Phase C Round %d/%d] Score=%.2f/10 | critical_bugs=%d | scene_warnings=%d", rnd, max_rounds, score, crit, len(scene_warnings))

            judge_failed = str(last_verdict.get("judge_model", "")) == "failed"
            err_cnt = len(last_audit.get("errors") or [])
            is_clean = (not judge_failed) and bool(last_audit.get("all_valid")) and bool(last_audit.get("all_distinct", True)) and err_cnt == 0
            cur_rank = (
                1 if is_clean else 0,
                1 if last_audit.get("all_valid") else 0,
                1 if (last_audit.get("all_valid") and last_audit.get("all_distinct", True)) else 0,
                -err_cnt,
                score,
            )
            if not isinstance(best_rank, tuple) or len(best_rank) != 5:
                best_rank = (-1, -1, -1, -999, -1.0)
            if (not judge_failed) and cur_rank > best_rank:
                best_rank = cur_rank
                best_score = score
                best_audit = dict(last_audit)
                best_verdict = dict(last_verdict)
                _save_best_snapshot()
            elif (not judge_failed) and (
                (best_rank[1] > cur_rank[1])
                or (best_rank[0] == cur_rank[0] and best_score > score + 0.4)
            ):
                logger.warning("[Phase C Round %d] Regression detected (rank=%s < best=%s) — restoring best snapshot!", rnd, cur_rank, best_rank)
                _restore_best_snapshot()
                last_audit = dict(best_audit)
                last_verdict = dict(best_verdict)
                score = best_score
                crit = int(last_verdict.get("critical_bug_count", 1))

            (stage_dir / "bug_tickets.json").write_text(json.dumps(last_verdict, indent=2, ensure_ascii=False), encoding="utf-8")
            (stage_dir / "bug_tickets_history.json").write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")

            if last_audit.get("all_valid") and last_audit.get("all_distinct", True) and not last_audit.get("errors") and score >= VISUAL_QA_TARGET_SCORE and crit == 0:
                break

            if rnd >= max_rounds:
                break

            tickets = list(last_verdict.get("tickets") or [])
            if not tickets and last_audit.get("errors"):
                tickets = [{
                    "id": f"R{rnd}_RUNTIME",
                    "severity": "critical",
                    "screen": "all",
                    "responsible_specialist": "system_architect",
                    "target_file": code_files[0] if code_files else "scripts/main_controller.gd",
                    "issue": "; ".join(last_audit.get("errors", [])[:5]),
                    "fix_instruction": "Fix runtime/script errors so all 4 screenshots render cleanly.",
                }]

            # Check generic studio contract items so Stage 3 anti-cheat never fails after Phase C
            req_autoloads = (
                "save_manager.gd",
                "locale_manager.gd",
                "audio_manager.gd",
                "economy_manager.gd",
                "graphics_manager.gd",
            )
            gd_names = {Path(f).name for f in code_files if f.endswith(".gd")}
            missing_autoloads = [fn for fn in req_autoloads if fn not in gd_names]
            has_multimesh = any(
                "MultiMeshInstance3D" in (tool_belt.proj_dir / f).read_text(encoding="utf-8", errors="replace")
                for f in code_files
                if f.endswith(".gd") and (tool_belt.proj_dir / f).is_file()
            )

            # Classify static scene/UI/world warnings by responsible specialist (100% genre-agnostic)
            ui_warn_prefixes = (
                "DARK_CONTAINER_MODULATE",
                "RUNTIME_ANCHORS_PRESET",
                "PRESET_BEFORE_ADD_CHILD",
                "DOUBLE_BUILD_SCREENS",
                "UNMATCHED_LOCALE_KEYS",
                "COLLAPSED_UI_CONTROL",
                "FULL_RECT_NEGATIVE_OFFSET",
                "OFFSCREEN_RIGHT_PANEL",
                "MINIMAL_UI_STUB",
            )
            world_warn_prefixes = (
                "UNATTACHED_WORLD_GENERATOR",
                "MISSING_GROUND_MESH",
                "UNUSED_STAGE2_TEXTURES",
                "DARK_TEXTURE_MULTIPLY",
                "TOO_DARK_EXPOSURE",
                "OVEREXPOSED_BRIGHT_FRAME",
                "OVEREXPOSED_GROUND_GLARE",
                "UV_STRETCH_ON_LARGE_PLANE",
                "DARK_SKY_COLOR",
                "UNRESOLVED_UNIQUE_NODE_NAME",
                "ORPHANED_NODES_LEAK",
                "GLB_DIRECT_MESH_LOOKUP",
                "PROPS_BEHIND_CAMERA_POS_Z",
                "PROP_USED_AS_GROUND",
                "WORLD_HIDDEN_IN_MENUS",
            )
            hard_arch_warnings: list[str] = []
            domain_tickets: list[dict[str, Any]] = []
            for w in scene_warnings:
                w_str = str(w)
                if w_str.startswith(ui_warn_prefixes):
                    domain_tickets.append({
                        "id": f"R{rnd}_UI_WARN",
                        "severity": "critical",
                        "screen": "all",
                        "responsible_specialist": "ui_ux_audio",
                        "target_file": next((f for f in code_files if "screen_builder" in f.lower()), "scripts/ui/screen_builder.gd"),
                        "issue": w_str,
                        "fix_instruction": "Fix this UI/locale bug strictly inside scripts/ui/* and scripts/autoloads/locale_manager.gd. Never set dark modulate on parent containers, never assign .anchors_preset at runtime, guard build_all_screens() idempotently, and define EN+HI entries for every t(...) key.",
                    })
                elif w_str.startswith(world_warn_prefixes):
                    domain_tickets.append({
                        "id": f"R{rnd}_WORLD_WARN",
                        "severity": "critical",
                        "screen": "03_race_gameplay.png",
                        "responsible_specialist": "tech_vfx_artist",
                        "target_file": next((f for f in code_files if "world/" in f.lower() or "biome" in f.lower() or "track" in f.lower()), "scripts/main_controller.gd"),
                        "issue": w_str,
                        "fix_instruction": "Fix this world/environment bug cleanly: remove unresolved %UniqueName lookups, instantiate/attach real ground + PBR textures from res://assets/textures/ + flanking MultiMeshInstance3D props in front of camera (z < 0) at y=0.0.",
                    })
                elif w_str.startswith("CAMERA_FACING_AWAY_FROM_ORIGIN"):
                    domain_tickets.append({
                        "id": f"R{rnd}_CAM_WARN",
                        "severity": "critical",
                        "screen": "all",
                        "responsible_specialist": "gameplay_engineer",
                        "target_file": next((f for f in code_files if "main_controller" in f.lower()), code_files[0] if code_files else "scripts/main_controller.gd"),
                        "issue": w_str,
                        "fix_instruction": "Place Camera3D at positive +Z with explicit look_at(hero_pos, Vector3.UP) and a low 3/4 eye height framing both hero and horizon props.",
                    })
                else:
                    hard_arch_warnings.append(w_str)

            if missing_autoloads:
                domain_tickets.append({
                    "id": f"R{rnd}_MISSING_AUTOLOADS",
                    "severity": "critical",
                    "screen": "all",
                    "responsible_specialist": "system_architect",
                    "target_file": "project.godot",
                    "issue": f"Missing required autoload script file(s): {missing_autoloads}",
                    "fix_instruction": f"Create each missing script under scripts/autoloads/ ({missing_autoloads}) and register them cleanly once in project.godot [autoload].",
                })
            if not has_multimesh:
                domain_tickets.append({
                    "id": f"R{rnd}_MISSING_MULTIMESH",
                    "severity": "major",
                    "screen": "03_race_gameplay.png",
                    "responsible_specialist": "tech_vfx_artist",
                    "target_file": next((f for f in code_files if "track" in f.lower() or "world" in f.lower() or "biome" in f.lower()), code_files[0] if code_files else "scripts/main_controller.gd"),
                    "issue": "MultiMeshInstance3D is not used yet in any .gd script (required by Mobile 60 FPS Lock).",
                    "fix_instruction": "Instantiate MultiMeshInstance3D for repeated environment scenery props along the world/track.",
                })

            has_hard_blockers = bool(
                (not last_audit.get("all_valid"))
                or (not last_audit.get("all_distinct", True))
                or bool(last_audit.get("errors"))
                or bool(missing_autoloads)
                or bool(hard_arch_warnings)
            )

            by_spec: dict[str, list[dict[str, Any]]] = {}
            if has_hard_blockers:
                blocker_tickets: list[dict[str, Any]] = []
                if hard_arch_warnings:
                    blocker_tickets.append({
                        "id": f"R{rnd}_SCENE_WIRING",
                        "severity": "critical",
                        "screen": "all",
                        "responsible_specialist": "system_architect",
                        "target_file": "project.godot",
                        "issue": "Hard scene-wiring blockers: " + "; ".join(hard_arch_warnings[:6]),
                        "fix_instruction": "Fix ONLY these hard scene/wiring blockers. Do NOT rewrite unrelated working UI or world art files.",
                    })
                if missing_autoloads:
                    blocker_tickets.extend(t for t in domain_tickets if t.get("id") == f"R{rnd}_MISSING_AUTOLOADS")
                if last_audit.get("errors"):
                    blocker_tickets.append({
                        "id": f"R{rnd}_GODOT_ERRORS",
                        "severity": "critical",
                        "screen": "all",
                        "responsible_specialist": "system_architect",
                        "target_file": next((f for f in code_files if "audit" in f.lower()), code_files[0] if code_files else "project.godot"),
                        "issue": "Godot runtime/parse or duplicate screenshot errors: " + "; ".join(last_audit.get("errors", [])[:6]),
                        "fix_instruction": "Fix every GDScript parse/runtime error at the EXACT file:line reported first, then ensure all 4 distinct 3D+UI states render (>= 12 process_frame ticks per state) before saving each PNG.",
                    })
                if not blocker_tickets:
                    blocker_tickets = [t for t in tickets if str(t.get("severity", "")).lower() == "critical"][:2] or tickets[:2]
                by_spec["system_architect"] = blocker_tickets
            else:
                for tk in domain_tickets + tickets:
                    skey = str(tk.get("responsible_specialist") or "tech_vfx_artist")
                    tf_low = str(tk.get("target_file") or "").lower()
                    if "scripts/world/" in tf_low or "track_generator" in tf_low or "biome" in tf_low:
                        skey = "tech_vfx_artist"
                    elif "scripts/ui/" in tf_low or "screen_builder" in tf_low or "locale_manager" in tf_low:
                        skey = "ui_ux_audio"
                    elif skey not in ("ui_ux_audio", "tech_vfx_artist", "gameplay_engineer", "system_architect"):
                        skey = "tech_vfx_artist"
                    by_spec.setdefault(skey, []).append(tk)
                # Run at most 2 highest-priority domains per round to stay surgical & avoid cross-file clobbering
                if len(by_spec) > 2:
                    def _spec_priority(item: tuple[str, list[dict[str, Any]]]) -> tuple[int, int]:
                        tks = item[1]
                        crit_cnt = sum(1 for t in tks if str(t.get("severity", "")).lower() == "critical")
                        return (-crit_cnt, -len(tks))
                    top_items = sorted(by_spec.items(), key=_spec_priority)[:2]
                    by_spec = dict(top_items)

            # Domain file-scope hints (strictly enforced in prompt so one specialist never breaks another's work)
            scope_map: dict[str, list[str]] = {
                "ui_ux_audio": [f for f in code_files if "scripts/ui/" in f or "locale_manager" in f or "audio_manager" in f],
                "tech_vfx_artist": [f for f in code_files if "scripts/world/" in f or f == "scripts/main_controller.gd"],
                "gameplay_engineer": [f for f in code_files if "scripts/gameplay/" in f or f == "scripts/main_controller.gd"],
                "system_architect": [f for f in code_files if f in ("project.godot", "scenes/main.tscn") or "audit_runner" in f or "autoloads/" in f or f == "scripts/main_controller.gd"],
            }

            for skey, spec_tickets in by_spec.items():
                allowed_scope = scope_map.get(skey) or code_files
                spec = self._compose_specialist_system_prompt(
                    skey,
                    "Fix visual QA bug tickets in Godot 4.8: " + "; ".join(str(t.get("issue", "")) for t in spec_tickets[:3]),
                    genre,
                )
                proj_info = tool_belt.godot_mcp_inspect("project_info")
                if has_hard_blockers:
                    fix_instructions = (
                        "INSTRUCTIONS (CRITICAL STRUCTURAL RECOVERY — MINIMAL SURGICAL FIXES ONLY):\n"
                        f"STRICT FOCUS: Fix ONLY the hard blocker errors/warnings below. Preserve working UI, hero 3D models, and world scripts!\n"
                        "1. DO NOT call `list_files` on `assets/` — the COMPLETE untruncated asset manifest and `code_files` are ALREADY listed above.\n"
                        "2. Call `read_file` ONLY on the 1–3 exact files cited in the errors/warnings (max 5 read calls per turn).\n"
                        "3. Immediately apply minimal fixes via `patch_file` or `write_file`. Check `godot_syntax_ok`/`godot_syntax_errors` in every response.\n"
                        "4. Fix EVERY hard scene warning: single authoritative `scenes/main.tscn`, `.glb` loaded as `PackedScene` (NEVER `type=\"Mesh\"`!), `instance=ExtResource(...)` on the `node` HEADER line (NO `type=...`, NEVER body property!), `Environment` with `background_mode = 2` + `sky = SubResource(\"<sky_id>\")` wrapping `ProceduralSkyMaterial` inside `type=\"Sky\"`, real `DirectionalLight3D`, active `Camera3D` at positive `+Z` with `look_at(hero_pos, Vector3.UP)`, `AuditRunner` checking `current_scene` itself FIRST, non-zero `estimated_draw_calls`, all 5 required autoloads.\n"
                        "5. Enforce ZERO `BoxMesh` (in `.gd` AND `.tscn`), ZERO runtime `queue_free()`, lowercase `true`/`false`/`null`. Call `run_godot_smoke` after editing."
                    )
                else:
                    fix_instructions = (
                        f"INSTRUCTIONS (DOMAIN-ISOLATED VISUAL POLISH `{skey}` -> >= 8.5/10 & 0 CRITICAL BUGS):\n"
                        f"STRICT FILE SCOPE — ONLY modify files inside: {json.dumps(allowed_scope)}\n"
                        "DO NOT rewrite or touch unrelated working scripts outside your scope!\n"
                        "1. DO NOT call `list_files` on `assets/` — EVERY real `.glb` and `res://assets/textures/` file is listed ABOVE with zero truncation! NEVER invent filenames.\n"
                        "2. Read ONLY the 1–3 exact files you will modify (max 5 read calls per turn), then immediately edit via `patch_file` or `write_file` (watch `godot_syntax_ok`/`godot_syntax_errors`!).\n"
                        "3. Apply real AAA craft for your domain:\n"
                        "   - `ui_ux_audio`: Keep `ScreenBuilder`/UI root INSIDE `CanvasLayer` with `anchors_preset = 15`, `anchor_right = 1.0`, `anchor_bottom = 1.0` (NEVER a 0x0 `Control` under `Node3D` — collapses every screen to top-left `(0,0)`!). NEVER set dark `.modulate` on a parent `Control`/`Panel` (turns child text invisible black!). Keep `modulate = Color.WHITE` and use `StyleBoxFlat` `bg_color = Color(0.05,0.08,0.14,0.84)` with rounded corners & accent border + bright text `Color(0.96,0.97,1.0)`! NEVER assign `.anchors_preset = ...` at runtime — AND ALWAYS call `parent.add_child(node)` FIRST **before** calling `node.set_anchors_and_offsets_preset(...)` (and on `PRESET_RIGHT_WIDE` ALWAYS set `grow_horizontal = Control.GROW_DIRECTION_BEGIN`, `offset_left = -460`, `offset_right = -24` so it stays ON-SCREEN!). Guard `build_all_screens()` with `if _built: return; _built = true` (hide old nodes with `visible = false`, NEVER `queue_free()`!) and hide ALL inactive panels on every state switch! Match EVERY `LocaleManager.t(\"KEY\")` call to real human-readable English & Hindi strings in `locale_manager.gd`! Home: title banner TOP, Play/Garage/Settings styled buttons BOTTOM, open center hero! Upgrade/Shop: left 60% open hero viewport, right 40% high-contrast styled panel with stat bars & Upgrade button! Gameplay HUD: compact dark-glass corner clusters (speed/score TOP-LEFT, nitro/controls BOTTOM-RIGHT) leaving center clear! Victory/Result: dark translucent dimmer + centered (`CenterContainer`) styled result card + earned rewards + buttons!\n"
                        "   - `tech_vfx_artist`: KEEP ground/road & flanking props VISIBLE (`visible = true`) across ALL 4 states (NEVER call `hide_track()` in Home/Upgrade/Victory!). NEVER leave `%UniqueName` null lookups, pitch-black voids, or stretch a rock `.glb` as ground! Build/attach a REAL matte textured PBR ground/road (`PlaneMesh` e.g. `size = Vector2(28, 1200)` with proportional `uv1_scale = Vector3(size.x / 10.0, size.y / 10.0, 1.0)` + REAL `albedo`/`normal`/`roughness` maps from `res://assets/textures/` listed above, `albedo_color = Color.WHITE`, `roughness = 0.9`, `metallic_specular = 0.2` so roads NEVER glare bright white!, at `y = 0.0` directly under hero!). Spawn DENSE flanking `.glb` props (barriers, arches, lamps, trees, billboards) every `12–18m` on BOTH sides (`x = ±10..16m`) along **NEGATIVE `-Z`** (`z = -8.0 - i * spacing`, NEVER positive `+Z` behind the camera!). NEVER use `preview.get_node_or_null(\"MeshInstance3D\")` — use `find_children(\"*\", \"MeshInstance3D\", true, false)` or directly `add_child(scene.instantiate())` for crisp multi-material props! Attach any temporary template node under a hidden child (`visible = false`) so zero ObjectDB/RID leaks occur (NEVER `queue_free()`!). Use balanced golden-hour/dusk lighting (`sky_top_color` `(0.22,0.42,0.78)`, `sky_horizon_color` `(0.85,0.58,0.42)`, `ambient_light_energy = 0.65–0.85`, `DirectionalLight3D` energy `1.1–1.35`, `TONE_MAPPER_ACES`), alpha-billboard celebratory `CPUParticles3D` for Victory, and preserve embedded hero `.glb` PBR materials.\n"
                        "   - `gameplay_engineer`: Frame `Camera3D` cleanly via `look_at(hero_pos, Vector3.UP)` at low dynamic 3/4 / chase height (`y = 2.0–3.2`, distance `6.0–8.5`, positive `+Z` — NEVER steep top-down or clipping hero at screen top edge!) with 4 VISUALLY DISTINCT camera framings for Home, Upgrade/Shop (shifted so hero sits in left 60%!), Gameplay chase, and Victory celebration!\n"
                        "4. Enforce ZERO `BoxMesh` and ZERO runtime `queue_free()`. Call `run_godot_smoke` after editing to verify 0 errors."
                    )
                fix_prompt = (
                    f"Visual QA Round {rnd} scored {score}/10 (target >= {VISUAL_QA_TARGET_SCORE}, 0 critical bugs).\n"
                    f"Current project info: main_scene={proj_info.get('main_scene')} | autoloads={json.dumps(proj_info.get('autoloads', {}))}\n"
                    f"Actual project code/scene files ({len(code_files)}): {json.dumps(code_files)}\n"
                    f"=== Scene Wiring Warnings ({len(scene_warnings)}) ===\n"
                    + ("\n".join(f"- {w}" for w in scene_warnings) if scene_warnings else "(none)") + "\n\n"
                    f"=== COMPLETE Verified Assets Manifest (res://assets/, UNTRUNCATED) ===\n{assets_tree}\n\n"
                    f"Screenshot audit details: {json.dumps(last_audit.get('files', {}))}\n"
                    f"Godot capture log tail:\n{last_audit.get('log_tail', '')[-900:]}\n\n"
                    f"Your assigned bug tickets:\n{json.dumps(spec_tickets, indent=2, ensure_ascii=False)}\n\n"
                    + fix_instructions
                )
                # Prefer Gemini (paced >= 6.2s, automatic NIM fallback on 429 cooldown) so smaller NIM models do not wipe out UI scenes
                use_nim_primary = False
                fix_sess = self.dsh.run_agent_session(
                    session_name=f"phase_c_r{rnd}_{skey}",
                    specialist_label=",".join(spec["ccgs_files"]),
                    system_prompt=spec["system_prompt"],
                    task_prompt=fix_prompt,
                    tool_belt=tool_belt,
                    max_turns=10,
                    prefer_nim=use_nim_primary,
                    require_write=True,
                )
                if not fix_sess.get("files_written"):
                    logger.warning("[Phase C Round %d] %s made 0 edits — escalating to next model!", rnd, skey)
                    self.dsh.run_agent_session(
                        session_name=f"phase_c_r{rnd}_{skey}_esc",
                        specialist_label=",".join(spec["ccgs_files"]),
                        system_prompt=spec["system_prompt"],
                        task_prompt=(
                            f"PREVIOUS REPAIR SESSION MADE 0 EDITS for Round {rnd} (score={score}/10).\n"
                            f"Allowed scope: {json.dumps(allowed_scope)}\n"
                            f"Tickets: {json.dumps(spec_tickets[:4], ensure_ascii=False)}\n"
                            "On Turn 1 read the exact target file, and by Turn 2 apply a real fix using `patch_file` or `write_file`."
                        ),
                        tool_belt=tool_belt,
                        max_turns=10,
                        prefer_nim=False,
                        require_write=True,
                        skip_models=list(fix_sess.get("models_used") or []),
                    )

        finally:
            cur_errs = len(last_audit.get("errors") or [])
            cur_is_clean = bool(last_audit.get("all_valid")) and bool(last_audit.get("all_distinct", True)) and cur_errs == 0
            final_rank = (
                1 if cur_is_clean else 0,
                1 if last_audit.get("all_valid") else 0,
                1 if (last_audit.get("all_valid") and last_audit.get("all_distinct", True)) else 0,
                -cur_errs,
                float(last_verdict.get("overall_score", -1.0)),
            )
            if best_rank > final_rank:
                _restore_best_snapshot()
                last_audit = dict(best_audit)
                last_verdict = dict(best_verdict)
            shutil.rmtree(snap_root, ignore_errors=True)

        passed = (
            bool(last_audit.get("all_valid"))
            and bool(last_audit.get("all_distinct", True))
            and not bool(last_audit.get("errors"))
            and float(last_verdict.get("overall_score", 0.0)) >= VISUAL_QA_TARGET_SCORE
            and int(last_verdict.get("critical_bug_count", 1)) == 0
        )
        return {
            "passed": passed,
            "rounds_used": len(history),
            "final_score": float(last_verdict.get("overall_score", 0.0)),
            "final_critical_bugs": int(last_verdict.get("critical_bug_count", 1)),
            "final_verdict": last_verdict,
            "capture_audit": last_audit,
            "history": history,
        }

    # ── Top-Level Autonomous Build Entrypoint ────────────────────────────────

    def run(
        self,
        *,
        proj_dir: Path,
        screenshots_dir: Path,
        stage_dir: Path,
        blueprint: dict[str, Any],
        max_visual_rounds: int = MAX_VISUAL_HEAL_ROUNDS,
    ) -> dict[str, Any]:
        """Run complete autonomous Phase A -> Phase B -> Phase C game creation & self-healing."""
        tool_belt = AgentToolBelt(proj_dir, screenshots_dir)

        plan = self._run_phase_a_planning(tool_belt, stage_dir, blueprint)
        phase_b = self._run_phase_b_execution(tool_belt, plan)
        phase_c = self._run_phase_c_visual_qa_loop(tool_belt, stage_dir, plan, max_rounds=max_visual_rounds)

        transcript_path = stage_dir / "agent_transcript.json"
        transcript_path.write_text(json.dumps(self.dsh.transcript, indent=2, ensure_ascii=False), encoding="utf-8")

        return {
            "production_plan": plan,
            "phase_b": phase_b,
            "phase_c": phase_c,
            "proof_logs": {
                "production_plan": str(stage_dir / "production_plan.json"),
                "agent_transcript": str(transcript_path),
                "bug_tickets_history": str(stage_dir / "bug_tickets_history.json"),
            },
            "sessions_count": len(self.dsh.transcript),
        }
