"""SK Game Studio v5.0 — V5-UPG-4: Real Iterative Godot 4.8 Coding Agent (`agent_coder_v5.py`).

Replaces hardcoded demo templates with a real LLM-driven iterative coding agent:
- 4 Lean Tools: `read_file`, `write_file`, `list_files`, `run_godot_check`
- Godot-Only Smart Skill Router (max 2-3 Godot 4.8 skills per call; blocks Unity/Unreal/Roblox)
- 5 Progressive Milestones:
  1. Playable Core Loop + Full-Bleed 1280x720 CanvasLayer UI + Real Mechanics (8x8 Grid / 3D Highway)
  2. 10 Progressive Levels + Difficulty/Reward Curve
  3. Animated Home, Garage/Shop (5 unlockable items + 3 upgrade tracks + coin HUD), & Offline Save
  4. VFX (`maneki-vfx` shaders), Balanced Continuous Looping Synthwave BGM (-14 dB) + Loud Synced SFX (0 dB)
  5. AdManager Hooks, Active 246s Walkthrough Bot (Splash->Home->Shop->LevelSelect->Gameplay->Win->L2->L3)
- Resilient multi-format file extractor: `<<<FILE:path>>>...<<<END_FILE>>>` (including unclosed trailing blocks),
  markdown path-header fenced code blocks, and JSON fallback — zero lost LLM outputs!
- Pure-code scene safety + Depth & Runtime Contracts:
  - Blocks `@onready var x = $Child` / `get_node(...)` crashes on `.new()` scripts
  - Enforces real visual rendering (`_draw()` + `draw_rect` + `queue_redraw` + `CPUParticles2D` + `level_completed` + >=120 lines)
  - Enforces rich Shop/Garage (`buy_next_demo_upgrade` + `coins` + >=80 lines)
  - Enforces `LOOP_FORWARD` + `loop_end` on procedural BGM
  - Verifies REAL runtime transitions (`HOME`, `SHOP`, `LEVEL_SELECT`, `GAMEPLAY`, `DEMO_MOVE`, AND `WIN`)
    in deterministic M5 fast smoke test (`--fixed-fps 60 --quit-after 360`) BEFORE the 4-minute recording!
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
        "guard with `if is_instance_valid(node):` BEFORE any cast or property access (NEVER store `queue_free()` nodes in an Array iterated in `_process()` without `is_instance_valid(x)`, or Godot 4.8 throws `Trying to cast a freed object`!), NEVER call `add_child(tween)` (use `var tw := create_tween()`), "
        "ALWAYS call `tw.tween_callback(lbl.queue_free)` on floating score labels so they NEVER pile up into a blob, "
        "NEVER use `:=` on Variant/untyped expressions (`dict.get(...)`, `node.prop`, untyped arithmetic) — Godot 4.8 throws Parse Error `Cannot infer the type`; ALWAYS declare explicit types (`var next_lvl: int = int(game_state.current_level) + 1`), "
        "NEVER reference `delta` outside `_process(delta: float)` / `_physics_process(delta: float)` (pass `delta: float` as a parameter to helper functions), "
        "NEVER call non-static methods on a class_name directly (always instantiate with `.new()`), "
        "NEVER mutate a `const` Array or `const` Dictionary (Godot 4.8 makes `const` collections read-only and throws `Invalid assignment on read-only value` — always use `var` or store unlock state in `game_state.unlocked_items`!), "
        "NEVER call `.has(...)` on a `Node` (e.g. `game_state.has(\"coins\")` throws `Nonexistent function has in base Node` — access `game_state.coins` / `game_state.upgrades` directly or check `\"prop\" in node`!), "
        "NEVER use Godot 3 APIs (`yield`, `KinematicBody`, `Spatial`, `update()`, `instance()`)."
    ),
    "godot4_mobile_touch_ui": (
        "Build vibrant dark-neon 1280x720 CanvasLayer UI programmatically in `_ready()` (NEVER `@onready $Node`!). "
        "ONLY `main.gd` creates a single `ui_layer := CanvasLayer.new()` and mounts ALL Control screens inside it with explicit "
        "`size = Vector2(1280, 720)`, `set_anchors_preset(Control.PRESET_FULL_RECT)`, and `mouse_filter = Control.MOUSE_FILTER_STOP`! "
        "NEVER create a `CanvasLayer` inside `shop_garage.gd` or `core_gameplay.gd` (in Godot 4, a child CanvasLayer ignores parent `.visible = false` and stays permanently stuck on top of Gameplay!). "
        "Use rich `#0A0D1E` midnight navy backdrop (NEVER flat grey or empty black!), glowing `StyleBoxFlat` rounded cards "
        "with cyan/magenta/gold borders, persistent coin/level HUD bar, large touch buttons (min 56px height), "
        "zero blank/unlabeled panels, and strict single-active-screen isolation."
    ),
    "godot4_3d_lighting_pbr": (
        "Use `WorldEnvironment` with `Environment` (`background_mode = Environment.BG_SKY` with bright `ProceduralSkyMaterial` synthwave horizon gradient + `ambient_light_source = Environment.AMBIENT_SOURCE_COLOR` + `ambient_light_energy = 0.85` so 3D scenes are NEVER a pitch-black void!, Godot 4 `Environment.TONE_MAPPER_ACES`, `glow_enabled = true`), "
        "`DirectionalLight3D` with crisp lighting, `StandardMaterial3D` with `albedo_texture` (procedural `ImageTexture`), `metallic`, `roughness`, `emission_enabled`."
    ),
    "godot4_3d_arcade_racing": (
        "Build a BREATHTAKING, AAA-POLISH 1280x720 2.5D OutRun / Horizon Chase Turbo Perspective Drift Racer (`extends Node2D` using `func _draw()` + `queue_redraw()` every frame + `CPUParticles2D` — NEVER untextured 3D BoxMesh cubes over a black void!): "
        "(1) LUSH SYNTHWAVE SKY & PARALLAX HORIZON (`y = 0..275`): Paint a vivid multi-band biome-tinted sunset gradient sky (from `data/levels.json` `theme_hex`), twinkling stars, a giant glowing horizontal-sliced Retro Synthwave Sun at the horizon, layered jagged neon mountain silhouettes, and a glowing cyberpunk city skyline with lit windows that parallax-scroll smoothly as the road curves! "
        "(2) TRUE CURVING 2.5D PERSPECTIVE HIGHWAY (`y = 275..720`, 55 horizontal perspective road strips): Draw alternating dark/charcoal asphalt perspective trapezoids (`draw_polygon`) with sinusoidal REAL ROAD CURVES (`road_curve` bending left & right!), alternating red/white or neon rumble-strip curbs, glowing perspective dashed lane lines, roadside neon speed-arches / cyberpunk palms / streetlamps scaling smoothly from horizon to foreground, and speedlines along viewport edges during Nitro! "
        "(3) SCULPTED SHADED SPORTS CAR (`draw_polygon` >=12 layered polygons — NEVER a plain red rectangle!): Draw a sleek rear-3/4 arcade drift supercar colored by `game_state.equipped_item` with wide sculpted fenders, metallic roof highlight, tinted rear windshield, aerodynamic rear wing spoiler, dark rear diffuser, twin glowing red LED taillights, wide angled tires, glowing cyan/orange drift skidmarks curving behind the rear wheels, dynamic body tilt & drift yaw (`drift_angle`), and roaring animated twin nitro exhaust flames + `CPUParticles2D` tire-smoke/sparks! "
        "(4) PERSPECTIVE TRAFFIC, COINS & REAL DRIFT MECHANICS: Spawn sculpted multi-polygon AI traffic cars (chassis + windshield + roof + glowing taillights) and spinning gold coins that scale smoothly from the horizon down the curving 3-lane highway; steer/drift around traffic (NEVER phase through obstacles!), trigger Nitro boost (`speed` surges `180 -> 310 KM/H` with camera FOV/zoom punch & screen shake), spawn self-freeing floating `+250 DRIFT x3!` labels, and tune `target_score` so each level takes ~18-22s (~12-15 `DEMO_MOVE` events). "
        "(5) CLEAN NON-OVERLAPPING HUD: Top bar with `Level N — Circuit Name` (left), `Score / Target` (center), `Coins` (right, well left of `PAUSE`/`RESTART` buttons so ZERO text overlap!), bottom-left digital `KM/H` + `NITRO` bar, bottom-right `DRIFT xN` badge. Mount HUD directly under `self` (NEVER a `CanvasLayer`!)."
    ),
    "godot4_2d_puzzle_grid": (
        "Build a FULL-FEATURED, AAA-POLISH 1280x720 2D Neon Block Surge puzzle (NEVER teleporting blocks or static center-screen VFX!): "
        "In `func _draw()` (calling `queue_redraw()` every frame with `bg_time += delta`), paint a LUSH, DYNAMIC MULTI-LAYER PARALLAX "
        "cyberpunk backdrop (`Rect2(0,0,1280,720)`) tinted to the active level's `theme_hex` from `data/levels.json`: (1) deep vertical gradient, "
        "(2) 2-layer parallax drifting starfield + 24 glowing floating bokeh orbs moving at distinct speeds, (3) animated scrolling perspective "
        "synthwave grid lines, and (4) audio-beat pulsing concentric neon aura rings around the centered 8x8 board (`board_origin = Vector2(340, 112)`, "
        "`cell_size = 58`, `464x464` with multi-layer neon glow border). Pre-seed DISTINCT board patterns per level 1..10 (ice corners, cross 2x gold, "
        "pillars, diamond fortress, etc.) so EVERY level looks and plays differently! "
        "Draw every empty cell (`#121A36` with inner recess), every filled cell as a rich beveled neon gem-tile colored by `game_state.equipped_item` "
        "(applied uniformly to BOTH placed board blocks AND right-side tray pieces!), PLUS starting Level 2+ draw special **Locked Ice Obstacle Cells** "
        "(crystalline cyan shield unlocked when adjacent/cleared) and **2x Multiplier Bonus Cells** (glowing gold star tile doubling clear score)! "
        "Include a styled right-side Piece Tray (`x = 850..1230`) drawing 3 distinct polyomino shapes, a left-side Surge Fever & Power-Up panel "
        "(`x = 40..290`) with an animated Surge meter AND an active **`SURGE NOVA` (Row Blast)** power-up button that blasts a full row when charged, "
        "and a live top HUD (`Level + Zone Name`, `Score / Target`, live `game_state.coins`, `Pause/Restart`) synced directly to `game_state.coins`! "
        "ANIMATED DRAG-AND-DROP + PARTICLE TRAIL + GHOST PREVIEW: Support real mouse/touch drag-and-drop AND make `demo_tick(delta)` smoothly glide the "
        "selected polyomino from its tray slot to the exact target `(row, col)` cell over 0.45s (ease-out), leaving a sparkling neon particle trail "
        "(glowing fading trail dots/orbs along the glide path) while drawing a translucent glowing ghost preview snapped to the target grid cells, "
        "and triggering `SURGE NOVA` with a full-row laser beam sweep whenever charged! "
        "DRAMATIC LOCALIZED VFX: On line clear or `SURGE NOVA`, draw an expanding neon shockwave ring, apply damped screen shake (`shake_intensity`), "
        "spawn vibrant multi-color `CPUParticles2D` bursts and self-freeing floating `+150 CLEAR!` / `2x BONUS!` labels (`queue_free()` after 0.7s) "
        "at the EXACT world coordinates of the placed block or cleared row/column (NEVER screen center!). "
        "STRICT ACTIVE & SAFETY GUARD: Only run gameplay/demo_tick when `is_active == true` and `not level_finished`; guard all indices and "
        "`is_instance_valid(...)` checks so runtime script errors stay 0; emit `level_completed` ONCE per level!"
    ),
    "godot4_audio_bus_sfx": (
        "Load imported `.wav` files with `load(\"res://assets/audio/sfx/...\")` (NEVER pass raw `res://` to "
        "`AudioStreamWAV.load_from_file()`!). Use `AudioStreamPlayer` on `bus = \"Master\"` (NEVER `AudioServer.add_bus()`). "
        "In `_ready()`, synthesize a RICH, MODERN, MULTI-LAYERED 8-second ambient synthwave BGM: warm detuned sine+triangle pad chords "
        "(`Cmaj7 -> Am7 -> Fmaj7 -> G6` at 130-392Hz) + soft pulsing sub-bass (`65-110Hz`) + gentle shimmering arpeggio motif (`261-523Hz`) "
        "with smooth ADSR envelopes and seamless loop crossfade (NEVER harsh square waves, retro bleeps, or clipping!), SET BOTH "
        "`bgm_stream.loop_mode = AudioStreamWAV.LOOP_FORWARD` AND `bgm_stream.loop_end = sample_count`, set BGM `volume_db = -12.0`, and call `.play()`. "
        "Create an 8-player SFX pool at `volume_db = -2.0` with `play_sfx(name: String, pitch_scale: float = 1.0)` playing modern harmonic "
        "musical sounds (warm percussive thud for `place`, shimmering major-triad chord chime for `clear`, pitch-rising harmonic swell for `combo` "
        "using `pitch_scale = 1.0 + min(combo, 6) * 0.08`, crisp metallic chime for `coin`, celebratory arpeggio fanfare for `win`, soft descending "
        "synth for `lose`, dramatic bass sweep for `boost`/power-up) ONLY on real discrete events (NEVER spammed every frame!)."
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
    """Fix C/JS-style comment slips (`//`) and strip any stray file-block delimiters or markdown fences."""
    fixed_lines: list[str] = []
    delim_re = re.compile(r"^\s*<{2,3}\s*(?:END[\s_]*FILE|FILE:[^\n>]*)\s*>{0,3}\s*$", flags=re.IGNORECASE)
    fence_re = re.compile(r"^\s*```[a-zA-Z0-9_]*\s*$")
    for line in content.splitlines():
        if delim_re.match(line) or fence_re.match(line):
            continue
        if re.match(r"^\s*//", line):
            line = re.sub(r"^(\s*)//", r"\1#", line, count=1)
        else:
            m = re.search(r"(?<=\s)//(?!/)", line)
            if m:
                prefix = line[: m.start()]
                if prefix.count('"') % 2 == 0 and prefix.count("'") % 2 == 0:
                    line = prefix + "#" + line[m.end() :]
        fixed_lines.append(line)
    out = "\n".join(fixed_lines)
    # Godot 3 -> 4 Environment tonemapper enum auto-guard (prevents Parse Error on TONEMAP_ACES/FILMIC)
    out = re.sub(r"\bEnvironment\.TONEMAP_(ACES|FILMIC|LINEAR|REINHARDT)\b", r"Environment.TONE_MAPPER_\1", out)
    # Undefined custom InputMap action auto-guard (project.godot only defines built-in ui_* actions)
    for _bad, _good in (
        ("move_left", "ui_left"), ("steer_left", "ui_left"), ("left", "ui_left"),
        ("move_right", "ui_right"), ("steer_right", "ui_right"), ("right", "ui_right"),
        ("move_up", "ui_up"), ("accelerate", "ui_up"),
        ("move_down", "ui_down"), ("brake", "ui_down"),
        ("nitro", "ui_accept"), ("boost", "ui_accept"), ("drift", "ui_accept"),
    ):
        out = re.sub(
            rf'(Input\.is_action_(?:pressed|just_pressed|just_released)\s*\(\s*["\']){_bad}(["\']\s*\))',
            rf"\1{_good}\2",
            out,
        )
    if content.endswith("\n") or out:
        out = out.rstrip("\n") + "\n"
    return out


def _extract_files_from_llm_text(raw_text: str) -> list[tuple[str, str]]:
    """Resilient multi-format parser: `<<<FILE:path>>>` (even if trailing block unclosed), markdown path fences, JSON."""
    extracted: list[tuple[str, str]] = []
    if not raw_text:
        return extracted

    # 1. Primary: `<<<FILE:path>>>...<<<END_FILE>>>` (tolerates 2-3 angle brackets, spaces, or unclosed last block)
    pattern = re.compile(
        r"<{2,3}\s*FILE:\s*([^\s>]+)\s*>{2,3}\s*\n([\s\S]*?)(?:<{2,3}\s*END[\s_]*FILE\s*>{2,3}|(?=<{2,3}\s*FILE:)|\Z)",
        flags=re.IGNORECASE,
    )
    stray_delim_re = re.compile(
        r"^\s*<{2,3}\s*(?:END[\s_]*FILE|FILE:[^\n>]*)\s*>{0,3}\s*$",
        flags=re.MULTILINE | re.IGNORECASE,
    )
    for m in pattern.finditer(raw_text):
        rel = m.group(1).strip().strip('"').strip("'").lstrip("/")
        body = stray_delim_re.sub("", m.group(2))
        body = re.sub(r"^```[a-zA-Z0-9_]*\n", "", body.strip())
        body = re.sub(r"\n```$", "", body)
        if rel and body.strip():
            extracted.append((rel, body.rstrip() + "\n"))
    if extracted:
        return extracted

    # 2. Secondary: Markdown headers or labels followed by fenced code blocks, e.g.
    #    `### scripts/core_gameplay.gd\n```gdscript\n...\n``` `
    md_pat = re.compile(
        r"(?:^|\n)[^\n]*?((?:scripts|data|scenes|assets)/[A-Za-z0-9_./-]+\.(?:gd|json|tscn|gdshader))[^\n]*\n+```[a-zA-Z0-9_]*\n([\s\S]*?)```",
        flags=re.IGNORECASE,
    )
    seen: set[str] = set()
    for m in md_pat.finditer(raw_text):
        rel = m.group(1).strip()
        body = m.group(2)
        if rel and body.strip() and rel not in seen:
            seen.add(rel)
            extracted.append((rel, body.rstrip() + "\n"))
    if extracted:
        return extracted

    # 3. Fallback: JSON payload `{"files": [{"path": ..., "content": ...}]}`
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

    def __init__(self, project_dir: Path, godot_bin: Path, router: StudioRouterV5, genre: str = "puzzle_2d_3d") -> None:
        self.project_dir = project_dir.resolve()
        self.project_dir.mkdir(parents=True, exist_ok=True)
        self.godot_bin = godot_bin
        self.router = router
        self.genre = genre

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

    def read_file_numbered(self, rel_path: str, max_chars: int = 28000) -> str:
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
        """Run real Godot 4.8 headless import + per-script `--check-only` + boot + depth & M5 runtime smoke checks."""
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

        try:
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
            proc_rc = proc.returncode
            combined_logs.append((proc.stdout or "") + "\n" + (proc.stderr or ""))
        except subprocess.TimeoutExpired as exc:
            proc_rc = 124
            partial = ((exc.stdout or "") if isinstance(exc.stdout, str) else "") + "\n" + ((exc.stderr or "") if isinstance(exc.stderr, str) else "")
            combined_logs.append(
                partial
                + "\nSCRIPT ERROR: Godot headless boot timed out after 60s (possible infinite `while` loop in `_ready()`/`_process()` — replace unbounded `while` loops with bounded `for` loops!)"
            )

        smoke_rc = 0
        smoke_output = ""
        if milestone_id == "M5_ADMANAGER_WALKTHROUGH":
            smoke_env = os.environ.copy()
            smoke_env["SK_WALKTHROUGH_BOT"] = "1"
            smoke_env["SK_WALKTHROUGH_FAST_SMOKE"] = "1"
            try:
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
                        "480",
                    ],
                    env=smoke_env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                smoke_rc = smoke_proc.returncode
                smoke_output = (smoke_proc.stdout or "") + "\n" + (smoke_proc.stderr or "")
            except subprocess.TimeoutExpired as exc:
                smoke_rc = 124
                partial_s = ((exc.stdout or "") if isinstance(exc.stdout, str) else "") + "\n" + ((exc.stderr or "") if isinstance(exc.stderr, str) else "")
                smoke_output = (
                    partial_s
                    + "\nSCRIPT ERROR: M5 walkthrough fast-smoke timed out after 60s (infinite `while` loop or heavy per-frame work in `main.gd`/`core_gameplay.gd` `demo_tick()` — ALWAYS bound loops with a max-iteration cap and NEVER loop forever!)"
                )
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
            src = self.read_file(rel_gd, max_chars=24000)
            if src and onready_pat.search(src):
                script_error_count += 1
                error_with_loc.append(
                    f"CONTRACT ERROR: {rel_gd} uses `@onready var ... = $Child` / `get_node(...)`, which returns NULL because pure-code `.new()` scripts have NO pre-existing scene children! Replace `@onready` with plain `var` members created via `.new()` + `add_child()` inside `_ready()`."
                )
                if rel_gd not in broken_files:
                    broken_files.append(rel_gd)

        # Anti-Stuck-Overlay Contract: NEVER allow child CanvasLayer inside sub-screens (ignores parent .visible = false in Godot 4!)
        for sub_screen in ("scripts/shop_garage.gd", "scripts/core_gameplay.gd"):
            sub_src = self.read_file(sub_screen, max_chars=24000)
            sub_code_only = "\n".join(ln.split("#", 1)[0] for ln in sub_src.splitlines()) if sub_src else ""
            if sub_code_only and re.search(r"\bCanvasLayer\b", sub_code_only):
                script_error_count += 1
                error_with_loc.append(
                    f"CONTRACT ERROR: {sub_screen} references/creates a `CanvasLayer`, which IGNORES parent `.visible = false` in Godot 4 and stays permanently stuck obscuring other screens! Remove `CanvasLayer` from {sub_screen} and attach all UI Controls directly to `self` (only `scripts/main.gd` owns the single `ui_layer: CanvasLayer`)."
                )
                if sub_screen not in broken_files:
                    broken_files.append(sub_screen)

        # Anti-Stub Gameplay Depth Contract (M1 & M5)
        is_racing = "racing" in self.genre.lower() or "drift" in self.genre.lower()
        if milestone_id in ("M1_CORE_LOOP", "M5_ADMANAGER_WALKTHROUGH"):
            cg_src = self.read_file("scripts/core_gameplay.gd", max_chars=30000)
            cg_lines = len(cg_src.splitlines()) if cg_src else 0
            if cg_lines < 120:
                script_error_count += 1
                error_with_loc.append(
                    f"CONTRACT ERROR: scripts/core_gameplay.gd is too thin ({cg_lines} lines < 120 minimum)! Implement a complete playable game with visible 8x8 neon grid / 3D track, active mechanics, HUD, particles, and level completion!"
                )
                if "scripts/core_gameplay.gd" not in broken_files:
                    broken_files.append("scripts/core_gameplay.gd")
            if is_racing and cg_src:
                missing_rc = []
                if "func _draw" not in cg_src:
                    missing_rc.append("func _draw() 2.5D OutRun perspective road renderer")
                if "draw_polygon(" not in cg_src:
                    missing_rc.append("draw_polygon() curving road strips & sculpted car")
                if "queue_redraw()" not in cg_src:
                    missing_rc.append("queue_redraw()")
                if "level_completed" not in cg_src:
                    missing_rc.append("level_completed signal emit")
                if missing_rc:
                    script_error_count += 1
                    error_with_loc.append(
                        f"CONTRACT ERROR: scripts/core_gameplay.gd missing real 2.5D OutRun drift racing rendering elements: {missing_rc}. Extend Node2D and render a full 1280x720 synthwave sky + skyline + curving perspective asphalt road + sculpted multi-polygon sports car + traffic via `_draw()` and `draw_polygon()`!"
                    )
                    if "scripts/core_gameplay.gd" not in broken_files:
                        broken_files.append("scripts/core_gameplay.gd")
            if not is_racing and cg_src:
                missing_cg = []
                if "func _draw" not in cg_src:
                    missing_cg.append("func _draw()")
                if "draw_rect(" not in cg_src and "draw_style_box(" not in cg_src:
                    missing_cg.append("draw_rect() glowing board & block tiles")
                if "queue_redraw()" not in cg_src:
                    missing_cg.append("queue_redraw()")
                if "level_completed" not in cg_src:
                    missing_cg.append("level_completed signal emit")
                if missing_cg:
                    script_error_count += 1
                    error_with_loc.append(
                        f"CONTRACT ERROR: scripts/core_gameplay.gd missing real 2D puzzle rendering/completion elements: {missing_cg}. Draw a full 1280x720 neon backdrop, centered 8x8 beveled grid, 3 polyomino tray pieces, line-clear effects, and emit `level_completed`!"
                    )
                    if "scripts/core_gameplay.gd" not in broken_files:
                        broken_files.append("scripts/core_gameplay.gd")

        # Anti-Stub Shop/Garage Depth Contract (M3 & M5)
        if milestone_id in ("M3_HOME_GARAGE_ECONOMY", "M5_ADMANAGER_WALKTHROUGH"):
            shop_src = self.read_file("scripts/shop_garage.gd", max_chars=24000)
            shop_lines = len(shop_src.splitlines()) if shop_src else 0
            if shop_lines < 80 or "buy_next_demo_upgrade" not in shop_src or "coins" not in shop_src.lower():
                script_error_count += 1
                error_with_loc.append(
                    f"CONTRACT ERROR: scripts/shop_garage.gd is incomplete ({shop_lines} lines) — MUST be >=80 lines with visible coin balance HUD, 5 unlockable themes/cars, 3 upgrade tracks, and `buy_next_demo_upgrade()`!"
                )
                if "scripts/shop_garage.gd" not in broken_files:
                    broken_files.append("scripts/shop_garage.gd")

        # Contract checks for M4 (looping AudioStreamWAV BGM + real audio playback) & M5
        if milestone_id in ("M4_VFX_AUDIO_POLISH", "M5_ADMANAGER_WALKTHROUGH"):
            audio_src = self.read_file("scripts/audio_manager.gd", max_chars=16000)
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
                        "CONTRACT ERROR: scripts/audio_manager.gd MUST set BOTH `bgm_stream.loop_mode = AudioStreamWAV.LOOP_FORWARD` AND `bgm_stream.loop_end = sample_count` so BGM loops continuously across the entire 246s walkthrough!"
                    )
                    if "scripts/audio_manager.gd" not in broken_files:
                        broken_files.append("scripts/audio_manager.gd")

        if milestone_id == "M5_ADMANAGER_WALKTHROUGH":
            main_src = self.read_file("scripts/main.gd", max_chars=40000)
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
                        "CONTRACT ERROR: scripts/main.gd missing `SK_WALKTHROUGH_FAST_SMOKE` fast-transition multiplier (`var bot_speed = 25.0 if OS.get_environment(\"SK_WALKTHROUGH_FAST_SMOKE\") == \"1\" else 1.0`)!"
                    )
                    if "scripts/main.gd" not in broken_files:
                        broken_files.append("scripts/main.gd")
                if "audio_manager" not in main_src.lower() or "play_sfx" not in main_src:
                    script_error_count += 1
                    error_with_loc.append(
                        "CONTRACT ERROR: scripts/main.gd must instantiate `audio_manager` AND call `audio_manager.play_sfx(...)` on UI clicks, shop buys, and level wins!"
                    )
                    if "scripts/main.gd" not in broken_files:
                        broken_files.append("scripts/main.gd")
                if ".visible = false" not in main_src and "hide()" not in main_src and "queue_free()" not in main_src:
                    script_error_count += 1
                    error_with_loc.append(
                        "CONTRACT ERROR: scripts/main.gd never hides inactive screens (`.visible = false`)!"
                    )
                    if "scripts/main.gd" not in broken_files:
                        broken_files.append("scripts/main.gd")

            # Runtime verification: prove full multi-level progression (ZERO frozen WIN modals, ZERO 1-block instant wins!)
            smoke_upper = smoke_output.upper()
            def _has_wt_screen(scr: str) -> bool:
                return bool(re.search(rf"\[WALKTHROUGH\]\s*(?:SHOW_)?SCREEN\s*[:=]\s*{scr}\b", smoke_upper))
            missing_transitions: list[str] = []
            if not _has_wt_screen("HOME"):
                missing_transitions.append("[WALKTHROUGH] SCREEN=HOME")
            if not (_has_wt_screen("SHOP") or _has_wt_screen("GARAGE")):
                missing_transitions.append("[WALKTHROUGH] SCREEN=SHOP")
            if "[WALKTHROUGH] SHOP_BUY" not in smoke_upper:
                missing_transitions.append("[WALKTHROUGH] SHOP_BUY")
            if not _has_wt_screen("LEVEL_SELECT"):
                missing_transitions.append("[WALKTHROUGH] SCREEN=LEVEL_SELECT")
            gameplay_hits = len(re.findall(r"\[WALKTHROUGH\]\s*(?:SHOW_)?SCREEN\s*[:=]\s*GAMEPLAY\b", smoke_upper))
            if gameplay_hits < 1:
                missing_transitions.append("[WALKTHROUGH] SCREEN=GAMEPLAY")
            demo_move_hits = smoke_upper.count("[WALKTHROUGH] DEMO_MOVE")
            if demo_move_hits < 10:
                missing_transitions.append(f"[WALKTHROUGH] DEMO_MOVE x10+ (got {demo_move_hits})")
            if not _has_wt_screen("WIN"):
                missing_transitions.append("[WALKTHROUGH] SCREEN=WIN")
            has_level2 = bool(re.search(r"\[WALKTHROUGH\]\s*LEVEL\s*[:=]\s*2\b", smoke_upper))
            if not has_level2:
                missing_transitions.append("[WALKTHROUGH] LEVEL=2 (WIN modal FROZE or Level 1 never completed to Level 2!)")
            if missing_transitions:
                script_error_count += 1
                wt_lines = [ln.strip() for ln in smoke_output.splitlines() if "[WALKTHROUGH]" in ln or "ERROR" in ln][:20]
                wt_trace = " | ".join(wt_lines) if wt_lines else "(no [WALKTHROUGH] lines printed)"
                if "[WALKTHROUGH] SCREEN=SHOP" in missing_transitions:
                    error_with_loc.append(
                        "CONTRACT ERROR: M5 fast walkthrough smoke test (480 frames @ 60 FPS = 8.0s real time) stalled BEFORE t=14s (`[WALKTHROUGH] SCREEN=SHOP` never fired)! "
                        f"Missing markers: {missing_transitions}. Observed trace: {wt_trace}. "
                        "ROOT CAUSE IN `scripts/main.gd`: `bot_timer` did NOT advance at `25x` speed during `SK_WALKTHROUGH_FAST_SMOKE=1` (or `bot_enabled` was false / `_process` returned early)! "
                        "FIX ONLY `scripts/main.gd`: set `var bot_speed: float = 25.0 if OS.get_environment(\"SK_WALKTHROUGH_FAST_SMOKE\") == \"1\" else 1.0`, "
                        "ALWAYS run `bot_timer += delta * bot_speed` in `_process(delta)` when `SK_WALKTHROUGH_BOT == \"1\"`, wire `shop_garage.game_state = game_state` & `shop_garage.audio_manager = audio_manager`, and trigger `HOME` (>=5s) -> `SHOP` (>=14s, calling `buy_next_demo_upgrade()` at 19s & 25s) -> `LEVEL_SELECT` (>=32s) -> `GAMEPLAY` (>=42s, calling `core_gameplay.demo_tick(delta * bot_speed)`) -> `WIN` (auto-advance after 4.0s `overlay_timer += delta * bot_speed` to Level 2)!"
                    )
                    if "scripts/main.gd" not in broken_files:
                        broken_files.append("scripts/main.gd")
                else:
                    error_with_loc.append(
                        "CONTRACT ERROR: M5 fast walkthrough smoke test failed multi-level runtime contract! "
                        f"Missing/failed markers: {missing_transitions}. Observed trace: {wt_trace}. "
                        "FIX ALL 3 ROOT CAUSES: "
                        "(1) In `main.gd`, MUST wire `shop_garage.game_state = game_state` and `shop_garage.audio_manager = audio_manager` before calling `buy_next_demo_upgrade()`, and `shop_garage.gd` MUST print `[WALKTHROUGH] SHOP_BUY` when `buy_next_demo_upgrade()` succeeds; "
                        "(2) In `core_gameplay.gd`, `start_level()` MUST reset `score = 0`, `moves = 0`, `level_finished = false`, `is_active = true`, `is_animating = false`, `demo_timer = 0.0` and print `[WALKTHROUGH] LEVEL=<n>`, and `demo_tick(dt)` MUST be 100% `dt`-driven (`demo_timer += dt; if demo_timer >= 0.85: ...`) — NEVER block `demo_tick` on real-time Tweens/Timers — requiring ~8-12 moves (printing `[WALKTHROUGH] DEMO_MOVE` each move) to emit `level_completed`; "
                        "(3) In `main.gd`, run `if current_screen == \"GAMEPLAY\": core_gameplay.demo_tick(delta * bot_speed)` unconditionally in `_process(delta)` (NOT inside an `elif`!), trigger the simulated `LOSE` retry ONLY during Level 3 (never on Level 1!), and while `current_screen == \"WIN\"` advance `overlay_timer += delta * bot_speed` to auto-start Level 2 at >=4.0s!"
                    )
                    for f in ("scripts/main.gd", "scripts/core_gameplay.gd", "scripts/shop_garage.gd"):
                        if f not in broken_files:
                            broken_files.append(f)

        ok = proc_rc == 0 and smoke_rc == 0 and script_error_count == 0
        return {
            "ok": ok,
            "returncode": proc_rc if proc_rc != 0 else smoke_rc,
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
        "2.5D OutRun / Horizon Chase Arcade Drift Racing (full-bleed 1280x720 landscape, extends Node2D, >=220 lines of rich GDScript — NEVER untextured 3D BoxMesh cubes over a black void!): "
        "In `func _draw()` (calling `queue_redraw()` every frame), paint: (1) vivid biome-tinted synthwave sunset sky gradient (`theme_hex`), stars, giant sliced glowing Sun, parallax mountains & cyberpunk city skyline; "
        "(2) 55-strip curving 2.5D perspective asphalt highway (`draw_polygon`) with sinusoidal road curves, red/white rumble-strip curbs, glowing lane dashes, and perspective-scaled roadside neon arches/trees; "
        "(3) a sculpted multi-polygon rear-3/4 player drift sports car (fenders, roof, tinted windshield, rear wing, LED taillights, angled wheels, drift skidmarks, nitro exhaust flames, `CPUParticles2D` tire smoke) with real drift tilt/yaw; "
        "(4) perspective-scaled multi-polygon AI traffic cars & spinning gold coins (dodge traffic, never phase through!); and (5) clean non-overlapping HUD (`Level + Circuit`, `Score/Target`, `KM/H`, `Nitro`, `Coins`, `PAUSE`, `RESTART`) mounted directly under `self` (NEVER `CanvasLayer`!)."
        if is_racing
        else "2D Neon Block Surge Puzzle (full-bleed 1280x720 viewport, >=180 lines of rich GDScript — NEVER a blank void "
        "or floating-number clicker!): Implement `func _draw()` painting a full-screen `#0A0D1E` cyberpunk backdrop with "
        "subtle animated grid lines (`Rect2(0,0,1280,720)`), a crisp centered 8x8 glowing neon board (`board_origin = Vector2(340, 112)`, "
        "`cell_size = 58`, `464x464` framed in glowing cyan) where every empty cell is drawn (`#141B38`) and every filled cell "
        "is a bright beveled glowing neon tile (`draw_rect` outer glow + fill + glossy highlight in cyan/magenta/gold/emerald/orange), "
        "3 vibrant polyomino block pieces in a styled right-hand tray (`x = 850..1230`) with glowing mini-blocks & active selection "
        "highlight, a left-hand Surge Fever & Combo panel (`x = 40..290`) with an animated glowing Surge meter bar, a crisp top HUD "
        "(`Level`, `Score / Target`, `Coins`, `Combo`, `PAUSE`, `RESTART`) mounted directly under `self` (NEVER create a `CanvasLayer` inside `core_gameplay.gd`!), real placement validation + full "
        "row/column line-clearing with bright flash + subtle camera/board shake + `CPUParticles2D` bursts + short-lived floating "
        "`+150 COMBO!` labels that ALWAYS `queue_free()` after 0.7s (NEVER pile up!), synced `audio_manager.play_sfx(\"place\"/\"clear\"/\"coin\")`, "
        "and `level_completed.emit(score, coins_earned)` once `score >= target_score` (tuned so demo bot completes Level 1 in ~25s)!"
    )
    return [
        {
            "id": "M1_CORE_LOOP",
            "title": "Playable Core Loop (Rich 8x8 Neon Grid / 3D Track) + GameState",
            "target_files": ["scripts/game_state.gd", "scripts/core_gameplay.gd"],
            "goal": (
                f"Implement Milestone 1 for '{title}' ({genre}): {core_desc} "
                + (
                    "Create `scripts/game_state.gd` (extends Node, storing coins=500, current_level=1, score=0, "
                    "unlocked_items=[\"Apex GT\"], equipped_item=\"Apex GT\", upgrades={\"turbo\":1,\"handling\":1,\"nitro\":1}, "
                    "and offline JSON save_game()/load_game() at `user://save_v5.json`), and `scripts/core_gameplay.gd` "
                    "(extends Node2D MUST explicitly declare `var current_level: int = 1`, `var audio_manager: Node = null`, "
                    "`var game_state: Node = null`, `signal level_completed(score: int, coins: int)`, "
                    "`func start_level(lvl_idx: int, lvl_data: Dictionary = {}) -> void` (which MUST reset `score = 0`, `moves = 0`, `level_finished = false`, `is_active = true`, `is_animating = false`, `demo_timer = 0.0`, apply track biome `theme_hex` & curve intensity & reset car/traffic/coins for `lvl_idx`, and `print(\"[WALKTHROUGH] LEVEL=\" + str(current_level))`), and `func demo_tick(dt: float) -> void` "
                    "that is 100% `dt`-driven (`demo_timer += dt;` advances road scroll, sinusoidal road curve, car lane steering, visible drift yaw/tilt, traffic dodging, coin pickups, nitro flames & `queue_redraw()` every frame, and every `demo_timer >= 0.85` resets `demo_timer = 0.0`, executes a drift/overtake/nitro maneuver awarding drift+distance score, plays `boost`/`coin` SFX via `audio_manager`, "
                    "prints `print(\"[WALKTHROUGH] DEMO_MOVE score=\" + str(score))`, and emits `level_completed` ONCE "
                    "when `score >= target_score` in ~12-15 moves! Render the full 2.5D OutRun perspective world in `func _draw()` using `draw_polygon()`/`draw_rect()`, build ALL HUD controls programmatically in `_ready()`, NEVER `@onready $Child` and NEVER `CanvasLayer`!)."
                    if is_racing
                    else "Create `scripts/game_state.gd` (extends Node, storing coins=500, current_level=1, score=0, "
                    "unlocked_items=[\"Neon Cyan\"], equipped_item=\"Neon Cyan\", upgrades={\"score_mult\":1,\"coin_boost\":1,\"surge_charge\":1}, "
                    "and offline JSON save_game()/load_game() at `user://save_v5.json`), and `scripts/core_gameplay.gd` "
                    "(extends Node2D or Node3D MUST explicitly declare `var current_level: int = 1`, `var audio_manager: Node = null`, "
                    "`var game_state: Node = null`, `signal level_completed(score: int, coins: int)`, "
                    "`func start_level(lvl_idx: int, lvl_data: Dictionary = {}) -> void` (which MUST reset `score = 0`, `moves = 0`, `level_finished = false`, `is_active = true`, `is_animating = false`, `demo_timer = 0.0`, clear/rebuild the board for `lvl_idx`, and `print(\"[WALKTHROUGH] LEVEL=\" + str(current_level))`), and `func demo_tick(dt: float) -> void` "
                    "that is 100% `dt`-driven (`demo_timer += dt; if demo_timer >= 0.85: demo_timer = 0.0; ...` — NEVER block `demo_tick` on real-time `Tween`s or `SceneTreeTimer`s so 25x fast-smoke never stalls!), actively picks a valid piece & grid cell every ~0.85s, places the polyomino on the 8x8 board, clears full rows/cols, "
                    "spawns `CPUParticles2D` bursts + self-freeing floating score popup, plays `place`/`clear` SFX via `audio_manager`, "
                    "calls `queue_redraw()`, prints `print(\"[WALKTHROUGH] DEMO_MOVE score=\" + str(score))`, and emits `level_completed` "
                    "when `score >= target_score`! Build ALL child nodes programmatically in `_ready()`, NEVER `@onready $Child`!)."
                )
            ),
        },
        {
            "id": "M2_LEVELS_PROGRESSION",
            "title": "10 Progressive Levels + Escalating Difficulty",
            "target_files": ["scripts/level_manager.gd", "data/levels.json"],
            "goal": (
                f"Implement Milestone 2 for '{title}': Create `data/levels.json` with 10 genuinely distinct progressive "
                + (
                    "highway drift circuits (level 1..10, unique track name like `Neon Strip`, `Cyber Canyon`, `Midnight Harbor`, `Solar Overpass`, `Drift Spire`, `Plasma Tunnel`, `Emerald Expressway`, `Vortex Viaduct`, `Apex Summit`, `Horizon Finale`, distinct vivid `theme_hex` biome color, `traffic_density` 1..5, `curve_intensity` 0.2..1.0, "
                    if is_racing
                    else "levels (level 1..10, unique neon zone name, distinct vivid `theme_hex` biome color, distinct `board_pattern` key such as `open_grid`, `ice_corners`, `gold_cross`, `twin_pillars`, `diamond_frost`, `cyber_fortress`, `laser_lanes`, `vortex_core`, `prism_vault`, `hyper_nexus`, "
                )
                + "`mechanic_label`, target_score 450..2600 so each level takes ~20-26s in walkthrough, difficulty multiplier, coin_reward 120..600) "
                "and `scripts/level_manager.gd` to load `res://data/levels.json` safely with built-in 10-level fallback and expose `get_level(idx: int) -> Dictionary` and `get_total_levels() -> int`."
            ),
        },
        {
            "id": "M3_HOME_GARAGE_ECONOMY",
            "title": "Rich Genre-Matched Shop (5 Themes/Cars + 3 Upgrades + Live Visual Preview + Synced Coin HUD)",
            "target_files": ["scripts/shop_garage.gd"],
            "goal": (
                f"Implement Milestone 3 for '{title}' ({genre}): Create a RICH `scripts/shop_garage.gd` (>=120 lines, extends Control, "
                "full-rect `size = Vector2(1280, 720)` opaque dark-neon panel `#0C1026` with `mouse_filter = Control.MOUSE_FILTER_STOP` built 100% programmatically in `_ready()` (NEVER create a `CanvasLayer` inside `shop_garage.gd` — `main.gd` already mounts it in `ui_layer`!) "
                "— NEVER `@onready $Child` or `get_node(...)`!). "
                + (
                    "RACING THEME (clean 2-column 1280x720 layout, ZERO clipped/off-screen rows!): Title `GARAGE & UPGRADES` + top Coin HUD; "
                    "Left column: ALL 5 purchasable cars (`Apex GT` 0c, `Cyber Coupe` 150c, `Drift Viper` 300c, `Neon GT-R` 500c, `Hyper Phantom` 800c) as compact styled cards with color swatch + BUY/EQUIP button; "
                    "Right column: top live `_draw()` top-down/profile neon sports car preview box in the equipped car's color + bottom 3 upgrade tracks (`Turbo Boost`, `Drift Handling`, `Nitro Capacity` — Lv 1..5 with progress bars & UPGRADE buttons, all fitting cleanly inside y=80..680)! "
                    if is_racing
                    else "PUZZLE THEME (ZERO racing words like Cars/Bolide/Magnet!): Title `BLOCK THEMES & POWER-UPS`, 5 unlockable Neon Block Themes "
                    "(Neon Cyan, Cyber Magenta, Solar Gold, Emerald Pulse, Plasma Violet) with real color swatches, realistic prices (0, 150, 250, 400, 600), "
                    "and BUY/EQUIP buttons; 3 puzzle upgrade tracks (Combo Multiplier, Surge Charge Speed, Line-Clear Bonus — Lv 1..5 with progress bars & UPGRADE buttons); "
                    "AND an ACTIVE VISUAL PREVIEW sub-Control (`func _draw()`) that ACTUALLY DRAWS a live animated glowing 3x3 beveled neon block cluster in the currently "
                    "equipped theme's exact colors (NEVER an empty text box!). "
                )
                + "STRICT ECONOMY SYNC: Always read and write `game_state.coins` directly (NEVER auto-increment coins in `_process()`!). "
                "Expose `var game_state: Node = null`, `var audio_manager: Node = null`, `func refresh_ui() -> void`, and "
                "`func buy_next_demo_upgrade() -> bool` that unlocks & equips the next affordable theme OR buys 1 upgrade ONCE per call, "
                "deducts the exact price from `game_state.coins`, redraws the live preview in the new theme color, updates the Coin HUD, "
                "saves via `game_state.save_game()`, prints `print(\"[WALKTHROUGH] SHOP_BUY coins=\" + str(game_state.coins))`, and plays `audio_manager.play_sfx(\"coin\")`! NEVER dump raw array/dictionary text on screen — use styled `PanelContainer` cards with color swatches and BUY/EQUIP buttons!"
            ),
        },
        {
            "id": "M4_VFX_AUDIO_POLISH",
            "title": "Warm Ambient Looping Synthwave BGM (-12 dB) + Crisp Synced SFX Pool (-2 dB)",
            "target_files": ["scripts/audio_manager.gd"],
            "goal": (
                f"Implement Milestone 4 for '{title}': Create `scripts/audio_manager.gd` (extends Node) that loads "
                "imported WAV files from `res://assets/audio/sfx/` using `load(\"res://assets/audio/sfx/...\")` "
                "(NEVER `AudioStreamWAV.load_from_file(\"res://...\")`!) on default `\"Master\"` bus (NEVER call "
                "`AudioServer.add_bus()`). In `_ready()`, synthesize a RICH, MODERN, MULTI-LAYERED 8-second ambient synthwave "
                "BGM (warm detuned sine+triangle pad chords `Cmaj7 -> Am7 -> Fmaj7 -> G6` + soft pulsing sub-bass 65-110Hz + "
                "gentle shimmering arpeggio motif 261-523Hz with smooth 0.08s ADSR envelopes and seamless loop crossfade — "
                "NEVER harsh retro bleeps, square waves, or clipping!), SET BOTH `bgm_stream.loop_mode = AudioStreamWAV.LOOP_FORWARD` "
                "AND `bgm_stream.loop_end = sample_count`, set BGM `volume_db = -12.0`, and start `.play()` immediately! "
                "Create an 8-channel `AudioStreamPlayer` SFX pool at `volume_db = -2.0` exposing `play_sfx(name: String, pitch_scale: float = 1.0)` "
                "with modern musical harmonic tones (NOT retro bleeps) mapped to `click`, `coin`, `place`, `clear`, `combo`, `win`, `lose`, `boost`, `collision`!"
            ),
        },
        {
            "id": "M5_ADMANAGER_WALKTHROUGH",
            "title": "AdManager Hooks + Full 246s Multi-Screen Walkthrough + One-Shot State Machine + Win/Lose/Retry Loop",
            "target_files": ["scripts/ad_manager.gd", "scripts/main.gd"],
            "goal": (
                f"Implement Milestone 5 for '{title}': Create `scripts/ad_manager.gd` (Node) with offline-safe "
                "`show_rewarded_ad(on_reward: Callable)` and `show_interstitial()`, and create `scripts/main.gd` "
                "that instantiates and `add_child()`s `game_state`, `level_manager`, `audio_manager`, `ad_manager`, "
                "`core_gameplay` (setting `core_gameplay.game_state = game_state`, `core_gameplay.audio_manager = audio_manager`, "
                "and connecting `core_gameplay.level_completed`), AND a `CanvasLayer` `ui_layer` holding ALL Control screens (CRITICAL: MUST also wire `shop_garage.game_state = game_state` and `shop_garage.audio_manager = audio_manager` right after instantiating `shop_garage` so `buy_next_demo_upgrade()` works and prints `[WALKTHROUGH] SHOP_BUY`!) "
                "(`splash_screen`, `home_screen`, `shop_garage`, `level_select_screen`, `win_overlay`, `lose_overlay`) each with "
                "explicit `size = Vector2(1280, 720)` and rich dark-neon `StyleBoxFlat` cards (ZERO blank panels!). "
                "STRICT SCREEN & STATE ISOLATION (ZERO POPUP LEAKS, ZERO RUNAWAY COINS): "
                "- `core_gameplay` MUST start hidden & paused (`visible = false`, `set_process(false)`). NEVER run `demo_tick()` or "
                "process `level_completed` unless `current_screen == \"GAMEPLAY\"`! "
                "- `show_screen(name: String)` MUST guard `if current_screen == name: return`, FIRST hide EVERY screen (`splash_screen.visible = false`, `home_screen.visible = false`, `shop_garage.visible = false`, `level_select_screen.visible = false`, `win_overlay.visible = false`, `lose_overlay.visible = false`, `core_gameplay.visible = false`), and ONLY THEN show the requested screen so Shop or Home NEVER stays stuck on top of Gameplay! "
                "- `_on_level_completed(score, coins)` MUST guard `if current_screen != \"GAMEPLAY\": return` so WIN overlay NEVER "
                "flashes over Splash, Home, Shop, or Level Select! Guard all node/tween accesses with `is_instance_valid(...)` so runtime script errors stay strictly 0! "
                "- Use ONE-SHOT boolean flags (`did_home`, `did_shop`, `did_buy_1`, `did_buy_2`, `did_level_select`, `did_start_l1`, "
                "`did_demo_lose`) so EVERY walkthrough transition and EVERY `buy_next_demo_upgrade()` fires EXACTLY ONCE (never every frame!). "
                "- Animate Splash progress bar smoothly from 0% to 100% over 0-5s (NEVER stuck at 75%!). "
                "- Keep `game_state.coins` 100% synchronized across Home, Shop, Level Select, and Gameplay HUDs (`shop_garage.refresh_ui()` on open). "
                "ACTIVE 246s WALKTHROUGH BOT (`OS.get_environment(\"SK_WALKTHROUGH_BOT\") == \"1\"`): "
                "Support `var bot_speed: float = 25.0 if OS.get_environment(\"SK_WALKTHROUGH_FAST_SMOKE\") == \"1\" else 1.0` "
                "multiplying `bot_timer += delta * bot_speed`! "
                "Timeline: 0-5s Animated Splash (0%->100% bar, `SCREEN=SPLASH`) -> "
                "5-14s Home Menu (`SCREEN=HOME`, live Coins/Level HUD, PLAY/SHOP/LEVELS buttons + click SFX) -> "
                "14-32s Shop (`SCREEN=SHOP`, call `shop_garage.buy_next_demo_upgrade()` ONCE at 19s to unlock+equip Cyber Magenta & ONCE at 25s for an upgrade, updating the live preview & Coin HUD) -> "
                "32-42s Level Select (`SCREEN=LEVEL_SELECT`, 10-level glowing grid, click Level 1) -> "
                "42-246s Active Live Gameplay (`SCREEN=GAMEPLAY`): `show_screen(\"GAMEPLAY\")` MUST set `core_gameplay.visible = true` and `core_gameplay.set_process(true)`. Run `if current_screen == \"GAMEPLAY\": core_gameplay.demo_tick(delta * bot_speed)` as an UNCONDITIONAL `if` block in `_process(delta)` (NEVER inside an `elif` that stops firing after retry!), and trigger the brief simulated `LOSE` -> retry ONLY ONCE during Level 3 (NEVER immediately on Level 1!). "
                "CRITICAL STARTUP & LAYOUT: `_ready()` MUST immediately call `show_screen(\"SPLASH\")` (NEVER start on LEVEL_SELECT!), center ALL Home/Win/Lose cards inside `CenterContainer` at `1280x720` (ZERO off-screen clipped buttons!), and NEVER reset `game_state.coins` to 0 on Home! "
                "CRITICAL AUTO-ADVANCE FROM WIN/LOSE (NEVER FREEZE ON LEVEL COMPLETE!): Maintain `var overlay_timer: float = 0.0` in `_process(delta)`: whenever `current_screen == \"WIN\"`, increment `overlay_timer += delta * bot_speed`, and when `overlay_timer >= 4.0`, AUTOMATICALLY hide `win_overlay`, advance `game_state.current_level` (`1..10`, and after clearing Level 10 show `CAMPAIGN COMPLETE!` trophy banner before wrapping cleanly to Level 1), call `core_gameplay.start_level(game_state.current_level, level_manager.get_level(game_state.current_level))`, and call `show_screen(\"GAMEPLAY\")`! Likewise for `LOSE` (retry after 3.5s). NEVER hardcode a static zone name on `win_overlay` — dynamically read `level_manager.get_level(cleared_level)` so EVERY level 1..10 displays its OWN unique zone/circuit name, animated 3-star rating, score, max combo, coins earned, and `NEXT: LEVEL N+1` (or `CAMPAIGN COMPLETE!` on Level 10)!"
            ),
        },
    ]


def _generate_files_safe(
    router: StudioRouterV5,
    role: str,
    prompt: str,
    *,
    fallback_role: str = "decision_router",
    max_tokens: int = 32768,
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
    max_fix_rounds: int = 5,
) -> dict[str, Any]:
    """Build a complete Godot 4.8 game across 5 iterative LLM-coded milestones with real Godot checks."""
    t0 = time.monotonic()
    router = router or StudioRouterV5()
    godot_bin, _ = _ensure_godot_and_templates()
    tools = GodotAgentToolsV5(game_dir, godot_bin, router, genre=genre)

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
            f: tools.read_file(f, max_chars=3500)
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
            f"Key existing scripts (for exact API consistency): {json.dumps(existing_snippets)[:12000]}\n\n"
            f"Required target files to write/update: {json.dumps(spec['target_files'])}\n"
            "STRICT GODOT 4.8 RULES:\n"
            "- Viewport is FULL-BLEED 1280x720 (`aspect=\"expand\"`). ONLY `scripts/main.gd` creates a `CanvasLayer` (`ui_layer`); sub-screens (`shop_garage.gd`, `core_gameplay.gd`) attach UI Controls directly to `self` with `size = Vector2(1280, 720)` — NEVER instantiate `CanvasLayer` in sub-screens!\n"
            "- For keyboard input, use ONLY built-in Godot actions (`ui_left`, `ui_right`, `ui_up`, `ui_down`, `ui_accept`) or `Input.is_key_pressed(KEY_...)` — NEVER undefined custom InputMap actions like `move_left`/`move_right`/`nitro`!\n"
            "- Every script MUST compile cleanly in Godot 4.8 headless (`SCRIPT ERROR = 0`).\n"
            "- PURE-CODE SCRIPTS HAVE NO .tscn CHILD NODES: NEVER use `@onready var x = $Child` or `get_node(...)`! Create all child nodes programmatically via `.new()` + `add_child()` inside `_ready()`.\n"
            "- Comments MUST use `#` (NEVER C-style `//`!).\n"
            "- NEVER use `:=` on Variant/untyped expressions (`dict.get(...)`, `game_state.current_level + 1`, `node.prop`) — ALWAYS use explicit types like `var next_lvl: int = int(game_state.current_level) + 1`!\n"
            "- NEVER reference `delta` outside `_process(delta: float)` or `_physics_process(delta: float)` — pass `delta: float` explicitly to helper functions!\n"
            "- NEVER write unbounded `while` loops (always use bounded `for` loops or an explicit iteration cap like `max_tries = 50`) so Godot never hangs!\n"
            "- NEVER call non-static functions or members on a `class_name` directly (instantiate with `load(\"res://scripts/...\").new()`).\n"
            "- NEVER assign or call undeclared properties/methods on another script — match the exact declarations in existing scripts above.\n"
            "- NEVER call `add_child(tween)` (use `create_tween()`), and ALWAYS `queue_free()` temporary floating labels after 0.7s.\n"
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
            raw_broken = list(check.get("broken_files") or [])
            files_to_inspect = sorted(set(raw_broken)) if raw_broken else sorted(set(spec["target_files"]))
            # Put files explicitly named in Godot error_lines FIRST so they are never truncated
            files_to_inspect.sort(key=lambda fn: (0 if fn in err_summary else 1, fn))
            broken_blocks = [
                f"--- FILE: {f} ---\n{tools.read_file_numbered(f, max_chars=40000)}"
                for f in files_to_inspect
                if tools.read_file(f, max_chars=40000)
            ]
            broken_context_text = "\n\n".join(broken_blocks)[:140000]
            repair_role = "decision_router"
            repair_fallback = "godot_coder"

            fix_prompt = (
                f"Godot 4.8 headless check FAILED on milestone {m_id} (repair round {fix_rounds}/{max_fix_rounds}).\n"
                f"Exact Godot Errors with File & Line Numbers:\n{err_summary}\n\n"
                f"Line-numbered Broken & Target Files (do NOT include line numbers in your output!):\n"
                f"{broken_context_text}\n\n"
                "Fix EVERY syntax, parse, runtime, null-node, depth-contract, type, class/instance, screen-isolation, audio-loop, walkthrough-transition, and API error across ALL broken files above so "
                "`godot --headless --check-only --script`, `--quit-after 30`, AND `SK_WALKTHROUGH_BOT=1 SK_WALKTHROUGH_FAST_SMOKE=1 --fixed-fps 60 --quit-after 360` exit 0 with ZERO SCRIPT ERRORs and ALL `[WALKTHROUGH]` markers (including `SCREEN=WIN` & `DEMO_MOVE`) printed.\n"
                "CRITICAL REMINDERS:\n"
                "- NEVER use `@onready var x = $Child` or `get_node(...)` — instantiate all UI/child nodes programmatically in `_ready()` and guard `.visible` with `if is_instance_valid(node):`!\n"
                "- In `audio_manager.gd`, set BOTH `bgm_stream.loop_mode = AudioStreamWAV.LOOP_FORWARD` AND `bgm_stream.loop_end = sample_count`!\n"
                "- GDScript comments use `#`, NEVER `//`!\n"
                "- NEVER use `:=` on Variant/untyped expressions (`dict.get(...)`, `node.prop`, untyped arithmetic) — ALWAYS declare explicit types (`var next_lvl: int = int(game_state.current_level) + 1`)!\n"
                "- NEVER reference `delta` outside `_process(delta: float)` / `_physics_process(delta: float)` — pass `delta: float` as a parameter!\n"
                "- NEVER call non-static methods/properties on a class name — always instantiate `load(\"res://scripts/...\").new()`.\n"
                "- NEVER call `add_child(tween)`, NEVER use `PRESET_TOP`, NEVER call `AudioServer.add_bus()`/`set_bus_parent()`.\n"
                "- NEVER iterate an Array of Nodes/Labels/Particles that call `queue_free()` without checking `if is_instance_valid(item):` first (prevents `Trying to cast a freed object`)!\n"
                "- Output ONLY the specific file(s) that have errors or need changes (do NOT re-emit already-valid files with 0 errors), and ALWAYS write each edited file completely through its final function and `<<<END_FILE>>>`!\n"
                f"{format_instructions}"
            )
            fix_files, fix_model = _generate_files_safe(
                router,
                repair_role,
                fix_prompt,
                fallback_role=repair_fallback,
                max_tokens=32768,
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
    genre = "racing_3d" if any(k in game_title.lower() for k in ("drift", "racing", "turbo")) else "puzzle_2d_3d"
    tools = GodotAgentToolsV5(game_dir, godot_bin, router, genre=genre)
    target_scripts = [
        f for f in ("scripts/main.gd", "scripts/core_gameplay.gd", "scripts/audio_manager.gd", "scripts/shop_garage.gd")
        if (game_dir / f).is_file()
    ]
    context_text = "\n\n".join(
        f"--- FILE: {f} ---\n{tools.read_file_numbered(f, max_chars=36000)}"
        for f in target_scripts
    )[:140000]

    prompt = (
        f"Native Video+Audio QA / Walkthrough Recorder flagged critical defects in '{game_title}':\n"
        f"{json.dumps(defects, ensure_ascii=False)}\n\n"
        f"Current line-numbered scripts (do NOT include line numbers in your output!):\n{context_text}\n\n"
        "ADDITIVE POLISH ONLY — NEVER delete, simplify, or regress existing working screens, levels 1-10, Shop preview, or audio! Upgrade the Godot 4.8 scripts to permanently fix EVERY defect & polish recommendation:\n"
        "1. ZERO RUNTIME ERRORS: NEVER use `@onready var x = $Child` or `get_node(...)` — create all child nodes programmatically in `_ready()`, guard `show_screen(name)` with `if current_screen == name: return`, and guard all array indices & node/tween refs with `is_instance_valid(...)` so `SCRIPT ERROR = 0` for the entire 246s run.\n"
        + (
            "2. AAA 2.5D OUTRUN PERSPECTIVE HIGHWAY + SCULPTED DRIFT CAR + DISTINCT 10-TRACK BIOMES: In `core_gameplay.gd` (`extends Node2D`), render a full 1280x720 synthwave sunset sky + sliced Sun + parallax cyberpunk skyline + 55-strip curving 2.5D perspective asphalt road (`draw_polygon`) with rumble strips & neon arches across ALL 10 circuits, a sculpted >=12-polygon rear-3/4 sports car with drift yaw/tire smoke/skidmarks/nitro flames (NEVER a red box!), perspective-scaled traffic cars & spinning coins, non-overlapping HUD, and advance `current_level` strictly by +1 (NEVER +2!) with a full styled `win_overlay`!\n"
            if genre == "racing_3d"
            else "2. DYNAMIC PARALLAX ATMOSPHERE + PARTICLE TRAILS + DISTINCT 10-LEVEL BOARDS: In `core_gameplay.gd`, update `bg_time += delta` and call `queue_redraw()` every frame to draw a rich 2-layer parallax starfield + 24 drifting glowing neon bokeh orbs + scrolling synthwave perspective grid + beat-pulsing radial aura rings tinted to each level's unique `theme_hex`; pre-seed DISTINCT board layouts across ALL 10 levels (Locked Ice cells, 2x Golden Multiplier cells, obstacle patterns) with a live Zone & Mechanic HUD badge; draw glowing **particle trails** behind pieces as they glide (0.45s ease-out) with a translucent ghost preview; trigger expanding shockwave rings + damped screen shake + vibrant multi-color `CPUParticles2D` bursts + self-freeing `+150 COMBO!` popups at exact tile coordinates + `SURGE NOVA` laser row-blast!\n"
        )
        + "3. GENRE-MATCHED SHOP (NO STUCK OVERLAY / NO CANVASLAYER) + LIVE PREVIEW + REALISTIC COINS: NEVER create a `CanvasLayer` inside `shop_garage.gd` or `core_gameplay.gd` (a child CanvasLayer ignores parent `.visible = false` and permanently obscures Gameplay!). Set `mouse_filter = Control.MOUSE_FILTER_STOP` on all screen Controls, hide ALL inactive screens in `main.gd`'s `show_screen()`, populate `shop_garage.gd` with a live `_draw()` animated block/car preview box, exact `game_state.coins` sync (ZERO phantom/runaway coins!), and one-shot `buy_next_demo_upgrade()`.\n"
        "4. ZERO FROZEN WIN MODALS + NON-REPEATING LEVEL 1->10 & RETRY PROGRESSION (NEVER loop back to Level 1 after Level 5; display unique cleared Zone Name, animated stars & stats on `win_overlay`!): Guard `_on_level_completed` with `if current_screen != \"GAMEPLAY\": return`; reset `score = 0` & `level_finished = false` in `start_level()` (NEVER 1-block instant win — require >=10 moves per level!); and in `main.gd` `_process(delta)`, while `current_screen == \"WIN\"`, increment `overlay_timer += delta * bot_speed` and at `>= 4.0` AUTOMATICALLY hide `win_overlay`, advance to `current_level + 1`, call `core_gameplay.start_level(...)`, and call `show_screen(\"GAMEPLAY\")` so it NEVER freezes on LEVEL COMPLETE!\n"
        "5. MODERN LUSH SYNTHWAVE AUDIO: Multi-layered ambient synthwave BGM (warm pad chords + soft sub-bass + gentle arpeggio, `LOOP_FORWARD` + `loop_end`, `-12 dB`, zero harsh buzzer/clipping) + harmonic musical SFX (`-2 dB`, NOT retro bleeps!) with rising combo `pitch_scale` ONLY on real discrete events.\n"
        "6. Keep `SCRIPT ERROR = 0`.\n\n"
        "OUTPUT FORMAT (REQUIRED — DO NOT USE JSON):\n"
        "<<<FILE:scripts/core_gameplay.gd>>>\n...\n<<<END_FILE>>>\n"
    )
    files_out, model_used = _generate_files_safe(
        router,
        "decision_router",
        prompt,
        fallback_role="godot_coder",
        max_tokens=32768,
        max_wall_s=90.0,
    )
    written: list[str] = []
    for rel, content in files_out:
        tools.write_file(rel, content)
        written.append(rel)

    check = tools.run_godot_check(milestone_id="M5_ADMANAGER_WALKTHROUGH")
    for _ in range(3):
        if check["ok"]:
            break
        err_summary = "\n".join(check.get("error_lines") or check.get("log_tail")[-10:])
        broken_text = "\n\n".join(
            f"--- FILE: {f} ---\n{tools.read_file_numbered(f, max_chars=40000)}"
            for f in (check.get("broken_files") or target_scripts)
            if tools.read_file(f, max_chars=40000)
        )[:140000]
        fix_p = (
            f"Fix these Godot 4.8 compile/runtime/contract errors after QA patch:\n{err_summary}\n\n"
            f"Files:\n{broken_text}\n\n"
            "Output ONLY fixed files using `<<<FILE:scripts/...>>>\n...\n<<<END_FILE>>>`."
        )
        fix_files, _ = _generate_files_safe(router, "decision_router", fix_p, fallback_role="godot_coder", max_tokens=32768, max_wall_s=85.0)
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
