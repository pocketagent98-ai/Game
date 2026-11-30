# E2E Playtest Flow Bot (Godot 4.8 — Fast QA + 3-Minute Showcase Walkthrough Edition)
# Walks all 8 Play Store screens: Splash -> Loading -> Home -> Settings ->
# 45-Car Garage (browse/upgrade/IAP inspect) -> Play -> Level 1 Race -> Pause -> Result.
# When STUDIO_LONG_PREVIEW=1, runs a smooth 3+ minute (200s) showcase recording with
# a lightweight preview-only banner showing each screen & button click (stripped before APK export).
extends Node

const OUTPUT_DIR := "res://../../qa_outputs"
const SCREENS_DIR := "res://../../qa_outputs/screens"

var _genre: String = "racing_3d"
var _long_preview: bool = false
var _genre_bot: Node = null
var _phase: String = "SPLASH"
var _phase_timer: float = 0.0
var _fps_samples: Array[float] = []
var _captured_screens: Dictionary = {}
var _transitions_ok: Array[String] = []
var _errors: Array[String] = []
var _start_pos: Vector3 = Vector3.ZERO
var _max_travel: float = 0.0
var _max_shocker_compression: float = 0.0
var _mid_race_ad_triggered: bool = false
var _score_start: float = 0.0
var _score_end: float = 0.0
var _finished: bool = false
var _garage_clicks: int = 0
var _banner_label: Label = null


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	_genre = OS.get_environment("STUDIO_GENRE")
	if _genre.is_empty():
		_genre = "racing_3d"
	_long_preview = (OS.get_environment("STUDIO_LONG_PREVIEW") == "1")
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(SCREENS_DIR))
	_attach_genre_bot()
	if _long_preview:
		_setup_preview_banner()
	print("[E2EBot] Initialized for genre=", _genre, " long_preview=", _long_preview)


func _setup_preview_banner() -> void:
	var layer := CanvasLayer.new()
	layer.layer = 120
	var panel := PanelContainer.new()
	panel.position = Vector2(16, 12)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.05, 0.07, 0.12, 0.78)
	style.set_corner_radius_all(8)
	style.content_margin_left = 14
	style.content_margin_right = 14
	style.content_margin_top = 6
	style.content_margin_bottom = 6
	panel.add_theme_stylebox_override("panel", style)
	_banner_label = Label.new()
	_banner_label.text = "PREVIEW | 01 Splash Screen"
	_banner_label.add_theme_font_size_override("font_size", 18)
	_banner_label.add_theme_color_override("font_color", Color(0.95, 0.98, 1.0, 1.0))
	panel.add_child(_banner_label)
	layer.add_child(panel)
	add_child(layer)


func _set_banner(msg: String) -> void:
	if _banner_label != null:
		_banner_label.text = "PREVIEW | " + msg


func _dur(fast_sec: float, long_sec: float) -> float:
	return long_sec if _long_preview else fast_sec


func _attach_genre_bot() -> void:
	var bot_map := {
		"racing_3d": "res://playtest_bots/racing_bot.gd",
		"puzzle_2d_3d": "res://playtest_bots/puzzle_bot.gd",
		"combat_tps_3d": "res://playtest_bots/combat_bot.gd",
		"endless_arcade": "res://playtest_bots/arcade_bot.gd",
	}
	var path: String = bot_map.get(_genre, "res://playtest_bots/racing_bot.gd")
	if ResourceLoader.exists(path):
		var script_res: Script = load(path)
		if script_res != null:
			_genre_bot = Node.new()
			_genre_bot.name = "ActiveGenreBot"
			_genre_bot.set_script(script_res)
			add_child(_genre_bot)


