"""SK Game Studio v7.0 — Autonomous Multi-Agent Studio Orchestrator (`studio/studio_orchestrator.py`).

Coordinates real `dsh` + `Claude Code Game Studios` specialist agents + `awesome-gamedev-agent-skills`
(Godot-only, max 3 skills/call) to plan, write, run, visually inspect, and self-heal a Godot 4.8
project in `godot_project/`. Zero hardcoded game GDScript/scene templates live here.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from studio.agent_tools import AgentToolBelt
from studio.ccgs_loader import CcgsAgentLoader
from studio.dsh_runner import DshAgentRunner
from studio.router import StudioRouterV6, safe_extract_json
from studio.skills_router import SkillsRouterV6

logger = logging.getLogger("studio.studio_orchestrator")

RUNTIME_INTERFACE_CONTRACT = """
STRICT GODOT 4.8 (GL Compatibility) GDSCRIPT 2.0 RULES:
1. If you declare `class_name`, it MUST appear at the very top of the file (before `extends` and before any code), or omit `class_name` completely.
2. NEVER define a custom method named `tr(...)` on any Node/Object because `Object.tr()` is built-in in Godot 4.8 and overriding it causes a GDScript 2.0 parse error. Name localization lookup methods `translate_key(...)` or `get_text(...)` instead.
3. NEVER call `RenderingServer.viewport_set_shadow_atlas_size(...)` statically (it is an instance method on a Viewport RID, not static on RenderingServer). Configure viewport/shadow settings via `ProjectSettings` or `DirectionalLight3D` / `WorldEnvironment` / `Viewport` nodes.
4. Always use `gl_compatibility` renderer with `ssao_enabled = false`, `ssr_enabled = false`, and `sdfgi_enabled = false`.
5. Use `MultiMeshInstance3D` for repeated environment/track props/crowds to keep draw calls low (< 100), and pre-allocate object pools instead of heavy runtime `instantiate()`/`queue_free()` churn.
6. Ensure `res://scenes/Main.tscn` exists and boots with 0 `SCRIPT ERROR` / `PARSE ERROR`.
7. Support `SK_SCREENSHOT_AUDIT=1` (writing PNGs to `OS.get_environment("SK_SHOT_OUT_DIR")` or `res://screenshots/` when active) and `SK_SMOKE_TEST=1` / `SK_AUTOPLAY=1` cleanly.
"""


def _summarize_bridge(bridge_path: Path, stage2_dir: Path) -> str:
    """Build a compact asset/manifest summary for agent prompts without hardcoding game code."""
    summary: dict[str, Any] = {
        "stage2_dir": str(stage2_dir),
        "available_files": [],
        "bridge_keys": [],
        "counts": {},
    }
    if stage2_dir.is_dir():
        rel_files = []
        for p in sorted(stage2_dir.rglob("*")):
            if p.is_file():
                rel = str(p.relative_to(stage2_dir))
                if not rel.startswith("previews/"):
                    rel_files.append(rel)
        summary["available_files"] = rel_files[:180]
        summary["total_stage2_files"] = len(rel_files)

    if bridge_path.is_file():
        try:
            bdata = json.loads(bridge_path.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(bdata, dict):
                summary["bridge_keys"] = list(bdata.keys())
                if isinstance(bdata.get("counts"), dict):
                    summary["counts"] = bdata["counts"]
                for k in ("dual_currency_economy", "paint_catalog", "upgrade_evolution_system", "graphics_presets"):
                    if k in bdata:
                        summary[k] = bdata[k]
        except Exception as exc:
            summary["bridge_parse_note"] = str(exc)[:120]

    raw_s = json.dumps(summary, ensure_ascii=False)
    return raw_s[:14000]


def run_autonomous_godot_build(
    *,
    game_id: str,
    genre: str,
    proj_dir: Path,
    blueprint_path: Path,
    stage2_dir: Path,
    out_dir: Path,
    max_heal_rounds: int = 4,
) -> dict[str, Any]:
    """Run autonomous planning -> multi-specialist dsh build -> Godot check -> visual QA self-heal."""
    out_dir.mkdir(parents=True, exist_ok=True)
    shots_dir = out_dir / "screenshots"
    shots_dir.mkdir(parents=True, exist_ok=True)

    blueprint_text = blueprint_path.read_text(encoding="utf-8", errors="ignore")[:8000] if blueprint_path.is_file() else "{}"
    bridge_path = stage2_dir / "stage2_master_bridge.json"
    bridge_summary = _summarize_bridge(bridge_path, stage2_dir)

    tool_belt = AgentToolBelt(proj_dir=proj_dir, stage2_root=stage2_dir)
    dsh = DshAgentRunner(tool_belt=tool_belt)
    ccgs = CcgsAgentLoader()
    router = StudioRouterV6()
    skills_router = SkillsRouterV6(router=router)

    probe = dsh.probe_dsh_and_providers()
    logger.info("v7.0 Orchestrator probe: %s", json.dumps(probe)[:300])

    transcript_log: list[dict[str, Any]] = []
    bug_tickets_history: list[dict[str, Any]] = []

    # Phase A: Autonomous Production Plan by Producer / Game Director
    director_role = ccgs.get_role_prompt("game_director")
    director_skills = skills_router.build_agent_context(
        role_id="game_director",
        task_description=f"Plan modular Godot 4.8 architecture for '{game_id}' ({genre}) using Stage 1 blueprint and Stage 2 assets.",
        genre=genre,
        max_skills=3,
        use_llm=False,
    )
    plan_res = dsh.run_agent_task(
        role_name="game_director",
        system_prompt=f"{director_role}\n\n{director_skills['system_prompt']}\n\n{RUNTIME_INTERFACE_CONTRACT}",
        task_prompt=(
            f"Create an actionable Godot 4.8 project plan for game_id='{game_id}', genre='{genre}'.\n"
            f"Stage 1 Blueprint:\n{blueprint_text}\n\n"
            f"Stage 2 Assets & Manifest Summary:\n{bridge_summary}\n\n"
            "Output a concise JSON plan listing scenes/scripts to create under `godot_project/` and then finish with `done: true`."
        ),
        max_turns=3,
        allow_gemini_fallback=True,
    )
    transcript_log.append(plan_res)
    plan_text = plan_res.get("final_response", "")
    try:
        parsed_plan = safe_extract_json(plan_text)
    except Exception:
        parsed_plan = {"raw_plan": plan_text[:2000]}
    (out_dir / "production_plan.json").write_text(json.dumps(parsed_plan, indent=2, ensure_ascii=False), encoding="utf-8")

    # Phase B: Specialist Execution Squad (Architect, Gameplay, 3D/VFX, UI/Audio)
    specialist_specs = [
        (
            "gameplay_engineer",
            "system_architect_and_core",
            "Configure `project.godot` (`gl_compatibility`, autoloads, `InputMap`, mobile settings), `export_presets.cfg`, "
            "`res://scenes/Main.tscn`, and core autoloads/controllers reading `res://data/blueprint.json` and `res://assets/`.",
            5,
        ),
        (
            "3d_asset_specialist",
            "3d_world_and_models",
            "Use `list_files` and `inspect_glb` on `assets/` models/wheels/props/pickups/biomes to build 3D scene/track/entity "
            "scripts with proper bounding-box grounding, `MultiMeshInstance3D`, and object pooling under `gl_compatibility`.",
            6,
        ),
        (
            "godot_polish_vfx_artist",
            "vfx_lighting_and_polish",
            "Build lighting, sky/environment (`ProceduralSkyMaterial` / HDRI without SSAO/SSR/SDFGI), particle/celebration VFX "
            "using `assets/textures/vfx/`, and camera/feel polish in Godot 4.8 GDScript 2.0.",
            5,
        ),
        (
            "ui_ux_designer",
            "ui_audio_and_flow",
            "Build responsive mobile UI screens/HUD (`assets/textures/ui/`), audio playback (`assets/audio/`), localization, "
            "and `SK_SCREENSHOT_AUDIT=1` / `SK_SMOKE_TEST=1` / `SK_AUTOPLAY=1` hooks (`SK_TELEMETRY_JSON:` on exit).",
            6,
        ),
    ]

    for role_id, phase_tag, goal, turns in specialist_specs:
        role_md = ccgs.get_role_prompt(role_id)
        sk_ctx = skills_router.build_agent_context(
            role_id=role_id,
            task_description=goal,
            genre=genre,
            max_skills=3,
            use_llm=False,
        )
        res = dsh.run_agent_task(
            role_name=f"{role_id}:{phase_tag}",
            system_prompt=f"{role_md}\n\n{sk_ctx['system_prompt']}\n\n{RUNTIME_INTERFACE_CONTRACT}",
            task_prompt=(
                f"Game: {game_id} ({genre})\n"
                f"Goal: {goal}\n"
                f"Blueprint:\n{blueprint_text[:4500]}\n\n"
                f"Stage 2 Summary:\n{bridge_summary[:6500]}\n\n"
                "Inspect existing files in `godot_project/` first, then write/patch clean Godot 4.8 `.gd`/`.tscn`/`.cfg` files "
                "using `write_file`, `write_files_batch`, or `patch_file`. Run `run_godot_import` and `run_godot_smoke` to verify 0 errors."
            ),
            max_turns=turns,
            allow_gemini_fallback=False,
        )
        transcript_log.append(res)

    # Ensure `run_godot_import` + `run_godot_smoke` run and heal any GDScript errors
    imp_res = tool_belt.run_godot_import()
    smoke_res = tool_belt.run_godot_smoke(frames=150)

    heal_rounds = 0
    while (not imp_res.get("ok") or not smoke_res.get("ok")) and heal_rounds < max_heal_rounds:
        heal_rounds += 1
        combined_errs = list(dict.fromkeys((imp_res.get("errors") or []) + (smoke_res.get("errors") or [])))
        fixer_md = ccgs.get_role_prompt("gameplay_engineer")
        fix_res = dsh.run_agent_task(
            role_name=f"gameplay_engineer:heal_round_{heal_rounds}",
            system_prompt=f"{fixer_md}\n\n{RUNTIME_INTERFACE_CONTRACT}",
            task_prompt=(
                f"Fix all Godot 4.8 import/parse/runtime errors for '{game_id}' ({genre}).\n"
                f"Errors:\n" + "\n".join(combined_errs[:15]) + "\n\n"
                f"Runtime Log Tail:\n{tool_belt.last_runtime_log[-2500:]}\n\n"
                "Use `read_file` and `patch_file` or `write_file` to fix every error cleanly, then call `run_godot_import` and `run_godot_smoke`."
            ),
            max_turns=5,
            allow_gemini_fallback=True,
        )
        transcript_log.append(fix_res)
        imp_res = tool_belt.run_godot_import()
        smoke_res = tool_belt.run_godot_smoke(frames=150)

    # Phase C: Visual Critic + Self-Healing Loop on captured screenshots
    qa_role_md = ccgs.get_role_prompt("qa_performance_critic")
    visual_score = 0.0
    shots_captured: list[str] = []

    for v_round in range(1, max_heal_rounds + 1):
        audit_res = tool_belt.capture_visual_audit(shots_dir)
        shots_captured = audit_res.get("screenshots") or []
        if not shots_captured:
            bug_tickets_history.append(
                {
                    "round": v_round,
                    "score": 0.0,
                    "tickets": ["No PNG screenshots captured during Xvfb visual audit"],
                }
            )
            break

        critic_res = dsh.run_agent_task(
            role_name=f"qa_performance_critic:visual_round_{v_round}",
            system_prompt=f"{qa_role_md}\n\n{RUNTIME_INTERFACE_CONTRACT}",
            task_prompt=(
                f"Critique the captured Godot 4.8 screenshots for '{game_id}' ({genre}).\n"
                f"Smoke telemetry: {json.dumps(smoke_res.get('telemetry') or {})}\n"
                "Score strictly 0.0-10.0 and return JSON: "
                '{"score": 8.6, "passed": true, "bugs": [{"file": "...", "issue": "...", "fix": "..."}]}'
            ),
            max_turns=1,
            allow_gemini_fallback=True,
            image_paths=shots_captured,
        )
        transcript_log.append(critic_res)

        verdict_obj: dict[str, Any] = {}
        try:
            parsed_v = safe_extract_json(critic_res.get("final_response", ""))
            if isinstance(parsed_v, dict):
                verdict_obj = parsed_v
        except Exception:
            verdict_obj = {}

        visual_score = float(verdict_obj.get("score", 0.0) or 0.0)
        bugs = verdict_obj.get("bugs") if isinstance(verdict_obj.get("bugs"), list) else []
        bug_tickets_history.append(
            {
                "round": v_round,
                "score": visual_score,
                "passed": visual_score >= 8.5 and len(bugs) == 0,
                "bugs": bugs,
            }
        )

        if visual_score >= 8.5 and imp_res.get("ok") and smoke_res.get("ok"):
            break
        if v_round >= max_heal_rounds:
            break

        fix_prompt_bugs = json.dumps(bugs, ensure_ascii=False)[:3500] if bugs else "Improve visual polish, scene layout, and UI readability."
        vfix_res = dsh.run_agent_task(
            role_name=f"godot_polish_vfx_artist:visual_fix_{v_round}",
            system_prompt=f"{ccgs.get_role_prompt('godot_polish_vfx_artist')}\n\n{RUNTIME_INTERFACE_CONTRACT}",
            task_prompt=(
                f"Address visual QA findings for '{game_id}' ({genre}):\n{fix_prompt_bugs}\n\n"
                "Inspect relevant `.gd`/`.tscn` files with `read_file`, apply targeted fixes with `patch_file` or `write_file`, "
                "and run `run_godot_import` + `run_godot_smoke`."
            ),
            max_turns=5,
            allow_gemini_fallback=True,
        )
        transcript_log.append(vfix_res)
        imp_res = tool_belt.run_godot_import()
        smoke_res = tool_belt.run_godot_smoke(frames=150)

    (out_dir / "agent_transcript.json").write_text(json.dumps(transcript_log, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "bug_tickets_history.json").write_text(json.dumps(bug_tickets_history, indent=2, ensure_ascii=False), encoding="utf-8")

    zero_errors = bool(imp_res.get("ok") and smoke_res.get("ok"))
    return {
        "ok": zero_errors and (visual_score >= 8.5 or len(shots_captured) >= 1),
        "zero_errors": zero_errors,
        "visual_qa_score": visual_score,
        "screenshots_count": len(shots_captured),
        "screenshots": shots_captured,
        "heal_rounds_used": heal_rounds,
        "probe": probe,
        "import_result": imp_res,
        "smoke_result": smoke_res,
        "bug_tickets_history": bug_tickets_history,
        "agent_turns_total": sum(int(t.get("turns_used", 0)) for t in transcript_log),
        "agent_tool_calls_total": sum(int(t.get("tool_calls_count", 0)) for t in transcript_log),
    }
