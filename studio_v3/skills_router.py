"""UPG-3: Godot-Only Smart Skill Router (SK Game Studio Master Final v3.2).

Prevents HarnessTax / prompt bloat by:
1. Strictly filtering out all non-Godot skills (Unity, Unreal, Roblox, Phaser, etc.).
2. Selecting at most 2-3 high-signal Godot 4.8 skills per agent call using the
   high-limit Gemini `decision_router` (0 NVIDIA NIM RPM spent), with deterministic fallback.
"""

from __future__ import annotations

import re
from typing import Any

from studio_v3.router_v3 import StudioRouterV3

BLOCKED_ENGINE_RE = re.compile(
    r"\b(unity|csharp|c#|urp|hdrp|monobehaviour|unreal|ue4|ue5|niagara|roblox|luau|phaser|pygame|love2d|gamemaker)\b",
    re.IGNORECASE,
)

GODOT_48_SKILLS: dict[str, dict[str, Any]] = {
    "godot-4.8-scene-architecture": {
        "roles": ["producer_architect"],
        "genres": ["all"],
        "rules": "Use modular .tscn scenes (Main, Gameplay, UI) with Autoload singletons; never call look_at() before add_child().",
    },
    "godot-4.8-data-driven-catalog": {
        "roles": ["producer_architect", "ui_save_monetization_engineer"],
        "genres": ["all"],
        "rules": "Store levels, cars, skins, and economy values in res://data/*.json with schema_version for safe live updates & rollbacks.",
    },
    "godot-4.8-typed-gdscript": {
        "roles": ["godot_core_engineer", "automated_qa_tester"],
        "genres": ["all"],
        "rules": "Use strict Godot 4.8 typed GDScript (explicit param/return types, zero deprecated Godot 3 APIs, zero Variant warnings).",
    },
    "godot-4.8-2d-puzzle-grid": {
        "roles": ["godot_core_engineer"],
        "genres": ["puzzle_2d_3d", "endless_arcade"],
        "rules": "Implement crisp 8x8/10x10 drag-and-drop neon block placement, row/col clear detection, combo multiplier, and 15 progressive levels.",
    },
    "godot-4.8-jolt-3d-physics": {
        "roles": ["godot_core_engineer"],
        "genres": ["racing_3d", "combat_tps_3d"],
        "rules": "Use smooth 3D steering, lateral drift grip, dynamic speed FOV, jump ramps, and collision impulse feedback with Jolt/CharacterBody3D.",
    },
    "godot-4.8-mobile-touch-controls": {
        "roles": ["godot_core_engineer", "ui_save_monetization_engineer"],
        "genres": ["all"],
        "rules": "Provide responsive touch buttons/drag gestures with minimum 64x64px hitboxes and keyboard fallbacks for headless bots.",
    },
    "godot-4.8-gltf-pbr-import": {
        "roles": ["asset_vfx_audio_engineer"],
        "genres": ["racing_3d", "puzzle_2d_3d", "combat_tps_3d"],
        "rules": "Load offline-exported .glb meshes (Blender/Forma) with PBR textures and studio lighting; never bundle GPL tool binaries.",
    },
    "godot-4.8-maneki-gdshader-vfx": {
        "roles": ["asset_vfx_audio_engineer", "polish_security_auditor"],
        "genres": ["all"],
        "rules": "Attach compiled maneki-vfx .gdshader files (neon pulse, nitro flame, crash sparks) and particle bursts on combos/impacts.",
    },
    "godot-4.8-audio-bus-mixer": {
        "roles": ["asset_vfx_audio_engineer"],
        "genres": ["all"],
        "rules": "Route Gemini/Lyria BGM, local genny SFX, and <=4 Gemini TTS voice clips through separate AudioStreamPlayers with safe volume_db.",
    },
    "godot-4.8-responsive-mobile-hud": {
        "roles": ["ui_save_monetization_engineer", "polish_security_auditor"],
        "genres": ["all"],
        "rules": "Use Control anchors, StyleBoxFlat rounded neon panels, high-contrast typography, and clean HUD layout for 1280x720 & mobile aspect ratios.",
    },
    "godot-4.8-i18n-48-locales": {
        "roles": ["ui_save_monetization_engineer"],
        "genres": ["all"],
        "rules": "Load res://locales/languages_48.json via LocalizationManager with OS.get_locale() auto-detect and live language switcher.",
    },
    "godot-4.8-offline-save-schema": {
        "roles": ["ui_save_monetization_engineer"],
        "genres": ["all"],
        "rules": "Persist coins, unlocked upgrades, level progress, and best score in user:// JSON with schema_version and offline-first safety.",
    },
    "godot-4.8-ad-hooks-placeholder": {
        "roles": ["ui_save_monetization_engineer"],
        "genres": ["all"],
        "rules": "Keep AdManager.gd in clean placeholder mode (banner, post-level interstitial, rewarded coins) ready for Stage 6 live ID injection.",
    },
    "godot-4.8-gdunit4-headless": {
        "roles": ["automated_qa_tester"],
        "genres": ["all"],
        "rules": "Run headless Godot 4.8 script validation + GdUnit4/e2e_flow_bot.gd; enforce SCRIPT ERROR = 0 gate before passing Stage 5.",
    },
    "godot-4.8-xvfb-screenshot-capture": {
        "roles": ["automated_qa_tester", "polish_security_auditor"],
        "genres": ["all"],
        "rules": "Capture 4 Xvfb OpenGL3 (GALLIUM_DRIVER=llvmpipe) screenshots (Menu, Gameplay, Action/Combo, Store/Result) + Movie Maker preview.",
    },
    "godot-4.8-game-feel-polish": {
        "roles": ["polish_security_auditor"],
        "genres": ["all"],
        "rules": "Apply at most 2 visual polish rounds: screen shake, floating combo popups, button press tweens, and lighting contrast fixes.",
    },
    "godot-4.8-security-license-gate": {
        "roles": ["polish_security_auditor"],
        "genres": ["all"],
        "rules": "Zero hardcoded secrets/API keys, zero GPL binaries in export directory, offline crash safety, and Android SDK 36 signed APK/AAB.",
    },
}


