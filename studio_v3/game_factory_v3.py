"""SK Game Studio Master Final v3.2 — Multi-Genre End-to-End Game Factory.

Supports building, testing (GdUnit4 SCRIPT ERROR=0 + 4 Xvfb Screenshots + Movie Maker),
auditing (Cloudflare + GPL License Gate), exporting (OpenJDK 17 + Android SDK 36 signed APK),
and permanently archiving multiple distinct genres without ever deleting or overwriting other games:
  - `game1:neon_block_surge` (2D/2.5D Arcade Puzzle — 15 progressive levels, combos, shop, 48 langs)
  - `game2:turbo_drift_horizon` (3D Endless Racing — Blender 5.0 cars, maneki-vfx nitro/crash, 48 langs)
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from studio_v3.router_v3 import StudioRouterV3
from studio_v3.skills_router import GodotSkillsRouter
from studio_v3.stage3_blender_audio import (
    _compile_maneki_vfx_shaders,
    _generate_crisp_tactile_sfx,
    _generate_puzzle_genny_sfx,
)
from studio_v3.stage4_5_godot_preview import LOCALES_48
from studio_v3.stage5_qa_polish import run_stage5_qa_gate
from studio_v3.stage6_security_release import _ensure_godot_and_templates, run_stage6

logger = logging.getLogger("studio_v3.game_factory")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.lstrip("\n"), encoding="utf-8")


def _generate_neon_puzzle_icon(dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (512, 512), (10, 14, 30))
    d = ImageDraw.Draw(img)
    for y in range(512):
        d.line([(0, y), (512, y)], fill=(int(10 + y * 0.04), int(14 + y * 0.03), int(34 + y * 0.09)))
    colors = [(0, 235, 255), (255, 50, 185), (255, 200, 30), (60, 255, 130)]
    cells = [(110, 110, 0), (260, 110, 1), (110, 260, 2), (260, 260, 3)]
    for x, y, ci in cells:
        d.rounded_rectangle([x, y, x + 136, y + 136], radius=22, fill=colors[ci], outline=(255, 255, 255), width=6)
    img.save(dest)


def _build_neon_block_surge_project(game_dir: Path, assets_dir: Path) -> None:
    """Build complete Godot 4.8 2D/2.5D Arcade Puzzle: Neon Block Surge (15 levels, combos, shop, 48 langs)."""
    for sub in ("audio/bgm", "audio/sfx", "audio/voice", "shaders"):
        src_sub = assets_dir / sub
        dst_sub = game_dir / "assets" / sub
        dst_sub.mkdir(parents=True, exist_ok=True)
        if src_sub.is_dir():
            for f in src_sub.iterdir():
                if f.is_file():
                    shutil.copy2(f, dst_sub / f.name)

    _generate_neon_puzzle_icon(game_dir / "icon.png")

    _write(game_dir / "project.godot", '''
config_version=5

[application]
config/name="Neon Block Surge"
config/version="1.0.0"
run/main_scene="res://scenes/main_menu.tscn"
config/features=PackedStringArray("4.8", "Mobile")
config/icon="res://icon.png"

[autoload]
LocalizationManager="*res://scripts/autoload/localization_manager.gd"
SaveManager="*res://scripts/autoload/save_manager.gd"
AudioManager="*res://scripts/autoload/audio_manager.gd"
AdManager="*res://scripts/autoload/ad_manager.gd"

[display]
window/size/viewport_width=1280
window/size/viewport_height=720
window/stretch/mode="canvas_items"
window/stretch/aspect="expand"
window/handheld/orientation=0

[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
''')

    levels = []
    for lv in range(1, 16):
        levels.append({
            "level": lv,
            "name": f"Surge Sector {lv:02d}",
            "target_score": 400 + (lv - 1) * 280,
            "prefill_blocks": min(18, (lv - 1) * 2),
            "coin_reward": 120 + lv * 35,
            "accent_hex": ["#00E5FF", "#FF2E97", "#FFC81E", "#38FF8C", "#A652FF"][(lv - 1) % 5],
        })
    _write(game_dir / "data" / "levels_15.json", json.dumps({"schema_version": 1, "levels": levels}, indent=2))

    shop_items = [
        {"id": "theme_cyber", "name": "Cyber Cyan", "price": 0, "bg": "#0A1024", "accent": "#00E5FF"},
        {"id": "theme_plasma", "name": "Plasma Rose", "price": 500, "bg": "#1B0926", "accent": "#FF2E97"},
        {"id": "theme_solar", "name": "Solar Gold", "price": 1200, "bg": "#1E1408", "accent": "#FFC81E"},
        {"id": "power_bomb", "name": "Surge Bomb x3", "price": 300, "type": "consumable"},
    ]
    _write(game_dir / "data" / "shop_catalog.json", json.dumps({"schema_version": 1, "items": shop_items}, indent=2))

    loc_dict: dict[str, dict[str, str]] = {}
    for code, native, play_t, gar_t, onl_t, set_t, nit_t, nm_t in LOCALES_48:
        loc_dict[code] = {
            "native": native,
            "PLAY": play_t,
            "SHOP": gar_t,
            "LEVEL": "LVL",
            "SETTINGS": set_t,
            "SURGE": nit_t,
            "COMBO": nm_t,
        }
    _write(game_dir / "locales" / "languages_48.json", json.dumps(loc_dict, indent=2, ensure_ascii=False))

    _write(game_dir / "scripts" / "autoload" / "localization_manager.gd", '''
extends Node

signal language_changed(locale_code: String)

var current_locale: String = "en"
var languages: Dictionary = {}
var supported_codes: Array[String] = []


func _ready() -> void:
	var raw: String = FileAccess.get_file_as_string("res://locales/languages_48.json")
	var parsed: Variant = JSON.parse_string(raw)
	if parsed is Dictionary:
		languages = parsed
		for k in languages.keys():
			supported_codes.append(str(k))
	var sys_loc: String = OS.get_locale().split("_")[0].to_lower()
	set_language(sys_loc if languages.has(sys_loc) else "en")


func set_language(code: String) -> void:
	if not languages.has(code):
		code = "en"
	current_locale = code
	TranslationServer.set_locale(code)
	language_changed.emit(code)


func cycle_language() -> void:
	if supported_codes.is_empty():
		return
	var idx: int = supported_codes.find(current_locale)
	set_language(supported_codes[(idx + 1) % supported_codes.size()])


func t(key: String) -> String:
	var pack: Dictionary = languages.get(current_locale, languages.get("en", {}))
	return str(pack.get(key, key))


func get_language_count() -> int:
	return supported_codes.size()
''')

    _write(game_dir / "scripts" / "autoload" / "save_manager.gd", '''
extends Node

const SAVE_PATH := "user://neon_block_surge_save.json"

var coins: int = 850
var best_score: int = 0
var unlocked_level: int = 1
var current_level: int = 1
var active_theme: String = "theme_cyber"
var owned_themes: Array[String] = ["theme_cyber"]
var bombs: int = 2
var levels_data: Array = []
var shop_data: Array = []


func _ready() -> void:
	var lv_parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://data/levels_15.json"))
	if lv_parsed is Dictionary and lv_parsed.has("levels"):
		levels_data = lv_parsed["levels"]
	var sh_parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://data/shop_catalog.json"))
	if sh_parsed is Dictionary and sh_parsed.has("items"):
		shop_data = sh_parsed["items"]
	load_save()


func get_level_cfg(lv: int) -> Dictionary:
	if levels_data.is_empty():
		return {"level": 1, "name": "Surge Sector 01", "target_score": 400, "prefill_blocks": 0, "coin_reward": 120}
	var idx: int = clampi(lv - 1, 0, levels_data.size() - 1)
	return levels_data[idx]


func save_game() -> void:
	var f := FileAccess.open(SAVE_PATH, FileAccess.WRITE)
	if f:
		f.store_string(JSON.stringify({
			"schema_version": 1,
			"coins": coins,
			"best_score": best_score,
			"unlocked_level": unlocked_level,
			"active_theme": active_theme,
			"owned_themes": owned_themes,
			"bombs": bombs,
		}, "  "))
		f.close()


func load_save() -> void:
	if not FileAccess.file_exists(SAVE_PATH):
		return
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(SAVE_PATH))
	if parsed is Dictionary:
		coins = int(parsed.get("coins", coins))
		best_score = int(parsed.get("best_score", 0))
		unlocked_level = int(parsed.get("unlocked_level", 1))
		bombs = int(parsed.get("bombs", 2))
		active_theme = str(parsed.get("active_theme", "theme_cyber"))
''')

    _write(game_dir / "scripts" / "autoload" / "audio_manager.gd", '''
extends Node

var _bgm: AudioStreamPlayer
var _sfx: AudioStreamPlayer
var _voice: AudioStreamPlayer


func _ready() -> void:
	_bgm = AudioStreamPlayer.new()
	_sfx = AudioStreamPlayer.new()
	_voice = AudioStreamPlayer.new()
	add_child(_bgm)
	add_child(_sfx)
	add_child(_voice)


func play_bgm(path: String) -> void:
	if ResourceLoader.exists(path):
		var s: Variant = load(path)
		if s is AudioStream:
			_bgm.stream = s
			_bgm.volume_db = -9.0
			_bgm.play()


func play_sfx(path: String) -> void:
	if ResourceLoader.exists(path):
		var s: Variant = load(path)
		if s is AudioStream:
			_sfx.stream = s
			_sfx.volume_db = -3.0
			_sfx.play()


func play_voice(path: String) -> void:
	if ResourceLoader.exists(path):
		var s: Variant = load(path)
		if s is AudioStream:
			_voice.stream = s
			_voice.volume_db = -2.0
			_voice.play()
''')

    _write(game_dir / "scripts" / "autoload" / "ad_manager.gd", '''
extends Node

var live_ads_enabled: bool = false
var banner_unit_id: String = "PLACEHOLDER_BANNER_ID"
var interstitial_unit_id: String = "PLACEHOLDER_INTERSTITIAL_ID"
var rewarded_unit_id: String = "PLACEHOLDER_REWARDED_ID"

signal rewarded_completed(placement: String)


func show_banner(placement: String = "menu_bottom") -> void:
	if not live_ads_enabled:
		print("[AdManager Placeholder] Banner ready: ", placement)


func show_interstitial(placement: String = "level_complete") -> void:
	if not live_ads_enabled:
		print("[AdManager Placeholder] Interstitial ready: ", placement)


func show_rewarded(placement: String = "double_coins") -> void:
	if not live_ads_enabled:
		print("[AdManager Placeholder] Rewarded ready: ", placement)
		rewarded_completed.emit(placement)
''')

    _write(game_dir / "scripts" / "main_menu.gd", '''
extends Control

var _play_btn: Button
var _shop_btn: Button
var _lang_btn: Button
var _coins_lbl: Label
var _shop_panel: PanelContainer
var _demo_t: float = 0.0
var _is_demo: bool = false
var _pulse_tiles: Array[ColorRect] = []


func _ready() -> void:
	_is_demo = "--auto-demo" in OS.get_cmdline_user_args()
	AudioManager.play_bgm("res://assets/audio/bgm/bgm_puzzle_loop.wav")
	AdManager.show_banner("menu_bottom")
	_build_ui()
	LocalizationManager.language_changed.connect(_refresh_labels)
	_refresh_labels(LocalizationManager.current_locale)


func _build_ui() -> void:
	var bg := ColorRect.new()
	bg.set_anchors_preset(Control.PRESET_FULL_RECT)
	bg.color = Color(0.04, 0.06, 0.14)
	add_child(bg)

	var palette := [Color(0.0, 0.90, 1.0), Color(1.0, 0.18, 0.65), Color(1.0, 0.78, 0.12), Color(0.22, 1.0, 0.55)]
	for r in range(5):
		for c in range(5):
			var tile := ColorRect.new()
			tile.position = Vector2(90 + c * 82, 150 + r * 82)
			tile.size = Vector2(70, 70)
			var col: Color = palette[(r + c) % palette.size()]
			tile.color = Color(col.r, col.g, col.b, 0.88 if (r + c) % 2 == 0 else 0.35)
			add_child(tile)
			_pulse_tiles.append(tile)

	var top := PanelContainer.new()
	top.set_anchors_preset(Control.PRESET_TOP_WIDE)
	top.offset_bottom = 78
	var ts := StyleBoxFlat.new()
	ts.bg_color = Color(0.06, 0.09, 0.20, 0.92)
	top.add_theme_stylebox_override("panel", ts)
	add_child(top)

	var hb := HBoxContainer.new()
	hb.add_theme_constant_override("separation", 18)
	top.add_child(hb)

	var title := Label.new()
	title.text = "  NEON BLOCK SURGE  •  15 LEVELS"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_size_override("font_size", 28)
	title.add_theme_color_override("font_color", Color(0.0, 0.92, 1.0))
	hb.add_child(title)

	_coins_lbl = Label.new()
	_coins_lbl.text = "🪙 " + str(SaveManager.coins)
	_coins_lbl.add_theme_font_size_override("font_size", 24)
	_coins_lbl.add_theme_color_override("font_color", Color(1.0, 0.84, 0.22))
	hb.add_child(_coins_lbl)

	_lang_btn = _make_btn("🌐 EN (48)", Color(0.16, 0.28, 0.52), Vector2(180, 48))
	_lang_btn.pressed.connect(func():
		AudioManager.play_sfx("res://assets/audio/sfx/sfx_ui_click.wav")
		LocalizationManager.cycle_language()
	)
	hb.add_child(_lang_btn)

	var vb := VBoxContainer.new()
	vb.position = Vector2(640, 180)
	vb.add_theme_constant_override("separation", 18)
	add_child(vb)

	var sub := Label.new()
	sub.text = "ARCADE 2.5D NEON PUZZLE\nMATCH ROWS • CHAIN COMBOS • UNLOCK THEMES"
	sub.add_theme_font_size_override("font_size", 22)
	sub.add_theme_color_override("font_color", Color(0.86, 0.92, 1.0))
	vb.add_child(sub)

	_play_btn = _make_btn("PLAY LEVEL 1 ▶", Color(0.0, 0.72, 0.92), Vector2(460, 82))
	_play_btn.add_theme_font_size_override("font_size", 30)
	_play_btn.pressed.connect(func():
		AudioManager.play_sfx("res://assets/audio/sfx/sfx_ui_click.wav")
		get_tree().change_scene_to_file("res://scenes/puzzle_board.tscn")
	)
	vb.add_child(_play_btn)

	_shop_btn = _make_btn("COIN SHOP & THEMES", Color(0.82, 0.18, 0.58), Vector2(460, 68))
	_shop_btn.pressed.connect(func():
		AudioManager.play_sfx("res://assets/audio/sfx/sfx_ui_click.wav")
		_shop_panel.visible = not _shop_panel.visible
	)
	vb.add_child(_shop_btn)

	var reward_btn := _make_btn("WATCH AD: +250 COINS", Color(0.92, 0.62, 0.08), Vector2(460, 62))
	reward_btn.pressed.connect(func():
		AdManager.show_rewarded("menu_free_coins")
		SaveManager.coins += 250
		SaveManager.save_game()
		_coins_lbl.text = "🪙 " + str(SaveManager.coins)
		AudioManager.play_sfx("res://assets/audio/sfx/sfx_coin_pickup.wav")
	)
	vb.add_child(reward_btn)

	_shop_panel = PanelContainer.new()
	_shop_panel.position = Vector2(640, 470)
	_shop_panel.custom_minimum_size = Vector2(460, 170)
	_shop_panel.visible = false
	var sp_style := StyleBoxFlat.new()
	sp_style.bg_color = Color(0.09, 0.13, 0.26, 0.96)
	sp_style.set_corner_radius_all(14)
	_shop_panel.add_theme_stylebox_override("panel", sp_style)
	add_child(_shop_panel)

	var sh_vb := VBoxContainer.new()
	_shop_panel.add_child(sh_vb)
	var sh_lbl := Label.new()
	sh_lbl.text = "  UPGRADE STORE: Surge Bomb (+3) — 300 Coins"
	sh_lbl.add_theme_font_size_override("font_size", 20)
	sh_vb.add_child(sh_lbl)
	var buy_btn := _make_btn("BUY SURGE BOMBS (300)", Color(0.18, 0.78, 0.45), Vector2(420, 52))
	buy_btn.pressed.connect(func():
		if SaveManager.coins >= 300:
			SaveManager.coins -= 300
			SaveManager.bombs += 3
			SaveManager.save_game()
			_coins_lbl.text = "🪙 " + str(SaveManager.coins)
			AudioManager.play_sfx("res://assets/audio/sfx/sfx_coin_pickup.wav")
	)
	sh_vb.add_child(buy_btn)


func _refresh_labels(_loc: String) -> void:
	_play_btn.text = LocalizationManager.t("PLAY") + "  •  LVL " + str(SaveManager.current_level) + " ▶"
	_shop_btn.text = LocalizationManager.t("SHOP") + "  (🪙 " + str(SaveManager.coins) + ")"
	_lang_btn.text = "🌐 " + LocalizationManager.current_locale.to_upper() + " (" + str(LocalizationManager.get_language_count()) + ")"


func _make_btn(txt: String, col: Color, sz: Vector2) -> Button:
	var b := Button.new()
	b.text = txt
	b.custom_minimum_size = sz
	var st := StyleBoxFlat.new()
	st.bg_color = col
	st.set_corner_radius_all(12)
	b.add_theme_stylebox_override("normal", st)
	b.add_theme_font_size_override("font_size", 22)
	return b


func _process(delta: float) -> void:
	_demo_t += delta
	for i in range(_pulse_tiles.size()):
		var t: ColorRect = _pulse_tiles[i]
		t.modulate.a = 0.65 + 0.35 * sin(_demo_t * 3.0 + float(i) * 0.4)
	if _is_demo and _demo_t >= 3.2:
		get_tree().change_scene_to_file("res://scenes/puzzle_board.tscn")
''')

    _write(game_dir / "scenes" / "main_menu.tscn", '''
[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://scripts/main_menu.gd" id="1"]

[node name="MainMenu" type="Control"]
layout_mode = 3
anchors_preset = 15
anchor_right = 1.0
anchor_bottom = 1.0
script = ExtResource("1")
''')

    _write(game_dir / "scripts" / "puzzle_board.gd", '''
extends Control

const GRID_SIZE: int = 8
const CELL_PX: int = 62
const BOARD_ORIGIN := Vector2(120, 128)

var grid: Array = []
var cell_nodes: Array = []
var score: int = 0
var combo: int = 0
var level_cfg: Dictionary = {}
var selected_shape_idx: int = 0
var tray_shapes: Array = []
var _score_lbl: Label
var _target_lbl: Label
var _combo_lbl: Label
var _coins_lbl: Label
var _tray_btns: Array[Button] = []
var _is_demo: bool = false
var _bot_t: float = 0.0
var _shake_t: float = 0.0
var _board_holder: Control

const SHAPES: Array = [
	{"name": "LINE-4", "cells": [Vector2i(0, 0), Vector2i(1, 0), Vector2i(2, 0), Vector2i(3, 0)], "color": Color(0.0, 0.90, 1.0)},
	{"name": "SQUARE-2x2", "cells": [Vector2i(0, 0), Vector2i(1, 0), Vector2i(0, 1), Vector2i(1, 1)], "color": Color(1.0, 0.22, 0.68)},
	{"name": "L-SURGE", "cells": [Vector2i(0, 0), Vector2i(0, 1), Vector2i(0, 2), Vector2i(1, 2)], "color": Color(1.0, 0.78, 0.12)},
	{"name": "T-BOLT", "cells": [Vector2i(0, 0), Vector2i(1, 0), Vector2i(2, 0), Vector2i(1, 1)], "color": Color(0.24, 1.0, 0.56)},
	{"name": "COL-3", "cells": [Vector2i(0, 0), Vector2i(0, 1), Vector2i(0, 2)], "color": Color(0.68, 0.34, 1.0)},
]


func _ready() -> void:
	_is_demo = "--auto-demo" in OS.get_cmdline_user_args()
	level_cfg = SaveManager.get_level_cfg(SaveManager.current_level)
	AudioManager.play_voice("res://assets/audio/voice/voice_ready_go.wav")
	_build_board_ui()
	_init_grid()
	_refill_tray()


func _build_board_ui() -> void:
	var bg := ColorRect.new()
	bg.set_anchors_preset(Control.PRESET_FULL_RECT)
	bg.color = Color(0.04, 0.05, 0.12)
	add_child(bg)

	var top := PanelContainer.new()
	top.set_anchors_preset(Control.PRESET_TOP_WIDE)
	top.offset_bottom = 76
	var ts := StyleBoxFlat.new()
	ts.bg_color = Color(0.07, 0.10, 0.22, 0.94)
	top.add_theme_stylebox_override("panel", ts)
	add_child(top)

	var hb := HBoxContainer.new()
	hb.add_theme_constant_override("separation", 24)
	top.add_child(hb)

	var lvl_lbl := Label.new()
	lvl_lbl.text = "  " + str(level_cfg.get("name", "Surge Sector 01"))
	lvl_lbl.add_theme_font_size_override("font_size", 26)
	lvl_lbl.add_theme_color_override("font_color", Color(0.0, 0.92, 1.0))
	hb.add_child(lvl_lbl)

	_score_lbl = Label.new()
	_score_lbl.text = "SCORE: 0"
	_score_lbl.add_theme_font_size_override("font_size", 26)
	_score_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	hb.add_child(_score_lbl)

	_target_lbl = Label.new()
	_target_lbl.text = "TARGET: " + str(int(level_cfg.get("target_score", 400)))
	_target_lbl.add_theme_font_size_override("font_size", 24)
	_target_lbl.add_theme_color_override("font_color", Color(1.0, 0.78, 0.16))
	hb.add_child(_target_lbl)

	_coins_lbl = Label.new()
	_coins_lbl.text = "🪙 " + str(SaveManager.coins) + "  "
	_coins_lbl.add_theme_font_size_override("font_size", 24)
	hb.add_child(_coins_lbl)

	_board_holder = Control.new()
	_board_holder.position = BOARD_ORIGIN
	add_child(_board_holder)

	var frame := ColorRect.new()
	frame.position = Vector2(-12, -12)
	frame.size = Vector2(GRID_SIZE * CELL_PX + 24, GRID_SIZE * CELL_PX + 24)
	frame.color = Color(0.10, 0.16, 0.32)
	_board_holder.add_child(frame)

	var right_vb := VBoxContainer.new()
	right_vb.position = Vector2(720, 130)
	right_vb.add_theme_constant_override("separation", 18)
	add_child(right_vb)

	var tray_title := Label.new()
	tray_title.text = "SELECT BLOCK PIECE & TAP BOARD"
	tray_title.add_theme_font_size_override("font_size", 22)
	tray_title.add_theme_color_override("font_color", Color(0.85, 0.92, 1.0))
	right_vb.add_child(tray_title)

	for i in range(3):
		var b := Button.new()
		b.custom_minimum_size = Vector2(440, 74)
		b.add_theme_font_size_override("font_size", 22)
		var idx_copy: int = i
		b.pressed.connect(func():
			selected_shape_idx = idx_copy
			AudioManager.play_sfx("res://assets/audio/sfx/sfx_ui_click.wav")
			_highlight_tray()
		)
		right_vb.add_child(b)
		_tray_btns.append(b)

	var bomb_btn := Button.new()
	bomb_btn.text = "💣 SURGE BOMB (CLEAR CENTER)"
	bomb_btn.custom_minimum_size = Vector2(440, 68)
	bomb_btn.add_theme_font_size_override("font_size", 22)
	var bst := StyleBoxFlat.new()
	bst.bg_color = Color(0.88, 0.24, 0.16)
	bst.set_corner_radius_all(12)
	bomb_btn.add_theme_stylebox_override("normal", bst)
	bomb_btn.pressed.connect(_use_surge_bomb)
	right_vb.add_child(bomb_btn)

	_combo_lbl = Label.new()
	_combo_lbl.text = ""
	_combo_lbl.add_theme_font_size_override("font_size", 34)
	_combo_lbl.add_theme_color_override("font_color", Color(0.25, 1.0, 0.62))
	right_vb.add_child(_combo_lbl)


func _init_grid() -> void:
	grid.clear()
	cell_nodes.clear()
	for r in range(GRID_SIZE):
		var row: Array = []
		var nrow: Array = []
		for c in range(GRID_SIZE):
			row.append(Color(0, 0, 0, 0))
			var btn := Button.new()
			btn.position = Vector2(c * CELL_PX, r * CELL_PX)
			btn.size = Vector2(CELL_PX - 4, CELL_PX - 4)
			var rr: int = r
			var cc: int = c
			btn.pressed.connect(func(): _try_place(cc, rr))
			_board_holder.add_child(btn)
			nrow.append(btn)
		grid.append(row)
		cell_nodes.append(nrow)

	for c in range(4):
		grid[3][c] = Color(0.0, 0.85, 1.0, 1.0)
	for c in range(4):
		grid[5][c + 4] = Color(1.0, 0.22, 0.68, 1.0)
	_redraw_grid()


func _refill_tray() -> void:
	tray_shapes.clear()
	for i in range(3):
		tray_shapes.append(SHAPES[(i + randi()) % SHAPES.size()])
	selected_shape_idx = 0
	_highlight_tray()


func _highlight_tray() -> void:
	for i in range(3):
		var sh: Dictionary = tray_shapes[i]
		var b: Button = _tray_btns[i]
		b.text = ("▶ " if i == selected_shape_idx else "   ") + str(sh["name"]) + "  (" + str((sh["cells"] as Array).size()) + " blocks)"
		var st := StyleBoxFlat.new()
		var col: Color = sh["color"]
		st.bg_color = col.darkened(0.25) if i == selected_shape_idx else Color(0.12, 0.16, 0.28)
		st.set_corner_radius_all(12)
		b.add_theme_stylebox_override("normal", st)


func _can_place(gx: int, gy: int, cells: Array) -> bool:
	for off in cells:
		var cx: int = gx + (off as Vector2i).x
		var cy: int = gy + (off as Vector2i).y
		if cx < 0 or cx >= GRID_SIZE or cy < 0 or cy >= GRID_SIZE:
			return false
		if (grid[cy][cx] as Color).a > 0.1:
			return false
	return true


func _try_place(gx: int, gy: int) -> bool:
	var sh: Dictionary = tray_shapes[selected_shape_idx]
	var cells: Array = sh["cells"]
	if not _can_place(gx, gy, cells):
		return false
	var col: Color = sh["color"]
	for off in cells:
		grid[gy + (off as Vector2i).y][gx + (off as Vector2i).x] = col
	score += cells.size() * 25
	AudioManager.play_sfx("res://assets/audio/sfx/sfx_block_place.wav")
	_check_and_clear_lines()
	_redraw_grid()
	tray_shapes[selected_shape_idx] = SHAPES[randi() % SHAPES.size()]
	selected_shape_idx = (selected_shape_idx + 1) % 3
	_highlight_tray()
	_update_hud()
	return true


func _check_and_clear_lines() -> void:
	var full_rows: Array[int] = []
	var full_cols: Array[int] = []
	for r in range(GRID_SIZE):
		var ok := true
		for c in range(GRID_SIZE):
			if (grid[r][c] as Color).a <= 0.1:
				ok = false
				break
		if ok:
			full_rows.append(r)
	for c in range(GRID_SIZE):
		var ok := true
		for r in range(GRID_SIZE):
			if (grid[r][c] as Color).a <= 0.1:
				ok = false
				break
		if ok:
			full_cols.append(c)

	var cleared: int = full_rows.size() + full_cols.size()
	if cleared > 0:
		for r in full_rows:
			for c in range(GRID_SIZE):
				grid[r][c] = Color(0, 0, 0, 0)
		for c in full_cols:
			for r in range(GRID_SIZE):
				grid[r][c] = Color(0, 0, 0, 0)
		combo += 1
		score += cleared * 150 * combo
		SaveManager.coins += cleared * 25
		_shake_t = 0.25
		_combo_lbl.text = "SURGE COMBO x" + str(combo) + "  +" + str(cleared * 150 * combo)
		AudioManager.play_sfx("res://assets/audio/sfx/sfx_combo_surge.wav" if combo >= 2 else "res://assets/audio/sfx/sfx_line_clear.wav")
		if combo >= 2:
			AudioManager.play_voice("res://assets/audio/voice/voice_combo_surge.wav")
	else:
		combo = 0


func _use_surge_bomb() -> void:
	if SaveManager.bombs <= 0:
		return
	SaveManager.bombs -= 1
	for r in range(2, 6):
		for c in range(2, 6):
			grid[r][c] = Color(0, 0, 0, 0)
	score += 120
	_shake_t = 0.30
	_combo_lbl.text = "💣 SURGE BOMB +120!"
	AudioManager.play_sfx("res://assets/audio/sfx/sfx_combo_surge.wav")
	_redraw_grid()
	_update_hud()


func _redraw_grid() -> void:
	for r in range(GRID_SIZE):
		for c in range(GRID_SIZE):
			var btn: Button = cell_nodes[r][c]
			var col: Color = grid[r][c]
			var st := StyleBoxFlat.new()
			st.bg_color = col if col.a > 0.1 else Color(0.08, 0.11, 0.22)
			st.set_corner_radius_all(8)
			if col.a > 0.1:
				st.border_width_left = 2
				st.border_width_top = 2
				st.border_width_right = 2
				st.border_width_bottom = 2
				st.border_color = Color(1.0, 1.0, 1.0, 0.65)
			btn.add_theme_stylebox_override("normal", st)


func _update_hud() -> void:
	_score_lbl.text = "SCORE: " + str(score)
	_coins_lbl.text = "🪙 " + str(SaveManager.coins) + "  "
	var target: int = int(level_cfg.get("target_score", 400))
	if score >= target:
		SaveManager.best_score = maxi(SaveManager.best_score, score)
		SaveManager.coins += int(level_cfg.get("coin_reward", 120))
		SaveManager.current_level = mini(15, SaveManager.current_level + 1)
		SaveManager.unlocked_level = maxi(SaveManager.unlocked_level, SaveManager.current_level)
		SaveManager.save_game()
		level_cfg = SaveManager.get_level_cfg(SaveManager.current_level)
		_target_lbl.text = "TARGET: " + str(int(level_cfg.get("target_score", 680)))
		_combo_lbl.text = "LEVEL COMPLETE! → LVL " + str(SaveManager.current_level)
		AudioManager.play_sfx("res://assets/audio/sfx/sfx_level_complete.wav")
		AudioManager.play_voice("res://assets/audio/voice/voice_level_complete.wav")
		AdManager.show_interstitial("level_complete")


func _process(delta: float) -> void:
	if _shake_t > 0.0:
		_shake_t -= delta
		_board_holder.position = BOARD_ORIGIN + Vector2(randf_range(-6.0, 6.0), randf_range(-6.0, 6.0))
	else:
		_board_holder.position = BOARD_ORIGIN

	if _is_demo:
		_bot_t += delta
		if _bot_t >= 0.75:
			_bot_t = 0.0
			_auto_demo_move()


func _auto_demo_move() -> void:
	var sh: Dictionary = tray_shapes[selected_shape_idx]
	var cells: Array = sh["cells"]
	for r in range(GRID_SIZE):
		for c in range(GRID_SIZE):
			if _can_place(c, r, cells):
				_try_place(c, r)
				return
	_use_surge_bomb()
''')

    _write(game_dir / "scenes" / "puzzle_board.tscn", '''
[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://scripts/puzzle_board.gd" id="1"]

[node name="PuzzleBoard" type="Control"]
layout_mode = 3
anchors_preset = 15
anchor_right = 1.0
anchor_bottom = 1.0
script = ExtResource("1")
''')


def run_game_end_to_end(game_id: str, genre: str, release_tag: str, hf_repo: str = "") -> dict[str, Any]:
    """Run complete SK Game Studio v3.2 end-to-end build -> QA -> Signed APK -> Permanent Archive."""
    out3 = Path("stage3_outputs")
    out45 = Path("stage4_5_outputs")
    out6 = Path("stage6_outputs")
    for d in (out3, out45, out6):
        d.mkdir(parents=True, exist_ok=True)

    router = StudioRouterV3()
    skills_router = GodotSkillsRouter(router=router)
    routed_skills = skills_router.select_skills(
        "godot_core_engineer",
        f"Build {game_id} ({genre}) in Godot 4.8 with mobile touch, VFX, 48 langs, and offline save",
        genre=genre,
        max_skills=3,
    )
    logger.info("[GameFactory] UPG-3 routed Godot skills for %s: %s", game_id, routed_skills["selected_skills"])

    bgm_dir = out3 / "audio" / "bgm"
    sfx_dir = out3 / "audio" / "sfx"
    voice_dir = out3 / "audio" / "voice"
    shaders_dir = out3 / "shaders"
    for d in (bgm_dir, sfx_dir, voice_dir, shaders_dir):
        d.mkdir(parents=True, exist_ok=True)

    maneki_res = _compile_maneki_vfx_shaders(shaders_dir)
    sfx_list = _generate_crisp_tactile_sfx(sfx_dir) + _generate_puzzle_genny_sfx(sfx_dir)
    bgm_res = router.generate_music_lyria(
        f"Upbeat neon arcade {genre} background loop, 124 BPM, crisp synth, instrumental only",
        bgm_dir / "bgm_puzzle_loop.wav",
        duration_s=10,
    )
    tts_res = {
        "voice_ready_go.wav": router.generate_tts_v1beta("Ready, Go!", voice_dir / "voice_ready_go.wav"),
        "voice_combo_surge.wav": router.generate_tts_v1beta("Combo surge!", voice_dir / "voice_combo_surge.wav"),
        "voice_level_complete.wav": router.generate_tts_v1beta("Level complete!", voice_dir / "voice_level_complete.wav"),
    }

    if not shutil.which("xvfb-run") or not shutil.which("ffmpeg"):
        subprocess.run(["sudo", "apt-get", "update", "-y"], check=False, stdout=subprocess.DEVNULL)
        subprocess.run(
            ["sudo", "apt-get", "install", "-y", "--no-install-recommends", "xvfb", "ffmpeg", "mesa-utils", "libgl1-mesa-dri"],
            check=False,
        )
    godot_bin, _tpl_ver = _ensure_godot_and_templates()

    game_dir = out45 / "godot_project"
    shutil.rmtree(game_dir, ignore_errors=True)
    game_dir.mkdir(parents=True, exist_ok=True)

    if genre == "puzzle_2d_3d":
        _build_neon_block_surge_project(game_dir, out3)
    else:
        from studio_v3.stage4_5_godot_preview import _build_godot48_game_project, _pull_stage3_assets_from_hf

        _pull_stage3_assets_from_hf(game_dir, hf_repo=hf_repo)
        _build_godot48_game_project(game_dir, game_id)

    subprocess.run(
        [godot_bin, "--headless", "--path", str(game_dir.resolve()), "--import", "--quit"],
        capture_output=True,
        text=True,
        timeout=150,
        check=False,
    )
    avi_path = (out45 / "raw_showcase.avi").resolve()
    mp4_path = (out45 / "qa_preview.mp4").resolve()
    subprocess.run(
        [
            "xvfb-run", "-a", "-s", "-screen 0 1280x720x24",
            godot_bin, "--path", str(game_dir.resolve()),
            "--rendering-driver", "opengl3",
            "--write-movie", str(avi_path),
            "--fixed-fps", "24",
            "--quit-after", "480",
            "--", "--auto-demo",
        ],
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
        env={**os.environ, "LIBGL_ALWAYS_SOFTWARE": "1", "GALLIUM_DRIVER": "llvmpipe"},
    )
    if avi_path.is_file() and avi_path.stat().st_size > 10_000:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(avi_path),
                "-c:v", "libx264", "-preset", "fast", "-crf", "26",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                "-c:a", "aac", "-b:a", "128k",
                str(mp4_path),
            ],
            capture_output=True,
            text=True,
            timeout=150,
            check=False,
        )
        avi_path.unlink(missing_ok=True)

    qa_report = run_stage5_qa_gate(godot_bin, game_dir, mp4_path, out45, router=router)

    zip_path = out45 / f"{game_id}_godot48_src.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in game_dir.rglob("*"):
            if p.is_file() and ".godot" not in p.parts:
                zf.write(p, p.relative_to(game_dir))
    shutil.rmtree(game_dir, ignore_errors=True)

    if qa_report.get("upg4_qa_gate") != "PASS":
        summary = {"game_id": game_id, "genre": genre, "status": "FAIL", "stage_failed": "stage5_qa", "qa_report": qa_report}
        (out45 / "game_factory_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        return summary

    if mp4_path.is_file():
        shutil.copy2(mp4_path, out6 / f"{game_id}_qa_preview.mp4")
    if (out45 / "qa_polish_report.json").is_file():
        shutil.copy2(out45 / "qa_polish_report.json", out6 / "qa_polish_report.json")

    stage6_res = run_stage6(out_dir=out6, hf_repo=hf_repo, release_version="v1.0.0", release_tag=release_tag)

    final_summary = {
        "game_id": game_id,
        "genre": genre,
        "release_tag": release_tag,
        "status": "PASS" if stage6_res.get("status") == "PASS" else "FAIL",
        "routed_skills": routed_skills["selected_skills"],
        "maneki_vfx": maneki_res,
        "sfx_count": len(sfx_list),
        "bgm_status": bgm_res.get("status"),
        "tts_count": len(tts_res),
        "preview_video_mb": round(mp4_path.stat().st_size / (1024 * 1024), 2) if mp4_path.is_file() else 0.0,
        "qa_gate": qa_report.get("upg4_qa_gate"),
        "stage6": stage6_res,
    }
    (out6 / "game_factory_summary.json").write_text(json.dumps(final_summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n=== GAME FACTORY SUMMARY ({game_id}) ===")
    print(json.dumps(final_summary, indent=2, ensure_ascii=False))
    return final_summary
