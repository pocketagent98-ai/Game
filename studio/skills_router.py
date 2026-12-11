"""SK Game Studio v6.0 — Godot-Only Skills & 7-Role Specialist Router (`studio/skills_router.py`).

Enforces:
- Real `gamedev-skills/awesome-gamedev-agent-skills` indexing with STRICT Godot-only filter
  (Unity, Unreal, Roblox, Web engines, Ebitengine, and Godot C# are strictly excluded).
- Anti-HarnessTax Hard Cap: loads at most 2-3 exact `SKILL.md` skills per AI call (never > 3).
- Gemini High-Limit Decision Router (`StudioRouterV6.generate_decision`) for fast skill selection,
  with deterministic keyword scoring fallback.
- 7 Core Specialist Roles (`studio/roles/`) modeled on `Donchitos/Claude-Code-Game-Studios`,
  optionally enriched with cached upstream agent conventions.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from studio.router import StudioRouterV6

logger = logging.getLogger("studio.skills_router")

ROOT = Path(__file__).resolve().parent.parent
ROLES_DIR = ROOT / "studio" / "roles"
ROLES_INDEX_PATH = ROLES_DIR / "ROLES_INDEX.json"

DEFAULT_SKILLS_ROOT = Path.home() / ".cache" / "sk_studio_v6" / "skills" / "awesome-gamedev-agent-skills" / "skills"
DEFAULT_UPSTREAM_ROLES_ROOT = (
    Path.home() / ".cache" / "sk_studio_v6" / "roles_upstream" / "claude-code-game-studios" / ".claude" / "agents"
)

ALLOWED_CATEGORIES = ("godot", "disciplines", "genres")
FORBIDDEN_TOKENS = (
    "unity",
    "unreal",
    "ebitengine",
    "other-engines",
    "web-engines",
    "godot-csharp",
    "roblox",
    "phaser",
    "pixijs",
    "threejs",
    "bevy",
    "defold",
    "love2d",
    "pygame",
)

MAX_SKILLS_PER_CALL = 3
MOBILE_60FPS_LOCK_SUMMARY = (
    "MOBILE 60 FPS LOCK: Godot 4.8 gl_compatibility | 60 FPS (<=16.6ms) | <100 draw calls | "
    "Hero 5K-15K tris | Textures 512-1024px (no 4K) | MultiMeshInstance3D + Object Pooling | "
    "1 DirectionalLight3D + HDRI/Clearcoat (no SSAO/SSR) | APK <35MB (2D) / <65MB (3D) | Cold start <3s."
)


@dataclass(frozen=True)
class SkillEntry:
    skill_id: str
    category: str
    name: str
    description: str
    path: Path


def _is_forbidden_path(rel_posix: str) -> bool:
    low = rel_posix.lower()
    return any(tok in low for tok in FORBIDDEN_TOKENS)


def _parse_skill_metadata(skill_md: Path) -> tuple[str, str]:
    """Extract name and concise description from YAML frontmatter or opening lines of SKILL.md."""
    try:
        text = skill_md.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return skill_md.parent.name, ""

    name = skill_md.parent.name
    desc = ""

    fm = re.match(r"^---\s*\n([\s\S]*?)\n---", text)
    if fm:
        block = fm.group(1)
        m_name = re.search(r"^name\s*:\s*(.+)$", block, flags=re.MULTILINE)
        m_desc = re.search(r"^description\s*:\s*(.+)$", block, flags=re.MULTILINE)
        if m_name:
            name = m_name.group(1).strip().strip('"').strip("'")
        if m_desc:
            desc = m_desc.group(1).strip().strip('"').strip("'")

    if not desc:
        body = re.sub(r"^---\s*\n[\s\S]*?\n---\s*", "", text).strip()
        for line in body.splitlines():
            clean = line.strip().lstrip("#").strip()
            if len(clean) >= 16:
                desc = clean[:180]
                break

    return name[:80], desc[:220]


class SkillsRouterV6:
    """Indexes Godot-only skills and builds lean, role-specialized prompts with max 3 skills/call."""

    def __init__(
        self,
        skills_root: Path | None = None,
        roles_dir: Path | None = None,
        upstream_roles_root: Path | None = None,
        router: StudioRouterV6 | None = None,
    ) -> None:
        self.skills_root = skills_root or DEFAULT_SKILLS_ROOT
        self.roles_dir = roles_dir or ROLES_DIR
        self.upstream_roles_root = upstream_roles_root or DEFAULT_UPSTREAM_ROLES_ROOT
        self.router = router or StudioRouterV6()
        self._skills: dict[str, SkillEntry] = {}
        self._roles_index: dict[str, Any] = {}
        self._forbidden_skipped: list[str] = []

        self._load_roles_index()
        self._index_skills()

    def _load_roles_index(self) -> None:
        idx_path = self.roles_dir / "ROLES_INDEX.json"
        if idx_path.is_file():
            data = json.loads(idx_path.read_text(encoding="utf-8"))
            self._roles_index = data.get("roles", {})
        else:
            self._roles_index = {}

    def _index_skills(self) -> None:
        self._skills.clear()
        self._forbidden_skipped.clear()
        if not self.skills_root.is_dir():
            logger.warning("Skills root not found: %s", self.skills_root)
            return

        for skill_md in sorted(self.skills_root.rglob("SKILL.md")):
            rel = skill_md.relative_to(self.skills_root).as_posix()
            if _is_forbidden_path(rel):
                self._forbidden_skipped.append(rel)
                continue
            parts = rel.split("/")
            if len(parts) < 3:
                continue
            category = parts[0]
            if category not in ALLOWED_CATEGORIES:
                self._forbidden_skipped.append(rel)
                continue
            slug = parts[1]
            skill_id = f"{category}/{slug}"
            name, desc = _parse_skill_metadata(skill_md)
            self._skills[skill_id] = SkillEntry(
                skill_id=skill_id,
                category=category,
                name=name,
                description=desc,
                path=skill_md,
            )

    @property
    def indexed_skills(self) -> dict[str, SkillEntry]:
        return dict(self._skills)

    @property
    def available_roles(self) -> list[str]:
        return sorted(self._roles_index.keys())

    def load_role(self, role_id: str, include_upstream_excerpt: bool = True) -> str:
        """Load one of the 7 core specialist roles (+ optional concise upstream CCGS excerpt)."""
        if role_id not in self._roles_index:
            raise KeyError(f"Unknown role_id '{role_id}'. Valid roles: {self.available_roles}")
        meta = self._roles_index[role_id]
        role_path = self.roles_dir / meta["file"]
        content = role_path.read_text(encoding="utf-8").strip()

        if include_upstream_excerpt and self.upstream_roles_root.is_dir():
            excerpts: list[str] = []
            for up_name in meta.get("upstream_agents", [])[:1]:
                up_file = self.upstream_roles_root / up_name
                if up_file.is_file():
                    raw = up_file.read_text(encoding="utf-8", errors="replace").strip()
                    raw = re.sub(r"^---\s*\n[\s\S]*?\n---\s*", "", raw).strip()
                    excerpts.append(f"### Upstream Reference ({up_name})\n{raw[:900].strip()}")
            if excerpts:
                content = content + "\n\n" + "\n\n".join(excerpts)
        return content

    def _deterministic_select(
        self,
        task_description: str,
        role_id: str,
        genre: str,
        max_skills: int,
    ) -> list[str]:
        """Deterministic keyword scorer used as safe fallback or offline validation."""
        tokens = set(re.findall(r"[a-z0-9]+", f"{task_description} {genre} {role_id}".lower()))
        preferred = set(self._roles_index.get(role_id, {}).get("preferred_skill_tags", []))

        scored: list[tuple[int, str]] = []
        for sid, entry in self._skills.items():
            score = 0
            slug = sid.split("/", 1)[1]
            if slug in preferred:
                score += 6
            if entry.category == "godot":
                score += 2
            hay = f"{sid} {entry.name} {entry.description}".lower()
            for tok in tokens:
                if len(tok) >= 3 and tok in hay:
                    score += 2
            scored.append((score, sid))

        scored.sort(key=lambda x: (-x[0], x[1]))
        return [sid for _, sid in scored[:max_skills]]

    def select_skills(
        self,
        task_description: str,
        role_id: str = "gameplay_engineer",
        genre: str = "",
        max_skills: int = MAX_SKILLS_PER_CALL,
        use_llm: bool = True,
    ) -> tuple[list[str], str]:
        """Select at most 2-3 exact Godot-only skills via Gemini high-limit router (+ deterministic fallback)."""
        limit = min(max(1, int(max_skills)), MAX_SKILLS_PER_CALL)
        if not self._skills:
            return [], "none:empty_catalog"

        if use_llm and self.router.gemini_api_key:
            catalog_lines = [
                f"- {sid}: {entry.description}"
                for sid, entry in sorted(self._skills.items())
            ]
            prompt = (
                f"You are the SK Game Studio v6.0 Skill Router (Godot 4.8 Mobile).\n"
                f"Role: {role_id}\n"
                f"Genre: {genre or 'general'}\n"
                f"Task: {task_description}\n\n"
                f"Available Godot-only skills:\n" + "\n".join(catalog_lines) + "\n\n"
                f"Pick the {limit} most directly relevant skill IDs from the list above (at least 2, at most {limit}).\n"
                f'Return strictly valid JSON: {{"skills": ["category/slug", ...]}}'
            )
            try:
                res, model_used = self.router.generate_decision(
                    prompt,
                    max_tokens=256,
                    expect_json=True,
                )
                raw_list = res.get("skills", []) if isinstance(res, dict) else []
                valid: list[str] = []
                for item in raw_list:
                    if isinstance(item, str) and item in self._skills and item not in valid:
                        valid.append(item)
                if valid:
                    return valid[:limit], model_used
            except Exception as exc:
                logger.warning("Gemini skill routing fallback triggered: %s", exc)

        return self._deterministic_select(task_description, role_id, genre, limit), "deterministic:keyword"

    def build_agent_context(
        self,
        role_id: str,
        task_description: str,
        genre: str = "",
        max_skills: int = MAX_SKILLS_PER_CALL,
        max_skill_chars: int = 2800,
        use_llm: bool = True,
    ) -> dict[str, Any]:
        """Assemble a compact, anti-HarnessTax system prompt for a specialist role + max 3 Godot skills."""
        role_text = self.load_role(role_id)
        selected_ids, model_used = self.select_skills(
            task_description=task_description,
            role_id=role_id,
            genre=genre,
            max_skills=max_skills,
            use_llm=use_llm,
        )

        skill_blocks: list[str] = []
        for sid in selected_ids:
            entry = self._skills[sid]
            raw = entry.path.read_text(encoding="utf-8", errors="replace").strip()
            body = re.sub(r"^---\s*\n[\s\S]*?\n---\s*", "", raw).strip()
            if len(body) > max_skill_chars:
                body = body[:max_skill_chars].rstrip() + "\n[...truncated for token budget...]"
            skill_blocks.append(f"## Active Skill: {sid}\n{body}")

        system_prompt = "\n\n".join(
            [
                role_text,
                f"## Performance Guardrail\n{MOBILE_60FPS_LOCK_SUMMARY}",
                *skill_blocks,
            ]
        )
        return {
            "role_id": role_id,
            "selected_skills": selected_ids,
            "selection_model": model_used,
            "system_prompt": system_prompt,
            "char_count": len(system_prompt),
            "approx_tokens": len(system_prompt) // 4,
        }

    def self_test(self, require_live_llm: bool = True) -> dict[str, Any]:
        """Verify F6-2: Godot-only skill filter, 7 specialist roles, and max-3 Gemini routing."""
        godot_count = sum(1 for e in self._skills.values() if e.category == "godot")
        discipline_count = sum(1 for e in self._skills.values() if e.category == "disciplines")
        genre_count = sum(1 for e in self._skills.values() if e.category == "genres")

        # Assert zero forbidden non-Godot skills exist in indexed set
        leaked_forbidden = [sid for sid in self._skills if _is_forbidden_path(sid)]

        # Verify all 7 core roles load cleanly
        expected_roles = [
            "game_director",
            "gameplay_engineer",
            "3d_asset_specialist",
            "godot_polish_vfx_artist",
            "ui_ux_designer",
            "audio_director",
            "qa_performance_critic",
        ]
        loaded_roles: dict[str, int] = {}
        missing_roles: list[str] = []
        for r in expected_roles:
            try:
                txt = self.load_role(r)
                loaded_roles[r] = len(txt)
            except Exception:
                missing_roles.append(r)

        upstream_agents_count = (
            len(list(self.upstream_roles_root.glob("*.md"))) if self.upstream_roles_root.is_dir() else 0
        )

        # Route two representative genre tasks (2D/2.5D Puzzle + 3D Racing)
        puzzle_ctx = self.build_agent_context(
            role_id="gameplay_engineer",
            task_description="Build a 60 FPS neon block puzzle grid with combo clearing, touch drag input, and zero-alloc pooling in Godot 4.8",
            genre="puzzle_2d_3d",
            max_skills=3,
            use_llm=require_live_llm,
        )
        racing_ctx = self.build_agent_context(
            role_id="godot_polish_vfx_artist",
            task_description="Create a 3D arcade drift car clearcoat shader, HDRI lighting, camera shake, and MultiMeshInstance3D trackside props for Android gl_compatibility",
            genre="racing_3d",
            max_skills=3,
            use_llm=require_live_llm,
        )

        puzzle_ok = 1 <= len(puzzle_ctx["selected_skills"]) <= 3
        racing_ok = 1 <= len(racing_ctx["selected_skills"]) <= 3
        llm_used = (
            puzzle_ctx["selection_model"].startswith("gemini:")
            and racing_ctx["selection_model"].startswith("gemini:")
        )

        ok = (
            len(self._skills) >= 15
            and godot_count >= 10
            and len(leaked_forbidden) == 0
            and len(missing_roles) == 0
            and len(loaded_roles) == 7
            and puzzle_ok
            and racing_ok
            and (llm_used if require_live_llm and self.router.gemini_api_key else True)
        )

        return {
            "checkpoint": "F6-2",
            "status": "PASS" if ok else "FAIL",
            "skills_index": {
                "total_indexed": len(self._skills),
                "godot_skills": godot_count,
                "discipline_skills": discipline_count,
                "genre_skills": genre_count,
                "leaked_forbidden": leaked_forbidden,
                "forbidden_skipped_count": len(self._forbidden_skipped),
            },
            "roles": {
                "count": len(loaded_roles),
                "missing": missing_roles,
                "loaded_chars": loaded_roles,
                "upstream_ccgs_agents_cached": upstream_agents_count,
            },
            "routing_tests": {
                "puzzle_2d_3d": {
                    "role": puzzle_ctx["role_id"],
                    "selected_skills": puzzle_ctx["selected_skills"],
                    "selection_model": puzzle_ctx["selection_model"],
                    "approx_tokens": puzzle_ctx["approx_tokens"],
                },
                "racing_3d": {
                    "role": racing_ctx["role_id"],
                    "selected_skills": racing_ctx["selected_skills"],
                    "selection_model": racing_ctx["selection_model"],
                    "approx_tokens": racing_ctx["approx_tokens"],
                },
            },
        }
