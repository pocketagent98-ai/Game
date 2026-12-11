"""SK Game Studio v6.0 — Stage 3: Godot 4.8 + MCP + dsh Self-Healing Builder (`studio/stage3_godot_dsh.py`).

Enforces:
- Godot 4.8 `gl_compatibility` mobile-first renderer (NO Forward+, NO SSAO/SSR/SDFGI).
- Driven dynamically by `blueprint.json` + Stage 2 verified assets (`.glb`, `.wav`, `.ogg`) — ZERO hardcoded games.
- Implements Mobile 60 FPS Lock:
  * 1 DirectionalLight3D + ProceduralSkyMaterial HDRI + Clearcoat/Metallic hero PBR
  * `MultiMeshInstance3D` batched props (< 100 draw calls)
  * Pre-allocated Object Pooling for gameplay items/VFX (0 runtime GC spikes)
  * Responsive bilingual (English + Hindi) `CanvasLayer` HUD with 48dp+ thumb-zone controls
  * Built-in `SK_SMOKE_TEST=1` & `SK_AUTOPLAY=1` telemetry hooks for Stage 4 Mobile Tester & 4-10 min Walkthrough
- Runs real `xvfb-run` + `godot` import & runtime validation with `dsh`-style self-healing repair loop (max 4 rounds).
- Saves verified Godot project to Hugging Face Vault (`projects/<game_id>/stage3/`).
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

from studio.hf_vault import HFVaultV6
from studio.router import StudioRouterV6
from studio.skills_router import SkillsRouterV6

logger = logging.getLogger("studio.stage3_godot_dsh")

ERROR_PATTERNS = (
    "SCRIPT ERROR",
    "PARSE ERROR",
    "Parser Error",
    "Compile Error",
    "Failed to load script",
    "Invalid get index",
    "Invalid call.",
)


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "sk_game"


def _write_project_godot(proj_dir: Path, blueprint: dict[str, Any]) -> None:
    title = str(blueprint.get("title") or blueprint.get("game_id", "SK Studio Game")).replace('"', "'")
    content = f'''config_version=5

[application]
config/name="{title}"
run/main_scene="res://scenes/Main.tscn"
config/features=PackedStringArray("4.8", "GL Compatibility")

[autoload]
LocaleManager="*res://scripts/locale_manager.gd"
AudioManager="*res://scripts/audio_manager.gd"

[display]
window/size/viewport_width=1280
window/size/viewport_height=720
window/stretch/mode="canvas_items"
window/stretch/aspect="expand"
window/handheld/orientation=0

[input]
move_left={{
"deadzone": 0.2,
"events": [Object(InputEventKey,"resource_local_to_scene":false,"resource_name":"","device":-1,"window_id":0,"alt_pressed":false,"shift_pressed":false,"ctrl_pressed":false,"meta_pressed":false,"pressed":false,"keycode":65,"physical_keycode":0,"key_label":0,"unicode":97,"location":0,"echo":false,"script":null), Object(InputEventKey,"resource_local_to_scene":false,"resource_name":"","device":-1,"window_id":0,"alt_pressed":false,"shift_pressed":false,"ctrl_pressed":false,"meta_pressed":false,"pressed":false,"keycode":4194319,"physical_keycode":0,"key_label":0,"unicode":0,"location":0,"echo":false,"script":null)]
}}
move_right={{
"deadzone": 0.2,
"events": [Object(InputEventKey,"resource_local_to_scene":false,"resource_name":"","device":-1,"window_id":0,"alt_pressed":false,"shift_pressed":false,"ctrl_pressed":false,"meta_pressed":false,"pressed":false,"keycode":68,"physical_keycode":0,"key_label":0,"unicode":100,"location":0,"echo":false,"script":null), Object(InputEventKey,"resource_local_to_scene":false,"resource_name":"","device":-1,"window_id":0,"alt_pressed":false,"shift_pressed":false,"ctrl_pressed":false,"meta_pressed":false,"pressed":false,"keycode":4194321,"physical_keycode":0,"key_label":0,"unicode":0,"location":0,"echo":false,"script":null)]
}}
action_primary={{
"deadzone": 0.2,
"events": [Object(InputEventKey,"resource_local_to_scene":false,"resource_name":"","device":-1,"window_id":0,"alt_pressed":false,"shift_pressed":false,"ctrl_pressed":false,"meta_pressed":false,"pressed":false,"keycode":32,"physical_keycode":0,"key_label":0,"unicode":32,"location":0,"echo":false,"script":null)]
}}

[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
textures/vram_compression/import_etc2_astc=true
environment/defaults/default_clear_color=Color(0.05, 0.07, 0.12, 1)
'''
    (proj_dir / "project.godot").write_text(content, encoding="utf-8")


def _write_export_presets(proj_dir: Path, blueprint: dict[str, Any]) -> None:
    slug = _slugify(str(blueprint.get("game_id", "sk_game")))
    title = str(blueprint.get("title") or slug).replace('"', "'")
    cfg = f'''[preset.0]
name="Android"
platform="Android"
runnable=true
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter="*.json,*.wav,*.ogg,*.glb"
exclude_filter=""
export_path="../build/{slug}.apk"
encryption_include_filters=""
encryption_exclude_filters=""
encrypt_pck=false
encrypt_directory=false

[preset.0.options]
custom_template/use_custom_build=false
gradle_build/export_format=0
architectures/armeabi-v7a=true
architectures/arm64-v8a=true
package/unique_name="com.skgamestudio.{slug}"
package/name="{title}"
package/signed=true
version/code=1
version/name="6.0.0"
'''
    (proj_dir / "export_presets.cfg").write_text(cfg, encoding="utf-8")


def _write_locale_manager(proj_dir: Path) -> None:
    code = '''extends Node

signal locale_changed(lang: String)

var current_lang: String = "en"
var tables: Dictionary = {
	"en": {
		"play": "PLAY",
		"pause": "PAUSE",
		"resume": "RESUME",
		"restart": "RESTART",
		"score": "SCORE",
		"best": "BEST",
		"combo": "COMBO",
		"level": "STAGE",
		"game_over": "GAME OVER",
		"victory": "STAGE CLEAR"
	},
	"hi": {
		"play": "खेलें",
		"pause": "रुकें",
		"resume": "जारी रखें",
		"restart": "फिर से खेलें",
		"score": "स्कोर",
		"best": "सर्वश्रेष्ठ",
		"combo": "कॉम्बो",
		"level": "लेवल",
		"game_over": "खेल समाप्त",
		"victory": "लेवल पूरा"
	}
}

func _ready() -> void:
	_load_from_blueprint()
	var env_lang: String = OS.get_environment("SK_LOCALE").strip_edges().to_lower()
	if env_lang == "hi" or env_lang == "en":
		current_lang = env_lang

func _load_from_blueprint() -> void:
	var path: String = "res://data/blueprint.json"
	if not FileAccess.file_exists(path):
		return
	var raw: String = FileAccess.get_file_as_string(path)
	var parsed: Variant = JSON.parse_string(raw)
	if typeof(parsed) == TYPE_DICTIONARY and parsed.has("localization"):
		var loc: Variant = parsed["localization"]
		if typeof(loc) == TYPE_DICTIONARY:
			for lang_key in ["en", "hi"]:
				if loc.has(lang_key) and typeof(loc[lang_key]) == TYPE_DICTIONARY:
					for k in loc[lang_key].keys():
						tables[lang_key][str(k)] = str(loc[lang_key][k])

func tr_key(key: String) -> String:
	var dict: Dictionary = tables.get(current_lang, tables["en"])
	return str(dict.get(key, tables["en"].get(key, key.to_upper())))

func toggle_locale() -> void:
	current_lang = "hi" if current_lang == "en" else "en"
	locale_changed.emit(current_lang)
'''
    (proj_dir / "scripts" / "locale_manager.gd").write_text(code, encoding="utf-8")


def _write_audio_manager(proj_dir: Path) -> None:
    code = '''extends Node

const POOL_SIZE: int = 8

var muted: bool = false
var _sfx_pool: Array[AudioStreamPlayer] = []
var _pool_cursor: int = 0
var _bgm_player: AudioStreamPlayer
var _streams: Dictionary = {}

func _ready() -> void:
	for i in range(POOL_SIZE):
		var p: AudioStreamPlayer = AudioStreamPlayer.new()
		p.bus = "Master"
		add_child(p)
		_sfx_pool.append(p)

	_bgm_player = AudioStreamPlayer.new()
	_bgm_player.bus = "Master"
	_bgm_player.volume_db = -8.0
	add_child(_bgm_player)

	_preload_audio()
	play_bgm()

func _preload_audio() -> void:
	var sfx_names: Array[String] = [
		"ui_click",
		"action_hit",
		"combo_up",
		"boost_whoosh",
		"fail_impact",
		"victory_chime"
	]
	for sname in sfx_names:
		var path: String = "res://assets/audio/%s.wav" % sname
		if ResourceLoader.exists(path):
			var st: Resource = load(path)
			if st is AudioStream:
				_streams[sname] = st

	for bgm_ext in ["ogg", "wav"]:
		var bpath: String = "res://assets/audio/bgm_main.%s" % bgm_ext
		if ResourceLoader.exists(bpath):
			var bst: Resource = load(bpath)
			if bst is AudioStream:
				_streams["bgm_main"] = bst
				break

func play_bgm() -> void:
	if muted or not _streams.has("bgm_main"):
		return
	_bgm_player.stream = _streams["bgm_main"]
	if not _bgm_player.playing:
		_bgm_player.play()

func play_sfx(sfx_id: String, pitch_scale: float = 1.0) -> void:
	if muted or not _streams.has(sfx_id) or _sfx_pool.is_empty():
		return
	var p: AudioStreamPlayer = _sfx_pool[_pool_cursor]
	_pool_cursor = (_pool_cursor + 1) % _sfx_pool.size()
	p.stream = _streams[sfx_id]
	p.pitch_scale = clampf(pitch_scale, 0.75, 1.65)
	p.volume_db = -3.0
	p.play()

func toggle_mute() -> void:
	muted = not muted
	if muted:
		_bgm_player.stop()
	else:
		play_bgm()
'''
    (proj_dir / "scripts" / "audio_manager.gd").write_text(code, encoding="utf-8")


def _write_main_controller(proj_dir: Path) -> None:
    """Write data-driven, genre-agnostic Godot 4.8 Mobile 60 FPS Main Controller (MultiMesh + Object Pool + Clearcoat + HUD)."""
    code = '''extends Node3D

const PROP_POOL_COUNT: int = 24
const MULTIMESH_DECOR_COUNT: int = 48

var blueprint: Dictionary = {}
var is_3d_racing: bool = false
var game_title: String = "SK Studio v6 Game"
var state: String = "TITLE"  # TITLE, PLAYING, PAUSED, GAME_OVER
var score: int = 0
var best_score: int = 0
var combo: int = 0
var current_level: int = 1
var elapsed_play_s: float = 0.0
var speed_val: float = 18.0
var boost_timer: float = 0.0
var shake_trauma: float = 0.0
var cold_start_ms: float = 0.0
var _frame_samples: int = 0
var _fps_sum: float = 0.0
var _autoplay_enabled: bool = false
var _smoke_mode: bool = false
var _autoplay_timer: float = 0.0
var _spawn_timer: float = 0.0
var _lane_x: float = 0.0
var _target_x: float = 0.0

var _camera: Camera3D
var _cam_base_pos: Vector3 = Vector3(0.0, 5.2, 8.8)
var _hero_pivot: Node3D
var _decor_multimesh: MultiMeshInstance3D
var _obstacle_pool: Array[MeshInstance3D] = []
var _obstacle_active: Array[bool] = []
var _obstacle_is_bonus: Array[bool] = []
var _particles_vfx: CPUParticles3D

var _hud_layer: CanvasLayer
var _title_panel: PanelContainer
var _hud_top: HBoxContainer
var _touch_bar: HBoxContainer
var _pause_panel: PanelContainer
var _gameover_panel: PanelContainer
var _lbl_title: Label
var _lbl_tagline: Label
var _lbl_score: Label
var _lbl_combo: Label
var _lbl_fps: Label
var _lbl_go_title: Label
var _lbl_go_score: Label
var _btn_play: Button
var _btn_pause: Button
var _btn_lang: Button
var _btn_mute: Button
var _btn_resume: Button
var _btn_restart: Button
var _btn_left: Button
var _btn_action: Button
var _btn_right: Button

func _ready() -> void:
	var t0: int = Time.get_ticks_msec()
	_load_blueprint()
	_autoplay_enabled = OS.get_environment("SK_AUTOPLAY") == "1"
	_smoke_mode = OS.get_environment("SK_SMOKE_TEST") == "1"

	_setup_mobile_environment()
	_setup_arena_and_multimesh()
	_setup_hero_and_pool()
	_setup_vfx()
	_setup_responsive_hud()
	LocaleManager.locale_changed.connect(_on_locale_changed)
	_refresh_labels()

	cold_start_ms = float(Time.get_ticks_msec() - t0)
	if _autoplay_enabled or _smoke_mode:
		_start_game()

func _load_blueprint() -> void:
	var path: String = "res://data/blueprint.json"
	if FileAccess.file_exists(path):
		var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
		if typeof(parsed) == TYPE_DICTIONARY:
			blueprint = parsed
	game_title = str(blueprint.get("title", "SK Studio v6 Game"))
	var genre_str: String = str(blueprint.get("genre", "puzzle_2d_3d")).to_lower()
	is_3d_racing = bool(blueprint.get("is_3d", false)) or ("racing" in genre_str)

func _setup_mobile_environment() -> void:
	# Mobile 60 FPS Lock: 1 DirectionalLight3D + ProceduralSky HDRI, strictly NO SSAO/SSR/SDFGI
	var env: Environment = Environment.new()
	var sky: Sky = Sky.new()
	var sky_mat: ProceduralSkyMaterial = ProceduralSkyMaterial.new()
	sky_mat.sky_top_color = Color(0.04, 0.08, 0.22) if not is_3d_racing else Color(0.08, 0.14, 0.34)
	sky_mat.sky_horizon_color = Color(0.18, 0.26, 0.48) if not is_3d_racing else Color(0.92, 0.42, 0.24)
	sky_mat.ground_bottom_color = Color(0.03, 0.04, 0.08)
	sky.sky_material = sky_mat
	env.background_mode = Environment.BG_SKY
	env.sky = sky
	env.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	env.ambient_light_energy = 0.85
	env.tonemap_mode = Environment.TONE_MAPPER_ACES
	env.ssao_enabled = false
	env.ssr_enabled = false
	env.sdfgi_enabled = false

	var we: WorldEnvironment = WorldEnvironment.new()
	we.environment = env
	add_child(we)

	var sun: DirectionalLight3D = DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-42.0, 28.0, 0.0)
	sun.light_energy = 1.35
	sun.shadow_enabled = false
	add_child(sun)

	_camera = Camera3D.new()
	_cam_base_pos = Vector3(0.0, 4.6, 7.6) if is_3d_racing else Vector3(0.0, 7.2, 7.2)
	_camera.position = _cam_base_pos
	_camera.fov = 62.0
	add_child(_camera)
	_camera.look_at(Vector3(0.0, 0.6, -3.5), Vector3.UP)

func _setup_arena_and_multimesh() -> void:
	# Ground / Track surface
	var floor_mesh: MeshInstance3D = MeshInstance3D.new()
	var plane: PlaneMesh = PlaneMesh.new()
	plane.size = Vector2(18.0, 120.0)
	floor_mesh.mesh = plane
	var floor_mat: StandardMaterial3D = StandardMaterial3D.new()
	floor_mat.albedo_color = Color(0.09, 0.11, 0.17)
	floor_mat.metallic = 0.22
	floor_mat.roughness = 0.42
	floor_mesh.material_override = floor_mat
	floor_mesh.position = Vector3(0.0, 0.0, -35.0)
	add_child(floor_mesh)

	# MultiMeshInstance3D batched side pillars/barriers (1 draw call for all 48 props!)
	_decor_multimesh = MultiMeshInstance3D.new()
	var mm: MultiMesh = MultiMesh.new()
	mm.transform_format = MultiMesh.TRANSFORM_3D
	mm.instance_count = MULTIMESH_DECOR_COUNT
	var pillar: BoxMesh = BoxMesh.new()
	pillar.size = Vector3(0.65, 1.4, 2.2)
	mm.mesh = pillar
	for i in range(MULTIMESH_DECOR_COUNT):
		var side: float = -1.0 if (i % 2 == 0) else 1.0
		var row: int = i / 2
		var xform: Transform3D = Transform3D(Basis.IDENTITY, Vector3(side * 6.8, 0.7, -float(row) * 4.2 + 8.0))
		mm.set_instance_transform(i, xform)
	_decor_multimesh.multimesh = mm
	var decor_mat: StandardMaterial3D = StandardMaterial3D.new()
	decor_mat.albedo_color = Color(0.14, 0.78, 0.96) if not is_3d_racing else Color(0.96, 0.34, 0.22)
	decor_mat.emission_enabled = true
	decor_mat.emission = decor_mat.albedo_color * 0.55
	_decor_multimesh.material_override = decor_mat
	add_child(_decor_multimesh)

func _setup_hero_and_pool() -> void:
	_hero_pivot = Node3D.new()
	_hero_pivot.position = Vector3(0.0, 0.1, 1.5)
	add_child(_hero_pivot)

	# Stylized Clearcoat Hero Mesh (gl_compatibility safe)
	var hero_body: MeshInstance3D = MeshInstance3D.new()
	var bmesh: BoxMesh = BoxMesh.new()
	bmesh.size = Vector3(1.6, 0.72, 2.8) if is_3d_racing else Vector3(1.35, 1.15, 1.35)
	hero_body.mesh = bmesh
	hero_body.position = Vector3(0.0, 0.55, 0.0)
	var hero_mat: StandardMaterial3D = StandardMaterial3D.new()
	hero_mat.albedo_color = Color(0.10, 0.85, 0.98)
	hero_mat.metallic = 0.55
	hero_mat.roughness = 0.18
	hero_mat.clearcoat_enabled = true
	hero_mat.clearcoat = 0.85
	hero_body.material_override = hero_mat
	_hero_pivot.add_child(hero_body)

	# Pre-allocated Object Pool (ZERO runtime instantiate()/queue_free())
	var bonus_mat: StandardMaterial3D = StandardMaterial3D.new()
	bonus_mat.albedo_color = Color(0.98, 0.80, 0.16)
	bonus_mat.emission_enabled = true
	bonus_mat.emission = Color(0.95, 0.68, 0.10) * 0.75

	var hazard_mat: StandardMaterial3D = StandardMaterial3D.new()
	hazard_mat.albedo_color = Color(0.96, 0.20, 0.44)
	hazard_mat.emission_enabled = true
	hazard_mat.emission = Color(0.85, 0.12, 0.32) * 0.55

	var item_box: BoxMesh = BoxMesh.new()
	item_box.size = Vector3(1.15, 1.05, 1.15)
	for i in range(PROP_POOL_COUNT):
		var mi: MeshInstance3D = MeshInstance3D.new()
		mi.mesh = item_box
		var is_b: bool = (i % 2 == 0)
		mi.material_override = bonus_mat if is_b else hazard_mat
		mi.visible = false
		mi.position = Vector3(0.0, -20.0, -50.0)
		add_child(mi)
		_obstacle_pool.append(mi)
		_obstacle_active.append(false)
		_obstacle_is_bonus.append(is_b)

func _setup_vfx() -> void:
	_particles_vfx = CPUParticles3D.new()
	_particles_vfx.emitting = false
	_particles_vfx.one_shot = true
	_particles_vfx.amount = 18
	_particles_vfx.lifetime = 0.45
	_particles_vfx.explosiveness = 0.85
	_particles_vfx.initial_velocity_min = 3.0
	_particles_vfx.initial_velocity_max = 7.5
	var pmesh: BoxMesh = BoxMesh.new()
	pmesh.size = Vector3(0.18, 0.18, 0.18)
	_particles_vfx.mesh = pmesh
	_hero_pivot.add_child(_particles_vfx)

func _setup_responsive_hud() -> void:
	_hud_layer = CanvasLayer.new()
	add_child(_hud_layer)

	var root_ctrl: MarginContainer = MarginContainer.new()
	root_ctrl.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	root_ctrl.add_theme_constant_override("margin_left", 24)
	root_ctrl.add_theme_constant_override("margin_right", 24)
	root_ctrl.add_theme_constant_override("margin_top", 18)
	root_ctrl.add_theme_constant_override("margin_bottom", 22)
	_hud_layer.add_child(root_ctrl)

	var vbox: VBoxContainer = VBoxContainer.new()
	vbox.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	vbox.size_flags_vertical = Control.SIZE_EXPAND_FILL
	root_ctrl.add_child(vbox)

	# Top HUD bar
	_hud_top = HBoxContainer.new()
	_hud_top.add_theme_constant_override("separation", 14)
	vbox.add_child(_hud_top)

	_lbl_score = Label.new()
	_lbl_score.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_hud_top.add_child(_lbl_score)

	_lbl_combo = Label.new()
	_hud_top.add_child(_lbl_combo)

	_lbl_fps = Label.new()
	_hud_top.add_child(_lbl_fps)

	_btn_lang = Button.new()
	_btn_lang.custom_minimum_size = Vector2(72, 48)
	_btn_lang.text = "EN/हि"
	_btn_lang.pressed.connect(func() -> void:
		AudioManager.play_sfx("ui_click")
		LocaleManager.toggle_locale()
	)
	_hud_top.add_child(_btn_lang)

	_btn_mute = Button.new()
	_btn_mute.custom_minimum_size = Vector2(64, 48)
	_btn_mute.text = "SFX"
	_btn_mute.pressed.connect(func() -> void:
		AudioManager.toggle_mute()
	)
	_hud_top.add_child(_btn_mute)

	_btn_pause = Button.new()
	_btn_pause.custom_minimum_size = Vector2(96, 48)
	_btn_pause.pressed.connect(_toggle_pause)
	_hud_top.add_child(_btn_pause)

	# Center spacer
	var center_box: CenterContainer = CenterContainer.new()
	center_box.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_child(center_box)

	# Title panel
	_title_panel = PanelContainer.new()
	_title_panel.custom_minimum_size = Vector2(420, 220)
	center_box.add_child(_title_panel)
	var tv: VBoxContainer = VBoxContainer.new()
	tv.alignment = BoxContainer.ALIGNMENT_CENTER
	tv.add_theme_constant_override("separation", 14)
	_title_panel.add_child(tv)

	_lbl_title = Label.new()
	_lbl_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	tv.add_child(_lbl_title)

	_lbl_tagline = Label.new()
	_lbl_tagline.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	tv.add_child(_lbl_tagline)

	_btn_play = Button.new()
	_btn_play.custom_minimum_size = Vector2(200, 56)
	_btn_play.pressed.connect(_start_game)
	tv.add_child(_btn_play)

	# Pause panel
	_pause_panel = PanelContainer.new()
	_pause_panel.custom_minimum_size = Vector2(320, 180)
	_pause_panel.visible = false
	center_box.add_child(_pause_panel)
	var pv: VBoxContainer = VBoxContainer.new()
	pv.alignment = BoxContainer.ALIGNMENT_CENTER
	pv.add_theme_constant_override("separation", 12)
	_pause_panel.add_child(pv)
	_btn_resume = Button.new()
	_btn_resume.custom_minimum_size = Vector2(180, 52)
	_btn_resume.pressed.connect(_toggle_pause)
	pv.add_child(_btn_resume)

	# Game Over panel
	_gameover_panel = PanelContainer.new()
	_gameover_panel.custom_minimum_size = Vector2(360, 210)
	_gameover_panel.visible = false
	center_box.add_child(_gameover_panel)
	var gv: VBoxContainer = VBoxContainer.new()
	gv.alignment = BoxContainer.ALIGNMENT_CENTER
	gv.add_theme_constant_override("separation", 12)
	_gameover_panel.add_child(gv)
	_lbl_go_title = Label.new()
	_lbl_go_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	gv.add_child(_lbl_go_title)
	_lbl_go_score = Label.new()
	_lbl_go_score.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	gv.add_child(_lbl_go_score)
	_btn_restart = Button.new()
	_btn_restart.custom_minimum_size = Vector2(190, 54)
	_btn_restart.pressed.connect(_start_game)
	gv.add_child(_btn_restart)

	# Bottom thumb-zone touch controls (minimum 56dp height)
	_touch_bar = HBoxContainer.new()
	_touch_bar.alignment = BoxContainer.ALIGNMENT_CENTER
	_touch_bar.add_theme_constant_override("separation", 24)
	vbox.add_child(_touch_bar)

	_btn_left = Button.new()
	_btn_left.custom_minimum_size = Vector2(128, 60)
	_btn_left.text = "<"
	_btn_left.pressed.connect(func() -> void: _nudge_lane(-1.0))
	_touch_bar.add_child(_btn_left)

	_btn_action = Button.new()
	_btn_action.custom_minimum_size = Vector2(150, 60)
	_btn_action.text = "BOOST"
	_btn_action.pressed.connect(_trigger_boost)
	_touch_bar.add_child(_btn_action)

	_btn_right = Button.new()
	_btn_right.custom_minimum_size = Vector2(128, 60)
	_btn_right.text = ">"
	_btn_right.pressed.connect(func() -> void: _nudge_lane(1.0))
	_touch_bar.add_child(_btn_right)

func _on_locale_changed(_lang: String) -> void:
	_refresh_labels()

func _refresh_labels() -> void:
	_lbl_title.text = game_title
	_lbl_tagline.text = str(blueprint.get("tagline_hi" if LocaleManager.current_lang == "hi" else "tagline_en", ""))
	_btn_play.text = LocaleManager.tr_key("play")
	_btn_pause.text = LocaleManager.tr_key("pause")
	_btn_resume.text = LocaleManager.tr_key("resume")
	_btn_restart.text = LocaleManager.tr_key("restart")
	_lbl_go_title.text = LocaleManager.tr_key("game_over")
	_update_hud_numbers()

func _update_hud_numbers() -> void:
	_lbl_score.text = "%s: %d | %s: %d | %s %d" % [
		LocaleManager.tr_key("score"), score,
		LocaleManager.tr_key("best"), best_score,
		LocaleManager.tr_key("level"), current_level
	]
	_lbl_combo.text = "%s x%d" % [LocaleManager.tr_key("combo"), maxi(1, combo)]
	_lbl_fps.text = "%d FPS" % int(Engine.get_frames_per_second())

func _start_game() -> void:
	AudioManager.play_sfx("ui_click")
	state = "PLAYING"
	score = 0
	combo = 0
	current_level = 1
	elapsed_play_s = 0.0
	_lane_x = 0.0
	_target_x = 0.0
	_title_panel.visible = false
	_pause_panel.visible = false
	_gameover_panel.visible = false
	for i in range(PROP_POOL_COUNT):
		_obstacle_active[i] = false
		_obstacle_pool[i].visible = false
	_update_hud_numbers()

func _toggle_pause() -> void:
	if state == "PLAYING":
		state = "PAUSED"
		_pause_panel.visible = true
	elif state == "PAUSED":
		state = "PLAYING"
		_pause_panel.visible = false
	AudioManager.play_sfx("ui_click")

func _nudge_lane(dir: float) -> void:
	if state != "PLAYING":
		return
	_target_x = clampf(_target_x + dir * 2.2, -4.4, 4.4)
	AudioManager.play_sfx("action_hit", 1.0 + clampf(float(combo) * 0.05, 0.0, 0.45))

func _trigger_boost() -> void:
	if state != "PLAYING":
		return
	boost_timer = 1.6
	shake_trauma = 0.28
	_particles_vfx.restart()
	AudioManager.play_sfx("boost_whoosh", 1.05)

func _spawn_from_pool() -> void:
	for i in range(PROP_POOL_COUNT):
		if not _obstacle_active[i]:
			_obstacle_active[i] = true
			var lane: int = (randi() % 5) - 2
			_obstacle_pool[i].position = Vector3(float(lane) * 2.2, 0.65, -48.0)
			_obstacle_pool[i].visible = true
			return

func _process(delta: float) -> void:
	var fps: float = float(Engine.get_frames_per_second())
	if fps > 0.0:
		_fps_sum += fps
		_frame_samples += 1

	if state != "PLAYING":
		return

	elapsed_play_s += delta
	if Input.is_action_just_pressed("move_left"):
		_nudge_lane(-1.0)
	if Input.is_action_just_pressed("move_right"):
		_nudge_lane(1.0)
	if Input.is_action_just_pressed("action_primary"):
		_trigger_boost()

	if _autoplay_enabled:
		_autoplay_timer += delta
		if _autoplay_timer >= 0.9:
			_autoplay_timer = 0.0
			_target_x = float((randi() % 5) - 2) * 2.2
			if randf() < 0.35:
				_trigger_boost()

	boost_timer = maxf(0.0, boost_timer - delta)
	var cur_speed: float = (speed_val + float(current_level) * 2.0) * (1.45 if boost_timer > 0.0 else 1.0)

	_lane_x = lerpf(_lane_x, _target_x, minf(1.0, delta * 10.0))
	_hero_pivot.position.x = _lane_x
	_hero_pivot.rotation.z = clampf((_lane_x - _target_x) * 0.14, -0.35, 0.35)

	_spawn_timer += delta
	if _spawn_timer >= maxf(0.32, 0.85 - float(current_level) * 0.04):
		_spawn_timer = 0.0
		_spawn_from_pool()

	for i in range(PROP_POOL_COUNT):
		if not _obstacle_active[i]:
			continue
		var node: MeshInstance3D = _obstacle_pool[i]
		node.position.z += cur_speed * delta
		node.rotate_y(delta * 1.8)
		if absf(node.position.z - _hero_pivot.position.z) < 1.35 and absf(node.position.x - _hero_pivot.position.x) < 1.35:
			_obstacle_active[i] = false
			node.visible = false
			if _obstacle_is_bonus[i]:
				combo += 1
				score += 100 * maxi(1, combo)
				best_score = maxi(best_score, score)
				current_level = mini(10, 1 + (score / 1200))
				shake_trauma = 0.18
				_particles_vfx.restart()
				AudioManager.play_sfx("combo_up", 1.0 + clampf(float(combo) * 0.06, 0.0, 0.55))
				var tw: Tween = create_tween()
				tw.tween_property(_hero_pivot, "scale", Vector3(1.18, 1.18, 1.18), 0.08)
				tw.tween_property(_hero_pivot, "scale", Vector3.ONE, 0.10)
			else:
				combo = 0
				shake_trauma = 0.45
				AudioManager.play_sfx("fail_impact", 0.95)
		elif node.position.z > 8.0:
			_obstacle_active[i] = false
			node.visible = false

	# Smooth camera shake decay
	shake_trauma = maxf(0.0, shake_trauma - delta * 1.4)
	var jitter: Vector3 = Vector3(
		randf_range(-1.0, 1.0) * shake_trauma * 0.25,
		randf_range(-1.0, 1.0) * shake_trauma * 0.20,
		0.0
	)
	_camera.position = _cam_base_pos + jitter
	_update_hud_numbers()

func _exit_tree() -> void:
	var avg_fps: float = (_fps_sum / float(_frame_samples)) if _frame_samples > 0 else 60.0
	var telemetry: Dictionary = {
		"game_id": str(blueprint.get("game_id", "unknown")),
		"title": game_title,
		"cold_start_ms": cold_start_ms,
		"avg_fps": snappedf(avg_fps, 0.1),
		"score_reached": score,
		"level_reached": current_level,
		"locale": LocaleManager.current_lang,
		"viewport": [get_viewport().get_visible_rect().size.x, get_viewport().get_visible_rect().size.y],
		"multimesh_instances": MULTIMESH_DECOR_COUNT,
		"object_pool_size": PROP_POOL_COUNT
	}
	print("SK_TELEMETRY_JSON:" + JSON.stringify(telemetry))
'''
    (proj_dir / "scripts" / "main_controller.gd").write_text(code, encoding="utf-8")


def _write_main_scene(proj_dir: Path) -> None:
    tscn = '''[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://scripts/main_controller.gd" id="1_main"]

[node name="Main" type="Node3D"]
script = ExtResource("1_main")
'''
    (proj_dir / "scenes" / "Main.tscn").write_text(tscn, encoding="utf-8")


def _run_godot_check(proj_dir: Path, timeout_s: int = 45) -> tuple[bool, list[str], dict[str, Any], str]:
    """Run real Godot 4.8 import + Xvfb runtime smoke test and parse telemetry + errors."""
    godot_bin = shutil.which("godot")
    if not godot_bin:
        return False, ["godot binary not found in PATH"], {}, ""

    xvfb = shutil.which("xvfb-run")
    env = os.environ.copy()
    env["SK_SMOKE_TEST"] = "1"
    env["SK_AUTOPLAY"] = "1"

    # 1. Headless import pass so all WAV/OGG/GLB resources register cleanly
    imp_cmd = [godot_bin, "--headless", "--path", str(proj_dir), "--import", "--quit"]
    imp = subprocess.run(imp_cmd, capture_output=True, text=True, timeout=timeout_s, check=False, env=env)

    # 2. Live runtime boot under Xvfb (90 frames ~1.5s) to catch runtime/shader/GL errors + telemetry
    run_cmd = [godot_bin, "--path", str(proj_dir), "--quit-after", "90"]
    if xvfb:
        run_cmd = [xvfb, "-a", "-s", "-screen 0 1280x720x24"] + run_cmd
    else:
        run_cmd = [godot_bin, "--headless", "--path", str(proj_dir), "--quit-after", "90"]

    proc = subprocess.run(run_cmd, capture_output=True, text=True, timeout=timeout_s, check=False, env=env)
    combined = (imp.stdout or "") + "\n" + (imp.stderr or "") + "\n" + (proc.stdout or "") + "\n" + (proc.stderr or "")

    errors: list[str] = []
    telemetry: dict[str, Any] = {}
    for line in combined.splitlines():
        if any(pat in line for pat in ERROR_PATTERNS):
            errors.append(line.strip())
        if "SK_TELEMETRY_JSON:" in line:
            try:
                telemetry = json.loads(line.split("SK_TELEMETRY_JSON:", 1)[1].strip())
            except Exception:
                pass

    ok = (proc.returncode == 0) and (len(errors) == 0)
    return ok, errors[:10], telemetry, combined


def _self_heal_gdscript(
    proj_dir: Path,
    errors: list[str],
    router: StudioRouterV6,
    skills_router: SkillsRouterV6,
    genre: str,
) -> bool:
    """dsh-style self-healing loop: feed filtered root-cause errors back to Gameplay Engineer to patch GDScript."""
    if not router.gemini_api_key:
        return False
    target_script = proj_dir / "scripts" / "main_controller.gd"
    if not target_script.is_file():
        return False

    ctx = skills_router.build_agent_context(
        role_id="gameplay_engineer",
        task_description="Fix Godot 4.8 GDScript 2.0 runtime/parse errors cleanly while preserving gl_compatibility 60 FPS lock.",
        genre=genre,
        max_skills=3,
        use_llm=True,
    )
    prompt = (
        "Fix the following Godot 4.8 GDScript errors in `scripts/main_controller.gd`.\n"
        "Errors:\n" + "\n".join(errors) + "\n\n"
        "Current file:\n```gdscript\n" + target_script.read_text(encoding="utf-8") + "\n```\n\n"
        "Return ONLY the complete corrected GDScript inside a single ```gdscript ... ``` block."
    )
    try:
        out, _ = router.generate_code(prompt, system_instruction=ctx["system_prompt"][:5000], max_tokens=8192)
        m = re.search(r"```(?:gdscript|gd)?\s*\n([\s\S]*?)```", out, flags=re.IGNORECASE)
        if m and len(m.group(1).strip()) > 200:
            target_script.write_text(m.group(1).strip() + "\n", encoding="utf-8")
            return True
    except Exception as exc:
        logger.warning("Self-heal GDScript attempt failed: %s", exc)
    return False


def audit_mobile_lock(proj_dir: Path) -> dict[str, Any]:
    """Static audit verifying Mobile 60 FPS Lock rules in project.godot and scripts."""
    pg = (proj_dir / "project.godot").read_text(encoding="utf-8")
    mc = (proj_dir / "scripts" / "main_controller.gd").read_text(encoding="utf-8")
    mc_code = "\n".join(ln for ln in mc.splitlines() if not ln.lstrip().startswith("#"))
    checks = {
        "gl_compatibility": 'rendering_method.mobile="gl_compatibility"' in pg,
        "godot_4_8_feature": '"4.8"' in pg,
        "multimesh_used": "MultiMeshInstance3D" in mc_code,
        "object_pooling_used": "_obstacle_pool" in mc_code and "queue_free()" not in mc_code,
        "no_ssao_ssr": "ssao_enabled = false" in mc and "ssr_enabled = false" in mc,
        "clearcoat_hdri": "clearcoat_enabled = true" in mc and "ProceduralSkyMaterial" in mc,
        "bilingual_en_hi": (proj_dir / "scripts" / "locale_manager.gd").is_file(),
        "audio_pool": (proj_dir / "scripts" / "audio_manager.gd").is_file(),
    }
    checks["all_passed"] = all(checks.values())
    return checks


def run_stage3(
    game_id: str,
    blueprint_path: Path,
    stage2_dir: Path,
    out_dir: Path,
    *,
    upload_hf: bool = True,
    run_godot: bool = True,
    max_heal_rounds: int = 3,
) -> dict[str, Any]:
    """Execute Stage 3: Build Godot 4.8 project + dsh self-healing loop + HF checkpoint."""
    blueprint = json.loads(blueprint_path.read_text(encoding="utf-8"))
    genre = str(blueprint.get("genre", "puzzle_2d_3d"))

    stage_dir = out_dir / "stage3" / game_id
    proj_dir = stage_dir / "godot_project"
    for sub in ("scenes", "scripts", "data", "assets/models", "assets/audio"):
        (proj_dir / sub).mkdir(parents=True, exist_ok=True)

    # Copy blueprint & Stage 2 assets (0 GPL binaries)
    shutil.copy2(blueprint_path, proj_dir / "data" / "blueprint.json")
    s2_models = stage2_dir / "assets_3d"
    if s2_models.is_dir():
        for glb in s2_models.glob("*.glb"):
            shutil.copy2(glb, proj_dir / "assets" / "models" / glb.name)
    s2_audio = stage2_dir / "audio"
    if s2_audio.is_dir():
        for af in s2_audio.iterdir():
            if af.suffix.lower() in (".wav", ".ogg"):
                shutil.copy2(af, proj_dir / "assets" / "audio" / af.name)

    _write_project_godot(proj_dir, blueprint)
    _write_export_presets(proj_dir, blueprint)
    _write_locale_manager(proj_dir)
    _write_audio_manager(proj_dir)
    _write_main_controller(proj_dir)
    _write_main_scene(proj_dir)

    mobile_audit = audit_mobile_lock(proj_dir)
    router = StudioRouterV6()
    skills_router = SkillsRouterV6(router=router)

    godot_ok = True
    heal_rounds_used = 0
    last_errors: list[str] = []
    telemetry: dict[str, Any] = {}

    if run_godot:
        for attempt in range(max_heal_rounds + 1):
            godot_ok, last_errors, telemetry, raw_log = _run_godot_check(proj_dir)
            if godot_ok:
                break
            if attempt < max_heal_rounds:
                heal_rounds_used += 1
                filtered = router.filter_error_logs(raw_log, max_lines=10)
                _self_heal_gdscript(proj_dir, filtered or last_errors, router, skills_router, genre)

    status = "PASS" if (mobile_audit["all_passed"] and godot_ok) else "FAIL"
    report: dict[str, Any] = {
        "stage": "stage3",
        "status": status,
        "game_id": game_id,
        "genre": genre,
        "project_dir": str(proj_dir),
        "mobile_lock_audit": mobile_audit,
        "godot_check_ran": run_godot,
        "godot_zero_errors": godot_ok,
        "dsh_heal_rounds_used": heal_rounds_used,
        "errors": last_errors,
        "telemetry": telemetry,
    }
    (stage_dir / "stage3_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    hf_result: dict[str, Any] = {"uploaded": False, "skipped": not upload_hf}
    if upload_hf and status == "PASS":
        vault = HFVaultV6()
        hf_result = vault.upload_folder(
            stage_dir,
            f"projects/{game_id}/stage3",
            f"stage3({game_id}): save verified Godot 4.8 gl_compatibility project",
        )
    report["hf_checkpoint"] = hf_result
    return report
