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
MAX_VISUAL_HEAL_ROUNDS = 7
MAX_SMOKE_HEAL_ROUNDS = 4

# Non-negotiable runtime contract between any generated Godot 4.8 game and the CI test harness
RUNTIME_INTERFACE_CONTRACT = """
MANDATORY GODOT 4.8 MOBILE STUDIO INTERFACE CONTRACT (apply to ANY game genre):
1. Engine & Mobile 60 FPS Lock:
   - `project.godot`: config_version=5, Godot 4.8, `renderer/rendering_method="gl_compatibility"`,
     `renderer/rendering_method.mobile="gl_compatibility"`, window 1280x720, stretch mode `canvas_items`, aspect `expand`.
   - `export_presets.cfg`: Android preset named `"Android"`, `architectures/arm64-v8a=true`, `architectures/armeabi-v7a=false`.
   - ZERO `BoxMesh` anywhere in `.gd` scripts — load real `.glb` 3D assets from `res://assets/models/`!
   - ZERO runtime `queue_free()` in active gameplay loops (use visibility toggle / object pooling).
   - Disable heavy post-FX (`ssao_enabled = false`, `ssr_enabled = false`, `sdfgi_enabled = false`).
   - Use `MultiMeshInstance3D` for repeated environment props; keep estimated draw calls < 100.
   - Include 5 Autoloads in `scripts/autoload/`: `save_manager.gd`, `locale_manager.gd`, `audio_manager.gd`, `economy_manager.gd`, `graphics_manager.gd`.
   - Support English (`en`) and Hindi (`hi`) via `OS.get_environment("SK_LOCALE")`.
   - GDScript 2.0 (Godot 4.8) syntax locks:
     * `class_name` MUST ONLY appear at the very top of a `.gd` file (NEVER inside a class body or inner class).
     * NEVER define a method named `tr()` (overrides native `Object.tr()` and fails to parse); use `translate_key()` or `t()`.
     * NEVER call `RenderingServer.viewport_set_shadow_atlas_size()` or non-existent `RenderingServer.environment_use_sky_fog`; configure shadow atlas via `get_viewport().positional_shadow_atlas_size` and sky/fog directly on `WorldEnvironment.environment`.
     * UI & Camera Composition Lock (ALL 4 states): (a) Home Showcase frames the 3D hero cleanly with legible title & CTA; (b) Upgrade/Shop uses a strict non-overlapping split layout (left 60% open 3D hero viewport, right 40% styled panel — NEVER overlap the 3D hero); (c) Live Gameplay keeps the center viewport unobstructed with compact corner HUD; (d) Victory/Result uses a full-screen dark translucent dimmer behind a centered high-contrast styled card + celebratory particles + unclipped hero framing.
     * NEVER call `set_input_as_handled()` directly on `self`/Node (use `get_viewport().set_input_as_handled()`).
     * NEVER call a Signal like a function (e.g. `ready()`); use `await ready` or connect signals properly.
     * In `SK_SCREENSHOT_AUDIT=1`: all 4 PNGs MUST be VISUALLY DISTINCT (different 3D camera/scene + different UI overlay for Home, Upgrade/Shop, Live Gameplay, and Victory/Result), awaiting >= 12 `process_frame` ticks after each state transition before calling `save_png()`. State 3 (`03_race_gameplay.png`) MUST show unobstructed active mid-action gameplay with NO result/defeat/pause popup; State 4 (`04_finish_celebration.png`) MUST explicitly showcase the VICTORY celebration state (1st place / level cleared, positive earned rewards, celebration particles) — NEVER a Defeat screen.
     * Any `CPUParticles3D` draw-pass mesh MUST use a colored/textured `StandardMaterial3D` with `transparency = BaseMaterial3D.TRANSPARENCY_ALPHA` and `billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES` (never opaque untextured white quads blocking the camera).
     * Ensure `MultiMeshInstance3D` is actively instantiated in the environment/track generator for repeated scenery props.
2. Automated CI Verification Hooks (MUST work cleanly under Xvfb software OpenGL):
   - When `OS.get_environment("SK_SMOKE_TEST") == "1"`: boot cleanly, run brief autoplay, print ONE line:
     `SK_TELEMETRY_JSON:{"cold_start_ms":..., "locale":"en|hi", "avg_fps":..., "track":{"estimated_draw_calls":...}, "audio":{"bgm_loaded":...,"sfx_loaded":...,"voice_loaded":...}, "boxmesh_hero_count":0, ...}`
   - When `OS.get_environment("SK_SCREENSHOT_AUDIT") == "1"`: deterministically visit all 4 core states
     (1: Home/Main Showcase -> `01_home_showroom.png`, 2: Upgrade/Customization/Shop -> `02_garage_upgrade.png`,
      3: Active Live Gameplay -> `03_race_gameplay.png`, 4: Victory/Celebration Result -> `04_finish_celebration.png`),
     wait several rendered frames per state, save each 1280x720 PNG into `OS.get_environment("SK_SCREENSHOT_DIR")`,
     print `SK_TELEMETRY_JSON:{...}`, and call `get_tree().quit(0)`.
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
            f"=== Verified Assets Count: {assets_listing.get('count', 0)} ===\n"
            f"Sample paths: {json.dumps(assets_listing.get('files', [])[:35])}\n\n"
            "Design a clean, modular 4-module production plan so our specialist agents build the entire game cleanly:\n"
            "1. Module 1 (`system_architect`): `project.godot` (MUST set `window/size/viewport_width=1280`, `window/size/viewport_height=720`, `window/stretch/mode=\"canvas_items\"`, `window/stretch/aspect=\"expand\"`, `renderer/rendering_method=\"gl_compatibility\"`, `renderer/rendering_method.mobile=\"gl_compatibility\"`), `export_presets.cfg`, all 5 autoloads "
            "(`save_manager.gd`, `locale_manager.gd`, `audio_manager.gd`, `economy_manager.gd`, `graphics_manager.gd`) PLUS a dedicated `AuditRunner` autoload (`scripts/autoloads/audit_runner.gd`) that automatically reads `SK_SCREENSHOT_AUDIT=1` & `SK_SCREENSHOT_DIR` on startup, switches cleanly through all 4 game states (Home, Upgrade/Garage, Active Gameplay, Result/Finish), saves exact 1280x720 PNGs (`01_home_showroom.png`, `02_garage_upgrade.png`, `03_race_gameplay.png`, `04_finish_celebration.png`), prints `SK_TELEMETRY_JSON:{...}`, and calls `get_tree().quit(0)`!\n"
            "2. Module 2 (`tech_vfx_artist`): 3D asset loader/assembler using real `.glb` bounds via `inspect_glb_bounds`, "
            "environment/world generator with PBR textures + HDRI + `MultiMeshInstance3D` + celebration VFX.\n"
            "3. Module 3 (`gameplay_engineer`): Core gameplay controller, physics/controls, AI/opponents, object pooling, "
            "progression, and automated `SK_SMOKE_TEST` / `SK_SCREENSHOT_AUDIT` / `SK_WALKTHROUGH` drivers.\n"
            "4. Module 4 (`ui_ux_audio`): Responsive mobile UI screens (Home, Upgrade/Shop, Settings with CREDITS.md, "
            "HUD, Pause, Victory/Result) + `scenes/main.tscn` + `scripts/main_controller.gd` wiring everything together.\n\n"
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

            existing = tool_belt.list_files(".", max_entries=120)
            is_last_mod = (mod == plan.get("modules", [])[-1])
            integration_note = (
                "\n5. CRITICAL FINAL INTEGRATION CHECK: Read `project.godot` and the configured `run/main_scene` — "
                "NEVER leave a placeholder label or empty dark screen! Ensure the main scene instantiates and renders "
                "the live 3D environment (`WorldEnvironment` + `DirectionalLight3D` + active `Camera3D` + real `.glb` models + PBR ground/sky) "
                "and full styled UI HUD for ALL 4 states (`HOME`, `UPGRADE/GARAGE`, `GAMEPLAY`, `RESULT/FINISH`), and verify "
                "`AuditRunner` switches between all 4 distinct visual states (waiting >= 8 rendered frames per state) before capturing each 1280x720 PNG."
                if is_last_mod else ""
            )
            task_prompt = (
                f"Execute Module `{mod_id}` ({mod_name}) for `{title}` ({genre}).\n\n"
                f"Target files to create/complete: {json.dumps(targets)}\n"
                f"Requirements:\n- " + "\n- ".join(str(r) for r in reqs) + "\n\n"
                f"Acceptance Tests:\n- " + "\n- ".join(str(t) for t in tests) + "\n\n"
                f"Current project files (sample): {json.dumps(existing.get('files', [])[:80])}\n\n"
                f"=== stage2_master_bridge.json (excerpt) ===\n{bridge_compact}\n\n"
                f"=== blueprint.json (excerpt) ===\n{bp_compact}\n\n"
                "EFFICIENCY & QUALITY INSTRUCTIONS:\n"
                "1. Use `write_files_batch` to write ALL target files for this module in 1–2 tool calls (do NOT waste turns writing 1 file per turn!).\n"
                "2. If working with 3D `.glb` models, call `inspect_glb_bounds` on 1 sample `.glb` if needed.\n"
                "3. Write complete, production-grade Godot 4.8 GDScript 2.0 files (ZERO `BoxMesh`, ZERO `queue_free()` in gameplay loops, strict typed GDScript).\n"
                "4. Do NOT call `run_godot_import` inside modules 1–3 (full import/smoke runs automatically after module 4). Once all target files are written, reply with DONE."
                + integration_note
            )

            logger.info("[Phase B] Starting %s via %s (skills=%s)", mod_id, spec["ccgs_files"], spec["selected_skills"])
            sess = self.dsh.run_agent_session(
                session_name=f"phase_b_{mod_id}",
                specialist_label=",".join(spec["ccgs_files"]),
                system_prompt=spec["system_prompt"],
                task_prompt=task_prompt,
                tool_belt=tool_belt,
                max_turns=8,
                prefer_nim=True,
            )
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
                "Use `read_file` on the failing scripts, fix every parse/type/runtime error via `patch_file` or `write_file`, "
                "then call `run_godot_import` and `run_godot_smoke` to confirm 0 errors."
            )
            self.dsh.run_agent_session(
                session_name=f"phase_b_smoke_heal_{smoke_heal_rounds}",
                specialist_label=",".join(heal_spec["ccgs_files"]),
                system_prompt=heal_spec["system_prompt"],
                task_prompt=heal_prompt,
                tool_belt=tool_belt,
                max_turns=12,
                prefer_nim=True,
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

        code_files = [f for f in (project_files or []) if f.endswith((".gd", ".tscn", "project.godot"))][:60]
        prompt = (
            f"You are an HONEST, strict AAA Mobile Game Visual QA Critic auditing Round {round_idx} "
            f"for `{plan.get('game_title', 'Game')}` ({plan.get('genre', '3d')}).\n"
            f"Actual project code/scene files: {json.dumps(code_files)}\n"
            "EVERY ticket MUST set `target_file` to a non-empty exact path from that list (NEVER empty string)!\n"
            "Inspect all 4 real rendered 1280x720 screenshots carefully.\n"
            "Check for:\n"
            "- Floating or misaligned 3D objects, detached parts, Z-fighting, or BoxMesh primitives\n"
            "- Black/empty screens, broken lighting, missing PBR textures, or clipped cameras\n"
            "- Overlapping/unreadable UI text, crowded HUD blocking gameplay, or broken proportions\n"
            "- Missing visual polish, weak framing, or unconvincing celebration/result screen\n\n"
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
        for model in ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-3.5-flash-lite"):
            try:
                url = f"{GEMINI_API_BASE}/{model}:generateContent?key={api_key}"
                payload = {
                    "contents": [{"role": "user", "parts": parts}],
                    "systemInstruction": {"parts": [{"text": qa_spec["system_prompt"][:3000]}]},
                    "generationConfig": {"temperature": 0.15, "maxOutputTokens": 2048},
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
                    return parsed
            except Exception as exc:
                last_err = f"{model}: {exc}"
                logger.warning("[Phase C Vision Critic] %s failed: %s", model, last_err)
                time.sleep(1.5)

        # Honest Multimodal Vision Fallback via NVIDIA NIM (30 RPM free tier) when Gemini hits 429/503
        nim_key = os.environ.get("NVIDIA_API_KEY", "").strip()
        if nim_key:
            nim_content: list[dict[str, Any]] = []
            for fn in attached:
                fp = screenshots_dir / fn
                b64 = base64.b64encode(fp.read_bytes()).decode("ascii")
                nim_content.append({"type": "text", "text": f"Screenshot `{fn}`:"})
                nim_content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
            nim_content.append({"type": "text", "text": prompt})
            for vmodel in ("nvidia/nemotron-3.5-super-vl-120b-a12b", "google/gemma-3-12b-it"):
                try:
                    nim_payload = {
                        "model": vmodel,
                        "messages": [
                            {"role": "system", "content": qa_spec["system_prompt"][:2500]},
                            {"role": "user", "content": nim_content},
                        ],
                        "temperature": 0.15,
                        "max_tokens": 2048,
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
                        return parsed
                except Exception as exc:
                    last_err = f"nim:{vmodel}: {exc}"
                    logger.warning("[Phase C Vision Critic] nim:%s failed: %s", vmodel, last_err)
                    time.sleep(2.0)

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
        best_score = -1.0
        best_audit: dict[str, Any] = {}
        best_verdict: dict[str, Any] = {}
        snap_root = Path(tempfile.mkdtemp(prefix="sk_phase_c_best_"))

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
            proj_listing = tool_belt.list_files(".", max_entries=160).get("files", [])
            last_verdict = self._judge_4_screenshots_multimodal(
                tool_belt.screenshots_dir, plan, rnd, project_files=proj_listing
            )
            history.append({
                "round": rnd,
                "capture_ok": bool(last_audit.get("all_valid")),
                "capture_errors": last_audit.get("errors", [])[:6],
                "verdict": last_verdict,
            })

            score = float(last_verdict.get("overall_score", 0.0))
            crit = int(last_verdict.get("critical_bug_count", 1))
            logger.info("[Phase C Round %d/%d] Score=%.2f/10 | critical_bugs=%d", rnd, max_rounds, score, crit)

            judge_failed = str(last_verdict.get("judge_model", "")) == "failed"
            is_clean = (not judge_failed) and bool(last_audit.get("all_valid")) and bool(last_audit.get("all_distinct", True)) and not bool(last_audit.get("errors"))
            if (is_clean and score >= best_score) or (best_score < 0.0 and not judge_failed):
                best_score = score
                best_audit = dict(last_audit)
                best_verdict = dict(last_verdict)
                _save_best_snapshot()
            elif (not judge_failed) and best_score > score + 0.5:
                logger.warning("[Phase C Round %d] Regression detected (%.2f < best %.2f) — restoring best snapshot!", rnd, score, best_score)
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
                    "target_file": "scripts/main_controller.gd",
                    "issue": "; ".join(last_audit.get("errors", [])[:5]),
                    "fix_instruction": "Fix runtime/script errors so all 4 screenshots render cleanly.",
                }]

            # If catastrophic blank/placeholder render (score < 3.0), consolidate all tickets
            # under a single Lead Technical Director session so scene wiring isn't fragmented.
            by_spec: dict[str, list[dict[str, Any]]] = {}
            if score < 5.0 or not last_audit.get("all_distinct", True) or last_audit.get("errors"):
                by_spec["system_architect"] = list(tickets)
                if last_audit.get("errors"):
                    by_spec["system_architect"].append({
                        "id": f"R{rnd}_GODOT_ERRORS",
                        "severity": "critical",
                        "screen": "all",
                        "responsible_specialist": "system_architect",
                        "target_file": "scripts/autoloads/audit_runner.gd",
                        "issue": "Godot runtime/parse or duplicate screenshot errors: " + "; ".join(last_audit.get("errors", [])[:5]),
                        "fix_instruction": "Fix every GDScript parse/runtime error first, then ensure AuditRunner transitions through 4 visually distinct 3D+UI states (awaiting >= 12 process_frame ticks per state) before saving each PNG.",
                    })
            else:
                for tk in tickets:
                    skey = str(tk.get("responsible_specialist") or "tech_vfx_artist")
                    by_spec.setdefault(skey, []).append(tk)

            code_files = [f for f in proj_listing if f.endswith((".gd", ".tscn", "project.godot"))][:60]
            for skey, spec_tickets in by_spec.items():
                spec = self._compose_specialist_system_prompt(
                    skey,
                    "Fix visual QA bug tickets in Godot 4.8: " + "; ".join(str(t.get("issue", "")) for t in spec_tickets[:3]),
                    genre,
                )
                proj_info = tool_belt.godot_mcp_inspect("project_info")
                if score < 5.0 or not last_audit.get("all_distinct", True) or last_audit.get("errors"):
                    fix_instructions = (
                        "INSTRUCTIONS (CRITICAL RECOVERY):\n"
                        "1. Read `project.godot`, the `run/main_scene` file, and `AuditRunner` with `read_file` to fix all GDScript parse/runtime errors and viewport rendering issues.\n"
                        "2. Wire the real 3D scenes (`WorldEnvironment` + `DirectionalLight3D` + active `Camera3D` + real `.glb` models from `res://assets/models/` + PBR environment/track) and styled UI HUD for ALL 4 states (`HOME`, `UPGRADE/GARAGE`, `GAMEPLAY`, `RESULT/FINISH`). Remove any placeholder/debug label!\n"
                        "3. Ensure `AuditRunner` switches between all 4 distinct states (waiting >= 12 rendered frames per state) before capturing each 1280x720 PNG into `SK_SCREENSHOT_DIR` and calling `get_tree().quit(0)`.\n"
                        "4. Enforce ZERO `BoxMesh` and ZERO runtime `queue_free()`. Call `run_godot_smoke` to confirm 0 errors."
                    )
                else:
                    fix_instructions = (
                        "INSTRUCTIONS (VISUAL QA POLISH TO >= 8.5/10 & 0 CRITICAL BUGS):\n"
                        "1. Read the exact `target_file` scripts listed in your tickets (or the UI/camera controller scripts from `code_files`) with `read_file`.\n"
                        "2. Fix EVERY critical and major visual defect directly via `patch_file` or `write_files_batch`:\n"
                        "   - For Upgrade/Shop overlap: enforce a clean split layout (left 60% open 3D hero viewport, right 40% styled panel with zero overlap over the 3D model).\n"
                        "   - For Victory/Result screen: add a full-screen dark translucent backdrop behind a centered high-contrast styled result card (title, rewards, stats, buttons), add celebratory particles, and pull the camera back slightly so the 3D hero is cleanly framed without clipping edges.\n"
                        "   - Preserve all 4 distinct states and working 3D rendering.\n"
                        "3. Enforce ZERO `BoxMesh` and ZERO runtime `queue_free()`. Call `run_godot_smoke` to confirm 0 errors."
                    )
                fix_prompt = (
                    f"Visual QA Round {rnd} scored {score}/10 (target >= {VISUAL_QA_TARGET_SCORE}, 0 critical bugs).\n"
                    f"Current project info: main_scene={proj_info.get('main_scene')} | autoloads={json.dumps(proj_info.get('autoloads', {}))}\n"
                    f"Actual project code/scene files: {json.dumps(code_files)}\n"
                    f"Godot capture log tail:\n{last_audit.get('log_tail', '')[-900:]}\n\n"
                    f"Your assigned bug tickets:\n{json.dumps(spec_tickets, indent=2, ensure_ascii=False)}\n\n"
                    + fix_instructions
                )
                self.dsh.run_agent_session(
                    session_name=f"phase_c_r{rnd}_{skey}",
                    specialist_label=",".join(spec["ccgs_files"]),
                    system_prompt=spec["system_prompt"],
                    task_prompt=fix_prompt,
                    tool_belt=tool_belt,
                    max_turns=16 if score < 3.0 else 12,
                    prefer_nim=True,
                )

        finally:
            if best_score > float(last_verdict.get("overall_score", -1.0)):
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
