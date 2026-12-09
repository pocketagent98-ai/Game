"""SK Game Studio v5.0 — V5-UPG-4: Real Iterative Godot 4.8 Coding Agent (`agent_coder_v5.py`).

Replaces hardcoded demo templates with a real LLM-driven iterative coding agent:
- 4 Lean Tools: `read_file`, `write_file`, `list_files`, `run_godot_check`
- Godot-Only Smart Skill Router (max 2-3 Godot 4.8 skills per call; blocks Unity/Unreal/Roblox)
- 5 Progressive Milestones:
  1. Playable Core Loop + Mobile Touch Controls + Strict Screen Isolation Architecture
  2. 10 Progressive Levels + Difficulty/Reward Curve
  3. Animated Home, Garage/Shop, Upgrade Economy & Offline Save (`user://save_v5.json`)
  4. VFX (`maneki-vfx` shaders), Lighting/Clearcoat & Multi-Note Audio Integration (`genny` SFX + Synthwave BGM)
  5. AdManager Hooks, Active 246s Walkthrough Bot & Visual Polish
- Uses robust `<<<FILE:path>>>...<<<END_FILE>>>` delimiter parsing (with JSON fallback) so large GDScript
  files with quotes/escapes NEVER fail with `JSONDecodeError`.
- Pure-code scene safety: enforces programmatic node creation (`var x := VBoxContainer.new(); add_child(x)`)
  and blocks `@onready var x = $Child` / `get_node(...)` crashes on `.new()`-instantiated scripts.
- After each milestone: real `godot --headless --check-only --script` across EVERY `.gd` file,
  headless boot (`--quit-after 30`), PLUS a fast headless runtime walkthrough smoke test
  (`SK_WALKTHROUGH_BOT=1 SK_WALKTHROUGH_FAST_SMOKE=1 --quit-after 180`) on M5.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from studio_v3.asset_factory_v5 import compile_maneki_vfx_pack, generate_genny_sfx_pack
from studio_v3.router_v5_safe import StudioRouterV5, safe_extract_json
from studio_v3.stage6_security_release import _ensure_godot_and_templates

logger = logging.getLogger("studio_v3.agent_coder_v5")

GODOT_SKILLS_CATALOG: dict[str, str] = {
    "godot4_gdscript_typing": (
        "Strict Godot 4.8 GDScript: comments MUST use `#` (NEVER `//`!). Typed vars (`var score: int = 0`), "
        "PURE-CODE SCRIPTS HAVE NO .tscn CHILD NODES — NEVER use `@onready var x = $Child` or `get_node(...)`! "
        "Always create child nodes programmatically in `_ready()` (`var box := VBoxContainer.new(); add_child(box)`), "
        "guard with `if is_instance_valid(node):`, NEVER call `add_child(tween)` (use `var tw := create_tween()`), "
        "NEVER call non-static methods on a class_name directly (always instantiate with `.new()`), "
        "NEVER use Godot 3 APIs (`yield`, `KinematicBody`, `Spatial`, `update()`, `instance()`)."
    ),
    "godot4_mobile_touch_ui": (
        "Build vibrant dark-neon mobile CanvasLayer UI programmatically in `_ready()` (NEVER `@onready $Node`!), "
        "rich `#0A0D1E` midnight navy backdrop (NEVER flat grey!), `Control.PRESET_FULL_RECT`, `Control.PRESET_TOP_WIDE`, "
        "`Control.PRESET_BOTTOM_WIDE`, `Control.PRESET_CENTER` (NEVER `PRESET_TOP`), glowing `StyleBoxFlat` rounded cards "
        "with cyan/magenta/gold borders, large touch buttons (min 64px height), and strict single-active-screen isolation."
    ),
    "godot4_3d_lighting_pbr": (
        "Use `WorldEnvironment` with `Environment` (ACES tonemap, subtle glow), `DirectionalLight3D` "
        "with soft shadows, `StandardMaterial3D` with `metallic`, `roughness`, `clearcoat_enabled = true`."
    ),
    "godot4_2d_puzzle_grid": (
        "Build crisp 8x8 glowing neon grid board centered cleanly in viewport, 3 vibrant polyomino pieces in bottom "
        "tray, smooth placement highlight, row & column clear with glowing flash, combo multiplier popups, "
        "surge fever meter, and `CPUParticles2D` bursts on every placement & clear."
    ),
    "godot4_audio_bus_sfx": (
        "Load imported `.wav` files with `load(\"res://assets/audio/sfx/...\")` (NEVER pass raw `res://` to "
        "`AudioStreamWAV.load_from_file()`!). Use `AudioStreamPlayer` on `bus = \"Master\"` (NEVER `AudioServer.add_bus()`). "
        "In `_ready()`, synthesize an upbeat multi-note arpeggiated synthwave melody (8-note major/pentatonic chord "
        "progression at 440-880Hz, NOT a flat low-frequency drone!) in a looping `AudioStreamWAV` at `volume_db = -8.0` "
        "AND play bright synced SFX (`sfx_ui_click`, `sfx_coin`, `sfx_block_place`, `sfx_line_clear`, `sfx_win_fanfare`, "
        "`sfx_nitro_boost`) on every UI click, purchase, move, and win."
    ),
    "godot4_offline_save_json": (
        "Persist coins, unlocked items, upgrade levels, and high scores in `user://save_v5.json` "
        "using `FileAccess.open()` + `JSON.stringify()` / `JSON.parse_string()` with safe defaults. "
        "Instantiate `GameState` via `load(\"res://scripts/game_state.gd\").new()` in `main.gd` and pass it "
        "to sub-screens; NEVER call `GameState.load_game()` or `GameState.instance` statically."
    ),
    "godot4_ad_manager_hooks": (
        "Create a clean offline-safe `AdManager` node with `show_rewarded_ad(callback: Callable)` "
        "and `show_interstitial()` that never crashes offline and grants fair rewards."
    ),
}


def _sanitize_gdscript(content: str) -> str:
    """Fix common C/JS-style comment slips (`// comment`) in generated GDScript without touching `res://` or `user://`."""
    fixed_lines: list[str] = []
    for line in content.splitlines():
        if re.match(r"^\s*//", line):
            line = re.sub(r"^(\s*)//", r"\1#", line, count=1)
        else:
            m = re.search(r"(?<=\s)//(?!/)" , line)
            if m:
                prefix = line[: m.start()]
                if prefix.count('"') % 2 == 0 and prefix.count("'") % 2 == 0:
                    line = prefix + "#" + line[m.end() :]
        fixed_lines.append(line)
    out = "\n".join(fixed_lines)
    if content.endswith("\n"):
        out += "\n"
    return out


def _extract_files_from_llm_text(raw_text: str) -> list[tuple[str, str]]:
    """Parse files from `<<<FILE:path>>>...<<<END_FILE>>>` blocks, falling back to JSON safely."""
    extracted: list[tuple[str, str]] = []
    if not raw_text:
        return extracted

    # 1. Primary: robust delimiter blocks (immune to JSON string-escaping errors in GDScript)
    pattern = re.compile(r"<<<FILE:\s*([^\s>]+)\s*>>>\s*\n([\s\S]*?)<<<END_FILE>>>", flags=re.IGNORECASE)
    for m in pattern.finditer(raw_text):
        rel = m.group(1).strip().strip('"').strip("'")
        body = m.group(2)
        body = re.sub(r"^```[a-zA-Z0-9_]*\n", "", body.strip())
        body = re.sub(r"\n```$", "", body)
        if rel and body.strip():
            extracted.append((rel, body.rstrip() + "\n"))
    if extracted:
        return extracted

    # 2. Fallback: JSON payload `{"files": [{"path": ..., "content": ...}]}`
    try:
        payload = safe_extract_json(raw_text)
        if isinstance(payload, dict):
            files = payload.get("files")
            if isinstance(files, list):
                for item in files:
                    if isinstance(item, dict) and item.get("path") and isinstance(item.get("content"), str):
                        extracted.append((str(item["path"]), item["content"]))
            elif isinstance(files, dict):
                for rel, content in files.items():
                    if isinstance(content, str):
                        extracted.append((str(rel), content))
    except Exception:
        pass
    return extracted


class GodotAgentToolsV5:
    """4 Lean Tools for the Iterative Godot 4.8 Coding Agent."""

    def __init__(self, project_dir: Path, godot_bin: Path, router: StudioRouterV5) -> None:
        self.project_dir = project_dir.resolve()
        self.project_dir.mkdir(parents=True, exist_ok=True)
        self.godot_bin = godot_bin
        self.router = router

    def _safe_path(self, rel_path: str) -> Path:
        clean = rel_path.lstrip("/").replace("..", "")
        target = (self.project_dir / clean).resolve()
        if not str(target).startswith(str(self.project_dir)):
            raise ValueError(f"Path escapes project_dir: {rel_path}")
        return target

    def list_files(self, rel_dir: str = ".") -> list[str]:
        base = self._safe_path(rel_dir)
        if not base.exists():
            return []
        files: list[str] = []
        for p in sorted(base.rglob("*")):
            if p.is_file() and ".git" not in p.parts and ".godot" not in p.parts:
                files.append(str(p.relative_to(self.project_dir)))
        return files

    def read_file(self, rel_path: str, max_chars: int = 8000) -> str:
        p = self._safe_path(rel_path)
        if not p.is_file():
            return ""
        return p.read_text(encoding="utf-8", errors="replace")[:max_chars]

    def read_file_numbered(self, rel_path: str, max_chars: int = 10000) -> str:
        """Read a file with 1-based line numbers so repair prompts match Godot's `file.gd:LINE` diagnostics."""
        raw = self.read_file(rel_path, max_chars=max_chars)
        if not raw:
            return ""
        return "\n".join(f"{idx:03d}: {ln}" for idx, ln in enumerate(raw.splitlines(), start=1))

    def write_file(self, rel_path: str, content: str) -> str:
        p = self._safe_path(rel_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if rel_path.endswith(".gd"):
            content = _sanitize_gdscript(content)
        p.write_text(content, encoding="utf-8")
        return f"WROTE {rel_path} ({len(content)} chars)"

    def run_godot_check(self, milestone_id: str = "") -> dict[str, Any]:
        """Run real Godot 4.8 headless import + per-script `--check-only` + boot check + M5 fast walkthrough smoke test."""
        subprocess.run(
            [str(self.godot_bin), "--headless", "--path", str(self.project_dir), "--import"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

        combined_logs: list[str] = []
        all_gd = [f for f in self.list_files("scripts") if f.endswith(".gd")]
        for rel_gd in all_gd:
            p_chk = subprocess.run(
                [
                    str(self.godot_bin),
                    "--headless",
                    "--path",
                    str(self.project_dir),
                    "--check-only",
                    "--script",
                    f"res://{rel_gd}",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            out_txt = ((p_chk.stdout or "") + "\n" + (p_chk.stderr or "")).strip()
            if p_chk.returncode != 0 or any(
                k in out_txt for k in ("SCRIPT ERROR", "PARSE ERROR", "Compile Error", "Parser Error")
            ):
                combined_logs.append(f"[check-only {rel_gd}]\n{out_txt}")

        proc = subprocess.run(
            [
                str(self.godot_bin),
                "--headless",
                "--audio-driver",
                "Dummy",
                "--path",
                str(self.project_dir),
                "--quit-after",
                "30",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        combined_logs.append((proc.stdout or "") + "\n" + (proc.stderr or ""))

        smoke_rc = 0
        if milestone_id == "M5_ADMANAGER_WALKTHROUGH":
            smoke_env = os.environ.copy()
            smoke_env["SK_WALKTHROUGH_BOT"] = "1"
            smoke_env["SK_WALKTHROUGH_FAST_SMOKE"] = "1"
            smoke_proc = subprocess.run(
                [
                    str(self.godot_bin),
                    "--headless",
                    "--audio-driver",
                    "Dummy",
                    "--path",
                    str(self.project_dir),
                    "--quit-after",
                    "180",
                ],
                env=smoke_env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            smoke_rc = smoke_proc.returncode
            combined_logs.append(
                "[walkthrough-fast-smoke]\n" + (smoke_proc.stdout or "") + "\n" + (smoke_proc.stderr or "")
            )

        combined = "\n".join(combined_logs)

        raw_lines = combined.splitlines()
        error_with_loc: list[str] = []
        script_error_count = 0
        for idx, ln in enumerate(raw_lines):
            s = ln.strip()
            if any(
                k in s
                for k in (
                    "SCRIPT ERROR",
                    "PARSE ERROR",
                    "Compile Error",
                    "Parser Error",
                    "Failed to load script",
                    "ERROR: Node not found:",
                )
            ):
                script_error_count += 1
                loc = ""
                if idx + 1 < len(raw_lines) and raw_lines[idx + 1].strip().startswith("at:"):
                    loc = f"  [{raw_lines[idx + 1].strip()}]"
                entry = f"{s}{loc}"
                if entry not in error_with_loc:
                    error_with_loc.append(entry)

        broken_files = sorted(set(re.findall(r"res://(scripts/[^\s:)\"']+\.gd)", combined)))
        for cls_name, rel_script in (
            ("GameState", "scripts/game_state.gd"),
            ("CoreGameplay", "scripts/core_gameplay.gd"),
            ("LevelManager", "scripts/level_manager.gd"),
            ("ShopGarage", "scripts/shop_garage.gd"),
            ("AudioManager", "scripts/audio_manager.gd"),
            ("AdManager", "scripts/ad_manager.gd"),
        ):
            if cls_name in combined and (self.project_dir / rel_script).is_file():
                if rel_script not in broken_files:
                    broken_files.append(rel_script)

        # Pure-code safety contract: block `@onready var ... = $Child` / `get_node(` on scripts without .tscn children
        onready_pat = re.compile(r"^\s*@onready\s+var\s+.*=\s*(\$|get_node\s*\()", flags=re.MULTILINE)
        for rel_gd in all_gd:
            src = self.read_file(rel_gd, max_chars=16000)
            if src and onready_pat.search(src):
                script_error_count += 1
                error_with_loc.append(
                    f"CONTRACT ERROR: {rel_gd} uses `@onready var ... = $Child` / `get_node(...)`, which returns NULL because pure-code `.new()` scripts have NO pre-existing scene children! Replace `@onready` with plain `var` members created via `.new()` + `add_child()` inside `_ready()`."
                )
                if rel_gd not in broken_files:
                    broken_files.append(rel_gd)

        # Contract checks for M4 (real audio playback) & M5 (walkthrough bot + screen isolation + audio wiring)
        if milestone_id in ("M4_VFX_AUDIO_POLISH", "M5_ADMANAGER_WALKTHROUGH"):
            audio_src = self.read_file("scripts/audio_manager.gd", max_chars=12000)
            if audio_src:
                if 'load_from_file("res://' in audio_src or "load_from_file('res://" in audio_src:
                    script_error_count += 1
                    error_with_loc.append(
                        'CONTRACT ERROR: scripts/audio_manager.gd calls AudioStreamWAV.load_from_file("res://...") which returns null in Godot 4! Use `load("res://assets/audio/sfx/...")`.'
                    )
                    if "scripts/audio_manager.gd" not in broken_files:
                        broken_files.append("scripts/audio_manager.gd")
                if ".play(" not in audio_src:
                    script_error_count += 1
                    error_with_loc.append(
                        "CONTRACT ERROR: scripts/audio_manager.gd never calls `.play()` — walkthrough.mp4 will be silent (-91 dB)!"
                    )
                    if "scripts/audio_manager.gd" not in broken_files:
                        broken_files.append("scripts/audio_manager.gd")

        if milestone_id == "M5_ADMANAGER_WALKTHROUGH":
            main_src = self.read_file("scripts/main.gd", max_chars=14000)
            if main_src:
                if "SK_WALKTHROUGH_BOT" not in main_src:
                    script_error_count += 1
                    error_with_loc.append(
                        "CONTRACT ERROR: scripts/main.gd missing `SK_WALKTHROUGH_BOT` auto-tour handler — walkthrough.mp4 will stay frozen!"
                    )
                    if "scripts/main.gd" not in broken_files:
                        broken_files.append("scripts/main.gd")
                if "SK_WALKTHROUGH_FAST_SMOKE" not in main_src:
                    script_error_count += 1
                    error_with_loc.append(
                        "CONTRACT ERROR: scripts/main.gd missing `SK_WALKTHROUGH_FAST_SMOKE` fast-transition multiplier (e.g. `var speed_scale = 20.0 if OS.get_environment(\"SK_WALKTHROUGH_FAST_SMOKE\") == \"1\" else 1.0`) so runtime smoke test exercises Gameplay in 3s!"
                    )
                    if "scripts/main.gd" not in broken_files:
                        broken_files.append("scripts/main.gd")
                if "audio_manager" not in main_src.lower():
                    script_error_count += 1
                    error_with_loc.append(
                        "CONTRACT ERROR: scripts/main.gd does not instantiate/add_child `scripts/audio_manager.gd`!"
                    )
                    if "scripts/main.gd" not in broken_files:
                        broken_files.append("scripts/main.gd")
                if ".visible = false" not in main_src and "hide()" not in main_src and "queue_free()" not in main_src:
                    script_error_count += 1
                    error_with_loc.append(
                        "CONTRACT ERROR: scripts/main.gd never hides inactive screens (`.visible = false` / `hide()` / `queue_free()`) — gameplay grid will overlap Garage/Shop UI!"
                    )
                    if "scripts/main.gd" not in broken_files:
                        broken_files.append("scripts/main.gd")

        ok = proc.returncode == 0 and smoke_rc == 0 and script_error_count == 0
        return {
            "ok": ok,
            "returncode": proc.returncode if proc.returncode != 0 else smoke_rc,
            "script_error_count": script_error_count,
            "broken_files": sorted(set(broken_files)),
            "error_lines": error_with_loc[:15],
            "log_tail": raw_lines[-25:],
        }


def _git_checkpoint(project_dir: Path, message: str) -> None:
    """Create a local rollback Git commit inside the generated project directory."""
    try:
        if not (project_dir / ".git").exists():
            subprocess.run(["git", "init", "-q"], cwd=project_dir, check=False)
            subprocess.run(["git", "config", "user.name", "SK Agent Coder v5"], cwd=project_dir, check=False)
            subprocess.run(["git", "config", "user.email", "agent@skstudio.local"], cwd=project_dir, check=False)
        subprocess.run(["git", "add", "-A"], cwd=project_dir, check=False)
        subprocess.run(["git", "commit", "-q", "-m", message], cwd=project_dir, check=False)
    except Exception as exc:
        logger.warning("[AgentCoderV5] Git checkpoint skipped: %s", exc)


def _write_base_project_skeleton(
    tools: GodotAgentToolsV5,
    *,
    game_id: str,
    title: str,
    genre: str,
) -> None:
    """Bootstrap minimal valid Godot 4.8 project.godot, shaders, SFX, and main scene container."""
    is_3d = "racing" in genre.lower() or "3d" in genre.lower()
    win_w, win_h = (1280, 720) if is_3d else (720, 1280)
    orient = "landscape" if is_3d else "portrait"

    project_godot = (
        "; Engine configuration file.\n"
        "config_version=5\n\n"
        "[application]\n"
        f'config/name="{title}"\n'
        'run/main_scene="res://scenes/main.tscn"\n'
        'config/features=PackedStringArray("4.8", "GL Compatibility")\n\n'
        "[display]\n"
        f"window/size/viewport_width={win_w}\n"
        f"window/size/viewport_height={win_h}\n"
        'window/stretch/mode="canvas_items"\n'
        'window/stretch/aspect="keep"\n'
        f'window/handheld/orientation="{orient}"\n\n'
        "[rendering]\n"
        'renderer/rendering_method="gl_compatibility"\n'
        'renderer/rendering_method.mobile="gl_compatibility"\n'
        'environment/defaults/default_clear_color=Color(0.04, 0.05, 0.12, 1)\n'
        "textures/vram_compression/import_etc2_astc=true\n"
    )
    tools.write_file("project.godot", project_godot)

    main_tscn = (
        '[gd_scene load_steps=2 format=3]\n\n'
        '[ext_resource type="Script" path="res://scripts/main.gd" id="1_main"]\n\n'
        '[node name="Main" type="Node"]\n'
        'script = ExtResource("1_main")\n'
    )
    tools.write_file("scenes/main.tscn", main_tscn)

    generate_genny_sfx_pack(tools.project_dir / "assets" / "audio" / "sfx")
    compile_maneki_vfx_pack(tools.project_dir / "assets" / "shaders")


def _select_skill_context(router: StudioRouterV5, milestone_desc: str) -> tuple[list[str], str]:
    chosen = router.select_godot_skills(milestone_desc, list(GODOT_SKILLS_CATALOG.keys()), max_skills=3)
    blocks = [f"- [{k}]: {GODOT_SKILLS_CATALOG[k]}" for k in chosen if k in GODOT_SKILLS_CATALOG]
    return chosen, "\n".join(blocks)


def _milestone_specs(title: str, genre: str) -> list[dict[str, Any]]:
    is_racing = "racing" in genre.lower() or "drift" in genre.lower()
    core_desc = (
        "3D Arcade Highway Drift Racing: Camera3D chase cam, WorldEnvironment + DirectionalLight3D, "
        "scrolling neon highway road with guardrails & speedlines, sculpted multi-part player car (chassis, cabin, "
        "4 rotating wheels, glowing headlights/taillights), AI traffic vehicles, drift physics, nitro boost flame, "
        "coin pickups, speed/score/level HUD, and mobile touch steer/drift/nitro controls."
        if is_racing
        else "2D Neon Block Surge Puzzle: Deep midnight-navy glowing cyberpunk backdrop (`#0A0D1E`), centered 8x8 "
        "neon grid board with beveled glowing cells, 3 colorful polyomino block pieces in bottom tray, live "
        "placement preview & animations, row/column clear flash + `CPUParticles2D` bursts + floating `+100 COMBO!` "
        "labels, surge fever meter, top HUD (Level, Score/Target, Coins, Combo), and mobile touch controls."
    )
    return [
        {
            "id": "M1_CORE_LOOP",
            "title": "Playable Core Loop + Strict Screen Isolation + Mobile Touch Controls",
            "target_files": ["scripts/game_state.gd", "scripts/core_gameplay.gd", "scripts/main.gd"],
            "goal": (
                f"Implement Milestone 1 for '{title}' ({genre}): {core_desc} "
                "Create `scripts/game_state.gd` (extends Node, storing coins=500, current_level=1, score=0, "
                "unlocked_items, upgrades, and offline JSON save_game()/load_game() at `user://save_v5.json`), "
                "`scripts/core_gameplay.gd` (extends Node2D or Node3D MUST explicitly declare `var current_level: int = 1`, "
                "`signal level_completed(score: int, coins: int)`, `func start_level(lvl_idx: int, lvl_data: Dictionary = {}) -> void`, "
                "and `func demo_tick(delta: float) -> void` that actively plays a move every ~0.8s with visible animations, "
                "particle bursts, and score gains — build ALL child nodes programmatically in `_ready()`, NEVER `@onready $Child`!), "
                "and `scripts/main.gd` (extends Node, with a strict `show_screen(screen_name: String)` state machine that "
                "guards `if is_instance_valid(scr):` and hides/disables ALL other screens via `.visible = false` so `core_gameplay` "
                "NEVER overlaps Home, Shop, or Level Select!)."
            ),
        },
        {
            "id": "M2_LEVELS_PROGRESSION",
            "title": "10 Progressive Levels + Escalating Difficulty",
            "target_files": ["scripts/level_manager.gd", "data/levels.json"],
            "goal": (
                f"Implement Milestone 2 for '{title}': Create `data/levels.json` with 10 distinct progressive "
                "levels (level 1..10, unique name, neon color theme hex, target_score 350..3000, difficulty multiplier, "
                "coin_reward) and `scripts/level_manager.gd` to load `res://data/levels.json` safely with built-in "
                "fallback and expose `get_level(idx: int) -> Dictionary` and `get_total_levels() -> int`."
            ),
        },
        {
            "id": "M3_HOME_GARAGE_ECONOMY",
            "title": "Animated Home, Garage/Shop, Upgrades & Offline Save",
            "target_files": ["scripts/shop_garage.gd"],
            "goal": (
                f"Implement Milestone 3 for '{title}': Create `scripts/shop_garage.gd` (extends Control, full-rect "
                "opaque dark-neon panel `#0C1026` built 100% programmatically in `_ready()` with `.new()` + `add_child()` — "
                "NEVER use `@onready var x = $Child` or `get_node(...)`!) displaying 5 original unlockable items "
                "(cars or neon block themes) with coin prices, 3 upgrade tracks (max level 5) with escalating costs, "
                "buy/equip/upgrade buttons, animated preview card, `buy_next_demo_upgrade()` helper for walkthrough, "
                "and persistence through the passed `game_state` Node instance (`user://save_v5.json`). Use ONLY valid "
                "Godot 4 Control presets (`PRESET_FULL_RECT`, `PRESET_TOP_WIDE`, `PRESET_BOTTOM_WIDE`, `PRESET_CENTER`) "
                "and `create_tween()`."
            ),
        },
        {
            "id": "M4_VFX_AUDIO_POLISH",
            "title": "Multi-Note Synthwave Audio Manager (genny SFX + BGM) & VFX",
            "target_files": ["scripts/audio_manager.gd"],
            "goal": (
                f"Implement Milestone 4 for '{title}': Create `scripts/audio_manager.gd` (extends Node) that loads "
                "imported WAV files from `res://assets/audio/sfx/` using `load(\"res://assets/audio/sfx/...\")` "
                "(NEVER `AudioStreamWAV.load_from_file(\"res://...\")`!) on default `\"Master\"` bus (NEVER call "
                "`AudioServer.add_bus()`). In `_ready()`, synthesize an upbeat 4-second multi-note arpeggiated "
                "synthwave melody (`[261.63, 329.63, 392.0, 523.25, 440.0, 392.0, 329.63, 293.66]` Hz notes with "
                "envelope decay, NOT a flat low-frequency drone!) in a looping `AudioStreamWAV` (`volume_db = -8.0`) "
                "and start `.play()` immediately, PLUS a multi-channel `play_sfx(name: String)` player for `click`, "
                "`coin`, `place`, `clear`, `win`, `lose`, `boost`, `collision`."
            ),
        },
        {
            "id": "M5_ADMANAGER_WALKTHROUGH",
            "title": "AdManager Hooks + Full 246s Multi-Screen Walkthrough Automation",
            "target_files": ["scripts/ad_manager.gd", "scripts/main.gd"],
            "goal": (
                f"Implement Milestone 5 for '{title}': Create `scripts/ad_manager.gd` (Node) with offline-safe "
                "`show_rewarded_ad(on_reward: Callable)` and `show_interstitial()`, and update `scripts/main.gd` "
                "so it instantiates and `add_child()`s `game_state`, `level_manager`, `shop_garage`, `audio_manager`, "
                "`core_gameplay`, and `ad_manager` via `load(\"res://scripts/...\").new()`. "
                "PURE-CODE SAFETY: NEVER use `@onready $Child` or `get_node(...)`; create every screen container in `_ready()` "
                "and guard every `.visible = ...` with `if is_instance_valid(node):`! "
                "SAFE API CONTRACT: Only call methods/properties that exist on `core_gameplay` (use `if core_gameplay.has_method(\"start_level\"): core_gameplay.start_level(lvl, lvl_data)` and NEVER assign undeclared properties!). "
                "STRICT SCREEN ISOLATION: `show_screen(name)` MUST set `.visible = false` and `process_mode = Node.PROCESS_MODE_DISABLED` "
                "on EVERY inactive screen (especially `core_gameplay` when on Splash/Home/Garage/LevelSelect!) so zero UI overlap occurs. "
                "ACTIVE 246s WALKTHROUGH BOT (`OS.get_environment(\"SK_WALKTHROUGH_BOT\") == \"1\"`): "
                "Support `var bot_speed: float = 20.0 if OS.get_environment(\"SK_WALKTHROUGH_FAST_SMOKE\") == \"1\" else 1.0` "
                "multiplying `bot_timer += delta * bot_speed` so fast headless smoke testing exercises ALL screens + gameplay in 3s! "
                "Normal timeline: 0-6s Animated Neon Splash (progress bar 0->100% + startup chime) -> "
                "6-16s Animated Home Menu (pulsing neon title, coins/level HUD, PLAY/SHOP/LEVELS buttons) -> "
                "16-34s Garage & Shop (visibly highlight items, buy 2 upgrades with `audio_manager.play_sfx(\"coin\")`, equip theme) -> "
                "34-46s Level Select (10-level glowing grid, click Level 1 with click SFX) -> "
                "46-246s Active Live Gameplay across Levels 1 -> Win Overlay (+fanfare SFX) -> Level 2 -> Win Overlay -> Level 3, "
                "calling `core_gameplay.demo_tick(delta)` every frame with synced `place`/`clear`/`coin`/`win` SFX!"
            ),
        },
    ]


def _generate_files_safe(
    router: StudioRouterV5,
    role: str,
    prompt: str,
    *,
    fallback_role: str = "decision_router",
    max_tokens: int = 8192,
    max_wall_s: float = 85.0,
) -> tuple[list[tuple[str, str]], str]:
    """Generate code files using delimiter blocks (immune to JSON escaping errors) with fallback role."""
    roles = [role] if role == fallback_role else [role, fallback_role]
    last_err: Exception | None = None
    for r in roles:
        try:
            raw, model_used = router.generate_with_backoff(
                r,
                prompt,
                max_tokens=max_tokens,
                max_wall_s=max_wall_s,
            )
            files = _extract_files_from_llm_text(raw)
            if files:
                return files, model_used
            logger.warning("[AgentCoderV5] No file blocks extracted from role=%s model=%s (%d chars)", r, model_used, len(raw))
        except Exception as exc:
            last_err = exc
            logger.warning("[AgentCoderV5] Generation failed on role=%s: %s", r, str(exc)[:200])
    logger.warning("[AgentCoderV5] All roles failed to return file blocks: %s", last_err)
    return [], "failed"


def build_game_iteratively_v5(
    *,
    game_dir: Path,
    game_id: str,
    title: str,
    genre: str,
    router: StudioRouterV5 | None = None,
    max_fix_rounds: int = 3,
) -> dict[str, Any]:
    """Build a complete Godot 4.8 game across 5 iterative LLM-coded milestones with real Godot checks."""
    t0 = time.monotonic()
    router = router or StudioRouterV5()
    godot_bin, _ = _ensure_godot_and_templates()
    tools = GodotAgentToolsV5(game_dir, godot_bin, router)

    _write_base_project_skeleton(tools, game_id=game_id, title=title, genre=genre)
    _git_checkpoint(game_dir, f"init: bootstrap Godot 4.8 project skeleton for {game_id}")

    format_instructions = (
        "OUTPUT FORMAT (REQUIRED — DO NOT USE JSON):\n"
        "Output each complete file wrapped in exact delimiters:\n"
        "<<<FILE:scripts/example.gd>>>\n"
        "extends Node\n"
        "...\n"
        "<<<END_FILE>>>\n"
    )

    milestone_results: list[dict[str, Any]] = []
    for spec in _milestone_specs(title, genre):
        m_id = spec["id"]
        skills_used, skills_text = _select_skill_context(router, spec["goal"])
        existing_files = tools.list_files()
        existing_snippets = {
            f: tools.read_file(f, max_chars=2500)
            for f in (
                "scripts/game_state.gd",
                "scripts/core_gameplay.gd",
                "scripts/shop_garage.gd",
                "scripts/audio_manager.gd",
                "scripts/main.gd",
            )
            if f in existing_files
        }

        prompt = (
            f"You are the SK Game Studio v5.0 Godot 4.8 Coding Agent working on '{title}' ({genre}).\n"
            f"Milestone: {m_id} — {spec['title']}\n"
            f"Goal: {spec['goal']}\n\n"
            f"Active Godot 4.8 Skills (max 3):\n{skills_text}\n\n"
            f"Existing project files: {json.dumps(existing_files)}\n"
            f"Key existing scripts (for exact API consistency): {json.dumps(existing_snippets)[:9500]}\n\n"
            f"Required target files to write/update: {json.dumps(spec['target_files'])}\n"
            "STRICT GODOT 4.8 RULES:\n"
            "- Every script MUST compile cleanly in Godot 4.8 headless (`SCRIPT ERROR = 0`).\n"
            "- PURE-CODE SCRIPTS HAVE NO .tscn CHILD NODES: NEVER use `@onready var x = $Child` or `get_node(...)`! Create all child nodes programmatically via `.new()` + `add_child()` inside `_ready()`.\n"
            "- Comments MUST use `#` (NEVER C-style `//`!).\n"
            "- NEVER call non-static functions or members on a `class_name` directly (instantiate with `load(\"res://scripts/...\").new()`).\n"
            "- NEVER assign or call undeclared properties/methods on another script — match the exact declarations in existing scripts above.\n"
            "- NEVER call `add_child(tween)` (use `create_tween()`).\n"
            "- NEVER use `Control.PRESET_TOP` (use `PRESET_TOP_WIDE` / `PRESET_FULL_RECT`).\n"
            "- NEVER call `AudioServer.add_bus()` or `AudioServer.set_bus_parent()` (use `\"Master\"` bus).\n"
            "- NEVER pass `res://` directly to `AudioStreamWAV.load_from_file()` — use `load(\"res://...\")` or procedural `AudioStreamWAV`.\n"
            f"{format_instructions}"
        )

        written_files: list[str] = []
        files_out, model_used = _generate_files_safe(router, "godot_coder", prompt, fallback_role="decision_router")
        for rel, content in files_out:
            tools.write_file(rel, content)
            written_files.append(rel)

        check = tools.run_godot_check(milestone_id=m_id)
        fix_rounds = 0
        while not check["ok"] and fix_rounds < max_fix_rounds:
            fix_rounds += 1
            err_summary = "\n".join(check.get("error_lines") or check.get("log_tail")[-15:])
            files_to_inspect = sorted(set(list(spec["target_files"]) + list(check.get("broken_files") or [])))
            broken_context = {
                f: tools.read_file_numbered(f, max_chars=7500)
                for f in files_to_inspect
                if tools.read_file(f)
            }
            # Use fast, high-precision Gemini decision_router immediately on repair rounds for reliable multi-file fixes
            repair_role = "decision_router"
            repair_fallback = "godot_coder"

            fix_prompt = (
                f"Godot 4.8 headless check FAILED on milestone {m_id} (repair round {fix_rounds}/{max_fix_rounds}).\n"
                f"Exact Godot Errors with File & Line Numbers:\n{err_summary}\n\n"
                f"Line-numbered Broken & Target Files (do NOT include line numbers in your output!):\n"
                f"{json.dumps(broken_context)[:18000]}\n\n"
                "Fix EVERY syntax, parse, runtime, null-node, type, class/instance, screen-isolation, audio, and API error across ALL broken files above so "
                "`godot --headless --check-only --script`, `--quit-after 30`, AND `SK_WALKTHROUGH_BOT=1 SK_WALKTHROUGH_FAST_SMOKE=1 --quit-after 180` exit 0 with ZERO SCRIPT ERRORs.\n"
                "CRITICAL REMINDERS:\n"
                "- NEVER use `@onready var x = $Child` or `get_node(...)` — instantiate all UI/child nodes programmatically in `_ready()` and guard `.visible` with `if is_instance_valid(node):`!\n"
                "- GDScript comments use `#`, NEVER `//`!\n"
                "- NEVER call non-static methods/properties on a class name — always instantiate `load(\"res://scripts/...\").new()`.\n"
                "- NEVER call `add_child(tween)`, NEVER use `PRESET_TOP`, NEVER call `AudioServer.add_bus()`/`set_bus_parent()`.\n"
                "- Return COMPLETE, valid, clean GDScript file contents (no line-number prefixes) for every file you fix.\n"
                f"{format_instructions}"
            )
            fix_files, fix_model = _generate_files_safe(
                router,
                repair_role,
                fix_prompt,
                fallback_role=repair_fallback,
                max_tokens=8192,
                max_wall_s=85.0,
            )
            model_used = f"{model_used}->{fix_model}"
            for rel, content in fix_files:
                tools.write_file(rel, content)
                written_files.append(rel)
            check = tools.run_godot_check(milestone_id=m_id)

        if check["ok"]:
            _git_checkpoint(game_dir, f"milestone({m_id}): verified Godot 4.8 check PASS (0 script errors)")

        milestone_results.append(
            {
                "milestone": m_id,
                "skills_used": skills_used,
                "model_used": model_used,
                "files_written": sorted(set(written_files)),
                "fix_rounds": fix_rounds,
                "godot_check": check,
            }
        )
        logger.info(
            "[AgentCoderV5] %s -> ok=%s | script_errors=%d | fix_rounds=%d | skills=%s",
            m_id,
            check["ok"],
            check["script_error_count"],
            fix_rounds,
            skills_used,
        )

    final_check = tools.run_godot_check(milestone_id="M5_ADMANAGER_WALKTHROUGH")
    all_files = tools.list_files()
    return {
        "agent": "agent_coder_v5",
        "game_id": game_id,
        "title": title,
        "genre": genre,
        "status": "PASS" if final_check["ok"] and len(all_files) >= 8 else "FAIL",
        "elapsed_s": round(time.monotonic() - t0, 2),
        "project_files": all_files,
        "milestones": milestone_results,
        "final_godot_check": final_check,
    }


def repair_from_qa_defects(
    *,
    game_dir: Path,
    game_title: str,
    defects: list[str],
    router: StudioRouterV5 | None = None,
) -> dict[str, Any]:
    """Iteratively patch a Godot 4.8 project based on Native Video+Audio QA or recording defects (JSON-crash-free)."""
    router = router or StudioRouterV5()
    godot_bin, _ = _ensure_godot_and_templates()
    tools = GodotAgentToolsV5(game_dir, godot_bin, router)
    target_scripts = [
        f for f in ("scripts/main.gd", "scripts/core_gameplay.gd", "scripts/audio_manager.gd", "scripts/shop_garage.gd")
        if (game_dir / f).is_file()
    ]
    context = {f: tools.read_file_numbered(f, max_chars=4500) for f in target_scripts}

    prompt = (
        f"Native Video+Audio QA / Walkthrough Recorder flagged critical defects in '{game_title}':\n"
        f"{json.dumps(defects, ensure_ascii=False)}\n\n"
        f"Current line-numbered scripts (do NOT include line numbers in your output!):\n{json.dumps(context)[:16000]}\n\n"
        "Upgrade the Godot 4.8 scripts to permanently fix EVERY defect:\n"
        "1. ZERO RUNTIME ERRORS: NEVER use `@onready var x = $Child` or `get_node(...)` — create all child nodes programmatically in `_ready()`. Fix any `SCRIPT ERROR` / missing property/method mismatches between `main.gd` and `core_gameplay.gd` (`var current_level: int = 1`, `func start_level(lvl_idx: int, lvl_data: Dictionary = {})`, `func demo_tick(delta: float)`).\n"
        "2. SCREEN ISOLATION: `main.gd` MUST have `show_screen(name)` that guards `if is_instance_valid(scr):` and sets `.visible = false` and "
        "`process_mode = Node.PROCESS_MODE_DISABLED` on ALL inactive screens (especially hiding `core_gameplay` during Splash/Home/Garage/LevelSelect).\n"
        "3. LIVE 246s WALKTHROUGH + FAST SMOKE: When `SK_WALKTHROUGH_BOT == \"1\"`, `main.gd` MUST smoothly transition "
        "(with `var bot_speed = 20.0 if OS.get_environment(\"SK_WALKTHROUGH_FAST_SMOKE\") == \"1\" else 1.0`): "
        "Splash (0-6s) -> Home (6-16s) -> Garage/Shop (16-34s, buy 2 upgrades + coin SFX) -> Level Select (34-46s) -> "
        "Active Gameplay Levels 1, 2, 3+ (46-246s, calling `core_gameplay.demo_tick(delta)` every frame so pieces move, clear lines, burst particles, and trigger Win overlays).\n"
        "4. VISUAL POLISH: Rich dark midnight-navy neon background (`#0A0D1E`), glowing `StyleBoxFlat` cards, crisp HUD, zero flat grey placeholders.\n"
        "5. AUDIO POLISH: Upbeat multi-note synthwave melody BGM (NOT a flat low drone!) + synced `click`/`coin`/`place`/`clear`/`win` SFX.\n"
        "6. Keep `SCRIPT ERROR = 0`.\n\n"
        "OUTPUT FORMAT (REQUIRED — DO NOT USE JSON):\n"
        "<<<FILE:scripts/main.gd>>>\n...\n<<<END_FILE>>>\n"
    )
    files_out, model_used = _generate_files_safe(
        router,
        "decision_router",
        prompt,
        fallback_role="godot_coder",
        max_tokens=8192,
        max_wall_s=85.0,
    )
    written: list[str] = []
    for rel, content in files_out:
        tools.write_file(rel, content)
        written.append(rel)

    check = tools.run_godot_check(milestone_id="M5_ADMANAGER_WALKTHROUGH")
    for _ in range(2):
        if check["ok"]:
            break
        err_summary = "\n".join(check.get("error_lines") or check.get("log_tail")[-10:])
        broken = {f: tools.read_file_numbered(f, max_chars=6000) for f in (check.get("broken_files") or target_scripts) if tools.read_file(f)}
        fix_p = (
            f"Fix these Godot 4.8 compile/runtime errors after QA patch:\n{err_summary}\n\n"
            f"Files:\n{json.dumps(broken)[:14000]}\n\n"
            "Output ONLY fixed files using `<<<FILE:scripts/...>>>\n...\n<<<END_FILE>>>`."
        )
        fix_files, _ = _generate_files_safe(router, "decision_router", fix_p, fallback_role="godot_coder", max_tokens=8192, max_wall_s=75.0)
        for rel, content in fix_files:
            tools.write_file(rel, content)
            written.append(rel)
        check = tools.run_godot_check(milestone_id="M5_ADMANAGER_WALKTHROUGH")

    if check["ok"]:
        _git_checkpoint(game_dir, f"qa-fix: addressed {len(defects)} Video/Audio QA defects")
    return {"status": "PASS" if check["ok"] else "FAIL", "model_used": model_used, "written": sorted(set(written)), "check": check}


def run_v5_upg4_self_test(out_dir: str = "stage4_5_outputs") -> dict[str, Any]:
    """V5-UPG-4 verification: run the real Iterative Godot 4.8 Coding Agent end-to-end."""
    root = Path(out_dir) / "v5_upg4_agent_verify"
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    report = build_game_iteratively_v5(
        game_dir=root / "godot_project",
        game_id="v5-upg4-verify",
        title="Neon Block Surge V5 Agent Verify",
        genre="puzzle_2d_3d",
    )
    out_path = Path(out_dir) / "v5_upg4_agent_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
