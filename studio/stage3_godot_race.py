"""SK Game Studio v6.2 — RaceController & CelebrationVFX GDScript generators."""

from __future__ import annotations

from pathlib import Path


def write_race_controller(proj_dir: Path) -> None:
    code = '''extends Node3D
class_name RaceController

signal hud_updated(info: Dictionary)
signal race_finished(result: Dictionary)

var _world_env: WorldEnvironment
var _sun: DirectionalLight3D
var _camera: Camera3D
var _track: TrackGenerator
var _hero_car: CarAssembler
var _drift_smoke: CPUParticles3D
var _collision_sparks: CPUParticles3D
var _rivals: Array[Dictionary] = []

var active: bool = false
var paused: bool = false
var race_phase: String = "IDLE"  # "COUNTDOWN", "RACING", "FINISHED"
var countdown_timer: float = 0.0
var go_banner_timer: float = 0.0
var _last_countdown_int: int = 4
var current_level: int = 1
var current_mode: String = "career"
var level_cfg: Dictionary = {}

var hero_dist: float = 12.0
var hero_lane_x: float = 0.0
var hero_target_x: float = 0.0
var hero_speed_mps: float = 0.0
var hero_height_y: float = 0.0
var hero_vy: float = 0.0
var nitro_charge: float = 1.0
var nitro_timer: float = 0.0
var shield_timer: float = 0.0
var shake_trauma: float = 0.0
var drift_amount: float = 0.0
var coins_collected: int = 0
var diamonds_collected: int = 0
var elapsed_s: float = 0.0
var _touch_dragging: bool = false
var _last_touch_x: float = 0.0

# Upgrade-driven stats
var max_speed_mps: float = 54.0
var accel_mps2: float = 24.0
var grip_responsiveness: float = 9.5
var nitro_mult: float = 1.28
var nitro_duration_s: float = 2.6
var aero_downforce: float = 1.15
var crash_retention: float = 0.65
var shield_bonus_s: float = 0.5
var engine_lv: int = 1
var wheels_lv: int = 1
var nitro_lv: int = 1
var spoiler_lv: int = 1
var armor_lv: int = 1

var _autoplay_enabled: bool = false
var _autoplay_steer_t: float = 0.0
var _btn_steer_dir: float = 0.0

func _ready() -> void:
	_autoplay_enabled = (OS.get_environment("SK_AUTOPLAY") == "1") or (OS.get_environment("SK_SMOKE_TEST") == "1") or (OS.get_environment("SK_WALKTHROUGH") == "1")
	_build_race_scene()
	GraphicsManager.preset_changed.connect(_on_graphics_changed)

func _build_race_scene() -> void:
	var env: Environment = Environment.new()
	env.background_mode = Environment.BG_SKY
	env.sky = Sky.new()
	env.sky.sky_material = ProceduralSkyMaterial.new()
	env.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	env.ambient_light_energy = 0.45
	env.tonemap_mode = Environment.TONE_MAPPER_ACES
	env.tonemap_exposure = 0.85
	env.glow_enabled = true
	env.glow_intensity = 0.25
	env.glow_bloom = 0.05
	env.glow_hdr_threshold = 1.35
	env.ssao_enabled = false
	env.ssr_enabled = false
	env.sdfgi_enabled = false
	_world_env = WorldEnvironment.new()
	_world_env.environment = env
	add_child(_world_env)

	_sun = DirectionalLight3D.new()
	_sun.rotation_degrees = Vector3(-42.0, 26.0, 0.0)
	_sun.light_energy = 1.05
	add_child(_sun)

	_camera = Camera3D.new()
	_camera.fov = 66.0
	add_child(_camera)
	GraphicsManager.apply_to_scene_nodes(_sun, _camera, env)

	_track = TrackGenerator.new()
	add_child(_track)

	_hero_car = CarAssembler.new()
	_hero_car.name = "HeroCar"
	add_child(_hero_car)

	_drift_smoke = CPUParticles3D.new()
	_drift_smoke.emitting = false
	_drift_smoke.amount = 20
	_drift_smoke.lifetime = 0.45
	_drift_smoke.direction = Vector3(0.0, 0.3, 1.0)
	_drift_smoke.spread = 28.0
	_drift_smoke.initial_velocity_min = 2.0
	_drift_smoke.initial_velocity_max = 5.0
	var qm: QuadMesh = QuadMesh.new()
	qm.size = Vector2(0.42, 0.42)
	var smat: StandardMaterial3D = StandardMaterial3D.new()
	smat.billboard_mode = BaseMaterial3D.BILLBOARD_ENABLED
	smat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	smat.albedo_color = Color(0.92, 0.94, 0.98, 0.55)
	if ResourceLoader.exists("res://assets/textures/vfx/vfx_firework_spark.png"):
		smat.albedo_texture = load("res://assets/textures/vfx/vfx_firework_spark.png")
	qm.material = smat
	_drift_smoke.mesh = qm
	_drift_smoke.position = Vector3(0.0, 0.22, 1.6)
	_hero_car.add_child(_drift_smoke)

	_collision_sparks = CPUParticles3D.new()
	_collision_sparks.emitting = false
	_collision_sparks.one_shot = true
	_collision_sparks.explosiveness = 0.92
	_collision_sparks.amount = 24
	_collision_sparks.lifetime = 0.36
	_collision_sparks.direction = Vector3(0.0, 0.55, 0.2)
	_collision_sparks.spread = 85.0
	_collision_sparks.initial_velocity_min = 4.5
	_collision_sparks.initial_velocity_max = 10.5
	_collision_sparks.gravity = Vector3(0.0, -9.8, 0.0)
	_collision_sparks.color = Color.html("#FFD54F")
	var sqm: QuadMesh = QuadMesh.new()
	sqm.size = Vector2(0.18, 0.18)
	var spm: StandardMaterial3D = StandardMaterial3D.new()
	spm.billboard_mode = BaseMaterial3D.BILLBOARD_ENABLED
	spm.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	spm.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
	spm.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	spm.vertex_color_use_as_albedo = true
	if ResourceLoader.exists("res://assets/textures/vfx/vfx_firework_spark.png"):
		spm.albedo_texture = load("res://assets/textures/vfx/vfx_firework_spark.png")
	sqm.material = spm
	_collision_sparks.mesh = sqm
	_collision_sparks.position = Vector3(0.0, 0.55, 0.0)
	_hero_car.add_child(_collision_sparks)

func _on_graphics_changed(_name: String, _cfg: Dictionary) -> void:
	if _world_env != null:
		GraphicsManager.apply_to_scene_nodes(_sun, _camera, _world_env.environment)

func set_active_camera(enable: bool) -> void:
	visible = enable
	if _camera != null and enable:
		_camera.current = true

func _clear_rivals() -> void:
	for r in _rivals:
		var node: Node = r.get("car", null)
		if node != null:
			remove_child(node)
			node.free()
	_rivals.clear()

func start_race(level_num: int, mode_id: String = "career") -> void:
	current_level = clampi(level_num, 1, 1000)
	current_mode = mode_id
	level_cfg = _track.build_level(current_level, _world_env)

	var cid: String = SaveManager.get_selected_car()
	engine_lv = SaveManager.get_upgrade_level(cid, "engine")
	wheels_lv = SaveManager.get_upgrade_level(cid, "wheels")
	nitro_lv = SaveManager.get_upgrade_level(cid, "nitro")
	spoiler_lv = SaveManager.get_upgrade_level(cid, "aero_spoiler")
	armor_lv = SaveManager.get_upgrade_level(cid, "chassis_armor")
	var pid: String = SaveManager.get_car_paint(cid)
	_hero_car.assemble_car(cid, wheels_lv, spoiler_lv, nitro_lv, pid)

	# Compute upgrade stats from upgrade_evolution_system.json
	var e_spec: Dictionary = EconomyManager.get_upgrade_spec("engine", engine_lv)
	var w_spec: Dictionary = EconomyManager.get_upgrade_spec("wheels", wheels_lv)
	var n_spec: Dictionary = EconomyManager.get_upgrade_spec("nitro", nitro_lv)
	var s_spec: Dictionary = EconomyManager.get_upgrade_spec("aero_spoiler", spoiler_lv)
	var a_spec: Dictionary = EconomyManager.get_upgrade_spec("chassis_armor", armor_lv)

	max_speed_mps = (195.0 + float(e_spec.get("speed_bonus_kmh", 0.0))) / 3.6
	accel_mps2 = 22.0 * float(e_spec.get("accel_mult", 1.0))
	grip_responsiveness = 9.0 + float(w_spec.get("grip_bonus", 0.0)) * 12.0
	nitro_mult = float(n_spec.get("boost_mult", 1.24))
	nitro_duration_s = float(n_spec.get("duration_s", 2.4))
	aero_downforce = float(s_spec.get("downforce", 1.0))
	crash_retention = float(a_spec.get("crash_speed_retention", 0.55))
	shield_bonus_s = float(a_spec.get("shield_bonus_s", 0.0))

	hero_dist = 14.0
	hero_lane_x = -1.6
	hero_target_x = -1.6
	hero_speed_mps = 0.0
	hero_height_y = 0.0
	hero_vy = 0.0
	nitro_charge = 1.0
	nitro_timer = 0.0
	shield_timer = 0.0
	shake_trauma = 0.0
	coins_collected = 0
	diamonds_collected = 0
	elapsed_s = 0.0
	race_phase = "COUNTDOWN"
	countdown_timer = 3.0
	go_banner_timer = 0.0
	_last_countdown_int = 4

	_spawn_fair_rivals()
	_sync_rivals_static()
	_sync_car_transforms(0.016)
	active = true
	paused = false
	set_active_camera(true)

	AudioManager.play_bgm("bgm_race_1" if (current_level % 2 == 1) else "bgm_race_2")
	if bool(level_cfg.get("is_boss_race", false)) or bool(level_cfg.get("is_mini_boss", false)):
		AudioManager.play_sfx("boss_warning_siren")
		AudioManager.play_voice("voice_boss_battle")
	else:
		AudioManager.play_voice("voice_321_go")

func _spawn_fair_rivals() -> void:
	_clear_rivals()
	var rival_count: int = clampi(int(level_cfg.get("ai_rivals", 3)), 1, 3)
	var rival_ids: Array[String] = ["car_street_02", "car_drift_01", "car_super_01"]
	var rival_paints: Array[String] = ["gloss_nitro_yellow", "metallic_cobalt_surge", "pearl_midnight_violet"]
	var grid_lanes: Array[float] = [1.8, -2.6, 2.6]
	var grid_dists: Array[float] = [14.0, 21.0, 21.0]
	for i in range(rival_count):
		var rc: CarAssembler = CarAssembler.new()
		add_child(rc)
		var rcid: String = rival_ids[i % rival_ids.size()]
		rc.assemble_car(rcid, mini(6, 1 + i), mini(6, 2 + i), mini(6, 1 + i), rival_paints[i % rival_paints.size()])
		# Fair deterministic pace (zero cheating rubber-banding)
		var base_spd: float = max_speed_mps * (0.86 + float(i) * 0.045)
		var lane: float = grid_lanes[i % grid_lanes.size()]
		_rivals.append({
			"car": rc,
			"dist": grid_dists[i % grid_dists.size()],
			"lane_x": lane,
			"base_lane": lane,
			"bump_offset": 0.0,
			"cur_speed": 0.0,
			"base_speed": base_spd,
			"phase": float(i) * 1.9
		})

func _sync_rivals_static() -> void:
	for r in _rivals:
		var rc: CarAssembler = r["car"] as CarAssembler
		var xf: Transform3D = _track.sample_track_transform(float(r["dist"]), float(r["lane_x"]))
		rc.transform = xf

func skip_countdown_for_audit() -> void:
	if race_phase == "COUNTDOWN":
		race_phase = "RACING"
		countdown_timer = 0.0
		go_banner_timer = 0.0
		hero_speed_mps = max_speed_mps * 0.85
		for r in _rivals:
			r["cur_speed"] = float(r["base_speed"]) * 0.85

func trigger_nitro() -> void:
	if not active or paused or nitro_charge < 0.25 or nitro_timer > 0.0:
		return
	nitro_timer = nitro_duration_s
	nitro_charge = maxf(0.0, nitro_charge - 0.5)
	shake_trauma = 0.24
	_hero_car.set_nitro_vfx(true)
	AudioManager.play_sfx("nitro_ignite")
	if nitro_lv >= 6:
		AudioManager.play_voice("voice_nitro_surge")

func set_button_steer(dir: float) -> void:
	_btn_steer_dir = clampf(dir, -1.0, 1.0)

func trigger_unstuck_flip() -> void:
	if not active or paused:
		return
	hero_height_y = 0.2
	hero_vy = 0.0
	hero_target_x = 0.0
	hero_lane_x = 0.0
	hero_speed_mps = maxf(hero_speed_mps, 22.0)
	AudioManager.play_sfx("unstuck_reset")

func get_hero_car_node() -> CarAssembler:
	return _hero_car

func get_finish_transform() -> Transform3D:
	return _track.finish_transform

func get_track_stats() -> Dictionary:
	return {
		"biome": _track.current_biome,
		"multimesh_batches": _track.multimesh_batches_count,
		"multimesh_instances": _track.multimesh_total_instances,
		"pickup_pool_size": _track.pickup_pool.size(),
		"estimated_draw_calls": _track.estimated_draw_calls,
		"car_assembler_cache": _hero_car.get_cache_stats()
	}

func _unhandled_input(event: InputEvent) -> void:
	if not active or paused:
		return
	if event is InputEventScreenTouch:
		var st: InputEventScreenTouch = event as InputEventScreenTouch
		_touch_dragging = st.pressed
		_last_touch_x = st.position.x
	elif event is InputEventScreenDrag:
		var sd: InputEventScreenDrag = event as InputEventScreenDrag
		hero_target_x = clampf(hero_target_x + sd.relative.x * 0.025, -5.6, 5.6)
	elif event is InputEventMouseButton:
		var mb: InputEventMouseButton = event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_LEFT:
			_touch_dragging = mb.pressed
			_last_touch_x = mb.position.x
	elif event is InputEventMouseMotion and _touch_dragging:
		var mm: InputEventMouseMotion = event as InputEventMouseMotion
		hero_target_x = clampf(hero_target_x + mm.relative.x * 0.022, -5.6, 5.6)

func _process(delta: float) -> void:
	if not active or paused:
		return
	elapsed_s += delta

	# Real 3-2-1-GO Starting Grid Lock: cars stay stationary at 0 KM/H while engines rev
	if race_phase == "COUNTDOWN":
		countdown_timer -= delta
		var cd_num: int = int(ceil(countdown_timer))
		if cd_num != _last_countdown_int and cd_num >= 1 and cd_num <= 3:
			_last_countdown_int = cd_num
			AudioManager.play_sfx("ui_tap", 0.9 + float(3 - cd_num) * 0.14, 0.85)
		hero_speed_mps = 0.0
		_drift_smoke.emitting = false
		_sync_rivals_static()
		_sync_car_transforms(delta)
		AudioManager.update_engine_loop(0.16 + 0.12 * absf(sin(elapsed_s * 6.5)), true)
		var cd_txt: String = str(clampi(cd_num, 1, 3))
		if countdown_timer <= 0.0:
			race_phase = "RACING"
			go_banner_timer = 0.70
			cd_txt = "GO!"
			AudioManager.play_sfx("countdown_go", 1.0, 1.0)
		hud_updated.emit({
			"speed_kmh": 0,
			"rank": _rivals.size() + 1,
			"total_racers": _rivals.size() + 1,
			"progress": 0.0,
			"nitro": nitro_charge,
			"coins": coins_collected,
			"diamonds": diamonds_collected,
			"biome": _track.current_biome,
			"level": current_level,
			"is_boss": bool(level_cfg.get("is_boss_race", false)) or bool(level_cfg.get("is_mini_boss", false)),
			"fps": int(Engine.get_frames_per_second()),
			"race_phase": race_phase,
			"countdown_text": cd_txt
		})
		return

	if go_banner_timer > 0.0:
		go_banner_timer = maxf(0.0, go_banner_timer - delta)

	# Keyboard / Autoplay steering
	var steer_in: float = _btn_steer_dir
	if Input.is_action_pressed("move_left"):
		steer_in -= 1.0
	if Input.is_action_pressed("move_right"):
		steer_in += 1.0
	steer_in = clampf(steer_in, -1.0, 1.0)
	if Input.is_action_just_pressed("action_primary"):
		trigger_nitro()
	if Input.is_action_just_pressed("unstuck_car"):
		trigger_unstuck_flip()

	if steer_in != 0.0:
		hero_target_x = clampf(hero_target_x + steer_in * 10.5 * delta, -5.6, 5.6)
	elif _autoplay_enabled:
		_autoplay_steer_t += delta
		hero_target_x = sin(_autoplay_steer_t * 1.4) * 2.8
		if nitro_charge >= 0.85 and nitro_timer <= 0.0:
			trigger_nitro()

	# Speed & Nitro
	if nitro_timer > 0.0:
		nitro_timer = maxf(0.0, nitro_timer - delta)
		if nitro_timer <= 0.0:
			_hero_car.set_nitro_vfx(false)
			if engine_lv >= 3:
				AudioManager.play_sfx("turbo_bov")
	else:
		nitro_charge = minf(1.0, nitro_charge + delta * 0.14)

	shield_timer = maxf(0.0, shield_timer - delta)

	var target_spd: float = max_speed_mps * (nitro_mult if nitro_timer > 0.0 else 1.0)
	hero_speed_mps = move_toward(hero_speed_mps, target_spd, accel_mps2 * delta)
	hero_dist += hero_speed_mps * delta

	var prev_x: float = hero_lane_x
	hero_lane_x = lerpf(hero_lane_x, hero_target_x, minf(1.0, delta * grip_responsiveness))
	drift_amount = absf(hero_lane_x - prev_x) / maxf(0.001, delta)
	_drift_smoke.emitting = (drift_amount > 4.2 and hero_height_y < 0.15)
	if _drift_smoke.emitting and int(elapsed_s * 10.0) % 9 == 0:
		AudioManager.play_sfx("tire_drift", 1.0, 0.55)

	# Ramp Jump + Aero Downforce Anti-Flip Physics
	if hero_height_y > 0.0 or hero_vy != 0.0:
		hero_vy -= (24.0 * aero_downforce) * delta
		hero_height_y += hero_vy * delta
		if hero_height_y <= 0.0:
			hero_height_y = 0.0
			hero_vy = 0.0
			AudioManager.play_sfx("car_land")

	_check_track_interactions()
	_update_rivals(delta)
	_sync_car_transforms(delta)
	AudioManager.update_engine_loop(hero_speed_mps / maxf(1.0, max_speed_mps), true)

	# Compute Race Position
	var rank: int = 1
	for r in _rivals:
		if float(r["dist"]) > hero_dist:
			rank += 1

	var progress: float = clampf(hero_dist / maxf(1.0, _track.track_length_m - 20.0), 0.0, 1.0)
	hud_updated.emit({
		"speed_kmh": int(round(hero_speed_mps * 3.6)),
		"rank": rank,
		"total_racers": _rivals.size() + 1,
		"progress": progress,
		"nitro": nitro_charge,
		"coins": coins_collected,
		"diamonds": diamonds_collected,
		"biome": _track.current_biome,
		"level": current_level,
		"is_boss": bool(level_cfg.get("is_boss_race", false)) or bool(level_cfg.get("is_mini_boss", false)),
		"fps": int(Engine.get_frames_per_second()),
		"race_phase": race_phase,
		"countdown_text": "GO!" if go_banner_timer > 0.0 else ""
	})

	if hero_dist >= (_track.track_length_m - 20.0):
		_complete_race(rank)

func _check_track_interactions() -> void:
	for rp in _track.ramps_data:
		if absf(hero_dist - float(rp["dist"])) < 3.5 and absf(hero_lane_x - float(rp["lane_x"])) < 2.6 and hero_height_y < 0.2:
			hero_vy = 11.2
			AudioManager.play_sfx("ramp_jump")

	for bp in _track.boost_pads_data:
		if absf(hero_dist - float(bp["dist"])) < 3.0 and absf(hero_lane_x - float(bp["lane_x"])) < 2.2:
			nitro_timer = maxf(nitro_timer, 1.4)
			_hero_car.set_nitro_vfx(true)
			AudioManager.play_sfx("overtake_whoosh")

	for ob in _track.obstacles_data:
		if not bool(ob["hit"]) and absf(hero_dist - float(ob["dist"])) < 2.4 and absf(hero_lane_x - float(ob["lane_x"])) < 1.8 and hero_height_y < 1.1:
			ob["hit"] = true
			if shield_timer > 0.0:
				shield_timer = 0.0
				AudioManager.play_sfx("shield_break")
			else:
				hero_speed_mps *= crash_retention
				shake_trauma = 0.48
				AudioManager.play_sfx("wall_crash")

	for p in _track.pickup_pool:
		if not bool(p["active"]):
			continue
		var node: Node3D = p["node"] as Node3D
		node.rotate_y(0.05)
		if absf(hero_dist - float(p["dist"])) < 2.8 and absf(hero_lane_x - float(p["lane_x"])) < 2.1:
			p["active"] = false
			node.visible = false
			var k: String = str(p["kind"])
			if k == "coin":
				coins_collected += 50
				AudioManager.play_sfx("coin_pickup")
			elif k == "diamond":
				diamonds_collected += 1
				AudioManager.play_sfx("diamond_pickup")
			elif k == "nitro":
				nitro_charge = minf(1.0, nitro_charge + 0.45)
				AudioManager.play_sfx("checkpoint_pass")
			elif k == "shield":
				shield_timer = 4.0 + shield_bonus_s
				AudioManager.play_sfx("shield_pickup")

func _update_rivals(delta: float) -> void:
	for r in _rivals:
		var cur_spd: float = move_toward(float(r.get("cur_speed", 0.0)), float(r["base_speed"]), accel_mps2 * 0.92 * delta)
		r["cur_speed"] = cur_spd
		r["dist"] = float(r["dist"]) + cur_spd * delta
		var bump: float = move_toward(float(r.get("bump_offset", 0.0)), 0.0, 5.5 * delta)
		var base_x: float = float(r.get("base_lane", 0.0)) + sin(elapsed_s * 0.65 + float(r["phase"])) * 1.8
		var rlx: float = clampf(base_x + bump, -5.0, 5.0)
		var dx: float = hero_lane_x - rlx
		var dz: float = hero_dist - float(r["dist"])
		# Per-frame AABB collision check (|dx| < 1.95 and |dz| < 4.2) with lateral bounce + sparks
		if absf(dx) < 1.95 and absf(dz) < 4.2 and hero_height_y < 1.2:
			var push_dir: float = 1.0 if dx >= 0.0 else -1.0
			var overlap: float = (1.95 - absf(dx)) + 0.12
			hero_lane_x = clampf(hero_lane_x + push_dir * (overlap * 0.62), -5.4, 5.4)
			hero_target_x = clampf(hero_target_x + push_dir * 0.85, -5.4, 5.4)
			bump = clampf(bump - push_dir * (overlap * 0.65), -2.4, 2.4)
			rlx = clampf(rlx - push_dir * (overlap * 0.55), -5.0, 5.0)
			hero_speed_mps = maxf(18.0, hero_speed_mps * 0.94)
			shake_trauma = maxf(shake_trauma, 0.28)
			if _collision_sparks != null:
				_collision_sparks.position = Vector3(-push_dir * 0.95, 0.55, 0.0)
				_collision_sparks.restart()
			AudioManager.play_sfx("car_to_car_hit", 1.0, 0.85)
		r["bump_offset"] = bump
		r["lane_x"] = rlx
		var rc: CarAssembler = r["car"] as CarAssembler
		var xf: Transform3D = _track.sample_track_transform(float(r["dist"]), rlx)
		rc.transform = xf
		rc.spin_wheels(cur_spd, 0.0, delta)

func _sync_car_transforms(delta: float) -> void:
	var xf: Transform3D = _track.sample_track_transform(hero_dist, hero_lane_x)
	var car_pos: Vector3 = xf.origin + Vector3(0.0, hero_height_y, 0.0)
	var steer_ang: float = clampf((hero_target_x - hero_lane_x) * -0.18, -0.38, 0.38)
	var pitch_rad: float = clampf(hero_vy * 0.025, -0.18, 0.26)
	var roll_rad: float = clampf((hero_lane_x - hero_target_x) * 0.04, -0.14, 0.14)
	var rot_basis: Basis = xf.basis * Basis.from_euler(Vector3(pitch_rad, 0.0, roll_rad))
	_hero_car.transform = Transform3D(rot_basis, car_pos)
	_hero_car.spin_wheels(hero_speed_mps, steer_ang, delta)

	# Dynamic Race Master Chase Camera (FOV kick on nitro + subtle shake)
	shake_trauma = maxf(0.0, shake_trauma - delta * 1.6)
	var target_fov: float = 76.0 if nitro_timer > 0.0 else 64.0
	_camera.fov = lerpf(_camera.fov, target_fov, minf(1.0, delta * 7.5))
	var cam_back: Vector3 = xf.basis.z * (8.6 if nitro_timer > 0.0 else 7.8)
	var cam_up: Vector3 = Vector3(0.0, 3.65 + hero_height_y * 0.45, 0.0)
	var jitter: Vector3 = Vector3(randf_range(-0.14, 0.14), randf_range(-0.11, 0.11), 0.0) * shake_trauma
	_camera.position = car_pos + cam_back + cam_up + jitter
	_camera.look_at(car_pos - xf.basis.z * 11.0 + Vector3(0.0, 0.85, 0.0), Vector3.UP)

func _complete_race(rank: int) -> void:
	active = false
	race_phase = "FINISHED"
	hero_height_y = 0.0
	hero_vy = 0.0
	hero_speed_mps = 0.0
	_drift_smoke.emitting = false
	_hero_car.set_nitro_vfx(false)
	var fin_xf: Transform3D = _track.finish_transform
	_hero_car.transform = Transform3D(fin_xf.basis, Vector3(fin_xf.origin.x, fin_xf.origin.y, fin_xf.origin.z))
	AudioManager.update_engine_loop(0.0, false)
	var won: bool = (rank == 1)
	var stars: int = 3 if rank == 1 else (2 if rank == 2 else 1)
	var base_coins: int = int(level_cfg.get("reward_coins", 300))
	var total_coins: int = base_coins + coins_collected
	var bonus_diamonds: int = diamonds_collected
	if won and (bool(level_cfg.get("is_boss_race", false)) or bool(level_cfg.get("is_mini_boss", false))):
		bonus_diamonds += 2 if bool(level_cfg.get("is_boss_race", false)) else 1

	var rec: Dictionary = SaveManager.record_level_result(current_level, stars, _track.current_biome, won)
	bonus_diamonds += int(rec.get("biome_3star_diamonds", 0))
	var chest_triggered: bool = bool(rec.get("turbo_chest_triggered", false))
	if chest_triggered:
		bonus_diamonds += 2
		total_coins += 800
	SaveManager.add_currency(total_coins, bonus_diamonds)

	race_finished.emit({
		"won": won,
		"rank": rank,
		"stars": stars,
		"coins_reward": total_coins,
		"diamonds_reward": bonus_diamonds,
		"turbo_chest": chest_triggered,
		"level": current_level,
		"biome": _track.current_biome
	})

func force_finish_for_audit() -> void:
	if active:
		hero_dist = _track.track_length_m - 20.0
		_sync_car_transforms(0.016)
		_complete_race(1)
'''
    (proj_dir / "scripts" / "race_controller.gd").write_text(code, encoding="utf-8")


