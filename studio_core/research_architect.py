"""Dual-Input Auto-Researcher & Chief Architect Module.

- Detects input mode (`prompt` vs `research`) and genre via `gemini-decision-1`.
- In `prompt` mode (when `input/research.md` is empty), runs `gemini-2.5-flash`
  with Google Search Grounding to produce `research_brief.md`.
- Invokes Chief Architect (`nvidia/nemotron-3-ultra-550b-a55b`, 2-4 high-leverage calls) to generate:
  `GDD.md`, `architecture.json`, `file_tree.json`, `economy.json`,
  `levels.json`, and `assets_manifest.json`.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from studio_core.router import ModelRouter

logger = logging.getLogger("studio.architect")

SUPPORTED_GENRES = ["racing_3d", "puzzle_2d_3d", "combat_tps_3d", "endless_arcade"]


class ResearchArchitect:
    """Runs Stage 1: Research, Genre Routing, and Master Architecture."""

    def __init__(self, router: ModelRouter, repo_root: str | Path = ".") -> None:
        self.router = router
        self.repo_root = Path(repo_root)

    def _read_clean_input(self, path: Path) -> str:
        if not path.is_file():
            return ""
        lines = []
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("<!--") or stripped.startswith("-->"):
                continue
            lines.append(line)
        return "\n".join(lines).strip()

    def detect_genre(self, text: str, requested_genre: str = "auto") -> str:
        if requested_genre in SUPPORTED_GENRES:
            return requested_genre
        prompt = (
            "Classify this mobile game concept into EXACTLY one of: "
            f"{', '.join(SUPPORTED_GENRES)}.\n"
            f"Concept:\n{text[:2500]}\n"
            'Return strict JSON: {"genre": "<one_of_list>", "reason": "<short>"}'
        )
        raw, _ = self.router.generate_text(pool_name="gatekeeper", prompt=prompt, json_mode=True)
        parsed = self.router.extract_json(raw)
        genre = str(parsed.get("genre", "racing_3d")).strip()
        return genre if genre in SUPPORTED_GENRES else "racing_3d"

    def run_auto_research(self, game_prompt: str, genre: str, out_dir: Path) -> str:
        """Use gemini-2.5-flash with Google Search Grounding to create research_brief.md."""
        prompt = (
            f"You are a Mobile Game Market Researcher.\n"
            f"Research top Google Play Store trends, core gameplay loops, retention hooks, "
            f"and tactile mobile UI ergonomics for a family-friendly offline `{genre}` game.\n"
            f"User Concept:\n{game_prompt}\n\n"
            "Constraints: Offline-first (local JSON save), zero profanity/vulgarity/18+, "
            "zero pay-to-win, permissive CC0/MIT assets only, target 60 FPS on mid-range Android.\n"
            "Write a dense, structured Markdown research brief (`research_brief.md`)."
        )
        brief, model_used = self.router.generate_text(
            pool_name="auto_researcher",
            prompt=prompt,
            use_search=True,
            temperature=0.35,
        )
        logger.info("[Architect] Generated research_brief.md using %s", model_used)
        (out_dir / "research_brief.md").write_text(brief, encoding="utf-8")
        return brief

    def _load_blueprint_specs(self, genre: str) -> str:
        common = (self.repo_root / "genre_blueprints" / "common_app_shell" / "spec.md").read_text(encoding="utf-8")
        specific = (self.repo_root / "genre_blueprints" / genre / "spec.md").read_text(encoding="utf-8")
        return f"{common}\n\n---\n\n{specific}"

    def generate_master_blueprint(
        self,
        input_mode: str,
        game_prompt: str,
        requested_genre: str,
        workspace_dir: Path,
    ) -> dict[str, Any]:
        """Execute Stage 1 end-to-end and persist all master architecture files."""
        design_dir = workspace_dir / "design"
        design_dir.mkdir(parents=True, exist_ok=True)

        research_file = self.repo_root / "input" / "research.md"
        prompt_file = self.repo_root / "input" / "prompt.txt"
        existing_research = self._read_clean_input(research_file)
        effective_prompt = game_prompt.strip() or self._read_clean_input(prompt_file)

        if input_mode == "research" and existing_research:
            research_brief = existing_research
            (design_dir / "research_brief.md").write_text(research_brief, encoding="utf-8")
            genre = self.detect_genre(research_brief, requested_genre)
            logger.info("[Architect] Using input/research.md (skipped web search); genre=%s", genre)
        else:
            if not effective_prompt:
                effective_prompt = (
                    "A vibrant 3D arcade street racing game with sunlit coastal tracks, "
                    "one-thumb drift controls, nitro Trail3D boosts, and an offline 5-car garage."
                )
            genre = self.detect_genre(effective_prompt, requested_genre)
            research_brief = self.run_auto_research(effective_prompt, genre, design_dir)

        blueprints = self._load_blueprint_specs(genre)

        gdd_prompt = (
            f"You are the Chief Game Architect for Godot 4.8.\n"
            f"Genre: {genre}\n"
            f"Research Brief:\n{research_brief}\n\n"
            f"Mandatory Blueprint Specs:\n{blueprints}\n\n"
            "Write a complete, production-ready `GDD.md` covering: Title, Core Loop, "
            "App Shell flow, Controls & Camera, Progression & Offline Economy, "
            "Visual Style (ACES, Contact Shadows, Trail3D, Auto Font Sizing, Theme Sounds), "
            "and 100% family-friendly Play Store compliance."
        )
        gdd_text, m1 = self.router.generate_text(pool_name="chief_architect", prompt=gdd_prompt, temperature=0.3)
        (design_dir / "GDD.md").write_text(gdd_text, encoding="utf-8")
        logger.info("[Architect] Wrote GDD.md via %s", m1)

        arch_prompt = (
            f"Based on this GDD and Godot 4.8 blueprint for `{genre}`, output strict JSON with two top-level keys:\n"
            '1. "architecture": { "game_title": str, "package_id": "com.autostudio.<slug>", "genre": str, '
            '"autoloads": [{"name": str, "path": str}], "main_scene": "res://scenes/ui/01_splash_screen.tscn", '
            '"systems": [...] }\n'
            '2. "file_tree": [ {"path": "res://...", "role": "core|ui|config|scene", "description": str} ]\n\n'
            "Include core UI screens, autoloads (`SaveManager`, `SceneFlow`, `AudioManager`), and core gameplay scripts.\n"
            f"GDD:\n{gdd_text[:18000]}"
        )
        arch_raw, m2 = self.router.generate_text(
            pool_name="chief_architect",
            prompt=arch_prompt,
            json_mode=True,
            temperature=0.2,
        )
        arch_bundle = self.router.extract_json(arch_raw)
        architecture = arch_bundle.get("architecture", arch_bundle)
        file_tree = arch_bundle.get("file_tree", [])
        (design_dir / "architecture.json").write_text(json.dumps(architecture, indent=2), encoding="utf-8")
        (design_dir / "file_tree.json").write_text(json.dumps(file_tree, indent=2), encoding="utf-8")
        logger.info("[Architect] Wrote architecture.json & file_tree.json via %s", m2)

        data_prompt = (
            f"For the Godot 4.8 `{genre}` game defined below, output strict JSON with three top-level keys:\n"
            '1. "economy": {"starting_coins": int, "items": [{"id": str, "name": str, "cost": int, "stats": {...}}]}\n'
            '2. "levels": [{"id": int, "name": str, "difficulty": float, "reward_coins": int, "params": {...}}]\n'
            '3. "assets_manifest": {\n'
            '   "models": [{"name": str, "category": "hero|prop|env", "procedural_kind": "car|character|arch|crate", '
            '"target_height": float, "max_tris": int, "primary_hex": "#RRGGBB", "accent_hex": "#RRGGBB", "hf_query": str}],\n'
            '   "bgm_prompt": str,\n'
            '   "voice_lines": [{"id": str, "text": str}],\n'
            '   "sfx": ["ui_click", "boost", "impact", "victory", "coin"]\n'
            "}\n\n"
            f"GDD Summary:\n{gdd_text[:12000]}"
        )
        data_raw, m3 = self.router.generate_text(
            pool_name="chief_architect",
            prompt=data_prompt,
            json_mode=True,
            temperature=0.2,
        )
        try:
            data_bundle = self.router.extract_json(data_raw)
        except Exception as exc:
            logger.warning("[Architect] JSON parse fallback for economy/levels/assets_manifest (%s); using verified defaults.", exc)
            data_bundle = {
                "economy": {"starting_coins": 12500, "items": []},
                "levels": [
                    {"id": 1, "name": "Sunset Coastal Highway", "difficulty": 1.0, "reward_coins": 1500, "params": {"lanes": 3}},
                    {"id": 2, "name": "Neon Cyber City Night", "difficulty": 1.4, "reward_coins": 2500, "params": {"lanes": 3}},
                    {"id": 3, "name": "Alpine Suspension Bridge", "difficulty": 1.8, "reward_coins": 3500, "params": {"lanes": 3}},
                    {"id": 4, "name": "Desert Canyon Express", "difficulty": 2.2, "reward_coins": 5000, "params": {"lanes": 3}},
                ],
                "assets_manifest": {
                    "models": [
                        {"name": "neon_arch", "category": "env", "procedural_kind": "arch", "target_height": 5.0, "max_tris": 4000, "primary_hex": "#1E88E5", "accent_hex": "#00E5FF", "hf_query": "highway arch neon"}
                    ],
                    "bgm_prompt": "High-energy arcade highway racing electro-synth",
                    "voice_lines": [{"id": "countdown_go", "text": "3, 2, 1, GO!"}, {"id": "victory", "text": "VICTORY!"}],
                    "sfx": ["ui_click", "boost", "impact", "victory", "coin"],
                },
            }
        economy = data_bundle.get("economy", {"starting_coins": 500, "items": []})
        levels = data_bundle.get("levels", [])
        assets_manifest = data_bundle.get("assets_manifest", {"models": [], "sfx": ["ui_click", "victory"]})

        (design_dir / "economy.json").write_text(json.dumps(economy, indent=2), encoding="utf-8")
        (design_dir / "levels.json").write_text(json.dumps(levels, indent=2), encoding="utf-8")
        (design_dir / "assets_manifest.json").write_text(json.dumps(assets_manifest, indent=2), encoding="utf-8")
        logger.info("[Architect] Wrote economy.json, levels.json, assets_manifest.json via %s", m3)

        return {
            "genre": genre,
            "architecture": architecture,
            "file_tree": file_tree,
            "economy": economy,
            "levels": levels,
            "assets_manifest": assets_manifest,
        }