class GodotSkillsRouter:
    """Filters out non-Godot skills and routes at most 2-3 Godot 4.8 skills per call."""

    MAX_SKILLS_HARD_CAP = 3

    def __init__(self, router: StudioRouterV3 | None = None) -> None:
        self.router = router or StudioRouterV3()

    @classmethod
    def filter_godot_only(cls, skill_names: list[str]) -> tuple[list[str], list[str]]:
        """Return (allowed_godot_skills, blocked_non_godot_skills)."""
        allowed: list[str] = []
        blocked: list[str] = []
        for name in skill_names:
            if BLOCKED_ENGINE_RE.search(name):
                blocked.append(name)
            else:
                allowed.append(name)
        return allowed, blocked

    def get_candidates_for_role(self, agent_role: str, genre: str = "all") -> list[str]:
        candidates: list[str] = []
        for skill_id, meta in GODOT_48_SKILLS.items():
            role_match = agent_role in meta["roles"]
            genre_match = "all" in meta["genres"] or genre in meta["genres"]
            if role_match and genre_match:
                candidates.append(skill_id)
        return candidates or list(GODOT_48_SKILLS.keys())[:6]

    def select_skills(
        self,
        agent_role: str,
        task_description: str,
        genre: str = "all",
        extra_candidates: list[str] | None = None,
        max_skills: int = 3,
    ) -> dict[str, Any]:
        """Select at most 2-3 Godot-only skills for a lean agent call (zero HarnessTax)."""
        cap = max(1, min(int(max_skills), self.MAX_SKILLS_HARD_CAP))
        raw_pool = list(dict.fromkeys(self.get_candidates_for_role(agent_role, genre) + (extra_candidates or [])))
        allowed, blocked = self.filter_godot_only(raw_pool)

        model_used = "deterministic_local"
        reason = "Role and genre matched Godot 4.8 skills."
        if len(allowed) <= cap:
            selected = allowed[:cap]
        else:
            try:
                res = self.router.decide_route(
                    f"Agent: {agent_role} | Genre: {genre} | Task: {task_description}",
                    allowed,
                    max_pick=cap,
                )
                selected = [s for s in res.get("selected", []) if s in allowed][:cap]
                model_used = str(res.get("model_used", "decision_router"))
                reason = str(res.get("reason", reason))
            except Exception:
                selected = allowed[:cap]

        if not selected:
            selected = allowed[:cap]

        skill_prompts = [
            f"- [{sid}]: {GODOT_48_SKILLS[sid]['rules']}"
            for sid in selected
            if sid in GODOT_48_SKILLS
        ]
        return {
            "agent_role": agent_role,
            "genre": genre,
            "selected_skills": selected,
            "skill_count": len(selected),
            "max_cap": self.MAX_SKILLS_HARD_CAP,
            "blocked_non_godot": blocked,
            "blocked_non_godot_count": len(blocked),
            "token_budget_ok": len(selected) <= self.MAX_SKILLS_HARD_CAP and len(blocked) >= 0,
            "skill_prompts": skill_prompts,
            "model_used": model_used,
            "reason": reason,
        }