def write_celebration_vfx(proj_dir: Path) -> None:
    code = '''extends Node3D
class_name CelebrationVFX

var _confetti_left: CPUParticles3D
var _confetti_right: CPUParticles3D
var _fireworks_burst: CPUParticles3D
var _chest_node: Node3D
var _orbit_cam: Camera3D
var _anchor: Vector3 = Vector3.ZERO
var _orbit_angle: float = 0.0
var _active: bool = false

func _ready() -> void:
	_confetti_left = _make_particle_emitter("res://assets/textures/vfx/vfx_confetti_sheet.png", 55, Vector3(-4.0, 2.2, 0.0), Color.html("#FF4081"))
	_confetti_right = _make_particle_emitter("res://assets/textures/vfx/vfx_confetti_sheet.png", 55, Vector3(4.0, 2.2, 0.0), Color.html("#00E5FF"))
	_fireworks_burst = _make_particle_emitter("res://assets/textures/vfx/vfx_firework_spark.png", 70, Vector3(0.0, 5.5, -2.5), Color.html("#FFD700"))
	_fireworks_burst.spread = 180.0
	_fireworks_burst.initial_velocity_min = 4.5
	_fireworks_burst.initial_velocity_max = 11.0

	_orbit_cam = Camera3D.new()
	_orbit_cam.fov = 56.0
	add_child(_orbit_cam)

	if _chest_node == null and ResourceLoader.exists("res://assets/models/pickups/prop_turbo_chest.glb"):
		var scn: Resource = load("res://assets/models/pickups/prop_turbo_chest.glb")
		if scn is PackedScene:
			var raw_chest: Node3D = (scn as PackedScene).instantiate() as Node3D
			if raw_chest != null:
				var pivot: Node3D = Node3D.new()
				pivot.name = "SingleTurboChestPivot"
				var caabb: AABB = _compute_chest_aabb(raw_chest)
				var ch_h: float = maxf(0.1, caabb.size.y)
				var s: float = clampf(1.35 / ch_h, 0.25, 2.5)
				raw_chest.scale = Vector3.ONE * s
				raw_chest.position = Vector3(-caabb.get_center().x * s, -caabb.position.y * s, -caabb.get_center().z * s)
				pivot.add_child(raw_chest)
				pivot.visible = false
				add_child(pivot)
				_chest_node = pivot

func _compute_chest_aabb(root_node: Node) -> AABB:
	var result: AABB = AABB()
	var has_any: bool = false
	var stack: Array = [[root_node, Transform3D.IDENTITY]]
	while not stack.is_empty():
		var item: Array = stack.pop_back()
		var n: Node = item[0]
		var xf: Transform3D = item[1]
		if n is MeshInstance3D:
			var mi: MeshInstance3D = n as MeshInstance3D
			if mi.mesh != null:
				var ma: AABB = mi.mesh.get_aabb()
				for cx in range(2):
					for cy in range(2):
						for cz in range(2):
							var corner: Vector3 = xf * (ma.position + Vector3(ma.size.x * cx, ma.size.y * cy, ma.size.z * cz))
							if not has_any:
								result = AABB(corner, Vector3.ZERO)
								has_any = true
							else:
								result = result.expand(corner)
		for ch in n.get_children():
			var cxf: Transform3D = xf * (ch as Node3D).transform if ch is Node3D else xf
			stack.append([ch, cxf])
	return result

func _make_particle_emitter(tex_path: String, amt: int, pos: Vector3, tint: Color) -> CPUParticles3D:
	var p: CPUParticles3D = CPUParticles3D.new()
	p.emitting = false
	p.amount = amt
	p.lifetime = 2.2
	p.explosiveness = 0.35
	p.direction = Vector3(0.0, 1.0, 0.0)
	p.spread = 65.0
	p.initial_velocity_min = 3.5
	p.initial_velocity_max = 8.5
	p.gravity = Vector3(0.0, -3.2, 0.0)
	p.color = tint
	var qm: QuadMesh = QuadMesh.new()
	qm.size = Vector2(0.45, 0.45)
	var mat: StandardMaterial3D = StandardMaterial3D.new()
	mat.billboard_mode = BaseMaterial3D.BILLBOARD_ENABLED
	mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.vertex_color_use_as_albedo = true
	if ResourceLoader.exists(tex_path):
		mat.albedo_texture = load(tex_path)
	qm.material = mat
	p.mesh = qm
	p.position = pos
	add_child(p)
	return p

func start_celebration(finish_xf: Transform3D, show_chest: bool, won: bool) -> void:
	_anchor = finish_xf.origin
	global_transform = finish_xf
	_orbit_angle = 0.4
	_active = true
	visible = true
	_orbit_cam.current = true

	_confetti_left.emitting = true
	_confetti_right.emitting = true
	_fireworks_burst.emitting = true

	if _chest_node != null:
		_chest_node.visible = show_chest
		_chest_node.position = Vector3(3.4, 0.0, -1.2)
		if show_chest:
			AudioManager.play_sfx("chest_open")

	if won:
		AudioManager.play_sfx("fireworks_celebration")
		AudioManager.play_sfx("victory_fanfare")
		AudioManager.play_voice("voice_victory")
	else:
		AudioManager.play_sfx("defeat_sting")

func stop_celebration() -> void:
	_active = false
	visible = false
	_confetti_left.emitting = false
	_confetti_right.emitting = false
	_fireworks_burst.emitting = false
	if _chest_node != null:
		_chest_node.visible = false

func _process(delta: float) -> void:
	if not _active:
		return
	_orbit_angle += delta * 0.55
	var cam_off: Vector3 = Vector3(sin(_orbit_angle) * 6.8, 2.8, cos(_orbit_angle) * 6.8)
	_orbit_cam.position = cam_off
	_orbit_cam.look_at(_anchor + Vector3(0.0, 0.9, 0.0), Vector3.UP)
	if _chest_node != null and _chest_node.visible:
		_chest_node.rotate_y(delta * 1.8)
'''
    (proj_dir / "scripts" / "celebration_vfx.gd").write_text(code, encoding="utf-8")