func _process(delta: float) -> void:
	if _finished:
		return
	_phase_timer += delta
	var fps := Engine.get_frames_per_second()
	if fps > 0:
		_fps_samples.append(float(fps))

	match _phase:
		"SPLASH":
			_set_banner("01 Splash Screen")
			if _phase_timer >= 0.4 and not _captured_screens.has("01_splash.png"):
				_capture_screen("01_splash.png")
			if _phase_timer >= _dur(2.0, 10.0):
				_advance_phase("LOADING")
		"LOADING":
			_set_banner("02 Loading Screen -> Initializing Assets")
			if _phase_timer >= 0.4 and not _captured_screens.has("02_loading.png"):
				_capture_screen("02_loading.png")
			if (not _long_preview and _find_button("PlayButton") != null) or _phase_timer >= _dur(2.8, 12.0):
				_advance_phase("HOME")
		"HOME":
			_set_banner("03 Home Screen -> Inspecting Menu")
			if _phase_timer >= 0.5 and not _captured_screens.has("03_home.png"):
				_capture_screen("03_home.png")
			if _phase_timer >= _dur(1.1, 18.0):
				_set_banner("03 Home Screen -> Clicking Settings")
				if _press_button("SettingsButton"):
					_advance_phase("SETTINGS")
				else:
					_advance_phase("GARAGE")
		"SETTINGS":
			_set_banner("05 Settings Modal -> Audio & Controls")
			if _phase_timer >= 0.5 and not _captured_screens.has("05_settings.png"):
				_capture_screen("05_settings.png")
			if _phase_timer >= _dur(1.0, 15.0):
				_press_button("CloseSettingsButton")
				_set_banner("03 Home Screen -> Clicking Garage")
				if _press_button("GarageButton"):
					_advance_phase("GARAGE")
				else:
					_advance_phase("START_PLAY")
		"GARAGE":
			_set_banner("04 Garage & 45-Car Showroom")
			if _phase_timer >= 0.6 and not _captured_screens.has("04_garage.png"):
				_capture_screen("04_garage.png")
			if _long_preview and _garage_clicks < 4 and _phase_timer >= (5.0 + float(_garage_clicks) * 5.0):
				_garage_clicks += 1
				_set_banner("04 Garage -> Browsing Cars & Upgrades (" + str(_garage_clicks) + "/4)")
				_press_button("NextCarButton")
				_press_button("UpgradeButton")
			if _phase_timer >= _dur(1.3, 30.0):
				_press_button("UpgradeButton")
				_press_button("BuyOrEquipButton")
				_press_button("BackButton")
				_advance_phase("START_PLAY")
		"START_PLAY":
			_set_banner("Clicking PLAY -> Loading Level 1")
			if _phase_timer >= _dur(0.4, 4.0):
				_press_button("PlayButton")
				_advance_phase("GAMEPLAY")
		"GAMEPLAY":
			_step_gameplay(delta)
			_set_banner("06 Level 1 Gameplay | Travel: " + str(snappedf(_max_travel, 0.1)) + "m | Score: " + str(int(_score_end)))
			if _phase_timer >= 2.2 and not _captured_screens.has("06_gameplay.png"):
				_capture_screen("06_gameplay.png")
			if _phase_timer >= _dur(7.0, 72.0):
				_set_banner("Clicking PAUSE")
				if _press_button("PauseButton"):
					_advance_phase("PAUSE")
				else:
					_advance_phase("TRIGGER_RESULT")
		"PAUSE":
			_set_banner("07 Pause Overlay -> Resuming Race")
			if _phase_timer >= 0.5 and not _captured_screens.has("07_pause.png"):
				_capture_screen("07_pause.png")
			if _phase_timer >= _dur(1.0, 12.0):
				_press_button("ResumeButton")
				_advance_phase("GAMEPLAY_FINAL")
		"GAMEPLAY_FINAL":
			_step_gameplay(delta)
			_set_banner("06 Level 1 Final Sprint -> Finish Line")
			if _phase_timer >= _dur(4.0, 16.0):
				_advance_phase("TRIGGER_RESULT")
		"TRIGGER_RESULT":
			var root_scene := get_tree().current_scene
			if root_scene != null and root_scene.has_method("trigger_finish"):
				root_scene.call("trigger_finish", true)
			_advance_phase("RESULT")
		"RESULT":
			_set_banner("08 Result Screen -> Coins & Rewards")
			if _phase_timer >= 0.8 and not _captured_screens.has("08_result.png"):
				_capture_screen("08_result.png")
			if _phase_timer >= _dur(1.5, 16.0):
				_press_button("RetryButton")
				_press_button("ResultHomeButton")
				_finish_and_write_telemetry()


