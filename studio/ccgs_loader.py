"""SK Game Studio v7.0 — Real Donchitos/Claude-Code-Game-Studios Loader (`studio/ccgs_loader.py`).

Loads authentic specialist agent `.md` prompts directly from the cached upstream repository:
`~/.cache/sk_studio_v6/roles_upstream/claude-code-game-studios/.claude/agents/`
and optional Godot 4.x reference docs from:
`~/.cache/sk_studio_v6/roles_upstream/claude-code-game-studios/docs/engine-reference/godot/`

Every autonomous specialist call in v7.0 receives its genuine CCGS specialist `.md` persona
in `system_prompt` (trimmed cleanly for token efficiency while preserving role directives).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger("studio.ccgs_loader")

CACHE_CCGS_ROOT = (
    Path.home() / ".cache" / "sk_studio_v6" / "roles_upstream" / "claude-code-game-studios"
)
DEFAULT_AGENTS_DIR = CACHE_CCGS_ROOT / ".claude" / "agents"
DEFAULT_GODOT_DOCS_DIR = CACHE_CCGS_ROOT / "docs" / "engine-reference" / "godot"

# Core CCGS specialists wired into v7.0 Multi-Agent Studio
CORE_SPECIALISTS: dict[str, list[str]] = {
    "producer": ["producer.md", "creative-director.md"],
    "system_architect": ["technical-director.md", "godot-specialist.md"],
    "gameplay_engineer": ["gameplay-programmer.md", "godot-gdscript-specialist.md"],
    "tech_vfx_artist": ["technical-artist.md", "godot-shader-specialist.md"],
    "ui_ux_audio": ["ui-programmer.md", "ux-designer.md", "audio-director.md", "sound-designer.md"],
    "qa_critic": ["qa-lead.md", "qa-tester.md"],
}

# Mapping from CCGS logical specialist to studio/roles/ ID for SkillsRouterV6
SPECIALIST_TO_SKILL_ROLE: dict[str, str] = {
    "producer": "game_director",
    "system_architect": "gameplay_engineer",
    "gameplay_engineer": "gameplay_engineer",
    "tech_vfx_artist": "godot_polish_vfx_artist",
    "ui_ux_audio": "ui_ux_designer",
    "qa_critic": "qa_performance_critic",
}


def _strip_frontmatter(text: str) -> str:
    return re.sub(r"^---\s*\n[\s\S]*?\n---\s*", "", text).strip()


class CCGSLoader:
    """Loads real specialist `.md` prompts from Donchitos/Claude-Code-Game-Studios."""

    def __init__(
        self,
        agents_dir: Path | None = None,
        godot_docs_dir: Path | None = None,
    ) -> None:
        self.agents_dir = agents_dir or DEFAULT_AGENTS_DIR
        self.godot_docs_dir = godot_docs_dir or DEFAULT_GODOT_DOCS_DIR

    def list_available_agents(self) -> list[str]:
        if not self.agents_dir.is_dir():
            return []
        return sorted(p.name for p in self.agents_dir.glob("*.md") if p.is_file())

    def load_agent_file(self, filename: str, max_chars: int = 3200) -> str:
        """Load a single CCGS `.md` agent file by name (e.g., `gameplay-programmer.md`)."""
        fname = filename if filename.endswith(".md") else f"{filename}.md"
        fp = self.agents_dir / fname
        if not fp.is_file():
            raise FileNotFoundError(f"CCGS specialist file not found: {fp}")
        raw = _strip_frontmatter(fp.read_text(encoding="utf-8", errors="replace"))
        if len(raw) > max_chars:
            raw = raw[:max_chars].rstrip() + "\n[...trimmed for context budget...]"
        return f"# CCGS Specialist: {fname}\n{raw}"

    def load_godot_engine_reference(self, max_chars: int = 1800) -> str:
        """Load concise Godot 4.x best-practices & breaking-changes excerpt from CCGS docs."""
        if not self.godot_docs_dir.is_dir():
            return ""
        chunks: list[str] = []
        per_file = max(400, max_chars // 2)
        for name in ("current-best-practices.md", "breaking-changes.md"):
            fp = self.godot_docs_dir / name
            if fp.is_file():
                body = _strip_frontmatter(fp.read_text(encoding="utf-8", errors="replace"))
                chunks.append(f"## Godot Engine Reference ({name})\n{body[:per_file].strip()}")
        return "\n\n".join(chunks)

    def build_specialist_prompt(
        self,
        specialist_key: str,
        *,
        explicit_files: list[str] | None = None,
        include_godot_ref: bool = True,
        max_chars_per_file: int = 2400,
    ) -> dict[str, Any]:
        """Assemble a real CCGS specialist system prompt from one or more `.md` files."""
        files = explicit_files or CORE_SPECIALISTS.get(specialist_key)
        if not files:
            files = [specialist_key if specialist_key.endswith(".md") else f"{specialist_key}.md"]

        loaded_files: list[str] = []
        sections: list[str] = []
        for fn in files:
            try:
                sections.append(self.load_agent_file(fn, max_chars=max_chars_per_file))
                loaded_files.append(fn)
            except FileNotFoundError:
                logger.warning("CCGS file missing for %s: %s", specialist_key, fn)

        if not loaded_files:
            raise RuntimeError(
                f"No CCGS specialist `.md` files could be loaded for '{specialist_key}' "
                f"from {self.agents_dir} (available={len(self.list_available_agents())})"
            )

        if include_godot_ref:
            ref_txt = self.load_godot_engine_reference(max_chars=1400)
            if ref_txt:
                sections.append(ref_txt)

        prompt_text = "\n\n".join(sections)
        return {
            "specialist_key": specialist_key,
            "loaded_ccgs_files": loaded_files,
            "skill_role_id": SPECIALIST_TO_SKILL_ROLE.get(specialist_key, "gameplay_engineer"),
            "system_prompt": prompt_text,
            "char_count": len(prompt_text),
        }

    def self_test(self) -> dict[str, Any]:
        """Verify cached Donchitos/Claude-Code-Game-Studios specialists & Godot docs."""
        available = self.list_available_agents()
        core_verified: dict[str, list[str]] = {}
        missing_core: list[str] = []

        for key, files in CORE_SPECIALISTS.items():
            found = [f for f in files if (self.agents_dir / f).is_file()]
            core_verified[key] = found
            for f in files:
                if f not in found:
                    missing_core.append(f)

        godot_docs = (
            sorted(p.name for p in self.godot_docs_dir.glob("*.md"))
            if self.godot_docs_dir.is_dir()
            else []
        )
        ok = len(available) >= 20 and len(missing_core) == 0
        return {
            "component": "ccgs_loader",
            "status": "PASS" if ok else "FAIL",
            "agents_dir": str(self.agents_dir),
            "total_cached_agents": len(available),
            "core_specialists_verified": core_verified,
            "missing_core_files": missing_core,
            "godot_engine_reference_docs": godot_docs,
        }
