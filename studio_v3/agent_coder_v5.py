"""SK Game Studio v5.0 — V5-UPG-4: Real Iterative Godot 4.8 Coding Agent (`agent_coder_v5.py`).

Replaces hardcoded demo templates with a real LLM-driven iterative coding agent:
- 4 Lean Tools: `read_file`, `write_file`, `list_files`, `run_godot_check`
- Godot-Only Smart Skill Router (max 2-3 Godot 4.8 skills per call; blocks Unity/Unreal/Roblox)
- 5 Progressive Milestones:
  1. Playable Core Loop + Mobile Touch Controls + Strict Screen Isolation Architecture (1280x720 full-bleed)
  2. 10 Progressive Levels + Difficulty/Reward Curve
  3. Animated Home, Garage/Shop, Upgrade Economy & Offline Save (`user://save_v5.json`)
  4. VFX (`maneki-vfx` shaders), Lighting/Clearcoat & Looping Multi-Note Audio (`genny` SFX + Synthwave BGM)
  5. AdManager Hooks, Active 246s Walkthrough Bot & Visual Polish
- Uses robust `<<<FILE:path>>>...<<<END_FILE>>>` delimiter parsing (with JSON fallback) + `generate_strong_code()`.
- Pure-code scene safety: enforces programmatic node creation (`var x := VBoxContainer.new(); add_child(x)`),
  blocks `@onready var x = $Child` / `get_node(...)`, enforces `LOOP_FORWARD` + `loop_end` on procedural BGM,
  and verifies REAL screen transitions (`HOME` -> `SHOP` -> `LEVEL_SELECT` -> `GAMEPLAY` + `DEMO_MOVE`) in the
  M5 fast headless walkthrough smoke test BEFORE the 4-minute recording!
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
        "Build vibrant dark-neon 1280x720 CanvasLayer UI programmatically in `_ready()` (NEVER `@onready $Node`!). "
        "Mount ALL Control screens inside a `CanvasLayer` with explicit `size = Vector2(1280, 720)` and "
        "`set_anchors_preset(Control.PRESET_FULL_RECT)` so Controls NEVER collapse to (0,0) under a Node root! "
        "Use rich `#0A0D1E` midnight navy backdrop (NEVER flat grey or black!), glowing `StyleBoxFlat` rounded cards "
        "with cyan/magenta/gold borders, large touch buttons (min 56px height), and strict single-active-screen isolation."
    ),
    "godot4_3d_lighting_pbr": (
        "Use `WorldEnvironment` with `Environment` (ACES tonemap, subtle glow), `DirectionalLight3D` "
        "with soft shadows, `StandardMaterial3D` with `metallic`, `roughness`, `clearcoat_enabled = true`."
    ),
    "godot4_2d_puzzle_grid": (
        "Build a full-viewport 1280x720 cyberpunk puzzle scene: deep animated `#0A0D1E` neon backdrop filling "
        "`Rect2(0, 0, 1280, 720)`, crisp centered 8x8 glowing neon grid board (`cell_size = 56`, board `448x448` "
        "drawn via `_draw()` + beveled glowing tiles at `origin = Vector2(360, 118)`), 3 vibrant glowing polyomino "
        "pieces in a styled right-side tray (`x = 870..1230`), top HUD bar (`Level`, `Score / Target`, `Coins`, "
        "`Combo`, `Surge Meter`), animated placement highlight, row/column clear flash, floating `+100 COMBO!` "
        "popups, and `CPUParticles2D` bursts on every placement & clear. Call `queue_redraw()` on every state change!"
    ),
    "godot4_audio_bus_sfx": (
        "Load imported `.wav` files with `load(\"res://assets/audio/sfx/...\")` (NEVER pass raw `res://` to "
        "`AudioStreamWAV.load_from_file()`!). Use `AudioStreamPlayer` on `bus = \"Master\"` (NEVER `AudioServer.add_bus()`). "
        "In `_ready()`, synthesize an upbeat 4-second multi-note arpeggiated synthwave melody (8-note chord progression "
        "at 261-523Hz, NOT a flat drone!) in an `AudioStreamWAV` AND YOU MUST SET BOTH "
        "`bgm_stream.loop_mode = AudioStreamWAV.LOOP_FORWARD` AND `bgm_stream.loop_end = sample_count` "
        "(otherwise Godot 4 stops playback after 4 seconds!) at `volume_db = -8.0`, then call `.play()`, PLUS play "
        "bright synced SFX (`sfx_ui_click`, `sfx_coin`, `sfx_block_place`, `sfx_line_clear`, `sfx_win_fanfare`, "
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
        """Run real Godot 4.8 headless import + per-script `--check-only` + boot check + M5 walkthrough smoke test."""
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
        smoke_output = ""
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
                    "--fixed-fps",
                    "60",
                    "--path",
                    str(self.project_dir),
                    "--quit-after",
                    "300",
                ],
                env=smoke_env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            smoke_rc = smoke_proc.returncode
            smoke_output = (smoke_proc.stdout or "") + "\n" + (smoke_proc.stderr or "")
            combined_logs.append("[walkthrough-fast-smoke]\n" + smoke_output)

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

        # Contract checks for M4 (looping AudioStreamWAV BGM + real audio playback) & M5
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
                if "LOOP_FORWARD" not in audio_src or "loop_end" not in audio_src:
                    script_error_count += 1
                    error_with_loc.append(
                        "CONTRACT ERROR: scripts/audio_manager.gd MUST set BOTH `bgm_stream.loop_mode = AudioStreamWAV.LOOP_FORWARD` AND `bgm_stream.loop_end = sample_count` so BGM loops continuously across the entire 246s walkthrough instead of stopping after 4 seconds!"
                    )
                    if "scripts/audio_manager.gd" not in broken_files:
                        broken_files.append("scripts/audio_manager.gd")

        if milestone_id == "M5_ADMANAGER_WALKTHROUGH":
            main_src = self.read_file("scripts/main.gd", max_chars=16000)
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
                        "CONTRACT ERROR: scripts/main.gd missing `SK_WALKTHROUGH_FAST_SMOKE` fast-transition multiplier (`var bot_speed = 25.0 if OS.get_environment(\"SK_WALKTHROUGH_FAST_SMOKE\") == \"1\" else 1.0`) so runtime smoke test exercises ALL screens + Gameplay!"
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

            # Runtime verification: prove Splash -> Home -> Shop -> Level Select -> Gameplay + DEMO_MOVE actually ran!
            smoke_upper = smoke_output.upper()
            missing_transitions: list[str] = []
            if "[WALKTHROUGH] SCREEN=HOME" not in smoke_upper:
                missing_transitions.append("[WALKTHROUGH] SCREEN=HOME")
            if "[WALKTHROUGH] SCREEN=SHOP" not in smoke_upper and "[WALKTHROUGH] SCREEN=GARAGE" not in smoke_upper:
                missing_transitions.append("[WALKTHROUGH] SCREEN=SHOP")
            if "[WALKTHROUGH] SCREEN=LEVEL_SELECT" not in smoke_upper:
                missing_transitions.append("[WALKTHROUGH] SCREEN=LEVEL_SELECT")
            if "[WALKTHROUGH] SCREEN=GAMEPLAY" not in smoke_upper:
                missing_transitions.append("[WALKTHROUGH] SCREEN=GAMEPLAY")
            if "[WALKTHROUGH] DEMO_MOVE" not in smoke_upper:
                missing_transitions.append("[WALKTHROUGH] DEMO_MOVE")
            if missing_transitions:
                script_error_count += 1
                error_with_loc.append(
                    "CONTRACT ERROR: M5 fast walkthrough smoke test did NOT execute all required screens/gameplay moves! "
                    f"Missing runtime log markers: {missing_transitions}. "
                    "Ensure `main.gd` prints `[WALKTHROUGH] SCREEN=HOME/SHOP/LEVEL_SELECT/GAMEPLAY` inside `show_screen()` "
                    "and advances `bot_timer += delta * (25.0 if OS.get_environment(\"SK_WALKTHROUGH_FAST_SMOKE\") == \"1\" else 1.0)` "
                    "through 0-6s Splash -> 6-16s Home -> 16-34s Shop -> 34-46s Level Select -> 46-246s Gameplay, "
                    "AND `core_gameplay.gd` prints `[WALKTHROUGH] DEMO_MOVE` when placing a block/driving in `demo_tick(delta)`!"
                )
                for f in ("scripts/main.gd", "scripts/core_gameplay.gd"):
                    if f not in broken_files:
                        broken_files.append(f)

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
    """Bootstrap full-bleed 1280x720 Godot 4.8 project.godot, shaders, SFX, and main scene container."""
    win_w, win_h = 1280, 720
    orient = "landscape"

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
        'window/stretch/aspect="expand"\n'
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
        "3D Arcade Highway Drift Racing (1280x720 landscape): Camera3D chase cam, WorldEnvironment + DirectionalLight3D, "
        "scrolling neon highway road with guardrails & speedlines, sculpted multi-part player car (chassis, cabin, "
        "4 rotating wheels, glowing headlights/taillights), AI traffic vehicles, drift physics, nitro boost flame, "
        "coin pickups, speed/score/level HUD inside a CanvasLayer, and mobile touch steer/drift/nitro controls."
        if is_racing
        else "2D Neon Block Surge Puzzle (full-bleed 1280x720 viewport): Deep midnight-navy glowing cyberpunk backdrop "
        "drawn across the entire `1280x720` screen (`#0A0D1E` with subtle animated neon grid lines), a crisp centered "
        "8x8 glowing neon board (`cell_size = 56`, `board_origin = Vector2(360, 118)`, beveled glowing cells with cyan/"
        "magenta/gold/emerald colors drawn in `_draw()`), 3 colorful polyomino block pieces in a glowing right-hand tray "
        "(`x = 870..1230`), live placement highlight & animated ghost preview, row/column clear flash + `CPUParticles2D` "
        "bursts + floating `+100 COMBO!` labels, surge fever meter bar, crisp top HUD (`Level`, `Score / Target`, "
        "`Coins`, `Combo`) in a `CanvasLayer`, and full touch/mouse drag-or-tap controls."
    )
    return [
        {
            "id": "M1_CORE_LOOP",
            "title": "Playable Core Loop + Full-Bleed 1280x720 CanvasLayer UI + Screen Isolation",
            "target_files": ["scripts/game_state.gd", "scripts/core_gameplay.gd", "scripts/main.gd"],
            "goal": (
                f"Implement Milestone 1 for '{title}' ({genre}): {core_desc} "
                "Create `scripts/game_state.gd` (extends Node, storing coins=500, current_level=1, score=0, "
                "unlocked_items, upgrades, and offline JSON save_game()/load_game() at `user://save_v5.json`), "
                "`scripts/core_gameplay.gd` (extends Node2D or Node3D MUST explicitly declare `var current_level: int = 1`, "
                "`signal level_completed(score: int, coins: int)`, `func start_level(lvl_idx: int, lvl_data: Dictionary = {}) -> void`, "
                "and `func demo_tick(delta: float) -> void` that actively places a piece / advances gameplay every ~0.8s with "
                "visible board updates via `queue_redraw()`, particle bursts, floating score popups, score gains, AND prints "
                "`print(\"[WALKTHROUGH] DEMO_MOVE score=\" + str(score))` on each move — build ALL child nodes programmatically "
                "in `_ready()`, NEVER `@onready $Child`, NEVER render a blank black screen!), "
                "and `scripts/main.gd` (extends Node, creating a `CanvasLayer` `ui_layer` for ALL Control screens with "
                "explicit `size = Vector2(1280, 720)` and `PRESET_FULL_RECT`, plus a strict `show_screen(screen_name: String)` "
                "state machine that prints `print(\"[WALKTHROUGH] SCREEN=\" + screen_name.to_upper())`, guards "
                "`if is_instance_valid(scr):`, and hides/disables ALL other screens via `.visible = false` so `core_gameplay` "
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
                "`size = Vector2(1280, 720)` opaque dark-neon panel `#0C1026` built 100% programmatically in `_ready()` "
                "with `.new()` + `add_child()` — NEVER use `@onready var x = $Child` or `get_node(...)`!) displaying "
                "5 original unlockable items (cars or neon block themes) with coin prices, 3 upgrade tracks (max level 5) "
                "with escalating costs, buy/equip/upgrade buttons, animated preview card, `buy_next_demo_upgrade()` helper "
                "for walkthrough, and persistence through the passed `game_state` Node instance (`user://save_v5.json`). "
                "Use ONLY valid Godot 4 Control presets (`PRESET_FULL_RECT`, `PRESET_TOP_WIDE`, `PRESET_BOTTOM_WIDE`, "
                "`PRESET_CENTER`) and `create_tween()`."
            ),
        },
        {
            "id": "M4_VFX_AUDIO_POLISH",
            "title": "Continuous Looping Multi-Note Synthwave Audio Manager (genny SFX + BGM) & VFX",
            "target_files": ["scripts/audio_manager.gd"],
            "goal": (
                f"Implement Milestone 4 for '{title}': Create `scripts/audio_manager.gd` (extends Node) that loads "
                "imported WAV files from `res://assets/audio/sfx/` using `load(\"res://assets/audio/sfx/...\")` "
                "(NEVER `AudioStreamWAV.load_from_file(\"res://...\")`!) on default `\"Master\"` bus (NEVER call "
                "`AudioServer.add_bus()`). In `_ready()`, synthesize an upbeat 4-second multi-note arpeggiated "
                "synthwave melody (`[261.63, 329.63, 392.0, 523.25, 440.0, 392.0, 329.63, 293.66]` Hz notes with "
                "warm synth harmonics & bass pulse, NOT a flat low-frequency drone!) in an `AudioStreamWAV` AND YOU MUST "
                "SET BOTH `bgm_stream.loop_mode = AudioStreamWAV.LOOP_FORWARD` AND `bgm_stream.loop_end = sample_count` "
                "so the BGM loops seamlessly for the entire 4-minute video at `volume_db = -8.0` and starts `.play()` "
                "immediately, PLUS a multi-channel `play_sfx(name: String)` player for `click`, `coin`, `place`, "
                "`clear`, `win`, `lose`, `boost`, `collision`."
            ),
        },
        {
            "id": "M5_ADMANAGER_WALKTHROUGH",
            "title": "AdManager Hooks + Full 246s Multi-Screen Walkthrough Automation",
            "target_files": ["scripts/ad_manager.gd", "scripts/main.gd"],
            "goal": (
                f"Implement Milestone 5 for '{title}': Create `scripts/ad_manager.gd` (Node) with offline-safe "
                "`show_rewarded_ad(on_reward: Callable)` and `show_interstitial()`, and update `scripts/main.gd` "
                "so it instantiates and `add_child()`s `game_state`, `level_manager`, `audio_manager`, `ad_manager`, "
                "`core_gameplay` (under root), AND a `CanvasLayer` `ui_layer` holding ALL Control screens (`splash_screen`, "
                "`home_screen`, `shop_garage`, `level_select_screen`, `win_overlay`) with explicit `size = Vector2(1280, 720)`! "
                "PURE-CODE SAFETY: NEVER use `@onready $Child` or `get_node(...)`; create every screen container in `_ready()` "
                "and guard every `.visible = ...` with `if is_instance_valid(node):`! "
                "SAFE API CONTRACT: Only call methods/properties that exist on `core_gameplay` (use `if core_gameplay.has_method(\"start_level\"): core_gameplay.start_level(lvl, lvl_data)`). "
                "STRICT SCREEN ISOLATION: `show_screen(name)` MUST print `print(\"[WALKTHROUGH] SCREEN=\" + name.to_upper())`, "
                "set `.visible = false` and `process_mode = Node.PROCESS_MODE_DISABLED` on EVERY inactive screen, and set "
                "`core_gameplay.visible = true` + `core_gameplay.process_mode = Node.PROCESS_MODE_INHERIT` when `name == \"GAMEPLAY\"`! "
                "ACTIVE 246s WALKTHROUGH BOT (`OS.get_environment(\"SK_WALKTHROUGH_BOT\") == \"1\"`): "
                "Support `var bot_speed: float = 25.0 if OS.get_environment(\"SK_WALKTHROUGH_FAST_SMOKE\") == \"1\" else 1.0` "
                "multiplying `bot_timer += delta * bot_speed` so fast headless smoke testing exercises ALL screens + gameplay! "
                "Normal timeline: 0-6s Animated Neon Splash (`SCREEN=SPLASH`, progress bar 0->100% + startup chime) -> "
                "6-16s Animated Home Menu (`SCREEN=HOME`, pulsing neon title, coins/level HUD, PLAY/SHOP/LEVELS buttons) -> "
                "16-34s Garage & Shop (`SCREEN=SHOP`, visibly highlight items, call `shop_garage.buy_next_demo_upgrade()` twice with `audio_manager.play_sfx(\"coin\")`) -> "
                "34-46s Level Select (`SCREEN=LEVEL_SELECT`, 10-level glowing grid, click Level 1 with click SFX) -> "
                "46-246s Active Live Gameplay (`SCREEN=GAMEPLAY`) across Levels 1 -> Win Overlay (+fanfare SFX) -> Level 2 -> Win Overlay -> Level 3, "
                "calling `core_gameplay.demo_tick(delta * bot_speed)` every frame so pieces visibly move, clear lines, burst particles, and print `[WALKTHROUGH] DEMO_MOVE`!"
            ),
        },
    ]


def _generate_files_safe(
    router: StudioRouterV5,
    role: str,
    prompt: str,
    *,
    fallback_role: str = "decision_router",
    max_tokens: int = 12288,
    max_wall_s: float = 90.0,
) -> tuple[list[tuple[str, str]], str]:
    """Generate code files via high-precision Gemini strong coder first, falling back to router roles."""
    last_err: Exception | None = None
    try:
        raw, model_used = router.generate_strong_code(prompt, max_tokens=max_tokens, max_wall_s=max_wall_s)
        files = _extract_files_from_llm_text(raw)
        if files:
            return files, model_used
        logger.warning(
            "[AgentCoderV5] No file blocks extracted from strong_code model=%s (%d chars)",
            model_used,
            len(raw),
        )
    except Exception as exc:
        last_err = exc
        logger.warning("[AgentCoderV5] strong_code failed: %s", str(exc)[:200])

    roles = [role] if role == fallback_role else [role, fallback_role]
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
            f: tools.read_file(f, max_chars=3000)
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
            f"Key existing scripts (for exact API consistency): {json.dumps(existing_snippets)[:11000]}\n\n"
            f"Required target files to write/update: {json.dumps(spec['target_files'])}\n"
            "STRICT GODOT 4.8 RULES:\n"
            "- Viewport is FULL-BLEED 1280x720 (`aspect=\"expand\"`). Place ALL Control UI inside a `CanvasLayer` with explicit `size = Vector2(1280, 720)`.\n"
            "- Every script MUST compile cleanly in Godot 4.8 headless (`SCRIPT ERROR = 0`).\n"
            "- PURE-CODE SCRIPTS HAVE NO .tscn CHILD NODES: NEVER use `@onready var x = $Child` or `get_node(...)`! Create all child nodes programmatically via `.new()` + `add_child()` inside `_ready()`.\n"
            "- Comments MUST use `#` (NEVER C-style `//`!).\n"
            "- NEVER call non-static functions or members on a `class_name` directly (instantiate with `load(\"res://scripts/...\").new()`).\n"
            "- NEVER assign or call undeclared properties/methods on another script — match the exact declarations in existing scripts above.\n"
            "- NEVER call `add_child(tween)` (use `create_tween()`).\n"
            "- NEVER use `Control.PRESET_TOP` (use `PRESET_TOP_WIDE` / `PRESET_FULL_RECT`).\n"
            "- NEVER call `AudioServer.add_bus()` or `AudioServer.set_bus_parent()` (use `\"Master\"` bus).\n"
            "- NEVER pass `res://` directly to `AudioStreamWAV.load_from_file()` — use `load(\"res://...\")` or procedural `AudioStreamWAV` with BOTH `loop_mode = AudioStreamWAV.LOOP_FORWARD` AND `loop_end = sample_count`.\n"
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
                f: tools.read_file_numbered(f, max_chars=8000)
                for f in files_to_inspect
                if tools.read_file(f)
            }
            repair_role = "decision_router"
            repair_fallback = "godot_coder"

            fix_prompt = (
                f"Godot 4.8 headless check FAILED on milestone {m_id} (repair round {fix_rounds}/{max_fix_rounds}).\n"
                f"Exact Godot Errors with File & Line Numbers:\n{err_summary}\n\n"
                f"Line-numbered Broken & Target Files (do NOT include line numbers in your output!):\n"
                f"{json.dumps(broken_context)[:20000]}\n\n"
                "Fix EVERY syntax, parse, runtime, null-node, type, class/instance, screen-isolation, audio-loop, walkthrough-transition, and API error across ALL broken files above so "
                "`godot --headless --check-only --script`, `--quit-after 30`, AND `SK_WALKTHROUGH_BOT=1 SK_WALKTHROUGH_FAST_SMOKE=1 --fixed-fps 60 --quit-after 300` exit 0 with ZERO SCRIPT ERRORs and ALL `[WALKTHROUGH]` markers printed.\n"
                "CRITICAL REMINDERS:\n"
                "- NEVER use `@onready var x = $Child` or `get_node(...)` — instantiate all UI/child nodes programmatically in `_ready()` and guard `.visible` with `if is_instance_valid(node):`!\n"
                "- In `audio_manager.gd`, set BOTH `bgm_stream.loop_mode = AudioStreamWAV.LOOP_FORWARD` AND `bgm_stream.loop_end = sample_count`!\n"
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
                max_tokens=12288,
                max_wall_s=90.0,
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
    context = {f: tools.read_file_numbered(f, max_chars=5500) for f in target_scripts}

    prompt = (
        f"Native Video+Audio QA / Walkthrough Recorder flagged critical defects in '{game_title}':\n"
        f"{json.dumps(defects, ensure_ascii=False)}\n\n"
        f"Current line-numbered scripts (do NOT include line numbers in your output!):\n{json.dumps(context)[:18000]}\n\n"
        "Upgrade the Godot 4.8 scripts to permanently fix EVERY defect:\n"
        "1. ZERO RUNTIME ERRORS: NEVER use `@onready var x = $Child` or `get_node(...)` — create all child nodes programmatically in `_ready()`. Fix any `SCRIPT ERROR` / missing property/method mismatches between `main.gd` and `core_gameplay.gd` (`var current_level: int = 1`, `func start_level(lvl_idx: int, lvl_data: Dictionary = {})`, `func demo_tick(delta: float)`).\n"
        "2. FULL-BLEED 1280x720 VISUALS & ZERO BLACK SCREEN: Place ALL Control screens inside a `CanvasLayer` with `size = Vector2(1280, 720)`. In `core_gameplay.gd`, render a full-screen 1280x720 `#0A0D1E` cyberpunk backdrop, a centered glowing 8x8 board (or 3D highway), 3 vibrant polyomino pieces in a visible tray, `CPUParticles2D` bursts, floating combo text, and top HUD — calling `queue_redraw()` on every move!\n"
        "3. SCREEN ISOLATION: `main.gd` MUST have `show_screen(name)` that prints `[WALKTHROUGH] SCREEN=<NAME>`, guards `if is_instance_valid(scr):`, and sets `.visible = false` + `process_mode = Node.PROCESS_MODE_DISABLED` on ALL inactive screens.\n"
        "4. LIVE 246s WALKTHROUGH + FAST SMOKE: When `SK_WALKTHROUGH_BOT == \"1\"`, `main.gd` MUST smoothly transition "
        "(with `var bot_speed = 25.0 if OS.get_environment(\"SK_WALKTHROUGH_FAST_SMOKE\") == \"1\" else 1.0`): "
        "Splash (0-6s) -> Home (6-16s) -> Shop (16-34s, buy 2 upgrades + coin SFX) -> Level Select (34-46s) -> "
        "Active Gameplay Levels 1, 2, 3+ (46-246s, calling `core_gameplay.demo_tick(delta * bot_speed)` every frame and printing `[WALKTHROUGH] DEMO_MOVE`).\n"
        "5. CONTINUOUS LOOPING BGM + SYNCED SFX: In `audio_manager.gd`, set BOTH `bgm_stream.loop_mode = AudioStreamWAV.LOOP_FORWARD` AND `bgm_stream.loop_end = sample_count` so upbeat multi-note synthwave BGM plays continuously for all 246s alongside synced `click`/`coin`/`place`/`clear`/`win` SFX.\n"
        "6. Keep `SCRIPT ERROR = 0`.\n\n"
        "OUTPUT FORMAT (REQUIRED — DO NOT USE JSON):\n"
        "<<<FILE:scripts/main.gd>>>\n...\n<<<END_FILE>>>\n"
    )
    files_out, model_used = _generate_files_safe(
        router,
        "decision_router",
        prompt,
        fallback_role="godot_coder",
        max_tokens=12288,
        max_wall_s=90.0,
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
        broken = {f: tools.read_file_numbered(f, max_chars=6500) for f in (check.get("broken_files") or target_scripts) if tools.read_file(f)}
        fix_p = (
            f"Fix these Godot 4.8 compile/runtime/contract errors after QA patch:\n{err_summary}\n\n"
            f"Files:\n{json.dumps(broken)[:16000]}\n\n"
            "Output ONLY fixed files using `<<<FILE:scripts/...>>>\n...\n<<<END_FILE>>>`."
        )
        fix_files, _ = _generate_files_safe(router, "decision_router", fix_p, fallback_role="godot_coder", max_tokens=12288, max_wall_s=85.0)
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
