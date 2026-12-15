"""SK Game Studio v6.0 — Stage 3 Godot 4.8 Project Config & 5 Autoload Managers (`studio/stage3_godot_autoloads.py`).

Writes:
- `project.godot` (Godot 4.8 `gl_compatibility`, Mobile 60 FPS lock, InputMap, 5 Autoloads)
- `export_presets.cfg` (Android ARM64/ARMv7 preset)
- `scripts/autoload/save_manager.gd`
- `scripts/autoload/locale_manager.gd`
- `scripts/autoload/audio_manager.gd`
- `scripts/autoload/economy_manager.gd`
- `scripts/autoload/graphics_manager.gd`
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "nitro_surge"


def write_project_godot(proj_dir: Path, blueprint: dict[str, Any]) -> None:
    title = str(blueprint.get("title") or "Nitro Surge: Track Rivals").replace('"', "'")
    content = f'''config_version=5

[application]
config/name="{title}"
run/main_scene="res://scenes/Main.tscn"
config/features=PackedStringArray("4.8", "GL Compatibility")

[autoload]
SaveManager="*res://scripts/autoload/save_manager.gd"
LocaleManager="*res://scripts/autoload/locale_manager.gd"
AudioManager="*res://scripts/autoload/audio_manager.gd"
EconomyManager="*res://scripts/autoload/economy_manager.gd"
GraphicsManager="*res://scripts/autoload/graphics_manager.gd"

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
unstuck_car={{
"deadzone": 0.2,
"events": [Object(InputEventKey,"resource_local_to_scene":false,"resource_name":"","device":-1,"window_id":0,"alt_pressed":false,"shift_pressed":false,"ctrl_pressed":false,"meta_pressed":false,"pressed":false,"keycode":82,"physical_keycode":0,"key_label":0,"unicode":114,"location":0,"echo":false,"script":null)]
}}

[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
textures/vram_compression/import_etc2_astc=true
environment/defaults/default_clear_color=Color(0.04, 0.06, 0.11, 1)
'''
    (proj_dir / "project.godot").write_text(content, encoding="utf-8")


def write_export_presets(proj_dir: Path, blueprint: dict[str, Any]) -> None:
    slug = _slugify(str(blueprint.get("game_id", "race_master_original")))
    title = str(blueprint.get("title") or "Nitro Surge: Track Rivals").replace('"', "'")
    cfg = f'''[preset.0]
name="Android"
platform="Android"
runnable=true
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter="*.json,*.wav,*.ogg,*.glb,*.png,*.jpg,*.hdr,*.md"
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


def write_save_manager(proj_dir: Path) -> None:
    code = '''extends Node

signal save_updated

const SAVE_PATH: String = "user://save_v6.json"
const MAX_LEVELS: int = 1000
const UPGRADE_CATS: Array[String] = ["engine", "wheels", "nitro", "aero_spoiler", "chassis_armor"]

var data: Dictionary = {}

func _ready() -> void:
	_init_defaults()
	load_save()

func _init_defaults() -> void:
	data = {
		"version": 6,
		"coins": 4500,
		"diamonds": 6,
		"selected_car": "car_street_01",
		"unlocked_cars": ["car_street_01"],
		"car_upgrades": {
			"car_street_01": {
				"engine": 1,
				"wheels": 1,
				"nitro": 1,
				"aero_spoiler": 1,
				"chassis_armor": 1
			}
		},
		"car_paints": {
			"car_street_01": "gloss_apex_red"
		},
		"unlocked_paints": ["matte_stealth_graphite", "gloss_apex_red"],
		"unlocked_modes": ["career"],
		"selected_mode": "career",
		"current_level": 1,
		"highest_level": 1,
		"level_stars": {},
		"biome_3star_claimed": {},
		"turbo_chest_wins": 0,
		"total_wins": 0,
		"upgrade_discount_active": false,
		"free_test_drive_car": "",
		"graphics_preset": "Balanced",
		"locale": "en",
		"bgm_volume": 0.78,
		"sfx_volume": 0.92,
		"voice_volume": 0.95,
		"muted": false
	}

func load_save() -> void:
	if not FileAccess.file_exists(SAVE_PATH):
		return
	var raw: String = FileAccess.get_file_as_string(SAVE_PATH)
	var parsed: Variant = JSON.parse_string(raw)
	if typeof(parsed) == TYPE_DICTIONARY:
		for k in parsed.keys():
			data[k] = parsed[k]
	ensure_car_record(get_selected_car())

func save_now() -> void:
	var f: FileAccess = FileAccess.open(SAVE_PATH, FileAccess.WRITE)
	if f != null:
		f.store_string(JSON.stringify(data, "\t"))
		f.close()
	save_updated.emit()

func ensure_car_record(car_id: String) -> void:
	var upgrades: Dictionary = data.get("car_upgrades", {})
	if not upgrades.has(car_id) or typeof(upgrades[car_id]) != TYPE_DICTIONARY:
		upgrades[car_id] = {
			"engine": 1,
			"wheels": 1,
			"nitro": 1,
			"aero_spoiler": 1,
			"chassis_armor": 1
		}
		data["car_upgrades"] = upgrades
	var paints: Dictionary = data.get("car_paints", {})
	if not paints.has(car_id):
		paints[car_id] = "gloss_apex_red"
		data["car_paints"] = paints

func get_coins() -> int:
	return int(data.get("coins", 0))

func get_diamonds() -> int:
	return int(data.get("diamonds", 0))

func add_currency(add_coins: int, add_diamonds: int = 0) -> void:
	data["coins"] = maxi(0, get_coins() + add_coins)
	data["diamonds"] = maxi(0, get_diamonds() + add_diamonds)
	save_now()

func spend_currency(cost_coins: int, cost_diamonds: int = 0) -> bool:
	if get_coins() < cost_coins or get_diamonds() < cost_diamonds:
		return false
	data["coins"] = get_coins() - cost_coins
	data["diamonds"] = get_diamonds() - cost_diamonds
	save_now()
	return true

func get_selected_car() -> String:
	return str(data.get("selected_car", "car_street_01"))

func set_selected_car(car_id: String) -> void:
	ensure_car_record(car_id)
	data["selected_car"] = car_id
	save_now()

func is_car_unlocked(car_id: String) -> bool:
	var arr: Array = data.get("unlocked_cars", [])
	return arr.has(car_id) or str(data.get("free_test_drive_car", "")) == car_id

func unlock_car(car_id: String) -> void:
	var arr: Array = data.get("unlocked_cars", [])
	if not arr.has(car_id):
		arr.append(car_id)
		data["unlocked_cars"] = arr
	ensure_car_record(car_id)
	save_now()

func get_upgrade_level(car_id: String, category: String) -> int:
	ensure_car_record(car_id)
	var upg: Dictionary = data["car_upgrades"][car_id]
	return clampi(int(upg.get(category, 1)), 1, 6)

func set_upgrade_level(car_id: String, category: String, level: int) -> void:
	ensure_car_record(car_id)
	data["car_upgrades"][car_id][category] = clampi(level, 1, 6)
	save_now()

func get_car_paint(car_id: String) -> String:
	ensure_car_record(car_id)
	return str(data["car_paints"].get(car_id, "gloss_apex_red"))

func set_car_paint(car_id: String, paint_id: String) -> void:
	ensure_car_record(car_id)
	data["car_paints"][car_id] = paint_id
	var up: Array = data.get("unlocked_paints", [])
	if not up.has(paint_id):
		up.append(paint_id)
		data["unlocked_paints"] = up
	save_now()

func is_paint_unlocked(paint_id: String) -> bool:
	var up: Array = data.get("unlocked_paints", [])
	return up.has(paint_id)

func is_mode_unlocked(mode_id: String) -> bool:
	var um: Array = data.get("unlocked_modes", ["career"])
	return um.has(mode_id)

func unlock_mode(mode_id: String) -> void:
	var um: Array = data.get("unlocked_modes", ["career"])
	if not um.has(mode_id):
		um.append(mode_id)
		data["unlocked_modes"] = um
	save_now()

func record_level_result(level: int, stars: int, biome: String, won: bool) -> Dictionary:
	var lstars: Dictionary = data.get("level_stars", {})
	var key: String = str(level)
	var prev_stars: int = int(lstars.get(key, 0))
	lstars[key] = maxi(prev_stars, clampi(stars, 0, 3))
	data["level_stars"] = lstars

	var chest_triggered: bool = false
	var biome_3star_bonus: int = 0
	if won:
		data["total_wins"] = int(data.get("total_wins", 0)) + 1
		var next_lvl: int = mini(MAX_LEVELS, level + 1)
		data["current_level"] = next_lvl
		data["highest_level"] = maxi(int(data.get("highest_level", 1)), next_lvl)
		var cw: int = int(data.get("turbo_chest_wins", 0)) + 1
		if cw >= 3:
			chest_triggered = true
			cw = 0
		data["turbo_chest_wins"] = cw

		if stars == 3:
			var claimed: Dictionary = data.get("biome_3star_claimed", {})
			if not claimed.has(biome):
				claimed[biome] = true
				data["biome_3star_claimed"] = claimed
				biome_3star_bonus = 5
	data["free_test_drive_car"] = ""
	save_now()
	return {
		"turbo_chest_triggered": chest_triggered,
		"biome_3star_diamonds": biome_3star_bonus
	}
'''
    (proj_dir / "scripts" / "autoload" / "save_manager.gd").write_text(code, encoding="utf-8")


def write_locale_manager(proj_dir: Path) -> None:
    code = '''extends Node

signal locale_changed(lang: String)

var current_lang: String = "en"
var tables: Dictionary = {
	"en": {
		"title": "NITRO SURGE: TRACK RIVALS",
		"play": "RACE NOW",
		"garage": "GARAGE",
		"settings": "SETTINGS",
		"pause": "PAUSE",
		"resume": "RESUME",
		"restart": "RESTART",
		"home": "HOME",
		"next_level": "NEXT RACE",
		"upgrade": "UPGRADE",
		"max_level": "MAX LV.6",
		"unlock": "UNLOCK",
		"equip": "EQUIP",
		"equipped": "EQUIPPED",
		"paint": "PAINT & GLOW",
		"graphics": "GRAPHICS PRESET",
		"language": "LANGUAGE",
		"credits": "CC-BY CREDITS",
		"close": "CLOSE",
		"unstuck": "FLIP",
		"nitro": "NITRO",
		"victory": "VICTORY!",
		"defeat": "FINISH",
		"boss_battle": "BOSS SHOWDOWN",
		"turbo_chest": "TURBO CHEST OPENED!",
		"free_test_drive": "FREE TEST DRIVE (AD)",
		"discount_ad": "-30% UPGRADE (AD)",
		"double_coins": "2X COINS (AD)",
		"career": "CAREER",
		"mode_drift_challenge": "DRIFT CHALLENGE",
		"mode_boss_rush": "BOSS RUSH",
		"mode_night_neon_cup": "NIGHT NEON CUP",
		"engine": "ENGINE",
		"wheels": "WHEELS",
		"aero_spoiler": "AERO SPOILER",
		"chassis_armor": "CHASSIS ARMOR"
	},
	"hi": {
		"title": "नाइट्रो सर्ज: ट्रैक राइवल्स",
		"play": "रेस शुरू करें",
		"garage": "गैराज",
		"settings": "सेटिंग्स",
		"pause": "रुकें",
		"resume": "जारी रखें",
		"restart": "फिर से खेलें",
		"home": "होम",
		"next_level": "अगली रेस",
		"upgrade": "अपग्रेड",
		"max_level": "मैक्स LV.6",
		"unlock": "अनलॉक",
		"equip": "चुनें",
		"equipped": "चयनित",
		"paint": "पेंट और ग्लो",
		"graphics": "ग्राफ़िक्स प्रीसेट",
		"language": "भाषा",
		"credits": "CC-BY क्रेडिट्स",
		"close": "बंद करें",
		"unstuck": "सीधा करें",
		"nitro": "नाइट्रो",
		"victory": "शानदार जीत!",
		"defeat": "रेस समाप्त",
		"boss_battle": "बॉस मुकाबला",
		"turbo_chest": "टर्बो चेस्ट खुला!",
		"free_test_drive": "फ़्री टेस्ट ड्राइव (AD)",
		"discount_ad": "-30% छूट (AD)",
		"double_coins": "2X कॉइन्स (AD)",
		"career": "करियर",
		"mode_drift_challenge": "ड्रिफ्ट चैलेंज",
		"mode_boss_rush": "बॉस रश",
		"mode_night_neon_cup": "नाइट नियॉन कप",
		"engine": "इंजन",
		"wheels": "व्हील्स",
		"aero_spoiler": "स्पॉइलर",
		"chassis_armor": "आर्मर"
	}
}

func _ready() -> void:
	var saved_lang: String = str(SaveManager.data.get("locale", "en"))
	if saved_lang == "hi" or saved_lang == "en":
		current_lang = saved_lang
	var env_lang: String = OS.get_environment("SK_LOCALE").strip_edges().to_lower()
	if env_lang == "hi" or env_lang == "en":
		current_lang = env_lang

func tr_key(key: String) -> String:
	var dict: Dictionary = tables.get(current_lang, tables["en"])
	return str(dict.get(key, tables["en"].get(key, key.to_upper())))

func set_locale(lang: String) -> void:
	if lang != "en" and lang != "hi":
		return
	current_lang = lang
	SaveManager.data["locale"] = lang
	SaveManager.save_now()
	locale_changed.emit(current_lang)

func toggle_locale() -> void:
	set_locale("hi" if current_lang == "en" else "en")
'''
    (proj_dir / "scripts" / "autoload" / "locale_manager.gd").write_text(code, encoding="utf-8")


def write_audio_manager(proj_dir: Path) -> None:
    code = '''extends Node

const SFX_POOL_SIZE: int = 12

var muted: bool = false
var bgm_volume: float = 0.78
var sfx_volume: float = 0.92
var voice_volume: float = 0.95

var _sfx_pool: Array[AudioStreamPlayer] = []
var _pool_cursor: int = 0
var _bgm_player: AudioStreamPlayer
var _voice_player: AudioStreamPlayer
var _engine_player: AudioStreamPlayer

var _bgm_streams: Dictionary = {}
var _sfx_streams: Dictionary = {}
var _voice_streams: Dictionary = {}
var _current_bgm_id: String = ""
var _current_engine_id: String = ""
var _sfx_last_play_ms: Dictionary = {}
const _SFX_COOLDOWNS_MS: Dictionary = {
	"coin_pickup": 150,
	"car_to_car_hit": 350,
	"tire_drift": 280,
	"overtake_whoosh": 220,
	"wall_crash": 300
}

func _ready() -> void:
	muted = bool(SaveManager.data.get("muted", false))
	bgm_volume = float(SaveManager.data.get("bgm_volume", 0.78))
	sfx_volume = float(SaveManager.data.get("sfx_volume", 0.92))
	voice_volume = float(SaveManager.data.get("voice_volume", 0.95))

	for i in range(SFX_POOL_SIZE):
		var p: AudioStreamPlayer = AudioStreamPlayer.new()
		p.bus = "Master"
		add_child(p)
		_sfx_pool.append(p)

	_bgm_player = AudioStreamPlayer.new()
	_bgm_player.bus = "Master"
	add_child(_bgm_player)

	_voice_player = AudioStreamPlayer.new()
	_voice_player.bus = "Master"
	add_child(_voice_player)

	_engine_player = AudioStreamPlayer.new()
	_engine_player.bus = "Master"
	add_child(_engine_player)

	_load_all_audio_from_bridge()
	_apply_volumes()

func _load_all_audio_from_bridge() -> void:
	var path: String = "res://data/stage2_master_bridge.json"
	if not FileAccess.file_exists(path):
		return
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
	if typeof(parsed) != TYPE_DICTIONARY:
		return
	var idx: Variant = parsed.get("asset_id_index", {})
	if typeof(idx) != TYPE_DICTIONARY:
		return

	var bgm_map: Dictionary = idx.get("bgm", {})
	for k in bgm_map.keys():
		var rp: String = "res://assets/" + str(bgm_map[k])
		if ResourceLoader.exists(rp):
			var st: Resource = load(rp)
			if st is AudioStream:
				_bgm_streams[str(k)] = st

	var sfx_map: Dictionary = idx.get("sfx", {})
	for k in sfx_map.keys():
		var rp: String = "res://assets/" + str(sfx_map[k])
		if ResourceLoader.exists(rp):
			var st: Resource = load(rp)
			if st is AudioStream:
				_sfx_streams[str(k)] = st

	var voice_map: Dictionary = idx.get("voice", {})
	for k in voice_map.keys():
		var rp: String = "res://assets/" + str(voice_map[k])
		if ResourceLoader.exists(rp):
			var st: Resource = load(rp)
			if st is AudioStream:
				_voice_streams[str(k)] = st

func get_loaded_counts() -> Dictionary:
	return {
		"bgm_loaded": _bgm_streams.size(),
		"sfx_loaded": _sfx_streams.size(),
		"voice_loaded": _voice_streams.size()
	}

func _lin_to_db_safe(v: float) -> float:
	return linear_to_db(clampf(v, 0.001, 1.0))

func _apply_volumes() -> void:
	if _bgm_player != null:
		_bgm_player.volume_db = _lin_to_db_safe(bgm_volume * 0.55)
	if _voice_player != null:
		_voice_player.volume_db = _lin_to_db_safe(voice_volume)
	if _engine_player != null:
		_engine_player.volume_db = _lin_to_db_safe(sfx_volume * 0.45)

func set_volumes(bgm_v: float, sfx_v: float, voice_v: float) -> void:
	bgm_volume = clampf(bgm_v, 0.0, 1.0)
	sfx_volume = clampf(sfx_v, 0.0, 1.0)
	voice_volume = clampf(voice_v, 0.0, 1.0)
	SaveManager.data["bgm_volume"] = bgm_volume
	SaveManager.data["sfx_volume"] = sfx_volume
	SaveManager.data["voice_volume"] = voice_volume
	SaveManager.save_now()
	_apply_volumes()

func play_bgm(bgm_id: String) -> void:
	if muted or not _bgm_streams.has(bgm_id):
		return
	if _current_bgm_id == bgm_id and _bgm_player.playing:
		return
	_current_bgm_id = bgm_id
	_bgm_player.stream = _bgm_streams[bgm_id]
	_apply_volumes()
	_bgm_player.play()

func stop_bgm() -> void:
	_current_bgm_id = ""
	if _bgm_player != null:
		_bgm_player.stop()

func play_sfx(sfx_id: String, pitch_scale: float = 1.0, vol_mult: float = 1.0) -> void:
	if muted or not _sfx_streams.has(sfx_id) or _sfx_pool.is_empty():
		return
	var now_ms: int = Time.get_ticks_msec()
	var cd_ms: int = int(_SFX_COOLDOWNS_MS.get(sfx_id, 0))
	if cd_ms > 0:
		var last_ms: int = int(_sfx_last_play_ms.get(sfx_id, -99999))
		if (now_ms - last_ms) < cd_ms:
			return
		_sfx_last_play_ms[sfx_id] = now_ms
	var p: AudioStreamPlayer = _sfx_pool[_pool_cursor]
	_pool_cursor = (_pool_cursor + 1) % _sfx_pool.size()
	p.stream = _sfx_streams[sfx_id]
	p.pitch_scale = clampf(pitch_scale, 0.65, 1.85)
	p.volume_db = _lin_to_db_safe(sfx_volume * vol_mult)
	p.play()

func play_voice(voice_id: String) -> void:
	if muted or not _voice_streams.has(voice_id):
		return
	_voice_player.stream = _voice_streams[voice_id]
	_voice_player.volume_db = _lin_to_db_safe(voice_volume)
	_voice_player.play()

func update_engine_loop(speed_ratio: float, active: bool) -> void:
	if muted or not active:
		if _engine_player.playing:
			_engine_player.stop()
		_current_engine_id = ""
		return
	var clamped_r: float = clampf(speed_ratio, 0.0, 1.35)
	var target_id: String = "engine_idle"
	if clamped_r > 0.66:
		target_id = "engine_high"
	elif clamped_r > 0.22:
		target_id = "engine_rev"
	if not _sfx_streams.has(target_id):
		return
	if _current_engine_id != target_id or not _engine_player.playing:
		_current_engine_id = target_id
		_engine_player.stream = _sfx_streams[target_id]
		_engine_player.volume_db = _lin_to_db_safe(sfx_volume * 0.42)
		_engine_player.play()
	var target_pitch: float = clampf(0.82 + clamped_r * 0.68, 0.78, 1.68)
	_engine_player.pitch_scale = lerpf(_engine_player.pitch_scale, target_pitch, 0.18)

func toggle_mute() -> void:
	muted = not muted
	SaveManager.data["muted"] = muted
	SaveManager.save_now()
	if muted:
		_bgm_player.stop()
		_engine_player.stop()
		_voice_player.stop()
	elif _current_bgm_id != "":
		play_bgm(_current_bgm_id)
'''
    (proj_dir / "scripts" / "autoload" / "audio_manager.gd").write_text(code, encoding="utf-8")


def write_economy_manager(proj_dir: Path) -> None:
    code = '''extends Node

var economy: Dictionary = {}
var upgrades_cfg: Dictionary = {}
var paint_catalog: Dictionary = {}
var car_rig_map: Dictionary = {}
var car_order: Array[String] = []

func _ready() -> void:
	_load_json_into("res://data/dual_currency_economy.json", economy)
	_load_json_into("res://data/upgrade_evolution_system.json", upgrades_cfg)
	_load_json_into("res://data/paint_catalog.json", paint_catalog)
	var rig: Dictionary = {}
	_load_json_into("res://data/car_rig_audit.json", rig)
	var cars_arr: Variant = rig.get("cars", [])
	if typeof(cars_arr) == TYPE_ARRAY:
		for c in cars_arr:
			if typeof(c) == TYPE_DICTIONARY and c.has("car_id"):
				var cid: String = str(c["car_id"])
				car_rig_map[cid] = c
				car_order.append(cid)

func _load_json_into(path: String, target: Dictionary) -> void:
	if not FileAccess.file_exists(path):
		return
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
	if typeof(parsed) == TYPE_DICTIONARY:
		target.merge(parsed, true)

func get_car_tier(car_id: String) -> String:
	if car_rig_map.has(car_id):
		return str(car_rig_map[car_id].get("tier", "tier1_street"))
	if car_id.begins_with("car_drift"):
		return "tier2_drift"
	if car_id.begins_with("car_super"):
		return "tier3_supercar"
	if car_id.begins_with("car_hyper"):
		return "tier4_hypercar"
	return "tier1_street"

func get_car_cost(car_id: String) -> Dictionary:
	var tier: String = get_car_tier(car_id)
	var cars_cost: Dictionary = economy.get("combined_unlock_costs", {}).get("cars", {})
	var tier_dict: Dictionary = cars_cost.get(tier, {})
	var slots: Array = tier_dict.get("slots", [])
	for s in slots:
		if typeof(s) == TYPE_DICTIONARY and str(s.get("id", "")) == car_id:
			return {"coins": int(s.get("coins", 0)), "diamonds": int(s.get("diamonds", 0))}
	return {"coins": 0, "diamonds": 0}

func buy_car(car_id: String) -> bool:
	if SaveManager.is_car_unlocked(car_id):
		return true
	var cost: Dictionary = get_car_cost(car_id)
	if SaveManager.spend_currency(int(cost["coins"]), int(cost["diamonds"])):
		SaveManager.unlock_car(car_id)
		AudioManager.play_sfx("car_unlock")
		return true
	return false

func get_upgrade_spec(category: String, level: int) -> Dictionary:
	var cats: Dictionary = upgrades_cfg.get("categories", {})
	var cat_d: Dictionary = cats.get(category, {})
	var levels: Array = cat_d.get("levels", [])
	for lv in levels:
		if typeof(lv) == TYPE_DICTIONARY and int(lv.get("level", 0)) == level:
			return lv
	return {}

func get_next_upgrade_cost(car_id: String, category: String) -> Dictionary:
	var cur_lv: int = SaveManager.get_upgrade_level(car_id, category)
	if cur_lv >= 6:
		return {"maxed": true, "next_level": 6, "coins": 0, "diamonds": 0}
	var next_lv: int = cur_lv + 1
	var spec: Dictionary = get_upgrade_spec(category, next_lv)
	var coins: int = int(spec.get("cost_coins", 500 * next_lv))
	if bool(SaveManager.data.get("upgrade_discount_active", false)):
		coins = int(round(float(coins) * 0.70))
	var diamonds: int = 0
	if next_lv == 5:
		diamonds = int(economy.get("combined_unlock_costs", {}).get("upgrades", {}).get("lv5_to_lv6_max", {}).get("diamonds_cost", {}).get("lv5", 2))
	elif next_lv == 6:
		diamonds = int(economy.get("combined_unlock_costs", {}).get("upgrades", {}).get("lv5_to_lv6_max", {}).get("diamonds_cost", {}).get("lv6", 4))
	return {"maxed": false, "next_level": next_lv, "coins": coins, "diamonds": diamonds}

func purchase_upgrade(car_id: String, category: String) -> Dictionary:
	var cost: Dictionary = get_next_upgrade_cost(car_id, category)
	if bool(cost.get("maxed", false)):
		return {"ok": false, "reason": "maxed"}
	if not SaveManager.spend_currency(int(cost["coins"]), int(cost["diamonds"])):
		return {"ok": false, "reason": "insufficient_funds"}
	var next_lv: int = int(cost["next_level"])
	SaveManager.set_upgrade_level(car_id, category, next_lv)
	SaveManager.data["upgrade_discount_active"] = false
	SaveManager.save_now()
	if next_lv >= 6:
		AudioManager.play_sfx("upgrade_levelup_max")
	else:
		AudioManager.play_sfx("upgrade_wrench")
	return {"ok": true, "new_level": next_lv, "is_max": next_lv >= 6}

func get_paint_presets() -> Array:
	var arr: Variant = paint_catalog.get("presets", [])
	return arr if typeof(arr) == TYPE_ARRAY else []

func get_paint_preset(paint_id: String) -> Dictionary:
	for p in get_paint_presets():
		if typeof(p) == TYPE_DICTIONARY and str(p.get("id", "")) == paint_id:
			return p
	return {}

func buy_or_equip_paint(car_id: String, paint_id: String) -> bool:
	if SaveManager.is_paint_unlocked(paint_id):
		SaveManager.set_car_paint(car_id, paint_id)
		AudioManager.play_sfx("paint_spray")
		return true
	var p: Dictionary = get_paint_preset(paint_id)
	if p.is_empty():
		return false
	if SaveManager.spend_currency(int(p.get("price_coins", 0)), int(p.get("price_diamonds", 0))):
		SaveManager.set_car_paint(car_id, paint_id)
		AudioManager.play_sfx("paint_spray")
		return true
	return false

func get_special_modes() -> Array:
	var arr: Variant = economy.get("combined_unlock_costs", {}).get("special_racing_modes", [])
	return arr if typeof(arr) == TYPE_ARRAY else []

func unlock_special_mode(mode_id: String) -> bool:
	if SaveManager.is_mode_unlocked(mode_id):
		return true
	for m in get_special_modes():
		if typeof(m) == TYPE_DICTIONARY and str(m.get("id", "")) == mode_id:
			if SaveManager.spend_currency(int(m.get("unlock_coins", 0)), int(m.get("unlock_diamonds", 0))):
				SaveManager.unlock_mode(mode_id)
				AudioManager.play_sfx("car_unlock")
				return true
	return false

func compute_car_pr(car_id: String) -> int:
	var tier: String = get_car_tier(car_id)
	var base_map: Dictionary = upgrades_cfg.get("pr_formula", {}).get("base_tier_pr", {})
	var pr: int = int(base_map.get(tier, 120))
	for cat in SaveManager.UPGRADE_CATS:
		var lv: int = SaveManager.get_upgrade_level(car_id, cat)
		var spec: Dictionary = get_upgrade_spec(cat, lv)
		pr += int(spec.get("pr_gain", 0))
	return pr

func recommended_pr_for_level(level: int) -> int:
	var boss_add: int = 45 if (level % 10 == 0) else (20 if (level % 5 == 0) else 0)
	return int(round(120.0 + float(level - 1) * 3.8 + float(boss_add)))

func claim_rewarded_ad_hook(hook_id: String, target_car: String = "") -> Dictionary:
	# Opt-in rewarded ad hooks only (0 forced mid-race ads)
	AudioManager.play_sfx("ad_reward_claim")
	if hook_id == "free_test_drive" and target_car != "":
		SaveManager.data["free_test_drive_car"] = target_car
		SaveManager.set_selected_car(target_car)
		return {"ok": true, "hook": hook_id, "car": target_car}
	if hook_id == "upgrade_discount_30":
		SaveManager.data["upgrade_discount_active"] = true
		SaveManager.save_now()
		return {"ok": true, "hook": hook_id, "discount_pct": 30}
	if hook_id == "optional_rewarded_ad_diamond":
		SaveManager.add_currency(0, 1)
		return {"ok": true, "hook": hook_id, "diamonds_added": 1}
	return {"ok": true, "hook": hook_id}
'''
    (proj_dir / "scripts" / "autoload" / "economy_manager.gd").write_text(code, encoding="utf-8")


def write_graphics_manager(proj_dir: Path) -> None:
    code = '''extends Node

signal preset_changed(preset_name: String, cfg: Dictionary)

const PRESET_ORDER: Array[String] = ["Smooth", "Balanced", "Ultra", "Extreme"]

var presets: Dictionary = {}
var current_preset: String = "Balanced"

func _ready() -> void:
	_load_presets()
	Engine.max_fps = 60
	var saved_p: String = str(SaveManager.data.get("graphics_preset", "Balanced"))
	if not presets.has(saved_p):
		saved_p = "Balanced"
	apply_preset(saved_p, false)

func _load_presets() -> void:
	var path: String = "res://data/graphics_presets.json"
	if FileAccess.file_exists(path):
		var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
		if typeof(parsed) == TYPE_DICTIONARY and typeof(parsed.get("presets", null)) == TYPE_DICTIONARY:
			presets = parsed["presets"]
	if presets.is_empty():
		presets = {
			"Smooth": {"resolution_scale": 0.7, "directional_shadow_enabled": false, "clearcoat_enabled": false, "max_particles": 40, "view_distance_m": 160, "target_fps": 60},
			"Balanced": {"resolution_scale": 0.85, "directional_shadow_enabled": true, "clearcoat_enabled": true, "max_particles": 90, "view_distance_m": 240, "target_fps": 60},
			"Ultra": {"resolution_scale": 1.0, "directional_shadow_enabled": true, "clearcoat_enabled": true, "max_particles": 160, "view_distance_m": 340, "target_fps": 60},
			"Extreme": {"resolution_scale": 1.15, "directional_shadow_enabled": true, "clearcoat_enabled": true, "max_particles": 260, "view_distance_m": 480, "target_fps": 60}
		}

func get_current_config() -> Dictionary:
	return presets.get(current_preset, presets.get("Balanced", {}))

func apply_preset(preset_name: String, persist: bool = true) -> void:
	if not presets.has(preset_name):
		return
	current_preset = preset_name
	var cfg: Dictionary = get_current_config()
	Engine.max_fps = int(cfg.get("target_fps", 60))

	var vp: Viewport = get_viewport()
	if vp != null:
		vp.scaling_3d_scale = clampf(float(cfg.get("resolution_scale", 0.85)), 0.65, 1.25)

	if persist:
		SaveManager.data["graphics_preset"] = preset_name
		SaveManager.save_now()
	preset_changed.emit(current_preset, cfg)

func apply_to_scene_nodes(sun: DirectionalLight3D, cam: Camera3D, env: Environment) -> void:
	var cfg: Dictionary = get_current_config()
	if sun != null:
		sun.shadow_enabled = bool(cfg.get("directional_shadow_enabled", false))
	if cam != null:
		cam.far = float(cfg.get("view_distance_m", 240.0))
	if env != null:
		# Mobile 60 FPS gl_compatibility Lock: strictly NO SSAO / SSR / SDFGI
		env.ssao_enabled = false
		env.ssr_enabled = false
		env.sdfgi_enabled = false
'''
    (proj_dir / "scripts" / "autoload" / "graphics_manager.gd").write_text(code, encoding="utf-8")


def write_all_autoloads(proj_dir: Path, blueprint: dict[str, Any]) -> None:
    (proj_dir / "scripts" / "autoload").mkdir(parents=True, exist_ok=True)
    write_project_godot(proj_dir, blueprint)
    write_export_presets(proj_dir, blueprint)
    write_save_manager(proj_dir)
    write_locale_manager(proj_dir)
    write_audio_manager(proj_dir)
    write_economy_manager(proj_dir)
    write_graphics_manager(proj_dir)