func _step_gameplay(delta: float) -> void:
	var scene := get_tree().current_scene
	if scene == null:
		return
	if _genre_bot != null and _genre_bot.has_method("step_bot"):
		_genre_bot.call("step_bot", scene, delta)
	if scene.has_method("get_player_node"):
		var player: Variant = scene.call("get_player_node")
		if player is Node3D:
			var p3: Vector3 = (player as Node3D).global_position
			if _start_pos == Vector3.ZERO:
				_start_pos = p3
			_max_travel = maxf(_max_travel, p3.distance_to(_start_pos))
	if scene.has_method("get_shocker_compression"):
		var comp: float = absf(float(scene.call("get_shocker_compression")))
		_max_shocker_compression = maxf(_max_shocker_compression, comp)
	if scene.has_method("was_mid_race_ad_shown") and bool(scene.call("was_mid_race_ad_shown")):
		_mid_race_ad_triggered = true
		_errors.append("POLICY VIOLATION: Mid-race pop-up ad triggered during gameplay.")
	if scene.has_method("get_score"):
		var s: float = float(scene.call("get_score"))
		if _score_start == 0.0:
			_score_start = s
		_score_end = maxf(_score_end, s)


func _advance_phase(next_phase: String) -> void:
	_transitions_ok.append(_phase + "->" + next_phase)
	_phase = next_phase
	_phase_timer = 0.0


func _find_button(btn_name: String) -> BaseButton:
	var root := get_tree().root
	var node := root.find_child(btn_name, true, false)
	if node is BaseButton and (node as Control).is_visible_in_tree():
		return node as BaseButton
	return null


func _press_button(btn_name: String) -> bool:
	var btn := _find_button(btn_name)
	if btn != null and not btn.disabled:
		btn.emit_signal("pressed")
		return true
	return false


func _capture_screen(filename: String) -> void:
	var img := get_viewport().get_texture().get_image()
	if img == null:
		_errors.append("Null viewport image for " + filename)
		return
	var abs_path := ProjectSettings.globalize_path(SCREENS_DIR + "/" + filename)
	var err := img.save_png(abs_path)
	if err == OK:
		_captured_screens[filename] = abs_path
		print("[E2EBot] Captured ", filename)
	else:
		_errors.append("Failed to save " + filename + " err=" + str(err))


func _finish_and_write_telemetry() -> void:
	_finished = true
	var avg_fps := 0.0
	if _fps_samples.size() > 0:
		var total := 0.0
		for v in _fps_samples:
			total += v
		avg_fps = total / float(_fps_samples.size())

	var telemetry := {
		"boot_success": true,
		"genre": _genre,
		"long_preview": _long_preview,
		"avg_fps": snappedf(avg_fps, 0.1),
		"captured_screens": _captured_screens.keys(),
		"screens_count": _captured_screens.size(),
		"transitions": _transitions_ok,
		"player_travel_delta": snappedf(_max_travel, 0.01),
		"max_shocker_compression": snappedf(_max_shocker_compression, 0.001),
		"zero_mid_race_ads": not _mid_race_ad_triggered,
		"score_delta": snappedf(_score_end - _score_start, 0.01),
		"stuck_detected": (_max_travel < 0.05 and _score_end <= _score_start and _genre != "puzzle_2d_3d"),
		"errors": _errors,
		"zero_runtime_errors": _errors.is_empty(),
	}
	var out_path := ProjectSettings.globalize_path(OUTPUT_DIR + "/telemetry.json")
	var f := FileAccess.open(out_path, FileAccess.WRITE)
	if f != null:
		f.store_string(JSON.stringify(telemetry, "  "))
		f.close()
	print("[E2EBot] Telemetry written -> ", out_path)
	get_tree().quit(0)
