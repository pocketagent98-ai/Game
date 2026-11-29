"""Atomic Single-File Godot 4.8 Game Builder with Compiler Gate & Escalation.

- Uses `antigravity` (`workflow_orchestrator`) to plan ordered atomic file tasks.
- Generates Godot 4.8 scripts/scenes using `gemma-4-31b` (core gameplay/physics/AI/shaders)
  and `gemma-4-26b` (UI/JSON/configs) with Fresh Code Shield RAG snippets (<2K tokens).
- Runs `godot --headless --path ./workspace/game --check-only` after every `.gd` file.
- Escalates to `gemini-3.8-flash` / `3.6-flash` / `3-flash` ONLY if Gemma 4 fails
  to repair a compile error after 2 attempts.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from studio_core.docs_rag import GODOT_4_8_SYSTEM_RULES, GodotDocsRAG
from studio_core.router import ModelRouter

logger = logging.getLogger("studio.builder")


class GameBuilder:
    """Generates, compiles, repairs, and polishes the Godot 4.8 game project."""

    def __init__(self, router: ModelRouter, docs_rag: GodotDocsRAG) -> None:
        self.router = router
        self.docs_rag = docs_rag

    @staticmethod
    def _strip_code_fences(raw: str) -> str:
        match = re.search(r"```(?:gdscript|gd|ini|json|tscn|glsl|gdshader)?\s*\n([\s\S]*?)```", raw)
        return match.group(1).strip() if match else raw.strip()

    @staticmethod
    def _res_to_local(res_path: str, game_dir: Path) -> Path:
        clean = res_path.replace("res://", "").lstrip("/")
        return game_dir / clean

    def write_project_godot(
        self,
        game_dir: Path,
        architecture: dict[str, Any],
        economy: dict[str, Any],
        levels: list[dict[str, Any]],
    ) -> None:
        game_dir.mkdir(parents=True, exist_ok=True)
        (game_dir / "data").mkdir(parents=True, exist_ok=True)
        (game_dir / "data" / "economy.json").write_text(json.dumps(economy, indent=2), encoding="utf-8")
        (game_dir / "data" / "levels.json").write_text(json.dumps(levels, indent=2), encoding="utf-8")

        title = str(architecture.get("game_title", "Autonomous Studio Game")).replace('"', "'")
        main_scene = str(architecture.get("main_scene", "res://scenes/ui/01_splash_screen.tscn"))
        autoloads = architecture.get("autoloads") or [
            {"name": "SaveManager", "path": "res://scripts/autoload/save_manager.gd"},
            {"name": "SceneFlow", "path": "res://scripts/autoload/scene_flow.gd"},
            {"name": "AudioManager", "path": "res://scripts/autoload/audio_manager.gd"},
        ]

        autoload_lines = [f'{a["name"]}="*{a["path"]}"' for a in autoloads if a.get("name") and a.get("path")]
        project_cfg = f"""config_version=5

[application]
config/name="{title}"
run/main_scene="{main_scene}"
config/features=PackedStringArray("4.8", "GL Compatibility")

[autoload]
{chr(10).join(autoload_lines)}

[display]
window/size/viewport_width=1280
window/size/viewport_height=720
window/stretch/mode="canvas_items"
window/stretch/aspect="expand"
window/handheld/orientation=0

