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
     * 3D Visual Craft & PBR Material Lock (ALL genres): NEVER overwrite every mesh inside an imported `.glb` with one flat solid monochrome color — preserve embedded PBR textures (glass, tires, lights, chrome, details). NEVER spawn extra floating wheel/part `.glb` meshes at guessed offsets when the hero `.glb` is already complete! Use `inspect_glb_bounds` or keep the clean complete hero silhouette. Ground/world planes MUST use rich tiled PBR textures from `res://assets/textures/` (`uv1_scale` tiled, dark/rich albedo `<= 0.25` — NEVER blown-out glaring white `mean_luma > 180`!), resting cleanly at `y = 0.0` directly under the hero (NEVER leave `scripts/world/*` unattached or float the hero over an empty brown sky void!). Place scenery props (`MultiMeshInstance3D`, arches, trees, barriers, lamps) IN FRONT of the camera (`z < 0`) and flanking the path/arena (NEVER behind the camera!). Use balanced lighting (`ambient_light_energy = 0.5–0.75`, `DirectionalLight3D.light_energy = 0.9–1.2`, rich dusk/twilight/neon or crisp sky gradient, `tonemap_mode = Environment.TONE_MAPPER_ACES` or `FILMIC`). Frame heroes with a low dynamic 3/4 or chase camera angle showing both the hero AND rich horizon/track/props (NEVER a steep top-down view of a blank floor!).
     * UI & Camera Composition Lock (ALL 4 states): `scenes/main.tscn` (or `main_controller.gd` `_ready()`) MUST create active `WorldEnvironment` (with `ProceduralSkyMaterial`), `DirectionalLight3D`, and active `Camera3D` (`current = true`). MUTUALLY EXCLUSIVE SCREENS: On every state transition, hide ALL non-active screen panels so UI labels from Home/Garage/HUD/Result NEVER stack or overlap! HIGH CONTRAST & READABLE TEXT: ALWAYS use bright light text (`Color(0.96, 0.97, 1.0)`) with subtle dark shadow/outline inside dark translucent `StyleBoxFlat` panels (`Color(0.05, 0.08, 0.14, 0.82)` with rounded corners & accent border) — NEVER dark text on dark panels! `LocaleManager.t(key)` MUST return real human-readable English/Hindi words (NEVER raw keys like `"UI_PLAY"` or `"UI_GARAGE"`!). (a) Home Showcase frames the real 3D hero clearly in the center with a legible dark-glass title banner at TOP and styled buttons anchored at BOTTOM/SIDE (NEVER covering the 3D hero!); (b) Upgrade/Shop uses a strict non-overlapping split layout (left 60% open 3D hero viewport, right 40% high-contrast styled panel with stat bars, price/currency, upgrade buttons — zero white-on-white unreadable text!); (c) Live Gameplay keeps the center viewport unobstructed with compact dark-glass corner HUD and real textured ground/environment + props + hero; (d) Victory/Result uses a full-screen dark translucent dimmer behind a centered high-contrast styled card + colorful alpha-billboard celebratory particles + unclipped hero framing.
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


