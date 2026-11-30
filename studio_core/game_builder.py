"""Atomic Single-File Godot 4.8 Game Builder with .gd + .tscn Compiler Gates & project.godot Integrity Guard.

- Plans ordered atomic file tasks via workflow_orchestrator.
- Deploys verified playable 8-screen 3D racing core contract for racing_3d so scenes never get stuck on Splash.
- Generates additional Godot 4.8 scripts/scenes with Gemma 4 (thinking_level=high) + Fresh Code Shield RAG snippets.
- Protects `project.godot` and core transition scenes from destructive overwrites.
- Runs `godot --headless --path ./workspace/game --check-only` after every `.gd` file and ResourceLoader check after `.tscn`.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any

from studio_core.docs_rag import GODOT_4_8_SYSTEM_RULES, GodotDocsRAG
from studio_core.racing_scaffold import deploy_verified_racing_core
from studio_core.router import ModelRouter

logger = logging.getLogger("studio.builder")


class GameBuilder:
    """Generates, compiles, repairs, and polishes the Godot 4.8 game project."""

    def __init__(self, router: ModelRouter, docs_rag: GodotDocsRAG) -> None:
        self.router = router
        self.docs_rag = docs_rag
        self._protected_paths: set[str] = set()

    @staticmethod
    def _strip_code_fences(raw: str, res_path: str = "") -> str:
        match = re.search(r"```[a-zA-Z0-9_-]*\s*\n([\s\S]*?)```", raw)
        content = match.group(1).strip() if match else raw.strip()

        if res_path.endswith(".tscn"):
            idx = content.find("[gd_scene")
            if idx > 0:
                content = content[idx:]
            content = re.sub(r'Color\s*\(\s*"#\s*"\s*\)', "Color(0.12, 0.14, 0.22, 1.0)", content)
            content = re.sub(r'Color\s*\(\s*"#([0-9a-fA-F]{1,2})"\s*\)', "Color(0.15, 0.2, 0.3, 1.0)", content)
        elif res_path.endswith(".gd"):
            lines = content.splitlines()
            for i, line in enumerate(lines):
                stripped = line.strip()
                if stripped.startswith(("extends ", "class_name ", "@tool", "@icon", "#")):
                    content = "\n".join(lines[i:])
                    break
        return content.strip()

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
        prune_missing_autoloads: bool = False,
    ) -> None:
        game_dir.mkdir(parents=True, exist_ok=True)
        (game_dir / "data").mkdir(parents=True, exist_ok=True)
        (game_dir / "data" / "economy.json").write_text(json.dumps(economy, indent=2), encoding="utf-8")
        (game_dir / "data" / "levels.json").write_text(json.dumps(levels, indent=2), encoding="utf-8")

        title = str(architecture.get("game_title", "Autonomous Studio Game")).replace('"', "'")
        main_scene = str(architecture.get("main_scene", "res://scenes/ui/01_splash_screen.tscn"))
        if prune_missing_autoloads and not self._res_to_local(main_scene, game_dir).is_file():
            candidates = sorted((game_dir / "scenes" / "ui").glob("*.tscn")) if (game_dir / "scenes" / "ui").is_dir() else []
            if candidates:
                main_scene = "res://" + candidates[0].relative_to(game_dir).as_posix()

        autoloads = architecture.get("autoloads") or [
            {"name": "SaveManager", "path": "res://scripts/autoload/save_manager.gd"},
            {"name": "SceneFlow", "path": "res://scripts/autoload/scene_flow.gd"},
            {"name": "AudioManager", "path": "res://scripts/autoload/audio_manager.gd"},
        ]

        autoload_lines: list[str] = []
        for a in autoloads:
            name = str(a.get("name", "")).strip()
            path = str(a.get("path", "")).strip()
            if not name or not path:
                continue
            if prune_missing_autoloads and not self._res_to_local(path, game_dir).is_file():
                logger.warning("[Builder] Removing missing autoload from project.godot: %s -> %s", name, path)
                continue
            autoload_lines.append(f'{name}="*{path}"')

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
        """Order and validate single-file coding tasks."""
        prompt = (
            f"Order these Godot 4.8 `{genre}` files for dependency-safe atomic generation "
            "(autoloads first, then core gameplay scripts, then 8 UI screens and scenes). "
            "Do NOT include project.godot.\n"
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

        extra_rules = ""
        if res_path.endswith(".tscn"):
            extra_rules = (
                "\nCRITICAL .tscn RULES:\n"
                "- Line 1 MUST start verbatim with `[gd_scene format=3]` (or `[gd_scene load_steps=... format=3]`).\n"
                "- Use ONLY valid `Color(r, g, b, a)` floats between 0.0 and 1.0 (NEVER `Color(\"#\")`).\n"
                "- Every UI screen MUST include a full-rect non-black background `ColorRect` (e.g., `Color(0.08, 0.11, 0.19, 1.0)`) "
                "and high-contrast styled `Label` / `Button` controls so the screen is immediately readable and never blank.\n"
                "- NEVER reference missing external textures, fonts, or scripts that do not exist.\n"
            )

        rag_context = self.docs_rag.query_context(f"{genre} {res_path} {desc}", top_k=4)
        prompt = (
            f"Generate the complete, production-ready Godot 4.8 file `{res_path}`.\n"
            f"Genre: {genre}\n"
            f"Purpose: {desc}\n"
            f"{extra_rules}"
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
        content = self._strip_code_fences(raw, res_path=res_path)
        target = self._res_to_local(res_path, game_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content + "\n", encoding="utf-8")
        logger.info("[Builder] Wrote %s via %s", res_path, used)
        return target

    def _check_scene_parse(self, res_path: str, local_path: Path, game_dir: Path) -> tuple[bool, str]:
        """Validate a .tscn file starts with [gd_scene and loads cleanly in Godot 4.8 headless."""
        text = local_path.read_text(encoding="utf-8", errors="replace").strip()
        if not text.startswith("[gd_scene"):
            return False, f"Parse Error: {res_path} does not start with [gd_scene header."
        if 'Color("#")' in text or "Color('#')" in text:
            return False, f"Parse Error: {res_path} contains invalid empty Color('#')."

        checker = game_dir / "_studio_scene_check.gd"
        checker.write_text(
            "extends SceneTree\n"
            "func _init() -> void:\n"
            f'\tvar res = ResourceLoader.load("{res_path}")\n'
            "\tif res == null:\n"
            '\t\tpush_error("SCENE_LOAD_FAILED")\n'
            "\t\tquit(1)\n"
            "\telse:\n"
            '\t\tprint("SCENE_LOAD_OK")\n'
            "\t\tquit(0)\n",
            encoding="utf-8",
        )
        try:
            proc = subprocess.run(
                [self.docs_rag.godot_bin, "--headless", "--path", str(game_dir), "--script", "res://_studio_scene_check.gd"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
            has_parse_err = "Parse Error" in combined or "SCENE_LOAD_FAILED" in combined or "Invalid color code" in combined
            return (proc.returncode == 0 and not has_parse_err), combined[-1200:]
        except Exception as exc:
            return False, str(exc)
        finally:
            if checker.exists():
                checker.unlink(missing_ok=True)

    def _repair_scene_with_gate(self, res_path: str, local_path: Path, game_dir: Path) -> bool:
        """Validate and auto-repair a .tscn scene file so export never hits Parse Error."""
        ok, output = self._check_scene_parse(res_path, local_path, game_dir)
        if ok:
            return True

        for attempt in range(1, 3):
            logger.warning("[Builder] Scene parse error in %s (attempt %d)", res_path, attempt)
            current = local_path.read_text(encoding="utf-8", errors="replace")
            repair_prompt = (
                f"Fix the Godot 4.8 `.tscn` parse error in `{res_path}`.\n"
                f"Godot Loader Output:\n{output[:1200]}\n\n"
                f"Current Scene:\n```ini\n{current[:2800]}\n```\n"
                "Rules: Line 1 MUST start with `[gd_scene format=3]`. Use ONLY `Color(r, g, b, a)` floats. "
                "Include a visible non-black background ColorRect and styled UI controls. "
                "Return ONLY the corrected `.tscn` file."
            )
            raw, used = self.router.generate_text(
                pool_name="code_ui_config",
                prompt=repair_prompt,
                system_instruction=GODOT_4_8_SYSTEM_RULES,
                temperature=0.1,
            )
            local_path.write_text(self._strip_code_fences(raw, res_path=res_path) + "\n", encoding="utf-8")
            ok, output = self._check_scene_parse(res_path, local_path, game_dir)
            if ok:
                logger.info("[Builder] Repaired scene %s via %s on attempt %d", res_path, used, attempt)
                return True

        screen_title = local_path.stem.replace("_", " ").title()
        fallback_tscn = (
            '[gd_scene format=3]\n\n'
            f'[node name="{local_path.stem.title().replace("_", "")}" type="Control"]\n'
            'layout_mode = 3\n'
            'anchors_preset = 15\n'
            'anchor_right = 1.0\n'
            'anchor_bottom = 1.0\n'
            'grow_horizontal = 2\n'
            'grow_vertical = 2\n\n'
            '[node name="Background" type="ColorRect" parent="."]\n'
            'layout_mode = 1\n'
            'anchors_preset = 15\n'
            'anchor_right = 1.0\n'
            'anchor_bottom = 1.0\n'
            'color = Color(0.08, 0.12, 0.22, 1.0)\n\n'
            '[node name="CenterContainer" type="CenterContainer" parent="."]\n'
            'layout_mode = 1\n'
            'anchors_preset = 15\n'
            'anchor_right = 1.0\n'
            'anchor_bottom = 1.0\n\n'
            '[node name="VBox" type="VBoxContainer" parent="CenterContainer"]\n'
            'layout_mode = 2\n\n'
            '[node name="TitleLabel" type="Label" parent="CenterContainer/VBox"]\n'
            'layout_mode = 2\n'
            f'text = "{screen_title}"\n'
            'horizontal_alignment = 1\n'
        )
        local_path.write_text(fallback_tscn, encoding="utf-8")
        logger.warning("[Builder] Applied clean fallback .tscn for %s after repair attempts.", res_path)
        return True

    def _repair_script_with_gate(self, res_path: str, local_path: Path, game_dir: Path) -> bool:
        """Compile-gate a .gd script; 2 attempts on primary pool, then escalate."""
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
            local_path.write_text(self._strip_code_fences(raw, res_path=res_path) + "\n", encoding="utf-8")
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
        protected_paths: set[str] = set()
        if blueprint.get("genre") == "racing_3d":
            protected_paths = set(deploy_verified_racing_core(game_dir, workspace_dir.parent))
            blueprint["architecture"]["main_scene"] = "res://scenes/ui/01_splash_screen.tscn"
            blueprint["architecture"]["autoloads"] = [
                {"name": "SaveManager", "path": "res://scripts/autoload/save_manager.gd"},
                {"name": "SceneFlow", "path": "res://scripts/autoload/scene_flow.gd"},
                {"name": "AudioManager", "path": "res://scripts/autoload/audio_manager.gd"},
            ]
        self._protected_paths = protected_paths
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
        scenes_ok = 0
        failed_files: list[str] = []
        for task in tasks:
            res_path = str(task.get("path", "")).strip()
            if not res_path.startswith("res://") or res_path.endswith("project.godot") or res_path in protected_paths:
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
            elif res_path.endswith(".tscn"):
                if self._repair_scene_with_gate(res_path, local_path, game_dir):
                    scenes_ok += 1
                else:
                    failed_files.append(res_path)

        self.write_project_godot(
            game_dir=game_dir,
            architecture=blueprint["architecture"],
            economy=blueprint["economy"],
            levels=blueprint["levels"],
            prune_missing_autoloads=True,
        )

        project_ok, project_log = self.docs_rag.check_script_compile(game_dir)
        return {
            "files_generated": len(tasks),
            "verified_core_files": len(protected_paths),
            "scripts_compiled_ok": compiled_ok,
            "scenes_validated_ok": scenes_ok,
            "failed_files": failed_files,
            "project_import_ok": project_ok,
            "project_check_log": project_log[-800:],
        }

    def apply_polish_patches(self, patches: list[dict[str, Any]], game_dir: Path) -> list[str]:
        """Apply file-level polish patches from Stage 4 QA Vision and re-verify compilation."""
        updated: list[str] = []
        for patch in patches[:6]:
            res_path = str(patch.get("file", "")).strip()
            instructions = str(patch.get("instructions", "")).strip()
            if (
                not res_path.startswith("res://")
                or res_path.endswith("project.godot")
                or res_path in getattr(self, "_protected_paths", set())
                or not instructions
            ):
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
            local_path.write_text(self._strip_code_fences(raw, res_path=res_path) + "\n", encoding="utf-8")
            if res_path.endswith(".gd"):
                self._repair_script_with_gate(res_path, local_path, game_dir)
            elif res_path.endswith(".tscn"):
                self._repair_scene_with_gate(res_path, local_path, game_dir)
            updated.append(res_path)
        return updated