[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
textures/vram_compression/import_etc2_astc=true
textures/vram_compression/astc_format=1
"""
        (game_dir / "project.godot").write_text(project_cfg, encoding="utf-8")

    def plan_atomic_tasks(self, file_tree: list[dict[str, Any]], genre: str) -> list[dict[str, Any]]:
        prompt = (
            f"Order these Godot 4.8 `{genre}` files for dependency-safe atomic generation "
            "(autoloads first, then core gameplay scripts, then 8 UI screens and scenes).\n"
            f"File tree:\n{json.dumps(file_tree, indent=2)}\n"
            'Return strict JSON: {"tasks": [{"path": "res://...", "role": "core|ui|config|scene", "description": "..."}]}'
        )
        try:
            raw, used = self.router.generate_text(
                pool_name="workflow_orchestrator",
                prompt=prompt,
                json_mode=True,
                temperature=0.1,
            )
            parsed = self.router.extract_json(raw)
            tasks = parsed.get("tasks", [])
            if isinstance(tasks, list) and tasks:
                logger.info("[Builder] Planned %d atomic tasks via %s", len(tasks), used)
                return tasks
        except Exception as exc:
            logger.warning("[Builder] Orchestrator ordering fallback (%s)", exc)
        return file_tree

    def _generate_single_file(
        self,
        task: dict[str, Any],
        genre: str,
        gdd_summary: str,
        available_assets: dict[str, Any],
        game_dir: Path,
    ) -> Path:
        res_path = str(task["path"])
        role = str(task.get("role", "core"))
        desc = str(task.get("description", ""))
        pool = "code_core" if role in ("core", "shader") else "code_ui_config"

        rag_context = self.docs_rag.query_context(f"{genre} {res_path} {desc}", top_k=4)
        prompt = (
            f"Generate the complete, production-ready Godot 4.8 file `{res_path}`.\n"
            f"Genre: {genre}\n"
            f"Purpose: {desc}\n"
            f"Available Assets:\n{json.dumps(available_assets, indent=2)[:1200]}\n"
            f"GDD Excerpt:\n{gdd_summary[:1800]}\n"
            "Output ONLY the raw file content inside a single code block. Zero placeholders."
        )
        raw, used = self.router.generate_text(
            pool_name=pool,
            prompt=prompt,
            system_instruction=rag_context,
            temperature=0.15,
        )
        content = self._strip_code_fences(raw)
        target = self._res_to_local(res_path, game_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content + "\n", encoding="utf-8")
        logger.info("[Builder] Wrote %s via %s", res_path, used)
        return target

    def _repair_script_with_gate(self, res_path: str, local_path: Path, game_dir: Path) -> bool:
        ok, output = self.docs_rag.check_script_compile(game_dir, script_rel_path=res_path)
        if ok:
            return True

        for attempt in range(1, 5):
            pool = "code_core" if attempt <= 2 else "escalation_coder"
            logger.warning(
                "[Builder] Compile error in %s (attempt %d -> pool %s)",
                res_path,
                attempt,
                pool,
            )
            current_code = local_path.read_text(encoding="utf-8")
            repair_prompt = (
                f"Fix the Godot 4.8 compiler error in `{res_path}`.\n"
                f"Compiler Output:\n{output[:1500]}\n\n"
                f"Current File:\n```gdscript\n{current_code[:3200]}\n```\n"
                "Return ONLY the corrected full GDScript file."
            )
            raw, used = self.router.generate_text(
                pool_name=pool,
                prompt=repair_prompt,
                system_instruction=GODOT_4_8_SYSTEM_RULES,
                temperature=0.1,
            )
            local_path.write_text(self._strip_code_fences(raw) + "\n", encoding="utf-8")
            ok, output = self.docs_rag.check_script_compile(game_dir, script_rel_path=res_path)
            if ok:
                logger.info("[Builder] Repaired %s via %s on attempt %d", res_path, used, attempt)
                return True
        logger.error("[Builder] Unresolved compile issue in %s: %s", res_path, output[:400])
        return False

    def build_project(
        self,
        blueprint: dict[str, Any],
        assets_report: dict[str, Any],
        workspace_dir: Path,
    ) -> dict[str, Any]:
        game_dir = workspace_dir / "game"
        self.write_project_godot(
            game_dir=game_dir,
            architecture=blueprint["architecture"],
            economy=blueprint["economy"],
            levels=blueprint["levels"],
        )

        gdd_path = workspace_dir / "design" / "GDD.md"
        gdd_summary = gdd_path.read_text(encoding="utf-8")[:3500] if gdd_path.is_file() else ""
        tasks = self.plan_atomic_tasks(blueprint.get("file_tree", []), blueprint["genre"])

        compiled_ok = 0
        failed_files: list[str] = []
        for task in tasks:
            res_path = str(task.get("path", ""))
            if not res_path.startswith("res://"):
                continue
            local_path = self._generate_single_file(
                task=task,
                genre=blueprint["genre"],
                gdd_summary=gdd_summary,
                available_assets=assets_report,
                game_dir=game_dir,
            )
            if res_path.endswith(".gd"):
                if self._repair_script_with_gate(res_path, local_path, game_dir):
                    compiled_ok += 1
                else:
                    failed_files.append(res_path)

        project_ok, project_log = self.docs_rag.check_script_compile(game_dir)
        return {
            "files_generated": len(tasks),
            "scripts_compiled_ok": compiled_ok,
            "failed_files": failed_files,
            "project_import_ok": project_ok,
            "project_check_log": project_log[-800:],
        }

    def apply_polish_patches(self, patches: list[dict[str, Any]], game_dir: Path) -> list[str]:
        updated: list[str] = []
        for patch in patches[:6]:
            res_path = str(patch.get("file", "")).strip()
            instructions = str(patch.get("instructions", "")).strip()
            if not res_path.startswith("res://") or not instructions:
                continue
            local_path = self._res_to_local(res_path, game_dir)
            existing = local_path.read_text(encoding="utf-8") if local_path.is_file() else ""
            pool = "code_ui_config" if "/ui/" in res_path else "code_core"
            prompt = (
                f"Apply this QA polish patch to Godot 4.8 file `{res_path}`:\n"
                f"Patch Instructions: {instructions}\n\n"
                f"Existing File:\n```\n{existing[:3200]}\n```\n"
                "Return ONLY the complete updated file."
            )
            raw, _ = self.router.generate_text(
                pool_name=pool,
                prompt=prompt,
                system_instruction=GODOT_4_8_SYSTEM_RULES,
                temperature=0.15,
            )
            local_path.parent.mkdir(parents=True, exist_ok=True)
            local_path.write_text(self._strip_code_fences(raw) + "\n", encoding="utf-8")
            if res_path.endswith(".gd"):
                self._repair_script_with_gate(res_path, local_path, game_dir)
            updated.append(res_path)
        return updated
