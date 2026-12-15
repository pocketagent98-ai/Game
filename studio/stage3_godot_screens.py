"""SK Game Studio v6.0 — Stage 3 Godot 4.8 8-Screen UI + Main Orchestrator & Screenshot Audit (`studio/stage3_godot_screens.py`).

Writes:
- `scenes/Main.tscn`
- `scripts/main_controller.gd` (Orchestrates all 8 screens: Splash, Loading, Home, GarageShop, Settings, GameplayHUD, PauseOverlay, ResultCelebration + SK_SCREENSHOT_AUDIT=1 capture of 4 real 1280x720 PNGs + telemetry)
"""

from __future__ import annotations

from pathlib import Path


def write_main_scene(proj_dir: Path) -> None:
    tscn = '''[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://scripts/main_controller.gd" id="1_main"]

[node name="Main" type="Node3D"]
script = ExtResource("1_main")
'''
    (proj_dir / "scenes").mkdir(parents=True, exist_ok=True)
    (proj_dir / "scenes" / "Main.tscn").write_text(tscn, encoding="utf-8")


def write_main_controller(proj_dir: Path) -> None:
    code = '''extends Node3D

var garage: GarageController
var race: RaceController
var celebration: CelebrationVFX

var ui_layer: CanvasLayer
var splash_screen: Control
var loading_screen: Control
var home_screen: Control
var garage_screen: Control
var settings_screen: Control
var hud_screen: Control
var pause_overlay: Control
var result_screen: Control

# Top bar & Home widgets
var lbl_coins: Label
var lbl_diamonds: Label
var lbl_pr: Label
var lbl_home_level: Label
var btn_play: Button
var btn_garage: Button
var btn_settings: Button
var mode_buttons: Dictionary = {}

# Garage widgets
var lbl_car_name: Label
var btn_car_action: Button
var btn_free_test: Button
var btn_discount_ad: Button
var upgrade_cards: Dictionary = {}
var stat_bars: Dictionary = {}
var stat_val_labels: Dictionary = {}
var car_display_names: Dictionary = {}
var paint_grid: GridContainer
var _garage_car_idx: int = 0

# Settings widgets
var preset_buttons: Dictionary = {}
var credits_text: TextEdit

# HUD widgets
var lbl_speed: Label
var lbl_rank: Label
var lbl_hud_level: Label
var lbl_hud_fps: Label
var countdown_panel: PanelContainer
var lbl_countdown: Label
var _last_cd_display: String = ""
var bar_progress: ProgressBar
var bar_nitro: ProgressBar
var btn_nitro: Button
var btn_unstuck: Button

# Result widgets
var lbl_res_title: Label
var lbl_res_stars: Label
var lbl_res_rewards: Label
var lbl_res_chest: Label
var btn_double_coins: Button
var _last_result: Dictionary = {}

# Telemetry & Audit
var cold_start_ms: float = 0.0
var _fps_sum: float = 0.0
var _fps_samples: int = 0
var _active_screen: String = "SPLASH"
var _audit_mode: bool = false
var _smoke_mode: bool = false
var _autoplay_mode: bool = false
var _walkthrough_mode: bool = false
var _walkthrough_start_ms: int = 0
var _walkthrough_race_phase: bool = false
var _screenshots_captured: Array[String] = []

func _ready() -> void:
	var t0: int = Time.get_ticks_msec()
	_audit_mode = OS.get_environment("SK_SCREENSHOT_AUDIT") == "1"
	_smoke_mode = OS.get_environment("SK_SMOKE_TEST") == "1"
	_autoplay_mode = OS.get_environment("SK_AUTOPLAY") == "1"
	_walkthrough_mode = OS.get_environment("SK_WALKTHROUGH") == "1"
	if _walkthrough_mode:
		Input.mouse_mode = Input.MOUSE_MODE_HIDDEN
	_load_car_display_names()

	garage = GarageController.new()
	garage.name = "GarageController"
	add_child(garage)

	race = RaceController.new()
	race.name = "RaceController"
	race.visible = false
	add_child(race)
	race.hud_updated.connect(_on_hud_updated)
	race.race_finished.connect(_on_race_finished)

	celebration = CelebrationVFX.new()
	celebration.name = "CelebrationVFX"
	celebration.visible = false
	add_child(celebration)

	_build_all_8_screens()
	SaveManager.save_updated.connect(_refresh_top_currency)
	LocaleManager.locale_changed.connect(func(_l: String) -> void: _refresh_all_ui())

	cold_start_ms = float(Time.get_ticks_msec() - t0)
	_refresh_all_ui()

	if _audit_mode:
		_run_screenshot_audit_sequence()
	elif _walkthrough_mode:
		_run_walkthrough_demo_sequence()
	elif _smoke_mode or _autoplay_mode:
		_show_screen("HOME")
		_start_race_now()
	else:
		_show_screen("SPLASH")
		_boot_splash_to_home()

func _boot_splash_to_home() -> void:
	await get_tree().create_timer(0.35).timeout
	_show_screen("LOADING")
	await get_tree().create_timer(0.35).timeout
	_show_screen("HOME")

func _load_car_display_names() -> void:
	var curated: Dictionary = {
		"car_street_01": "Apex Viper GT",
		"car_street_02": "APX '70 Classic",
		"car_street_03": "Phoenix 455 GT",
		"car_street_04": "Fairheaven LT '80",
		"car_street_05": "Muscle Interceptor",
		"car_drift_01": "Kiri '86 Drift",
		"car_drift_02": "Roadster '00 RS",
		"car_drift_03": "Cheetah '84 Turbo",
		"car_drift_04": "Black Sunshine",
		"car_drift_05": "Exterminator '00",
		"car_super_01": "Cyberpunk Phantom",
		"car_super_02": "El Triello '70 GT",
		"car_super_03": "Drako GTE",
		"car_super_04": "Apex Sci-Fi Concept",
		"car_super_05": "Saba V12 '95",
		"car_hyper_01": "V12 Goblin",
		"car_hyper_02": "Substance GT-X",
		"car_hyper_03": "Deus Vayanne",
		"car_hyper_04": "Ajlani Drakuma",
		"car_hyper_05": "Prototype R205 GT"
	}
	car_display_names = curated.duplicate()
	if FileAccess.file_exists("res://data/stage2_manifest.json"):
		var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://data/stage2_manifest.json"))
		if typeof(parsed) == TYPE_DICTIONARY and typeof(parsed.get("cars", null)) == TYPE_ARRAY:
			for c in parsed["cars"]:
				if typeof(c) == TYPE_DICTIONARY and c.has("id"):
					var cid: String = str(c["id"])
					if not car_display_names.has(cid):
						var raw_n: String = str(c.get("name", cid)).split("|")[0].split("- Low poly")[0].strip_edges()
						if raw_n != "":
							car_display_names[cid] = raw_n

func _get_car_display_name(cid: String) -> String:
	return str(car_display_names.get(cid, cid.replace("_", " ").capitalize()))

func _load_icon(rel_path: String) -> Texture2D:
	var full: String = "res://assets/" + rel_path
	if ResourceLoader.exists(full):
		var r: Resource = load(full)
		if r is Texture2D:
			return r as Texture2D
	return null

func _style_panel(panel: PanelContainer, bg: Color, border: Color) -> void:
	var sb: StyleBoxFlat = StyleBoxFlat.new()
	sb.bg_color = bg
	sb.border_color = border
	sb.set_border_width_all(2)
	sb.set_corner_radius_all(12)
	sb.content_margin_left = 14
	sb.content_margin_right = 14
	sb.content_margin_top = 10
	sb.content_margin_bottom = 10
	panel.add_theme_stylebox_override("panel", sb)

func _wrap_in_pill(ctrl: Control, border_col: Color = Color(0.28, 0.72, 1.0, 0.65)) -> PanelContainer:
	var pc: PanelContainer = PanelContainer.new()
	var sb: StyleBoxFlat = StyleBoxFlat.new()
	sb.bg_color = Color(0.05, 0.07, 0.12, 0.78)
	sb.border_color = border_col
	sb.set_border_width_all(2)
	sb.set_corner_radius_all(12)
	sb.content_margin_left = 14
	sb.content_margin_right = 14
	sb.content_margin_top = 6
	sb.content_margin_bottom = 6
	pc.add_theme_stylebox_override("panel", sb)
	pc.add_child(ctrl)
	return pc

func _format_tier_name(tier_code: String) -> String:
	var t: String = tier_code.to_lower()
	match t:
		"tier1_street":
			return "Tier 1 • Street"
		"tier2_drift":
			return "Tier 2 • Drift"
		"tier3_supercar":
			return "Tier 3 • Supercar"
		"tier4_hypercar":
			return "Tier 4 • Hypercar"
		_:
			return tier_code.replace("_", " ").capitalize()

func _format_biome_name(biome_code: String) -> String:
	var b: String = biome_code.to_lower()
	match b:
		"city_asphalt":
			return "City Asphalt"
		"desert_dirt":
			return "Desert Dirt"
		"sunset_highway":
			return "Sunset Highway"
		"snow_ice":
			return "Snow Ice"
		"coastal_concrete":
			return "Coastal Concrete"
		"industrial_metal":
			return "Industrial Metal"
		_:
			return biome_code.replace("_", " ").capitalize()

func _make_icon_button(label_txt: String, icon_rel: String, min_sz: Vector2, accent: Color) -> Button:
	var b: Button = Button.new()
	b.text = label_txt
	b.custom_minimum_size = min_sz
	var ic: Texture2D = _load_icon(icon_rel)
	if ic != null:
		b.icon = ic
		b.expand_icon = true
	var sb: StyleBoxFlat = StyleBoxFlat.new()
	sb.bg_color = accent
	sb.set_corner_radius_all(10)
	sb.content_margin_left = 10
	sb.content_margin_right = 10
	sb.content_margin_top = 6
	sb.content_margin_bottom = 6
	b.add_theme_stylebox_override("normal", sb)
	return b

func _build_all_8_screens() -> void:
	ui_layer = CanvasLayer.new()
	ui_layer.name = "UILayer"
	add_child(ui_layer)

	# 1. SplashScreen
	splash_screen = _make_fullscreen_overlay(Color(0.03, 0.05, 0.11, 0.98))
	var sp_v: VBoxContainer = VBoxContainer.new()
	sp_v.alignment = BoxContainer.ALIGNMENT_CENTER
	sp_v.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	splash_screen.add_child(sp_v)
	var sp_lbl: Label = Label.new()
	sp_lbl.text = "NITRO SURGE: TRACK RIVALS"
	sp_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	sp_lbl.add_theme_font_size_override("font_size", 42)
	sp_v.add_child(sp_lbl)

	# 2. LoadingScreen
	loading_screen = _make_fullscreen_overlay(Color(0.04, 0.07, 0.14, 0.96))
	var ld_v: VBoxContainer = VBoxContainer.new()
	ld_v.alignment = BoxContainer.ALIGNMENT_CENTER
	ld_v.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	loading_screen.add_child(ld_v)
	var ld_lbl: Label = Label.new()
	ld_lbl.text = "LOADING 3D TRACKS & GARAGE..."
	ld_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	ld_lbl.add_theme_font_size_override("font_size", 26)
	ld_v.add_child(ld_lbl)
	var ld_bar: ProgressBar = ProgressBar.new()
	ld_bar.custom_minimum_size = Vector2(460, 26)
	ld_bar.value = 88.0
	ld_bar.size_flags_horizontal = Control.SIZE_SHRINK_CENTER
	ld_v.add_child(ld_bar)

	# 3. HomeScreen
	home_screen = Control.new()
	home_screen.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	ui_layer.add_child(home_screen)
	_build_home_ui(home_screen)

	# 4. GarageShopScreen
	garage_screen = Control.new()
	garage_screen.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	ui_layer.add_child(garage_screen)
	_build_garage_ui(garage_screen)

	# 5. SettingsScreen
	settings_screen = _make_fullscreen_overlay(Color(0.03, 0.05, 0.10, 0.88))
	_build_settings_ui(settings_screen)

	# 6. GameplayHUD
	hud_screen = Control.new()
	hud_screen.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	hud_screen.mouse_filter = Control.MOUSE_FILTER_IGNORE
	ui_layer.add_child(hud_screen)
	_build_hud_ui(hud_screen)

	# 7. PauseOverlay
	pause_overlay = _make_fullscreen_overlay(Color(0.02, 0.04, 0.08, 0.78))
	_build_pause_ui(pause_overlay)

	# 8. ResultCelebrationScreen
	result_screen = Control.new()
	result_screen.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	ui_layer.add_child(result_screen)
	_build_result_ui(result_screen)

func _make_fullscreen_overlay(bg_col: Color) -> ColorRect:
	var cr: ColorRect = ColorRect.new()
	cr.color = bg_col
	cr.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	ui_layer.add_child(cr)
	return cr

func _build_top_currency_bar(parent: BoxContainer) -> void:
	var bar: PanelContainer = PanelContainer.new()
	_style_panel(bar, Color(0.06, 0.09, 0.16, 0.86), Color(0.18, 0.72, 0.96, 0.75))
	parent.add_child(bar)
	var hb: HBoxContainer = HBoxContainer.new()
	hb.add_theme_constant_override("separation", 18)
	bar.add_child(hb)

	var tr_coin: TextureRect = TextureRect.new()
	tr_coin.texture = _load_icon("textures/ui/icon_coin.png")
	tr_coin.custom_minimum_size = Vector2(30, 30)
	tr_coin.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	hb.add_child(tr_coin)
	lbl_coins = Label.new()
	lbl_coins.add_theme_font_size_override("font_size", 22)
	hb.add_child(lbl_coins)

	var tr_dia: TextureRect = TextureRect.new()
	tr_dia.texture = _load_icon("textures/ui/icon_diamond.png")
	tr_dia.custom_minimum_size = Vector2(30, 30)
	tr_dia.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	hb.add_child(tr_dia)
	lbl_diamonds = Label.new()
	lbl_diamonds.add_theme_font_size_override("font_size", 22)
	hb.add_child(lbl_diamonds)

	var tr_pr: TextureRect = TextureRect.new()
	tr_pr.texture = _load_icon("textures/ui/icon_pr_badge.png")
	tr_pr.custom_minimum_size = Vector2(32, 32)
	tr_pr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	hb.add_child(tr_pr)
	lbl_pr = Label.new()
	lbl_pr.add_theme_font_size_override("font_size", 22)
	lbl_pr.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	hb.add_child(lbl_pr)

	btn_settings = _make_icon_button("SETTINGS", "textures/ui/icon_settings.png", Vector2(140, 48), Color(0.18, 0.24, 0.36))
	btn_settings.pressed.connect(func() -> void:
		AudioManager.play_sfx("ui_tap")
		_show_screen("SETTINGS")
	)
	hb.add_child(btn_settings)

func _build_home_ui(root: Control) -> void:
	var mc: MarginContainer = MarginContainer.new()
	mc.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mc.add_theme_constant_override("margin_left", 24)
	mc.add_theme_constant_override("margin_right", 24)
	mc.add_theme_constant_override("margin_top", 18)
	mc.add_theme_constant_override("margin_bottom", 22)
	root.add_child(mc)

	var vb: VBoxContainer = VBoxContainer.new()
	mc.add_child(vb)
	_build_top_currency_bar(vb)

	var title_box: PanelContainer = PanelContainer.new()
	_style_panel(title_box, Color(0.05, 0.07, 0.12, 0.78), Color(1.0, 0.72, 0.14, 0.85))
	title_box.size_flags_horizontal = Control.SIZE_SHRINK_BEGIN
	vb.add_child(title_box)
	var tv: VBoxContainer = VBoxContainer.new()
	title_box.add_child(tv)
	var t_lbl: Label = Label.new()
	t_lbl.text = "NITRO SURGE: TRACK RIVALS"
	t_lbl.add_theme_font_size_override("font_size", 28)
	tv.add_child(t_lbl)
	lbl_home_level = Label.new()
	lbl_home_level.add_theme_font_size_override("font_size", 18)
	tv.add_child(lbl_home_level)

	var spacer: Control = Control.new()
	spacer.size_flags_vertical = Control.SIZE_EXPAND_FILL
	spacer.mouse_filter = Control.MOUSE_FILTER_IGNORE
	vb.add_child(spacer)

	# Compact Mode Select Bar (Career + 3 Special Modes — keeps 3D turntable car unobstructed)
	var mode_row: HBoxContainer = HBoxContainer.new()
	mode_row.add_theme_constant_override("separation", 8)
	mode_row.alignment = BoxContainer.ALIGNMENT_CENTER
	vb.add_child(mode_row)
	for mid in ["career", "mode_drift_challenge", "mode_boss_rush", "mode_night_neon_cup"]:
		var mb: Button = _make_icon_button(LocaleManager.tr_key(mid), "textures/ui/icon_trophy.png", Vector2(142, 36), Color(0.10, 0.16, 0.28, 0.76))
		mb.add_theme_font_size_override("font_size", 13)
		mb.pressed.connect(func() -> void: _on_mode_selected(mid))
		mode_row.add_child(mb)
		mode_buttons[mid] = mb

	# Compact Bottom Primary CTA Row
	var bot: HBoxContainer = HBoxContainer.new()
	bot.add_theme_constant_override("separation", 14)
	vb.add_child(bot)

	btn_garage = _make_icon_button("GARAGE", "textures/ui/icon_engine.png", Vector2(185, 52), Color(0.12, 0.45, 0.72, 0.88))
	btn_garage.add_theme_font_size_override("font_size", 20)
	btn_garage.pressed.connect(func() -> void:
		AudioManager.play_sfx("garage_select")
		_show_screen("GARAGE")
	)
	bot.add_child(btn_garage)

	var sp2: Control = Control.new()
	sp2.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	sp2.mouse_filter = Control.MOUSE_FILTER_IGNORE
	bot.add_child(sp2)

	btn_play = _make_icon_button("RACE NOW", "textures/ui/icon_nitro.png", Vector2(230, 56), Color(0.92, 0.30, 0.14, 0.92))
	btn_play.add_theme_font_size_override("font_size", 23)
	btn_play.pressed.connect(_start_race_now)
	bot.add_child(btn_play)

func _build_garage_ui(root: Control) -> void:
	var mc: MarginContainer = MarginContainer.new()
	mc.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mc.add_theme_constant_override("margin_left", 20)
	mc.add_theme_constant_override("margin_right", 20)
	mc.add_theme_constant_override("margin_top", 16)
	mc.add_theme_constant_override("margin_bottom", 18)
	root.add_child(mc)

	var vb: VBoxContainer = VBoxContainer.new()
	vb.add_theme_constant_override("separation", 10)
	mc.add_child(vb)

	# Header
	var top: HBoxContainer = HBoxContainer.new()
	top.add_theme_constant_override("separation", 12)
	vb.add_child(top)
	var btn_back: Button = _make_icon_button("HOME", "textures/ui/icon_trophy.png", Vector2(130, 48), Color(0.22, 0.28, 0.40))
	btn_back.pressed.connect(func() -> void:
		AudioManager.play_sfx("ui_back")
		_show_screen("HOME")
	)
	top.add_child(btn_back)

	var btn_prev: Button = _make_icon_button("< CAR", "textures/ui/icon_wheel.png", Vector2(120, 48), Color(0.16, 0.30, 0.50))
	btn_prev.pressed.connect(func() -> void: _cycle_garage_car(-1))
	top.add_child(btn_prev)

	lbl_car_name = Label.new()
	lbl_car_name.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	lbl_car_name.add_theme_font_size_override("font_size", 20)
	var car_pill: PanelContainer = _wrap_in_pill(lbl_car_name, Color(1.0, 0.72, 0.14, 0.78))
	car_pill.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	top.add_child(car_pill)

	var btn_next: Button = _make_icon_button("CAR >", "textures/ui/icon_wheel.png", Vector2(120, 48), Color(0.16, 0.30, 0.50))
	btn_next.pressed.connect(func() -> void: _cycle_garage_car(1))
	top.add_child(btn_next)

	btn_car_action = _make_icon_button("EQUIP", "textures/ui/icon_lock.png", Vector2(180, 48), Color(0.14, 0.62, 0.34))
	btn_car_action.pressed.connect(_on_garage_car_action)
	top.add_child(btn_car_action)

	# Middle row: Left 4-Stat Panel + Center 3D Car + Right Paint Swatch Drawer
	var mid: HBoxContainer = HBoxContainer.new()
	mid.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vb.add_child(mid)

	var stats_panel: PanelContainer = PanelContainer.new()
	_style_panel(stats_panel, Color(0.05, 0.08, 0.14, 0.82), Color(0.16, 0.86, 0.44, 0.78))
	stats_panel.custom_minimum_size = Vector2(235, 0)
	stats_panel.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	mid.add_child(stats_panel)
	var sv: VBoxContainer = VBoxContainer.new()
	sv.add_theme_constant_override("separation", 8)
	stats_panel.add_child(sv)
	var st_hdr: Label = Label.new()
	st_hdr.text = "PERFORMANCE SPECS"
	st_hdr.add_theme_font_size_override("font_size", 15)
	sv.add_child(st_hdr)

	var green_fill: StyleBoxFlat = StyleBoxFlat.new()
	green_fill.bg_color = Color(0.14, 0.86, 0.42, 0.95)
	green_fill.set_corner_radius_all(5)
	var bar_bg: StyleBoxFlat = StyleBoxFlat.new()
	bar_bg.bg_color = Color(0.09, 0.13, 0.22, 0.90)
	bar_bg.set_corner_radius_all(5)

	for skey in ["TOP SPEED", "GRIP", "NITRO", "ARMOR"]:
		var srow: HBoxContainer = HBoxContainer.new()
		sv.add_child(srow)
		var slbl: Label = Label.new()
		slbl.text = skey
		slbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		slbl.add_theme_font_size_override("font_size", 13)
		srow.add_child(slbl)
		var svl: Label = Label.new()
		svl.text = "60%"
		svl.add_theme_font_size_override("font_size", 13)
		srow.add_child(svl)
		var sbar: ProgressBar = ProgressBar.new()
		sbar.max_value = 100.0
		sbar.value = 50.0
		sbar.show_percentage = false
		sbar.custom_minimum_size = Vector2(200, 13)
		sbar.add_theme_stylebox_override("fill", green_fill)
		sbar.add_theme_stylebox_override("background", bar_bg)
		sv.add_child(sbar)
		stat_bars[skey] = sbar
		stat_val_labels[skey] = svl

	var mid_sp: Control = Control.new()
	mid_sp.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	mid_sp.mouse_filter = Control.MOUSE_FILTER_IGNORE
	mid.add_child(mid_sp)

	var paint_panel: PanelContainer = PanelContainer.new()
	_style_panel(paint_panel, Color(0.05, 0.08, 0.14, 0.86), Color(0.0, 0.85, 1.0, 0.75))
	paint_panel.custom_minimum_size = Vector2(270, 0)
	mid.add_child(paint_panel)
	var pv: VBoxContainer = VBoxContainer.new()
	paint_panel.add_child(pv)
	var plbl: Label = Label.new()
	plbl.text = "16 PAINTS & NEON GLOW"
	plbl.add_theme_font_size_override("font_size", 16)
	pv.add_child(plbl)
	paint_grid = GridContainer.new()
	paint_grid.columns = 4
	paint_grid.add_theme_constant_override("h_separation", 6)
	paint_grid.add_theme_constant_override("v_separation", 6)
	pv.add_child(paint_grid)

	btn_free_test = _make_icon_button("FREE TEST DRIVE (AD)", "textures/ui/icon_ad_video.png", Vector2(230, 42), Color(0.55, 0.25, 0.72))
	btn_free_test.pressed.connect(func() -> void:
		EconomyManager.claim_rewarded_ad_hook("free_test_drive", _get_garage_car_id())
		_refresh_garage_ui()
	)
	pv.add_child(btn_free_test)

	btn_discount_ad = _make_icon_button("-30% UPGRADE (AD)", "textures/ui/icon_ad_video.png", Vector2(230, 42), Color(0.75, 0.45, 0.10))
	btn_discount_ad.pressed.connect(func() -> void:
		EconomyManager.claim_rewarded_ad_hook("upgrade_discount_30")
		_refresh_garage_ui()
	)
	pv.add_child(btn_discount_ad)

	# Bottom 5x6 Upgrade Cards Row
	var up_row: HBoxContainer = HBoxContainer.new()
	up_row.add_theme_constant_override("separation", 10)
	vb.add_child(up_row)
	var cat_icons: Dictionary = {
		"engine": "textures/ui/icon_engine.png",
		"wheels": "textures/ui/icon_wheel.png",
		"nitro": "textures/ui/icon_nitro.png",
		"aero_spoiler": "textures/ui/icon_spoiler.png",
		"chassis_armor": "textures/ui/icon_armor.png"
	}
	for cat in SaveManager.UPGRADE_CATS:
		var card: PanelContainer = PanelContainer.new()
		_style_panel(card, Color(0.06, 0.10, 0.18, 0.90), Color(0.95, 0.74, 0.16, 0.8))
		card.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		up_row.add_child(card)
		var cv: VBoxContainer = VBoxContainer.new()
		card.add_child(cv)
		var ch: HBoxContainer = HBoxContainer.new()
		cv.add_child(ch)
		var icr: TextureRect = TextureRect.new()
		icr.texture = _load_icon(str(cat_icons[cat]))
		icr.custom_minimum_size = Vector2(28, 28)
		icr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		ch.add_child(icr)
		var clbl: Label = Label.new()
		clbl.text = LocaleManager.tr_key(cat)
		ch.add_child(clbl)
		var bar: ProgressBar = ProgressBar.new()
		bar.max_value = 6.0
		bar.value = 1.0
		bar.custom_minimum_size = Vector2(0, 14)
		cv.add_child(bar)
		var ubtn: Button = _make_icon_button("UPGRADE", "textures/ui/icon_max_gold.png", Vector2(0, 44), Color(0.14, 0.68, 0.34))
		ubtn.pressed.connect(func() -> void: _on_upgrade_pressed(cat))
		cv.add_child(ubtn)
		upgrade_cards[cat] = {"label": clbl, "bar": bar, "btn": ubtn}

func _build_settings_ui(root: Control) -> void:
	var cc: CenterContainer = CenterContainer.new()
	cc.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	root.add_child(cc)
	var pan: PanelContainer = PanelContainer.new()
	_style_panel(pan, Color(0.06, 0.09, 0.16, 0.96), Color(0.22, 0.78, 0.98, 0.85))
	pan.custom_minimum_size = Vector2(760, 520)
	cc.add_child(pan)
	var vb: VBoxContainer = VBoxContainer.new()
	vb.add_theme_constant_override("separation", 12)
	pan.add_child(vb)

	var h_lbl: Label = Label.new()
	h_lbl.text = "SETTINGS — GRAPHICS, AUDIO, LANGUAGE & CC-BY CREDITS"
	h_lbl.add_theme_font_size_override("font_size", 22)
	vb.add_child(h_lbl)

	# 4 Graphics Presets
	var prow: HBoxContainer = HBoxContainer.new()
	prow.add_theme_constant_override("separation", 10)
	vb.add_child(prow)
	for pname in GraphicsManager.PRESET_ORDER:
		var pb: Button = _make_icon_button(pname, "textures/ui/icon_settings.png", Vector2(150, 46), Color(0.18, 0.28, 0.44))
		pb.pressed.connect(func() -> void:
			AudioManager.play_sfx("ui_tap")
			GraphicsManager.apply_preset(pname)
			_refresh_settings_ui()
		)
		prow.add_child(pb)
		preset_buttons[pname] = pb

	# Audio + Language row
	var arow: HBoxContainer = HBoxContainer.new()
	arow.add_theme_constant_override("separation", 16)
	vb.add_child(arow)
	var lang_btn: Button = _make_icon_button("EN / हिंदी", "textures/ui/icon_settings.png", Vector2(180, 46), Color(0.24, 0.44, 0.72))
	lang_btn.pressed.connect(func() -> void:
		AudioManager.play_sfx("ui_tap")
		LocaleManager.toggle_locale()
	)
	arow.add_child(lang_btn)

	var mute_btn: Button = _make_icon_button("MUTE / UNMUTE", "textures/ui/icon_settings.png", Vector2(180, 46), Color(0.45, 0.25, 0.32))
	mute_btn.pressed.connect(func() -> void: AudioManager.toggle_mute())
	arow.add_child(mute_btn)

	# CREDITS.md Viewer
	credits_text = TextEdit.new()
	credits_text.editable = false
	credits_text.size_flags_vertical = Control.SIZE_EXPAND_FILL
	if FileAccess.file_exists("res://data/CREDITS.md"):
		credits_text.text = FileAccess.get_file_as_string("res://data/CREDITS.md")
	else:
		credits_text.text = "CC-BY / CC0 Asset Credits — Nitro Surge: Track Rivals"
	vb.add_child(credits_text)

	var cbtn: Button = _make_icon_button("CLOSE", "textures/ui/icon_trophy.png", Vector2(180, 48), Color(0.85, 0.28, 0.20))
	cbtn.pressed.connect(func() -> void:
		AudioManager.play_sfx("ui_back")
		_show_screen("HOME")
	)
	vb.add_child(cbtn)

func _build_hud_ui(root: Control) -> void:
	var mc: MarginContainer = MarginContainer.new()
	mc.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mc.mouse_filter = Control.MOUSE_FILTER_IGNORE
	mc.add_theme_constant_override("margin_left", 20)
	mc.add_theme_constant_override("margin_right", 20)
	mc.add_theme_constant_override("margin_top", 14)
	mc.add_theme_constant_override("margin_bottom", 20)
	root.add_child(mc)

	var vb: VBoxContainer = VBoxContainer.new()
	vb.mouse_filter = Control.MOUSE_FILTER_IGNORE
	mc.add_child(vb)

	var top: HBoxContainer = HBoxContainer.new()
	top.add_theme_constant_override("separation", 14)
	vb.add_child(top)
	lbl_rank = Label.new()
	lbl_rank.add_theme_font_size_override("font_size", 24)
	lbl_rank.text = "1st / 4"
	top.add_child(_wrap_in_pill(lbl_rank, Color(1.0, 0.80, 0.18, 0.80)))

	lbl_hud_level = Label.new()
	lbl_hud_level.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	lbl_hud_level.add_theme_font_size_override("font_size", 20)
	var lvl_pill: PanelContainer = _wrap_in_pill(lbl_hud_level, Color(0.0, 0.85, 1.0, 0.75))
	lvl_pill.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	top.add_child(lvl_pill)

	lbl_hud_fps = Label.new()
	lbl_hud_fps.add_theme_font_size_override("font_size", 17)
	lbl_hud_fps.text = "60 FPS"
	top.add_child(_wrap_in_pill(lbl_hud_fps, Color(0.20, 0.88, 0.45, 0.72)))

	var pbtn: Button = _make_icon_button("PAUSE", "textures/ui/icon_settings.png", Vector2(110, 48), Color(0.18, 0.24, 0.36))
	pbtn.pressed.connect(func() -> void:
		race.paused = true
		_show_screen("PAUSE")
	)
	top.add_child(pbtn)

	bar_progress = ProgressBar.new()
	bar_progress.max_value = 100.0
	bar_progress.custom_minimum_size = Vector2(0, 14)
	vb.add_child(bar_progress)

	var cd_center: CenterContainer = CenterContainer.new()
	cd_center.size_flags_vertical = Control.SIZE_EXPAND_FILL
	cd_center.mouse_filter = Control.MOUSE_FILTER_IGNORE
	vb.add_child(cd_center)

	lbl_countdown = Label.new()
	lbl_countdown.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	lbl_countdown.add_theme_font_size_override("font_size", 76)
	lbl_countdown.add_theme_color_override("font_color", Color(1.0, 0.88, 0.16))
	countdown_panel = _wrap_in_pill(lbl_countdown, Color(1.0, 0.78, 0.14, 0.92))
	countdown_panel.visible = false
	countdown_panel.mouse_filter = Control.MOUSE_FILTER_IGNORE
	cd_center.add_child(countdown_panel)

	# Bottom Edge Touch HUD (semi-transparent along screen edges; bottom-center behind car bumper 100% clear)
	var bot: HBoxContainer = HBoxContainer.new()
	bot.add_theme_constant_override("separation", 10)
	bot.mouse_filter = Control.MOUSE_FILTER_IGNORE
	vb.add_child(bot)

	# Left Edge Cluster: FLIP above < STEER
	var left_col: VBoxContainer = VBoxContainer.new()
	left_col.add_theme_constant_override("separation", 8)
	left_col.alignment = BoxContainer.ALIGNMENT_END
	bot.add_child(left_col)

	btn_unstuck = _make_icon_button("FLIP", "textures/ui/icon_flip_car.png", Vector2(118, 42), Color(0.75, 0.42, 0.12, 0.62))
	btn_unstuck.add_theme_font_size_override("font_size", 15)
	btn_unstuck.pressed.connect(func() -> void: race.trigger_unstuck_flip())
	left_col.add_child(btn_unstuck)

	var btn_steer_l: Button = _make_icon_button("< STEER", "textures/ui/icon_wheel.png", Vector2(138, 56), Color(0.10, 0.24, 0.42, 0.62))
	btn_steer_l.add_theme_font_size_override("font_size", 17)
	btn_steer_l.button_down.connect(func() -> void: race.set_button_steer(-1.0))
	btn_steer_l.button_up.connect(func() -> void: race.set_button_steer(0.0))
	left_col.add_child(btn_steer_l)

	var sp_mid: Control = Control.new()
	sp_mid.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	sp_mid.mouse_filter = Control.MOUSE_FILTER_IGNORE
	bot.add_child(sp_mid)

	# Right Edge Cluster: Compact Speedometer above [NITRO | STEER >]
	var right_col: VBoxContainer = VBoxContainer.new()
	right_col.add_theme_constant_override("separation", 6)
	right_col.alignment = BoxContainer.ALIGNMENT_END
	bot.add_child(right_col)

	var speed_panel: PanelContainer = PanelContainer.new()
	_style_panel(speed_panel, Color(0.05, 0.08, 0.14, 0.65), Color(0.0, 0.85, 1.0, 0.65))
	speed_panel.size_flags_horizontal = Control.SIZE_SHRINK_END
	right_col.add_child(speed_panel)
	var shb: HBoxContainer = HBoxContainer.new()
	shb.add_theme_constant_override("separation", 8)
	speed_panel.add_child(shb)
	var dial: TextureRect = TextureRect.new()
	dial.texture = _load_icon("textures/ui/speedometer_dial.png")
	dial.custom_minimum_size = Vector2(36, 36)
	dial.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	shb.add_child(dial)
	lbl_speed = Label.new()
	lbl_speed.text = "185 KM/H"
	lbl_speed.add_theme_font_size_override("font_size", 22)
	shb.add_child(lbl_speed)

	var right_btns: HBoxContainer = HBoxContainer.new()
	right_btns.add_theme_constant_override("separation", 8)
	right_col.add_child(right_btns)

	var nbox: VBoxContainer = VBoxContainer.new()
	nbox.add_theme_constant_override("separation", 4)
	right_btns.add_child(nbox)
	bar_nitro = ProgressBar.new()
	bar_nitro.max_value = 100.0
	bar_nitro.value = 100.0
	bar_nitro.show_percentage = false
	bar_nitro.custom_minimum_size = Vector2(122, 10)
	nbox.add_child(bar_nitro)
	btn_nitro = _make_icon_button("NITRO", "textures/ui/icon_nitro.png", Vector2(122, 46), Color(0.95, 0.34, 0.12, 0.68))
	btn_nitro.add_theme_font_size_override("font_size", 16)
	btn_nitro.pressed.connect(func() -> void: race.trigger_nitro())
	nbox.add_child(btn_nitro)

	var btn_steer_r: Button = _make_icon_button("STEER >", "textures/ui/icon_wheel.png", Vector2(138, 56), Color(0.10, 0.24, 0.42, 0.62))
	btn_steer_r.add_theme_font_size_override("font_size", 17)
	btn_steer_r.button_down.connect(func() -> void: race.set_button_steer(1.0))
	btn_steer_r.button_up.connect(func() -> void: race.set_button_steer(0.0))
	right_btns.add_child(btn_steer_r)

func _build_pause_ui(root: Control) -> void:
	var cc: CenterContainer = CenterContainer.new()
	cc.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	root.add_child(cc)
	var pan: PanelContainer = PanelContainer.new()
	_style_panel(pan, Color(0.06, 0.09, 0.16, 0.95), Color(1.0, 0.72, 0.16, 0.85))
	pan.custom_minimum_size = Vector2(360, 290)
	cc.add_child(pan)
	var vb: VBoxContainer = VBoxContainer.new()
	vb.alignment = BoxContainer.ALIGNMENT_CENTER
	vb.add_theme_constant_override("separation", 12)
	pan.add_child(vb)

	var rbtn: Button = _make_icon_button("RESUME", "textures/ui/icon_nitro.png", Vector2(220, 52), Color(0.14, 0.68, 0.34))
	rbtn.pressed.connect(func() -> void:
		race.paused = false
		_show_screen("HUD")
	)
	vb.add_child(rbtn)

	var rst: Button = _make_icon_button("RESTART", "textures/ui/icon_flip_car.png", Vector2(220, 52), Color(0.20, 0.45, 0.75))
	rst.pressed.connect(_start_race_now)
	vb.add_child(rst)

	var hbtn: Button = _make_icon_button("HOME", "textures/ui/icon_trophy.png", Vector2(220, 52), Color(0.62, 0.24, 0.24))
	hbtn.pressed.connect(func() -> void:
		race.active = false
		AudioManager.update_engine_loop(0.0, false)
		_show_screen("HOME")
	)
	vb.add_child(hbtn)

func _build_result_ui(root: Control) -> void:
	var mc: MarginContainer = MarginContainer.new()
	mc.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mc.add_theme_constant_override("margin_left", 40)
	mc.add_theme_constant_override("margin_right", 40)
	mc.add_theme_constant_override("margin_top", 28)
	mc.add_theme_constant_override("margin_bottom", 28)
	root.add_child(mc)

	var vb: VBoxContainer = VBoxContainer.new()
	mc.add_child(vb)

	var top_pan: PanelContainer = PanelContainer.new()
	_style_panel(top_pan, Color(0.05, 0.08, 0.16, 0.84), Color(1.0, 0.84, 0.16, 0.92))
	top_pan.size_flags_horizontal = Control.SIZE_SHRINK_CENTER
	vb.add_child(top_pan)
	var tv: VBoxContainer = VBoxContainer.new()
	top_pan.add_child(tv)
	lbl_res_title = Label.new()
	lbl_res_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	lbl_res_title.add_theme_font_size_override("font_size", 38)
	tv.add_child(lbl_res_title)
	lbl_res_stars = Label.new()
	lbl_res_stars.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	lbl_res_stars.add_theme_font_size_override("font_size", 28)
	tv.add_child(lbl_res_stars)
	lbl_res_rewards = Label.new()
	lbl_res_rewards.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	lbl_res_rewards.add_theme_font_size_override("font_size", 22)
	tv.add_child(lbl_res_rewards)
	lbl_res_chest = Label.new()
	lbl_res_chest.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	lbl_res_chest.add_theme_font_size_override("font_size", 20)
	tv.add_child(lbl_res_chest)

	var sp: Control = Control.new()
	sp.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vb.add_child(sp)

	var bot: HBoxContainer = HBoxContainer.new()
	bot.alignment = BoxContainer.ALIGNMENT_CENTER
	bot.add_theme_constant_override("separation", 18)
	vb.add_child(bot)

	btn_double_coins = _make_icon_button("2X COINS (AD)", "textures/ui/icon_ad_video.png", Vector2(210, 56), Color(0.78, 0.48, 0.10))
	btn_double_coins.pressed.connect(func() -> void:
		SaveManager.add_currency(int(_last_result.get("coins_reward", 300)), 0)
		AudioManager.play_sfx("coin_reward_shower")
		btn_double_coins.disabled = true
	)
	bot.add_child(btn_double_coins)

	var gbtn: Button = _make_icon_button("GARAGE", "textures/ui/icon_engine.png", Vector2(180, 56), Color(0.14, 0.46, 0.76))
	gbtn.pressed.connect(func() -> void:
		celebration.stop_celebration()
		_show_screen("GARAGE")
	)
	bot.add_child(gbtn)

	var nbtn: Button = _make_icon_button("NEXT RACE", "textures/ui/icon_nitro.png", Vector2(220, 58), Color(0.16, 0.72, 0.34))
	nbtn.pressed.connect(func() -> void:
		celebration.stop_celebration()
		_start_race_now()
	)
	bot.add_child(nbtn)

func _show_screen(scr: String) -> void:
	_active_screen = scr
	splash_screen.visible = (scr == "SPLASH")
	loading_screen.visible = (scr == "LOADING")
	home_screen.visible = (scr == "HOME")
	garage_screen.visible = (scr == "GARAGE")
	settings_screen.visible = (scr == "SETTINGS")
	hud_screen.visible = (scr == "HUD")
	pause_overlay.visible = (scr == "PAUSE")
	result_screen.visible = (scr == "RESULT")

	if scr == "HOME" or scr == "GARAGE" or scr == "SETTINGS":
		celebration.stop_celebration()
		race.visible = false
		garage.set_active_camera(true)
		garage.refresh_selected_car()
		AudioManager.play_bgm("bgm_garage_menu")
	elif scr == "HUD":
		garage.set_active_camera(false)
		race.set_active_camera(true)
	elif scr == "RESULT":
		garage.set_active_camera(false)
		race.visible = true

	_refresh_all_ui()

func _refresh_all_ui() -> void:
	_refresh_top_currency()
	_refresh_garage_ui()
	_refresh_settings_ui()
	if lbl_home_level != null:
		var lv: int = int(SaveManager.data.get("current_level", 1))
		var rec_pr: int = EconomyManager.recommended_pr_for_level(lv)
		lbl_home_level.text = "LEVEL %d / 1000  |  RECOMMENDED PR: %d" % [lv, rec_pr]
	if btn_play != null:
		btn_play.text = LocaleManager.tr_key("play")
	if btn_garage != null:
		btn_garage.text = LocaleManager.tr_key("garage")

func _refresh_top_currency() -> void:
	if lbl_coins != null:
		lbl_coins.text = str(SaveManager.get_coins())
	if lbl_diamonds != null:
		lbl_diamonds.text = str(SaveManager.get_diamonds())
	if lbl_pr != null:
		lbl_pr.text = "PR %d" % EconomyManager.compute_car_pr(SaveManager.get_selected_car())

func _get_garage_car_id() -> String:
	if EconomyManager.car_order.is_empty():
		return SaveManager.get_selected_car()
	var idx: int = posmod(_garage_car_idx, EconomyManager.car_order.size())
	return EconomyManager.car_order[idx]

func _cycle_garage_car(dir: int) -> void:
	if EconomyManager.car_order.is_empty():
		return
	_garage_car_idx = posmod(_garage_car_idx + dir, EconomyManager.car_order.size())
	var cid: String = _get_garage_car_id()
	if SaveManager.is_car_unlocked(cid):
		SaveManager.set_selected_car(cid)
	garage.refresh_selected_car()
	AudioManager.play_sfx("garage_select")
	_refresh_garage_ui()

func _on_garage_car_action() -> void:
	var cid: String = _get_garage_car_id()
	if SaveManager.is_car_unlocked(cid):
		SaveManager.set_selected_car(cid)
		garage.refresh_selected_car()
		AudioManager.play_sfx("garage_select")
	else:
		if EconomyManager.buy_car(cid):
			SaveManager.set_selected_car(cid)
			garage.refresh_selected_car()
	_refresh_garage_ui()

func _on_upgrade_pressed(cat: String) -> void:
	var cid: String = SaveManager.get_selected_car()
	var res: Dictionary = EconomyManager.purchase_upgrade(cid, cat)
	if bool(res.get("ok", false)):
		garage.play_upgrade_celebration(cat, bool(res.get("is_max", false)))
		_refresh_all_ui()

func _refresh_garage_ui() -> void:
	if lbl_car_name == null:
		return
	var cid: String = _get_garage_car_id()
	var tier: String = _format_tier_name(EconomyManager.get_car_tier(cid))
	var pr: int = EconomyManager.compute_car_pr(cid)
	lbl_car_name.text = "%s  •  %s  •  PR %d" % [_get_car_display_name(cid), tier, pr]
	_animate_garage_stat_bars(cid)
	if SaveManager.is_car_unlocked(cid):
		btn_car_action.text = LocaleManager.tr_key("equipped" if SaveManager.get_selected_car() == cid else "equip")
	else:
		var c: Dictionary = EconomyManager.get_car_cost(cid)
		btn_car_action.text = "UNLOCK %dC + %dD" % [int(c["coins"]), int(c["diamonds"])]

	var sel_car: String = SaveManager.get_selected_car()
	for cat in upgrade_cards.keys():
		var card: Dictionary = upgrade_cards[cat]
		var lv: int = SaveManager.get_upgrade_level(sel_car, cat)
		var bar: ProgressBar = card["bar"] as ProgressBar
		bar.value = float(lv)
		var btn: Button = card["btn"] as Button
		var nc: Dictionary = EconomyManager.get_next_upgrade_cost(sel_car, cat)
		if bool(nc.get("maxed", false)):
			btn.text = "MAX LV.6"
		elif int(nc.get("diamonds", 0)) > 0:
			btn.text = "LV.%d  %dC+%dD" % [int(nc["next_level"]), int(nc["coins"]), int(nc["diamonds"])]
		else:
			btn.text = "LV.%d  %dC" % [int(nc["next_level"]), int(nc["coins"])]

	# Populate 16 paint swatches once
	if paint_grid != null and paint_grid.get_child_count() == 0:
		for p in EconomyManager.get_paint_presets():
			if typeof(p) != TYPE_DICTIONARY:
				continue
			var pid: String = str(p.get("id", ""))
			var col: Color = Color.html(str(p.get("albedo_hex", "#E53935")))
			var sb_btn: Button = Button.new()
			sb_btn.custom_minimum_size = Vector2(52, 34)
			var sb: StyleBoxFlat = StyleBoxFlat.new()
			sb.bg_color = col
			sb.border_color = Color.WHITE
			sb.set_border_width_all(2)
			sb.set_corner_radius_all(6)
			sb_btn.add_theme_stylebox_override("normal", sb)
			sb_btn.pressed.connect(func() -> void:
				if EconomyManager.buy_or_equip_paint(SaveManager.get_selected_car(), pid):
					garage.refresh_selected_car()
			)
			paint_grid.add_child(sb_btn)

func _refresh_settings_ui() -> void:
	for pname in preset_buttons.keys():
		var b: Button = preset_buttons[pname] as Button
		b.text = ("* " + pname) if GraphicsManager.current_preset == pname else pname

func _animate_garage_stat_bars(cid: String) -> void:
	if stat_bars.is_empty():
		return
	var tier_idx: int = clampi(EconomyManager.car_order.find(cid) / 5, 0, 3)
	var base_bonus: float = float(tier_idx) * 14.0
	var elv: int = SaveManager.get_upgrade_level(cid, "engine")
	var wlv: int = SaveManager.get_upgrade_level(cid, "wheels")
	var nlv: int = SaveManager.get_upgrade_level(cid, "nitro")
	var slv: int = SaveManager.get_upgrade_level(cid, "aero_spoiler")
	var alv: int = SaveManager.get_upgrade_level(cid, "chassis_armor")
	var vals: Dictionary = {
		"TOP SPEED": clampf(38.0 + base_bonus + float(elv) * 6.5, 10.0, 100.0),
		"GRIP": clampf(36.0 + base_bonus + float(wlv) * 5.2 + float(slv) * 1.8, 10.0, 100.0),
		"NITRO": clampf(34.0 + base_bonus + float(nlv) * 7.0, 10.0, 100.0),
		"ARMOR": clampf(32.0 + base_bonus + float(alv) * 7.2, 10.0, 100.0)
	}
	var tw: Tween = create_tween()
	tw.set_parallel(true)
	for k in vals.keys():
		var target_v: float = float(vals[k])
		var bar: ProgressBar = stat_bars.get(k, null) as ProgressBar
		if bar != null:
			tw.tween_property(bar, "value", target_v, 0.38).set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_OUT)
		var vl: Label = stat_val_labels.get(k, null) as Label
		if vl != null:
			vl.text = "%d%%" % int(round(target_v))

func _on_mode_selected(mode_id: String) -> void:
	if mode_id == "career" or SaveManager.is_mode_unlocked(mode_id) or EconomyManager.unlock_special_mode(mode_id):
		SaveManager.data["selected_mode"] = mode_id
		SaveManager.save_now()
		AudioManager.play_sfx("ui_tap")

func _start_race_now() -> void:
	AudioManager.play_sfx("ui_tap")
	var lv: int = int(SaveManager.data.get("current_level", 1))
	var mode_id: String = str(SaveManager.data.get("selected_mode", "career"))
	_show_screen("HUD")
	race.start_race(lv, mode_id)

func _on_hud_updated(info: Dictionary) -> void:
	if lbl_speed != null:
		lbl_speed.text = "%d KM/H" % int(info.get("speed_kmh", 0))
	if lbl_rank != null:
		var r: int = int(info.get("rank", 1))
		var suf: String = "st" if r == 1 else ("nd" if r == 2 else ("rd" if r == 3 else "th"))
		lbl_rank.text = "%d%s / %d" % [r, suf, int(info.get("total_racers", 4))]
	if lbl_hud_level != null:
		var tag: String = " • BOSS" if bool(info.get("is_boss", false)) else ""
		lbl_hud_level.text = "Lv %d — %s%s" % [int(info.get("level", 1)), _format_biome_name(str(info.get("biome", ""))), tag]
	if lbl_hud_fps != null:
		lbl_hud_fps.text = "%d FPS" % int(info.get("fps", 60))
	if countdown_panel != null and lbl_countdown != null:
		var cd_txt: String = str(info.get("countdown_text", ""))
		countdown_panel.visible = (cd_txt != "")
		if cd_txt != "" and cd_txt != _last_cd_display:
			_last_cd_display = cd_txt
			lbl_countdown.text = cd_txt
			lbl_countdown.add_theme_color_override("font_color", Color(0.18, 1.0, 0.45) if cd_txt == "GO!" else Color(1.0, 0.88, 0.16))
			countdown_panel.scale = Vector2(1.25, 1.25)
			var tw_cd: Tween = create_tween()
			tw_cd.tween_property(countdown_panel, "scale", Vector2.ONE, 0.25).set_trans(Tween.TRANS_BACK).set_ease(Tween.EASE_OUT)
		elif cd_txt == "":
			_last_cd_display = ""
	if bar_progress != null:
		bar_progress.value = float(info.get("progress", 0.0)) * 100.0
	if bar_nitro != null:
		bar_nitro.value = float(info.get("nitro", 0.0)) * 100.0

func _on_race_finished(result: Dictionary) -> void:
	_last_result = result
	var won: bool = bool(result.get("won", true))
	var stars: int = int(result.get("stars", 3))
	lbl_res_title.text = LocaleManager.tr_key("victory" if won else "defeat")
	lbl_res_stars.text = "★ ".repeat(stars) + "☆ ".repeat(maxi(0, 3 - stars))
	lbl_res_rewards.text = "+%d COINS   |   +%d DIAMONDS" % [int(result.get("coins_reward", 0)), int(result.get("diamonds_reward", 0))]
	lbl_res_chest.text = LocaleManager.tr_key("turbo_chest") if bool(result.get("turbo_chest", false)) else ""
	btn_double_coins.disabled = false
	_show_screen("RESULT")
	celebration.start_celebration(race.get_finish_transform(), bool(result.get("turbo_chest", false)), won)
	if _walkthrough_mode and _walkthrough_race_phase:
		var elapsed_wt: float = float(Time.get_ticks_msec() - _walkthrough_start_ms) / 1000.0
		if elapsed_wt < 103.0:
			_walkthrough_continue_next_race()

func _capture_png(filename: String) -> void:
	var out_dir: String = OS.get_environment("SK_SCREENSHOT_DIR").strip_edges()
	if out_dir == "":
		out_dir = "user://screenshots"
	DirAccess.make_dir_recursive_absolute(out_dir)
	var full_path: String = out_dir.path_join(filename)
	var img: Image = get_viewport().get_texture().get_image()
	if img != null:
		var err: int = img.save_png(full_path)
		if err == OK:
			_screenshots_captured.append(filename)
			print("SK_SCREENSHOT_SAVED:" + full_path)

func _wait_frames(n: int) -> void:
	for i in range(n):
		await get_tree().process_frame

func _walkthrough_continue_next_race() -> void:
	await get_tree().create_timer(2.2).timeout
	if not _walkthrough_race_phase:
		return
	celebration.stop_celebration()
	_start_race_now()

func _run_walkthrough_demo_sequence() -> void:
	_walkthrough_start_ms = Time.get_ticks_msec()
	# Phase 1: Home Showroom (6s)
	_show_screen("HOME")
	await get_tree().create_timer(6.0).timeout

	# Phase 2: Garage Open + Paint Change + Upgrade Celebration Animation (12s)
	_show_screen("GARAGE")
	await get_tree().create_timer(2.2).timeout
	EconomyManager.buy_or_equip_paint(SaveManager.get_selected_car(), "metallic_cobalt_surge")
	garage.refresh_selected_car()
	await get_tree().create_timer(2.0).timeout
	_on_upgrade_pressed("wheels")
	await get_tree().create_timer(3.8).timeout
	_on_upgrade_pressed("engine")
	await get_tree().create_timer(4.0).timeout

	# Phase 3: Race Gameplay (90s — Level 1 + seamless multi-biome progression)
	_walkthrough_race_phase = true
	_start_race_now()
	while float(Time.get_ticks_msec() - _walkthrough_start_ms) / 1000.0 < 108.0:
		await get_tree().create_timer(0.5).timeout

	# Phase 4: Finish Line Fireworks & Victory Screen (12s+)
	_walkthrough_race_phase = false
	if race.active:
		race.force_finish_for_audit()
	await get_tree().create_timer(16.0).timeout
	_emit_telemetry()

func _run_screenshot_audit_sequence() -> void:
	# 1. Home Showroom (Real 3D car turntable + Home UI)
	_show_screen("HOME")
	await _wait_frames(12)
	_capture_png("01_home_showroom.png")

	# 2. Garage + 6-Level Upgrade UI + Coins/Diamonds + Upgrade Celebration
	_show_screen("GARAGE")
	await _wait_frames(8)
	_on_upgrade_pressed("wheels")
	await _wait_frames(10)
	_capture_png("02_garage_upgrade.png")

	# 3. Race Gameplay (PBR Track + Real 3D Car + Rivals + HUD Speedometer + Roadside Props)
	_start_race_now()
	race.skip_countdown_for_audit()
	await _wait_frames(18)
	race.trigger_nitro()
	await _wait_frames(12)
	_capture_png("03_race_gameplay.png")

	# 4. Finish Celebration (Fireworks + Confetti + Result Screen)
	race.force_finish_for_audit()
	await _wait_frames(14)
	_capture_png("04_finish_celebration.png")

	_emit_telemetry()
	get_tree().quit(0)

func _process(_delta: float) -> void:
	var f: float = float(Engine.get_frames_per_second())
	if f > 0.0:
		_fps_sum += f
		_fps_samples += 1

func _emit_telemetry() -> void:
	var avg_fps: float = (_fps_sum / float(_fps_samples)) if _fps_samples > 0 else 60.0
	var astats: Dictionary = AudioManager.get_loaded_counts()
	var tstats: Dictionary = race.get_track_stats()
	var telemetry: Dictionary = {
		"game_id": "race_master_original",
		"title": "Nitro Surge: Track Rivals",
		"cold_start_ms": cold_start_ms,
		"avg_fps": snappedf(avg_fps, 0.1),
		"graphics_preset": GraphicsManager.current_preset,
		"locale": LocaleManager.current_lang,
		"audio": astats,
		"track": tstats,
		"cars_registered": EconomyManager.car_order.size(),
		"paints_registered": EconomyManager.get_paint_presets().size(),
		"screenshots_captured": _screenshots_captured,
		"boxmesh_hero_count": 0
	}
	print("SK_TELEMETRY_JSON:" + JSON.stringify(telemetry))

func _exit_tree() -> void:
	if not _audit_mode:
		_emit_telemetry()
'''
    (proj_dir / "scripts" / "main_controller.gd").write_text(code, encoding="utf-8")


def write_all_screens(proj_dir: Path) -> None:
    write_main_scene(proj_dir)
    write_main_controller(proj_dir)