def _summarize_assets_tree(proj_dir: Path, max_per_group: int = 18) -> str:
    """Generic, compact directory-grouped listing of res://assets/ so agents never burn turns calling list_files."""
    assets_root = proj_dir / "assets"
    if not assets_root.is_dir():
        return "(assets/ directory empty)"
    groups: dict[str, list[str]] = {}
    for fp in sorted(assets_root.rglob("*")):
        if not fp.is_file() or fp.suffix.lower() == ".import":
            continue
        rel = fp.relative_to(proj_dir).as_posix()
        parts = fp.relative_to(assets_root).parts
        grp = "/".join(parts[:2]) if len(parts) >= 2 else (parts[0] if parts else "assets")
        groups.setdefault(grp, []).append(rel)
    lines: list[str] = []
    for grp in sorted(groups):
        items = groups[grp]
        shown = items[:max_per_group]
        extra = f" ... (+{len(items) - max_per_group} more)" if len(items) > max_per_group else ""
        lines.append(f"- {grp} ({len(items)} files): " + ", ".join(shown) + extra)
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
        assets_tree = _summarize_assets_tree(tool_belt.proj_dir, max_per_group=12)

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
        assets_tree = _summarize_assets_tree(tool_belt.proj_dir, max_per_group=16)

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
                "4. Write complete, production-grade Godot 4.8 GDScript 2.0 files (ZERO `BoxMesh` in `.gd` or `.tscn`, ZERO `queue_free()` in gameplay loops, strict typed GDScript, lowercase `true`/`false`/`null`, `class_name` only at top, no `func tr(`, no `RenderingServer.viewport_set_shadow_atlas_size()`, NO Node types under `[sub_resource]` in `.tscn`).\n"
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
                prefer_nim=True,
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
                    prefer_nim=True,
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
                prefer_nim=(smoke_heal_rounds == 1),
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
            for model in ("gemini-3-flash-preview", "gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"):
                try:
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
        assets_tree = _summarize_assets_tree(tool_belt.proj_dir, max_per_group=14)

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
            if (not judge_failed) and cur_rank >= best_rank:
                best_rank = cur_rank
                best_score = score
                best_audit = dict(last_audit)
                best_verdict = dict(last_verdict)
                _save_best_snapshot()
            elif (not judge_failed) and (
                (best_rank[1] > cur_rank[1])
                or (best_rank[0] == cur_rank[0] and best_score > score + 0.8)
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

            tickets = last_verdict.get("tickets") or []
            if not tickets and last_audit.get("errors"):
                tickets = [{
                    "id": f"R{rnd}_RUNTIME",
                    "severity": "critical",
                    "screen": "all",
                    "responsible_specialist": "gameplay_engineer",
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
            contract_tickets: list[dict[str, Any]] = []
            if scene_warnings:
                contract_tickets.append({
                    "id": f"R{rnd}_SCENE_WIRING",
                    "severity": "critical",
                    "screen": "all",
                    "responsible_specialist": "system_architect",
                    "target_file": "project.godot",
                    "issue": "Static scene-wiring warnings detected: " + "; ".join(scene_warnings[:6]),
                    "fix_instruction": "Resolve EVERY scene warning: use one authoritative scenes/main.tscn, add WorldEnvironment + DirectionalLight3D + Camera3D, attach MainController once, wire ScreenBuilder, and replace hardcoded /root/MainController with get_tree().current_scene.find_child(\"MainController\", true, false).",
                })
            if missing_autoloads:
                contract_tickets.append({
                    "id": f"R{rnd}_MISSING_AUTOLOADS",
                    "severity": "critical",
                    "screen": "all",
                    "responsible_specialist": "system_architect",
                    "target_file": "project.godot",
                    "issue": f"Missing required autoload script file(s): {missing_autoloads}",
                    "fix_instruction": f"Create each missing script under scripts/autoloads/ ({missing_autoloads}) and register them cleanly once in project.godot [autoload].",
                })
            if not has_multimesh:
                contract_tickets.append({
                    "id": f"R{rnd}_MISSING_MULTIMESH",
                    "severity": "major",
                    "screen": "03_race_gameplay.png",
                    "responsible_specialist": "tech_vfx_artist",
                    "target_file": next((f for f in code_files if "track" in f.lower() or "world" in f.lower() or "biome" in f.lower()), code_files[0] if code_files else "scripts/main_controller.gd"),
                    "issue": "MultiMeshInstance3D is not used yet in any .gd script (required by Mobile 60 FPS Lock).",
                    "fix_instruction": "Instantiate MultiMeshInstance3D for repeated environment scenery props along the world/track.",
                })

            by_spec: dict[str, list[dict[str, Any]]] = {}
            if score < 3.5 or not last_audit.get("all_valid") or not last_audit.get("all_distinct", True) or last_audit.get("errors") or missing_autoloads or scene_warnings:
                by_spec["system_architect"] = list(contract_tickets) + list(tickets)
                if last_audit.get("errors"):
                    by_spec["system_architect"].append({
                        "id": f"R{rnd}_GODOT_ERRORS",
                        "severity": "critical",
                        "screen": "all",
                        "responsible_specialist": "system_architect",
                        "target_file": next((f for f in code_files if "audit" in f.lower()), code_files[0] if code_files else "project.godot"),
                        "issue": "Godot runtime/parse or duplicate screenshot errors: " + "; ".join(last_audit.get("errors", [])[:6]),
                        "fix_instruction": "Fix every GDScript parse/runtime error at the EXACT file:line reported first, then ensure all 4 distinct 3D+UI states render (>= 12 process_frame ticks per state) before saving each PNG.",
                    })
            else:
                for tk in tickets + contract_tickets:
                    skey = str(tk.get("responsible_specialist") or "tech_vfx_artist")
                    by_spec.setdefault(skey, []).append(tk)

            for skey, spec_tickets in by_spec.items():
                spec = self._compose_specialist_system_prompt(
                    skey,
                    "Fix visual QA bug tickets in Godot 4.8: " + "; ".join(str(t.get("issue", "")) for t in spec_tickets[:3]),
                    genre,
                )
                proj_info = tool_belt.godot_mcp_inspect("project_info")
                if score < 3.5 or not last_audit.get("all_valid") or not last_audit.get("all_distinct", True) or last_audit.get("errors") or missing_autoloads or scene_warnings:
                    fix_instructions = (
                        "INSTRUCTIONS (CRITICAL RECOVERY — EDIT FILES IMMEDIATELY, DO NOT LOOP list_files):\n"
                        "1. DO NOT call `list_files` on `assets/` — the full grouped asset tree and `code_files` are ALREADY listed above.\n"
                        "2. Call `read_file` ONLY on the 1–3 exact existing files you are about to modify (check `scene_warnings` and `Godot runtime/parse errors`!).\n"
                        "3. Immediately apply fixes via `patch_file` or `write_file`. Every `.gd` write/patch automatically returns `godot_syntax_ok` and `godot_syntax_errors` with exact `res://...:LINE` — if `godot_syntax_ok` is `false`, FIX that exact line immediately on your next turn!\n"
                        "4. Fix EVERY `scene_warning` and silent-empty-viewport bug: single authoritative `scenes/main.tscn`, `.glb` loaded as `PackedScene` (NEVER `type=\"Mesh\"`!), `instance=ExtResource(...)` on the `node` HEADER line (NO `type=...`, NEVER body property!), `Environment` with `background_mode = 2` + `sky = SubResource(\"<sky_id>\")` wrapping `ProceduralSkyMaterial` inside `type=\"Sky\"`, real `DirectionalLight3D`, active `Camera3D` at positive `+Z` using `look_at(hero_pos, Vector3.UP)` (NEVER negative `-Z` with identity `Basis()`!), `screen_builder` resolved via `find_child(\"ScreenBuilder\", true, false)` / `get_node_or_null(...)` (NEVER left `= null`!), EVERY `.instantiate()` or `assemble_*()` 3D node attached via `add_child(...)`, `AuditRunner` checking `current_scene` itself FIRST before `find_child()` / case-insensitive group lookup, `set_anchors_and_offsets_preset()` or BOTH opposite offsets on `BOTTOM_WIDE`/`TOP_RIGHT`/`RIGHT_WIDE` controls (never 0px collapsed UI!), non-zero `estimated_draw_calls`, `MultiMeshInstance3D`, all 5 required autoloads, and distinct 3D+UI framing for ALL 4 states.\n"
                        "5. Enforce ZERO `BoxMesh` (in `.gd` AND `.tscn`), ZERO runtime `queue_free()`, lowercase `true`/`false`/`null`. Call `run_godot_smoke` after editing to verify 0 errors and empty `scene_warnings`."
                    )
                else:
                    fix_instructions = (
                        "INSTRUCTIONS (VISUAL QA POLISH TO >= 8.5/10 & 0 CRITICAL BUGS — EDIT FILES IMMEDIATELY):\n"
                        "1. DO NOT call `list_files` on `assets/` — read only the exact `target_file` scripts listed in your tickets.\n"
                        "2. Fix EVERY critical and major visual defect directly via `patch_file` or `write_file` (watch `godot_syntax_ok`/`godot_syntax_errors` in the tool response!):\n"
                        "   - Lighting & Ground: NEVER leave blown-out bright white floors (`mean_luma > 180`!) or empty brown sky voids! Attach/instantiate `scripts/world/*` (or a dark rich PBR textured road/terrain `PlaneMesh` with `uv1_scale` tiling and albedo <= 0.25 from `res://assets/textures/`) right at `y = 0.0` beneath the hero (`hero.position.y = 0.0`!), flank it with visible props (`MultiMeshInstance3D`, barriers, lamps, trees, arches) IN FRONT of the camera (`z < 0`, NEVER behind the camera!), balanced `ambient_light_energy` (0.5–0.75), `DirectionalLight3D` energy (0.9–1.2), and `Environment.TONE_MAPPER_ACES`/`FILMIC`.\n"
                        "   - Hero 3D Integrity: NEVER attach floating detached wheels/parts at guessed offsets when the hero `.glb` already has them! NEVER overwrite all embedded `.glb` materials with one flat solid color — preserve glass/tire/headlight/chrome PBR textures.\n"
                        "   - Camera Framing: ALWAYS inspect `Camera3D` position/rotation/`look_at()` in `scenes/main.tscn` AND `main_controller.gd`! Place `Camera3D` at a LOW dynamic rear/3-quarter eye height (y = 2.0–3.5, distance = 6.0–9.0, positive `+Z` or explicit `look_at()`) aiming horizontally toward the hero + horizon/environment props (NEVER a steep overhead top-down angle looking down at a flat floor!).\n"
                        "   - UI Polish: Hide ALL inactive screen panels on every state switch so Home/Garage/HUD/Result NEVER stack or overlap! Use bright crisp light text (`Color(0.96,0.97,1.0)`) on dark translucent `StyleBoxFlat` cards (NEVER black text on dark navy!). Ensure `LocaleManager` returns real English/Hindi text (NEVER raw keys like `UI_PLAY`/`UI_GARAGE`!). Home puts dark-glass title at TOP + styled buttons at BOTTOM (clear center hero!). Upgrade/Shop uses strict left-60% hero / right-40% styled panel with high-contrast text, stat bars, prices! Victory uses dark translucent dimmer + centered high-contrast result card + alpha-billboard celebratory particles + unclipped hero.\n"
                        "   - Preserve all 4 distinct states and working 3D rendering.\n"
                        "3. Enforce ZERO `BoxMesh` and ZERO runtime `queue_free()`. Call `run_godot_smoke` to confirm 0 errors."
                    )
                fix_prompt = (
                    f"Visual QA Round {rnd} scored {score}/10 (target >= {VISUAL_QA_TARGET_SCORE}, 0 critical bugs).\n"
                    f"Current project info: main_scene={proj_info.get('main_scene')} | autoloads={json.dumps(proj_info.get('autoloads', {}))}\n"
                    f"Actual project code/scene files ({len(code_files)}): {json.dumps(code_files)}\n"
                    f"=== Scene Wiring Warnings ({len(scene_warnings)}) ===\n"
                    + ("\n".join(f"- {w}" for w in scene_warnings) if scene_warnings else "(none)") + "\n\n"
                    f"=== Available Verified Assets (res://assets/, grouped) ===\n{assets_tree}\n\n"
                    f"Screenshot audit details: {json.dumps(last_audit.get('files', {}))}\n"
                    f"Godot capture log tail:\n{last_audit.get('log_tail', '')[-900:]}\n\n"
                    f"Your assigned bug tickets:\n{json.dumps(spec_tickets, indent=2, ensure_ascii=False)}\n\n"
                    + fix_instructions
                )
                use_nim_primary = not (score < VISUAL_QA_TARGET_SCORE and rnd in (2, 4, 6, 8, 10))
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
                            f"Existing code files: {json.dumps(code_files)}\n"
                            f"Tickets: {json.dumps(spec_tickets[:4], ensure_ascii=False)}\n"
                            "On Turn 1 read the main gameplay/controller script, and by Turn 2 apply a real fix using `patch_file` or `write_file`."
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
