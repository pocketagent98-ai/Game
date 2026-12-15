"""SK Game Studio v6.0 — Stage 3 Godot 4.8 3D Car, Garage, Track, Race & Celebration Modules (`studio/stage3_godot_gameplay.py`).

Writes (strictly ZERO BoxMesh, ZERO runtime queue_free()):
- `scripts/car_assembler.gd`
- `scripts/garage_controller.gd`
- `scripts/track_generator.gd`
- `scripts/race_controller.gd`
- `scripts/celebration_vfx.gd`
"""

from __future__ import annotations

from pathlib import Path


def write_car_assembler(proj_dir: Path) -> None:
    code = '''extends Node3D
class_name CarAssembler

var _bridge_index: Dictionary = {}
var _rig_by_id: Dictionary = {}
var _car_scene_cache: Dictionary = {}
var _part_scene_cache: Dictionary = {}

var active_car_id: String = "car_street_01"
var active_paint_id: String = "gloss_apex_red"
var _body_root: Node3D
var _wheels_root: Node3D
var _parts_root: Node3D
var _underglow_light: OmniLight3D
var _underglow_ring: MeshInstance3D
var _underglow_mat: StandardMaterial3D
var _wheel_pivots: Array[Node3D] = []
var _front_steer_pivots: Array[Node3D] = []
var _spoiler_node: Node3D = null
var _body_meshes: Array[MeshInstance3D] = []
var _orig_surface_mats: Dictionary = {}
var _nitro_particles: CPUParticles3D
var _pulse_time: float = 0.0

func _ready() -> void:
	_load_metadata()
	_ensure_containers()

func _ensure_containers() -> void:
	if _body_root == null:
		_body_root = Node3D.new()
		_body_root.name = "BodyRoot"
		add_child(_body_root)
	if _wheels_root == null:
		_wheels_root = Node3D.new()
		_wheels_root.name = "WheelsRoot"
		add_child(_wheels_root)
	if _parts_root == null:
		_parts_root = Node3D.new()
		_parts_root.name = "PartsRoot"
		add_child(_parts_root)
	if _underglow_light == null:
		_underglow_light = OmniLight3D.new()
		_underglow_light.position = Vector3(0.0, 0.22, 0.0)
		_underglow_light.omni_range = 4.2
		_underglow_light.light_energy = 0.0
		add_child(_underglow_light)
	if _underglow_ring == null:
		_underglow_ring = MeshInstance3D.new()
		var pmesh: PlaneMesh = PlaneMesh.new()
		pmesh.size = Vector2(2.35, 4.75)
		_underglow_ring.mesh = pmesh
		_underglow_ring.position = Vector3(0.0, 0.03, 0.0)
		_underglow_mat = StandardMaterial3D.new()
		_underglow_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		_underglow_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		_underglow_mat.albedo_color = Color(0.0, 0.9, 1.0, 0.0)
		_underglow_mat.emission_enabled = true
		_underglow_mat.emission = Color(0.0, 0.9, 1.0)
		_underglow_mat.emission_energy_multiplier = 1.4
		_underglow_ring.material_override = _underglow_mat
		_underglow_ring.visible = false
		add_child(_underglow_ring)
	if _nitro_particles == null:
		_nitro_particles = CPUParticles3D.new()
		_nitro_particles.emitting = false
		_nitro_particles.amount = 24
		_nitro_particles.lifetime = 0.28
		_nitro_particles.direction = Vector3(0.0, 0.05, 1.0)
		_nitro_particles.spread = 14.0
		_nitro_particles.initial_velocity_min = 6.0
		_nitro_particles.initial_velocity_max = 12.0
		_nitro_particles.gravity = Vector3.ZERO
		var qm: QuadMesh = QuadMesh.new()
		qm.size = Vector2(0.32, 0.32)
		var pm: StandardMaterial3D = StandardMaterial3D.new()
		pm.billboard_mode = BaseMaterial3D.BILLBOARD_ENABLED
		pm.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		pm.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		pm.vertex_color_use_as_albedo = true
		if ResourceLoader.exists("res://assets/textures/vfx/vfx_firework_spark.png"):
			pm.albedo_texture = load("res://assets/textures/vfx/vfx_firework_spark.png")
		qm.material = pm
		_nitro_particles.mesh = qm
		_nitro_particles.position = Vector3(0.0, 0.32, 2.25)
		add_child(_nitro_particles)

func _load_metadata() -> void:
	if not _bridge_index.is_empty():
		return
	if FileAccess.file_exists("res://data/stage2_master_bridge.json"):
		var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://data/stage2_master_bridge.json"))
		if typeof(parsed) == TYPE_DICTIONARY:
			_bridge_index = parsed.get("asset_id_index", {})
	if FileAccess.file_exists("res://data/car_rig_audit.json"):
		var rparsed: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://data/car_rig_audit.json"))
		if typeof(rparsed) == TYPE_DICTIONARY:
			var arr: Variant = rparsed.get("cars", [])
			if typeof(arr) == TYPE_ARRAY:
				for c in arr:
					if typeof(c) == TYPE_DICTIONARY and c.has("car_id"):
						_rig_by_id[str(c["car_id"])] = c

func _load_glb_scene(res_path: String) -> PackedScene:
	if _car_scene_cache.has(res_path):
		return _car_scene_cache[res_path]
	if _part_scene_cache.has(res_path):
		return _part_scene_cache[res_path]
	if ResourceLoader.exists(res_path):
		var res: Resource = load(res_path)
		if res is PackedScene:
			if "/cars/" in res_path:
				_car_scene_cache[res_path] = res
			else:
				_part_scene_cache[res_path] = res
			return res
	return null

func _clear_children_immediate(parent_node: Node) -> void:
	if parent_node == null:
		return
	var kids: Array[Node] = parent_node.get_children()
	for k in kids:
		parent_node.remove_child(k)
		k.free()

func _collect_meshes(node: Node, out_list: Array[MeshInstance3D]) -> void:
	if node is MeshInstance3D:
		out_list.append(node)
	for child in node.get_children():
		_collect_meshes(child, out_list)

func _hide_original_wheels(node: Node, wheel_names: Array) -> void:
	if wheel_names.has(node.name):
		if node is Node3D:
			(node as Node3D).visible = false
	for child in node.get_children():
		_hide_original_wheels(child, wheel_names)

func assemble_car(car_id: String, wheel_lv: int = 1, spoiler_lv: int = 1, nitro_lv: int = 1, paint_id: String = "gloss_apex_red") -> bool:
	_load_metadata()
	_ensure_containers()
	active_car_id = car_id
	active_paint_id = paint_id

	_clear_children_immediate(_body_root)
	_clear_children_immediate(_wheels_root)
	_clear_children_immediate(_parts_root)
	_wheel_pivots.clear()
	_front_steer_pivots.clear()
	_body_meshes.clear()
	_orig_surface_mats.clear()
	_spoiler_node = null

	var cars_map: Dictionary = _bridge_index.get("cars", {})
	var rel_car: String = str(cars_map.get(car_id, "models/cars/tier1_street/car_street_01.glb"))
	var car_path: String = "res://assets/" + rel_car
	var car_scene: PackedScene = _load_glb_scene(car_path)
	if car_scene == null:
		return false

	var car_inst: Node = car_scene.instantiate()
	_body_root.add_child(car_inst)

	var rig: Dictionary = _rig_by_id.get(car_id, {})
	if bool(rig.get("has_separate_wheel_nodes", false)):
		var wnames: Array = rig.get("detected_wheel_node_names", [])
		_hide_original_wheels(car_inst, wnames)

	_collect_meshes(car_inst, _body_meshes)
	for mi in _body_meshes:
		if mi != null and mi.mesh != null:
			var arr_m: Array = []
			for s in range(mi.mesh.get_surface_count()):
				var m0: Material = mi.get_active_material(s)
				if m0 == null:
					m0 = mi.mesh.surface_get_material(s)
				arr_m.append(m0)
			_orig_surface_mats[mi.get_instance_id()] = arr_m

	# Mount real Alloy Wheels (wheel_lv1..lv6) at exact rig coordinates
	var wheel_spec: Dictionary = EconomyManager.get_upgrade_spec("wheels", clampi(wheel_lv, 1, 6))
	var wheel_rel: String = str(wheel_spec.get("mesh", "models/wheels/wheel_lv1_matte_stock.glb"))
	var wheel_scene: PackedScene = _load_glb_scene("res://assets/" + wheel_rel)
	var mp: Dictionary = rig.get("mount_points", {})
	var wcoords: Dictionary = mp.get("wheels", {
		"front_left": [-0.84, 0.34, -1.34],
		"front_right": [0.84, 0.34, -1.34],
		"rear_left": [-0.84, 0.34, 1.34],
		"rear_right": [0.84, 0.34, 1.34]
	})
	var target_r: float = float(mp.get("wheel_radius_m", 0.34))
	var w_scale: float = clampf(target_r / 0.34, 0.78, 1.25)

	if wheel_scene != null:
		for wkey in ["front_left", "front_right", "rear_left", "rear_right"]:
			var arr: Array = wcoords.get(wkey, [0.0, 0.34, 0.0])
			var steer_piv: Node3D = Node3D.new()
			steer_piv.name = "Steer_" + wkey
			steer_piv.position = Vector3(float(arr[0]), float(arr[1]), float(arr[2]))
			_wheels_root.add_child(steer_piv)
			if wkey.begins_with("front"):
				_front_steer_pivots.append(steer_piv)

			var spin_piv: Node3D = Node3D.new()
			spin_piv.name = "Spin_" + wkey
			steer_piv.add_child(spin_piv)
			_wheel_pivots.append(spin_piv)

			var w_inst: Node3D = wheel_scene.instantiate() as Node3D
			if w_inst != null:
				w_inst.scale = Vector3.ONE * w_scale
				if wkey.ends_with("right"):
					w_inst.rotation_degrees.y = 180.0
				spin_piv.add_child(w_inst)

	# Mount Spoiler at spoiler_mount
	var sp_spec: Dictionary = EconomyManager.get_upgrade_spec("aero_spoiler", clampi(spoiler_lv, 1, 6))
	var sp_mesh_val: Variant = sp_spec.get("mesh", null)
	if typeof(sp_mesh_val) == TYPE_STRING and str(sp_mesh_val) != "":
		var sp_scene: PackedScene = _load_glb_scene("res://assets/" + str(sp_mesh_val))
		if sp_scene != null:
			var sp_inst: Node3D = sp_scene.instantiate() as Node3D
			if sp_inst != null:
				var sp_pos: Array = mp.get("spoiler_mount", [0.0, 0.96, 1.92])
				sp_inst.position = Vector3(float(sp_pos[0]), float(sp_pos[1]), float(sp_pos[2]))
				_parts_root.add_child(sp_inst)
				_spoiler_node = sp_inst

	# Mount Nitro Booster at exhaust_mounts
	var ni_spec: Dictionary = EconomyManager.get_upgrade_spec("nitro", clampi(nitro_lv, 1, 6))
	var ni_mesh_val: Variant = ni_spec.get("mesh", null)
	var ex_map: Dictionary = mp.get("exhaust_mounts", {"left": [-0.42, 0.25, 2.2], "right": [0.42, 0.25, 2.2]})
	if typeof(ni_mesh_val) == TYPE_STRING and str(ni_mesh_val) != "":
		var ni_scene: PackedScene = _load_glb_scene("res://assets/" + str(ni_mesh_val))
		if ni_scene != null:
			for side_k in ["left", "right"]:
				var epos: Array = ex_map.get(side_k, [0.0, 0.25, 2.2])
				var bi: Node3D = ni_scene.instantiate() as Node3D
				if bi != null:
					bi.position = Vector3(float(epos[0]), float(epos[1]), float(epos[2]))
					bi.scale = Vector3.ONE * 0.72
					_parts_root.add_child(bi)

	var flame_hex: String = str(ni_spec.get("flame_color", "#FF9800"))
	_nitro_particles.color = Color.html(flame_hex)

	apply_paint_preset(paint_id)
	return true

func apply_paint_preset(paint_id: String) -> void:
	active_paint_id = paint_id
	var preset: Dictionary = EconomyManager.get_paint_preset(paint_id)
	if preset.is_empty():
		return

	var gcfg: Dictionary = GraphicsManager.get_current_config()
	var allow_cc: bool = bool(gcfg.get("clearcoat_enabled", true))
	var albedo_col: Color = Color.html(str(preset.get("albedo_hex", "#E53935")))
	var met: float = float(preset.get("metallic", 0.2))
	var rgh: float = float(preset.get("roughness", 0.22))
	var cc: float = float(preset.get("clearcoat", 0.6))
	var cc_rgh: float = float(preset.get("clearcoat_roughness", 0.1))
	var em_val: Variant = preset.get("emission_hex", null)
	var em_e: float = float(preset.get("emission_energy", 0.0))

	for mi in _body_meshes:
		if mi == null or not mi.visible or mi.mesh == null:
			continue
		var nlow: String = mi.name.to_lower()
		if "wheel" in nlow or "tire" in nlow or "tyre" in nlow or "glass" in nlow or "window" in nlow or "windshield" in nlow or "light" in nlow or "lamp" in nlow or "grille" in nlow or "grill" in nlow or "interior" in nlow or "brake" in nlow or "caliper" in nlow or "rim" in nlow:
			continue
		mi.material_override = null
		var orig_arr: Array = _orig_surface_mats.get(mi.get_instance_id(), [])
		var scount: int = mi.mesh.get_surface_count()
		for s in range(scount):
			var base_mat: Material = orig_arr[s] if s < orig_arr.size() else mi.get_active_material(s)
			var mname: String = base_mat.resource_name.to_lower() if base_mat != null else ""
			if "glass" in mname or "window" in mname or "windshield" in mname or "light" in mname or "lamp" in mname or "headlight" in mname or "taillight" in mname or "tire" in mname or "tyre" in mname or "rubber" in mname or "wheel" in mname or "rim" in mname or "chrome" in mname or "grille" in mname or "interior" in mname or "black" in mname or "plastic" in mname or "carbon" in mname:
				continue
			var dup_mat: StandardMaterial3D
			if base_mat is StandardMaterial3D:
				dup_mat = (base_mat as StandardMaterial3D).duplicate() as StandardMaterial3D
			else:
				dup_mat = StandardMaterial3D.new()
			if dup_mat.albedo_texture != null:
				# Preserve original Sketchfab texture (headlights/grille/details) with clean body tint
				dup_mat.albedo_color = Color.WHITE.lerp(albedo_col, 0.42)
			else:
				dup_mat.albedo_color = albedo_col
			dup_mat.metallic = maxf(dup_mat.metallic, met)
			dup_mat.roughness = clampf(rgh, 0.08, 0.85)
			dup_mat.clearcoat_enabled = allow_cc and (cc > 0.05)
			dup_mat.clearcoat = cc
			dup_mat.clearcoat_roughness = cc_rgh
			if typeof(em_val) == TYPE_STRING and str(em_val) != "" and em_e > 0.0:
				dup_mat.emission_enabled = true
				dup_mat.emission = Color.html(str(em_val))
				dup_mat.emission_energy_multiplier = em_e * (0.55 if dup_mat.albedo_texture != null else 1.0)
			mi.set_surface_override_material(s, dup_mat)

	var ug_val: Variant = preset.get("underglow_hex", null)
	if typeof(ug_val) == TYPE_STRING and str(ug_val) != "":
		var ug_col: Color = Color.html(str(ug_val))
		_underglow_light.light_color = ug_col
		_underglow_light.light_energy = 1.65
		_underglow_mat.albedo_color = Color(ug_col.r, ug_col.g, ug_col.b, 0.38)
		_underglow_mat.emission = ug_col
		_underglow_ring.visible = true
	else:
		_underglow_light.light_energy = 0.0
		_underglow_ring.visible = false

func spin_wheels(speed_mps: float, steer_angle_rad: float, delta: float) -> void:
	var spin_step: float = -(speed_mps / 0.34) * delta
	for piv in _wheel_pivots:
		if piv != null:
			piv.rotate_x(spin_step)
	for fp in _front_steer_pivots:
		if fp != null:
			fp.rotation.y = lerpf(fp.rotation.y, clampf(steer_angle_rad, -0.45, 0.45), minf(1.0, delta * 12.0))
	if _spoiler_node != null:
		var target_tilt: float = clampf((speed_mps - 25.0) * 0.008, 0.0, 0.24)
		_spoiler_node.rotation.x = lerpf(_spoiler_node.rotation.x, target_tilt, minf(1.0, delta * 8.0))

func set_nitro_vfx(active: bool) -> void:
	if _nitro_particles != null:
		_nitro_particles.emitting = active

func _process(delta: float) -> void:
	if _underglow_ring != null and _underglow_ring.visible:
		_pulse_time += delta * 4.2
		var pulse: float = 0.78 + 0.22 * sin(_pulse_time)
		_underglow_light.light_energy = 1.65 * pulse
		_underglow_mat.emission_energy_multiplier = 1.5 * pulse

func get_cache_stats() -> Dictionary:
	return {
		"car_scenes_cached": _car_scene_cache.size(),
		"part_scenes_cached": _part_scene_cache.size()
	}
'''
    (proj_dir / "scripts" / "car_assembler.gd").write_text(code, encoding="utf-8")


def write_garage_controller(proj_dir: Path) -> None:
    code = '''extends Node3D
class_name GarageController

var _turntable_pivot: Node3D
var _car_assembler: CarAssembler
var _camera: Camera3D
var _sun: DirectionalLight3D
var _world_env: WorldEnvironment
var _spark_vfx: CPUParticles3D
var _max_aura_vfx: CPUParticles3D

var _orbit_yaw: float = 0.58
var _orbit_pitch: float = -0.22
var _orbit_dist: float = 5.9
var _target_focus: Vector3 = Vector3(0.0, 0.72, 0.0)
var _dragging: bool = false
var _auto_spin: bool = true
var _celebration_active: bool = false

func _ready() -> void:
	_build_showroom_environment()
	_build_turntable_and_car()
	_build_upgrade_vfx()
	GraphicsManager.preset_changed.connect(_on_graphics_changed)
	refresh_selected_car()

func _build_showroom_environment() -> void:
	var env: Environment = Environment.new()
	var sky: Sky = Sky.new()
	var hdr_path: String = "res://assets/textures/biomes/garage_showroom/sky_1k.hdr"
	if ResourceLoader.exists(hdr_path):
		var pmat: PanoramaSkyMaterial = PanoramaSkyMaterial.new()
		pmat.panorama = load(hdr_path)
		sky.sky_material = pmat
	else:
		var smat: ProceduralSkyMaterial = ProceduralSkyMaterial.new()
		smat.sky_top_color = Color(0.06, 0.09, 0.16)
		smat.sky_horizon_color = Color(0.20, 0.28, 0.42)
		sky.sky_material = smat
	env.background_mode = Environment.BG_SKY
	env.sky = sky
	env.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	env.ambient_light_energy = 1.05
	env.tonemap_mode = Environment.TONE_MAPPER_ACES
	env.ssao_enabled = false
	env.ssr_enabled = false
	env.sdfgi_enabled = false

	_world_env = WorldEnvironment.new()
	_world_env.environment = env
	add_child(_world_env)

	_sun = DirectionalLight3D.new()
	_sun.rotation_degrees = Vector3(-48.0, 32.0, 0.0)
	_sun.light_energy = 1.55
	add_child(_sun)

	var fill_spot: SpotLight3D = SpotLight3D.new()
	fill_spot.position = Vector3(0.0, 6.2, 1.5)
	fill_spot.rotation_degrees = Vector3(-78.0, 0.0, 0.0)
	fill_spot.spot_range = 16.0
	fill_spot.spot_angle = 48.0
	fill_spot.light_energy = 2.4
	add_child(fill_spot)

	# Showroom floor with garage_showroom PBR textures
	var floor_mi: MeshInstance3D = MeshInstance3D.new()
	var pmesh: PlaneMesh = PlaneMesh.new()
	pmesh.size = Vector2(36.0, 36.0)
	floor_mi.mesh = pmesh
	var fmat: StandardMaterial3D = StandardMaterial3D.new()
	var base_dir: String = "res://assets/textures/biomes/garage_showroom/"
	if ResourceLoader.exists(base_dir + "albedo.jpg"):
		fmat.albedo_texture = load(base_dir + "albedo.jpg")
	if ResourceLoader.exists(base_dir + "normal.jpg"):
		fmat.normal_enabled = true
		fmat.normal_texture = load(base_dir + "normal.jpg")
	if ResourceLoader.exists(base_dir + "roughness.jpg"):
		fmat.roughness_texture = load(base_dir + "roughness.jpg")
	fmat.uv1_scale = Vector3(6.0, 6.0, 1.0)
	fmat.metallic = 0.25
	fmat.roughness = 0.35
	floor_mi.material_override = fmat
	add_child(floor_mi)

	_camera = Camera3D.new()
	_camera.fov = 52.0
	add_child(_camera)
	GraphicsManager.apply_to_scene_nodes(_sun, _camera, env)

func _build_turntable_and_car() -> void:
	_turntable_pivot = Node3D.new()
	_turntable_pivot.name = "TurntablePivot"
	add_child(_turntable_pivot)

	var tt_path: String = "res://assets/models/props/garage_turntable.glb"
	if ResourceLoader.exists(tt_path):
		var tt_scn: Resource = load(tt_path)
		if tt_scn is PackedScene:
			var tt_inst: Node3D = (tt_scn as PackedScene).instantiate() as Node3D
			if tt_inst != null:
				tt_inst.position = Vector3(0.0, 0.0, 0.0)
				_turntable_pivot.add_child(tt_inst)

	_car_assembler = CarAssembler.new()
	_car_assembler.position = Vector3(0.0, 0.16, 0.0)
	_turntable_pivot.add_child(_car_assembler)

func _build_upgrade_vfx() -> void:
	_spark_vfx = CPUParticles3D.new()
	_spark_vfx.emitting = false
	_spark_vfx.one_shot = true
	_spark_vfx.amount = 36
	_spark_vfx.lifetime = 0.65
	_spark_vfx.explosiveness = 0.9
	_spark_vfx.spread = 180.0
	_spark_vfx.initial_velocity_min = 3.2
	_spark_vfx.initial_velocity_max = 8.4
	_spark_vfx.color = Color.html("#FFD700")
	var qm: QuadMesh = QuadMesh.new()
	qm.size = Vector2(0.28, 0.28)
	var pm: StandardMaterial3D = StandardMaterial3D.new()
	pm.billboard_mode = BaseMaterial3D.BILLBOARD_ENABLED
	pm.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	pm.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	pm.vertex_color_use_as_albedo = true
	if ResourceLoader.exists("res://assets/textures/vfx/vfx_firework_spark.png"):
		pm.albedo_texture = load("res://assets/textures/vfx/vfx_firework_spark.png")
	qm.material = pm
	_spark_vfx.mesh = qm
	_spark_vfx.position = Vector3(0.0, 0.95, 0.0)
	add_child(_spark_vfx)

	_max_aura_vfx = CPUParticles3D.new()
	_max_aura_vfx.emitting = false
	_max_aura_vfx.one_shot = true
	_max_aura_vfx.amount = 48
	_max_aura_vfx.lifetime = 1.15
	_max_aura_vfx.explosiveness = 0.78
	_max_aura_vfx.direction = Vector3(0.0, 1.0, 0.0)
	_max_aura_vfx.spread = 65.0
	_max_aura_vfx.initial_velocity_min = 4.0
	_max_aura_vfx.initial_velocity_max = 9.5
	_max_aura_vfx.color = Color.html("#FFE066")
	var qm2: QuadMesh = QuadMesh.new()
	qm2.size = Vector2(0.32, 0.32)
	var pm2: StandardMaterial3D = StandardMaterial3D.new()
	pm2.billboard_mode = BaseMaterial3D.BILLBOARD_ENABLED
	pm2.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	pm2.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	pm2.vertex_color_use_as_albedo = true
	if ResourceLoader.exists("res://assets/textures/vfx/vfx_confetti_sheet.png"):
		pm2.albedo_texture = load("res://assets/textures/vfx/vfx_confetti_sheet.png")
	qm2.material = pm2
	_max_aura_vfx.mesh = qm2
	_max_aura_vfx.position = Vector3(0.0, 0.65, 0.0)
	add_child(_max_aura_vfx)

func _on_graphics_changed(_name: String, _cfg: Dictionary) -> void:
	if _world_env != null:
		GraphicsManager.apply_to_scene_nodes(_sun, _camera, _world_env.environment)
	refresh_selected_car()

func set_active_camera(enable: bool) -> void:
	visible = enable
	if _camera != null and enable:
		_camera.current = true

func refresh_selected_car() -> void:
	if _car_assembler == null:
		return
	var cid: String = SaveManager.get_selected_car()
	var wlv: int = SaveManager.get_upgrade_level(cid, "wheels")
	var slv: int = SaveManager.get_upgrade_level(cid, "aero_spoiler")
	var nlv: int = SaveManager.get_upgrade_level(cid, "nitro")
	var pid: String = SaveManager.get_car_paint(cid)
	_car_assembler.assemble_car(cid, wlv, slv, nlv, pid)

func play_upgrade_celebration(category: String, is_max_lv6: bool) -> void:
	refresh_selected_car()
	_celebration_active = true
	_spark_vfx.restart()
	if is_max_lv6:
		_max_aura_vfx.restart()

	var focus_target: Vector3 = Vector3(0.0, 0.72, 0.0)
	var target_yaw: float = _orbit_yaw + 0.25
	if category == "wheels":
		focus_target = Vector3(-0.75, 0.42, -1.1)
		target_yaw = -0.85
	elif category == "aero_spoiler" or category == "nitro":
		focus_target = Vector3(0.0, 0.82, 1.55)
		target_yaw = 2.65
	elif category == "engine":
		focus_target = Vector3(0.0, 0.78, -1.35)
		target_yaw = 0.42

	var tw: Tween = create_tween()
	tw.set_parallel(true)
	tw.tween_property(self, "_orbit_dist", 4.45, 0.30).set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_OUT)
	tw.tween_property(self, "_orbit_yaw", target_yaw, 0.35).set_trans(Tween.TRANS_SINE)
	tw.tween_property(self, "_target_focus", focus_target, 0.30)
	if _camera != null:
		tw.tween_property(_camera, "fov", 44.5, 0.30)

	# Car suspension bounce Tween (-0.09m drop -> +0.14m rebound -> 0.16m rest)
	var bounce: Tween = create_tween()
	bounce.tween_property(_car_assembler, "position:y", 0.07, 0.11).set_trans(Tween.TRANS_QUAD)
	bounce.tween_property(_car_assembler, "position:y", 0.30, 0.15).set_trans(Tween.TRANS_BACK)
	bounce.tween_property(_car_assembler, "position:y", 0.16, 0.19).set_trans(Tween.TRANS_SINE)

	var restore: Tween = create_tween()
	restore.tween_interval(0.75)
	restore.tween_property(self, "_orbit_dist", 5.9, 0.45).set_trans(Tween.TRANS_SINE)
	restore.parallel().tween_property(self, "_target_focus", Vector3(0.0, 0.72, 0.0), 0.45)
	if _camera != null:
		restore.parallel().tween_property(_camera, "fov", 52.0, 0.45)
	restore.tween_callback(func() -> void: _celebration_active = false)

func _unhandled_input(event: InputEvent) -> void:
	if not visible:
		return
	if event is InputEventMouseButton:
		var mb: InputEventMouseButton = event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_LEFT:
			_dragging = mb.pressed
	elif event is InputEventMouseMotion and _dragging:
		var mm: InputEventMouseMotion = event as InputEventMouseMotion
		_orbit_yaw -= mm.relative.x * 0.008
		_orbit_pitch = clampf(_orbit_pitch - mm.relative.y * 0.005, -0.58, -0.08)
	elif event is InputEventScreenDrag:
		var sd: InputEventScreenDrag = event as InputEventScreenDrag
		_orbit_yaw -= sd.relative.x * 0.008
		_orbit_pitch = clampf(_orbit_pitch - sd.relative.y * 0.005, -0.58, -0.08)

func _process(delta: float) -> void:
	if not visible:
		return
	if _auto_spin and not _dragging and not _celebration_active:
		_orbit_yaw += delta * 0.32
	if _camera != null:
		var cx: float = sin(_orbit_yaw) * cos(_orbit_pitch) * _orbit_dist
		var cy: float = -sin(_orbit_pitch) * _orbit_dist + 1.05
		var cz: float = cos(_orbit_yaw) * cos(_orbit_pitch) * _orbit_dist
		_camera.position = _target_focus + Vector3(cx, maxf(0.85, cy), cz)
		_camera.look_at(_target_focus, Vector3.UP)
'''
    (proj_dir / "scripts" / "garage_controller.gd").write_text(code, encoding="utf-8")


def write_track_generator(proj_dir: Path) -> None:
    code = '''extends Node3D
class_name TrackGenerator

const ROAD_HALF_WIDTH: float = 7.2
const PICKUP_POOL_SIZE: int = 36

var levels_list: Array = []
var current_level_cfg: Dictionary = {}
var track_path: Path3D
var track_length_m: float = 752.0
var current_biome: String = "city_asphalt"
var finish_transform: Transform3D = Transform3D.IDENTITY

var ramps_data: Array[Dictionary] = []
var boost_pads_data: Array[Dictionary] = []
var obstacles_data: Array[Dictionary] = []
var hazards_data: Array[Dictionary] = []
var pickup_pool: Array[Dictionary] = []

var multimesh_batches_count: int = 0
var multimesh_total_instances: int = 0
var estimated_draw_calls: int = 0

var _mesh_extract_cache: Dictionary = {}
var _scene_cache: Dictionary = {}
var _track_root: Node3D
var _pool_root: Node3D

func _ready() -> void:
	_load_levels_json()
	_track_root = Node3D.new()
	_track_root.name = "TrackRoot"
	add_child(_track_root)
	_pool_root = Node3D.new()
	_pool_root.name = "PickupPoolRoot"
	add_child(_pool_root)
	_init_pickup_pool()

func _load_levels_json() -> void:
	if not levels_list.is_empty():
		return
	var p: String = "res://data/track_biomes_1000.json"
	if FileAccess.file_exists(p):
		var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(p))
		if typeof(parsed) == TYPE_DICTIONARY and typeof(parsed.get("levels", null)) == TYPE_ARRAY:
			levels_list = parsed["levels"]

func get_level_config(level_num: int) -> Dictionary:
	_load_levels_json()
	var idx: int = clampi(level_num - 1, 0, maxi(0, levels_list.size() - 1))
	if idx < levels_list.size() and typeof(levels_list[idx]) == TYPE_DICTIONARY:
		return levels_list[idx]
	return {
		"level": level_num,
		"seed": 100000 + level_num * 7919,
		"biome": "city_asphalt",
		"is_boss_race": (level_num % 10 == 0),
		"is_mini_boss": (level_num % 5 == 0 and level_num % 10 != 0),
		"recommended_tier": 1,
		"recommended_pr": EconomyManager.recommended_pr_for_level(level_num),
		"track_length_m": 760,
		"curvature": 0.28,
		"ramps": 3,
		"boost_pads": 4,
		"obstacles": 4,
		"ai_rivals": 3,
		"reward_coins": 300
	}

func _load_glb(rel_path: String) -> PackedScene:
	var full: String = "res://assets/" + rel_path
	if _scene_cache.has(full):
		return _scene_cache[full]
	if ResourceLoader.exists(full):
		var r: Resource = load(full)
		if r is PackedScene:
			_scene_cache[full] = r
			return r
	return null

func _extract_mesh_and_mat(rel_path: String) -> Dictionary:
	if _mesh_extract_cache.has(rel_path):
		return _mesh_extract_cache[rel_path]
	var scn: PackedScene = _load_glb(rel_path)
	var out: Dictionary = {"mesh": null, "mat": null}
	if scn != null:
		var inst: Node = scn.instantiate()
		var found: MeshInstance3D = _find_first_mesh(inst)
		if found != null:
			out["mesh"] = found.mesh
			out["mat"] = found.get_active_material(0)
		inst.free()
	_mesh_extract_cache[rel_path] = out
	return out

func _find_first_mesh(n: Node) -> MeshInstance3D:
	if n is MeshInstance3D and (n as MeshInstance3D).mesh != null:
		return n as MeshInstance3D
	for c in n.get_children():
		var r: MeshInstance3D = _find_first_mesh(c)
		if r != null:
			return r
	return null

func _init_pickup_pool() -> void:
	# Pre-allocate real 3D GLB pickups (ZERO runtime instantiate / queue_free)
	var kind_paths: Dictionary = {
		"coin": "models/pickups/pickup_coin.glb",
		"diamond": "models/pickups/pickup_diamond.glb",
		"nitro": "models/pickups/pickup_nitro.glb",
		"shield": "models/pickups/pickup_shield.glb"
	}
	var pattern: Array[String] = ["coin", "coin", "coin", "nitro", "coin", "shield", "coin", "diamond"]
	for i in range(PICKUP_POOL_SIZE):
		var kind: String = pattern[i % pattern.size()]
		var holder: Node3D = Node3D.new()
		holder.visible = false
		holder.position = Vector3(0.0, -40.0, 0.0)
		var scn: PackedScene = _load_glb(str(kind_paths[kind]))
		if scn != null:
			var inst: Node3D = scn.instantiate() as Node3D
			if inst != null:
				inst.scale = Vector3.ONE * (1.25 if kind == "diamond" else 1.05)
				holder.add_child(inst)
		_pool_root.add_child(holder)
		pickup_pool.append({
			"node": holder,
			"kind": kind,
			"active": false,
			"dist": 0.0,
			"lane_x": 0.0
		})

func _clear_track_root() -> void:
	if _track_root == null:
		return
	var kids: Array[Node] = _track_root.get_children()
	for k in kids:
		_track_root.remove_child(k)
		k.free()
	ramps_data.clear()
	boost_pads_data.clear()
	obstacles_data.clear()
	hazards_data.clear()
	multimesh_batches_count = 0
	multimesh_total_instances = 0
	for p in pickup_pool:
		p["active"] = false
		(p["node"] as Node3D).visible = false

func build_level(level_num: int, world_env: WorldEnvironment) -> Dictionary:
	_clear_track_root()
	current_level_cfg = get_level_config(level_num)
	current_biome = str(current_level_cfg.get("biome", "city_asphalt"))
	track_length_m = clampf(float(current_level_cfg.get("track_length_m", 752.0)), 620.0, 1450.0)
	var curv: float = clampf(float(current_level_cfg.get("curvature", 0.25)), 0.12, 0.65)
	var rng: RandomNumberGenerator = RandomNumberGenerator.new()
	rng.seed = int(current_level_cfg.get("seed", 107919))

	# 1. Apply Biome HDRI Sky
	if world_env != null and world_env.environment != null:
		var sky: Sky = Sky.new()
		var hdr_p: String = "res://assets/textures/biomes/%s/sky_1k.hdr" % current_biome
		if ResourceLoader.exists(hdr_p):
			var pmat: PanoramaSkyMaterial = PanoramaSkyMaterial.new()
			pmat.panorama = load(hdr_p)
			sky.sky_material = pmat
		else:
			sky.sky_material = ProceduralSkyMaterial.new()
		world_env.environment.sky = sky
		world_env.environment.ssao_enabled = false
		world_env.environment.ssr_enabled = false
		world_env.environment.sdfgi_enabled = false

	# 2. Build deterministic Path3D Spline
	track_path = Path3D.new()
	track_path.name = "RaceSpline"
	var curve: Curve3D = Curve3D.new()
	var seg_len: float = 36.0
	var num_pts: int = int(ceil(track_length_m / seg_len)) + 3
	var x_pos: float = 0.0
	var y_pos: float = 0.0
	for i in range(num_pts):
		var z_pos: float = -float(i) * seg_len
		if i > 2 and i < num_pts - 2:
			x_pos += sin(float(i) * 0.42 + float(level_num) * 0.7) * 14.0 * curv
			y_pos = sin(float(i) * 0.28) * 2.2 * curv
		else:
			y_pos = lerpf(y_pos, 0.0, 0.5)
		curve.add_point(Vector3(x_pos, y_pos, z_pos))
	track_path.curve = curve
	_track_root.add_child(track_path)

	# 3. Build smooth UV-mapped ArrayMesh Road Ribbon + Biome Side Terrain & Curbs
	_build_road_ribbon(curve)
	_build_side_terrain_and_curbs(curve)
	_place_road_decals(curve, rng)

	# 4. MultiMeshInstance3D Batched Roadside Props + Track Obstacles/Ramps (< 100 draw calls)
	_build_multimesh_props(curve, rng)

	# 5. Activate Pooled 3D Pickups (Coins, Rare Diamond, Nitro, Shield)
	_place_pooled_pickups(curve, rng)

	# 6. Finish Arch
	finish_transform = sample_track_transform(track_length_m - 20.0, 0.0)
	var arch_scn: PackedScene = _load_glb("models/props/prop_finish_arch.glb")
	if arch_scn != null:
		var arch: Node3D = arch_scn.instantiate() as Node3D
		if arch != null:
			arch.transform = finish_transform
			arch.scale = Vector3(1.85, 1.55, 1.4)
			_apply_material_recursive(arch, _make_prop_material("models/props/prop_finish_arch.glb"))
			_track_root.add_child(arch)

	estimated_draw_calls = 16 + multimesh_batches_count * 2
	return current_level_cfg

func sample_track_transform(dist_m: float, lateral_x: float) -> Transform3D:
	if track_path == null or track_path.curve == null:
		return Transform3D(Basis.IDENTITY, Vector3(lateral_x, 0.0, -dist_m))
	var c: Curve3D = track_path.curve
	var max_l: float = maxf(1.0, c.get_baked_length())
	var d: float = clampf(dist_m, 0.0, max_l - 0.5)
	var p0: Vector3 = c.sample_baked(d)
	var p1: Vector3 = c.sample_baked(minf(max_l, d + 1.5))
	var fwd: Vector3 = (p1 - p0).normalized()
	if fwd.length_squared() < 0.001:
		fwd = Vector3(0.0, 0.0, -1.0)
	var right: Vector3 = fwd.cross(Vector3.UP).normalized()
	if right.length_squared() < 0.001:
		right = Vector3(1.0, 0.0, 0.0)
	var up: Vector3 = right.cross(fwd).normalized()
	var basis: Basis = Basis(right, up, -fwd)
	return Transform3D(basis, p0 + right * lateral_x)

func _build_road_ribbon(curve: Curve3D) -> void:
	var st: SurfaceTool = SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var step: float = 4.0
	var total_len: float = curve.get_baked_length()
	var steps: int = int(total_len / step)
	var prev_l: Vector3 = Vector3.ZERO
	var prev_r: Vector3 = Vector3.ZERO
	var prev_v: float = 0.0

	for i in range(steps + 1):
		var d: float = minf(total_len, float(i) * step)
		var xf: Transform3D = sample_track_transform(d, 0.0)
		var left_pt: Vector3 = xf.origin - xf.basis.x * ROAD_HALF_WIDTH
		var right_pt: Vector3 = xf.origin + xf.basis.x * ROAD_HALF_WIDTH
		var v_coord: float = d / 12.0
		if i > 0:
			st.set_normal(Vector3.UP)
			st.set_uv(Vector2(0.0, prev_v))
			st.add_vertex(prev_l)
			st.set_uv(Vector2(1.0, prev_v))
			st.add_vertex(prev_r)
			st.set_uv(Vector2(1.0, v_coord))
			st.add_vertex(right_pt)

			st.set_uv(Vector2(0.0, prev_v))
			st.add_vertex(prev_l)
			st.set_uv(Vector2(1.0, v_coord))
			st.add_vertex(right_pt)
			st.set_uv(Vector2(0.0, v_coord))
			st.add_vertex(left_pt)
		prev_l = left_pt
		prev_r = right_pt
		prev_v = v_coord

	var road_mesh: ArrayMesh = st.commit()
	var mi: MeshInstance3D = MeshInstance3D.new()
	mi.name = "PBRRoadRibbon"
	mi.mesh = road_mesh
	var mat: StandardMaterial3D = StandardMaterial3D.new()
	var bdir: String = "res://assets/textures/biomes/%s/" % current_biome
	if ResourceLoader.exists(bdir + "albedo.jpg"):
		mat.albedo_texture = load(bdir + "albedo.jpg")
	if ResourceLoader.exists(bdir + "normal.jpg"):
		mat.normal_enabled = true
		mat.normal_texture = load(bdir + "normal.jpg")
	if ResourceLoader.exists(bdir + "roughness.jpg"):
		mat.roughness_texture = load(bdir + "roughness.jpg")
	mat.roughness = 0.72
	mat.metallic = 0.08
	mi.material_override = mat
	_track_root.add_child(mi)

func _build_side_terrain_and_curbs(curve: Curve3D) -> void:
	# Single ArrayMesh for biome-matched outer terrain shoulders + single ArrayMesh for raised curbs (only +2 draw calls)
	var st_ground: SurfaceTool = SurfaceTool.new()
	st_ground.begin(Mesh.PRIMITIVE_TRIANGLES)
	var st_curb: SurfaceTool = SurfaceTool.new()
	st_curb.begin(Mesh.PRIMITIVE_TRIANGLES)

	var step: float = 6.0
	var total_len: float = curve.get_baked_length()
	var steps: int = int(total_len / step)
	var curb_w: float = 0.85
	var shoulder_w: float = 52.0

	var p_li: Vector3 = Vector3.ZERO
	var p_lc: Vector3 = Vector3.ZERO
	var p_lo: Vector3 = Vector3.ZERO
	var p_ri: Vector3 = Vector3.ZERO
	var p_rc: Vector3 = Vector3.ZERO
	var p_ro: Vector3 = Vector3.ZERO
	var prev_v: float = 0.0

	for i in range(steps + 1):
		var d: float = minf(total_len, float(i) * step)
		var xf: Transform3D = sample_track_transform(d, 0.0)
		var li: Vector3 = xf.origin - xf.basis.x * ROAD_HALF_WIDTH + Vector3(0.0, 0.02, 0.0)
		var lc: Vector3 = xf.origin - xf.basis.x * (ROAD_HALF_WIDTH + curb_w) + Vector3(0.0, 0.14, 0.0)
		var lo: Vector3 = xf.origin - xf.basis.x * (ROAD_HALF_WIDTH + shoulder_w) + Vector3(0.0, -0.35, 0.0)
		var ri: Vector3 = xf.origin + xf.basis.x * ROAD_HALF_WIDTH + Vector3(0.0, 0.02, 0.0)
		var rc: Vector3 = xf.origin + xf.basis.x * (ROAD_HALF_WIDTH + curb_w) + Vector3(0.0, 0.14, 0.0)
		var ro: Vector3 = xf.origin + xf.basis.x * (ROAD_HALF_WIDTH + shoulder_w) + Vector3(0.0, -0.35, 0.0)
		var vc: float = d / 16.0
		if i > 0:
			_emit_quad(st_curb, p_lc, p_li, li, lc, prev_v, vc)
			_emit_quad(st_curb, p_ri, p_rc, rc, ri, prev_v, vc)
			_emit_quad(st_ground, p_lo, p_lc, lc, lo, prev_v, vc)
			_emit_quad(st_ground, p_rc, p_ro, ro, rc, prev_v, vc)
		p_li = li; p_lc = lc; p_lo = lo
		p_ri = ri; p_rc = rc; p_ro = ro
		prev_v = vc

	var ground_colors: Dictionary = {
		"city_asphalt": Color(0.10, 0.13, 0.20),
		"desert_dirt": Color(0.66, 0.48, 0.30),
		"sunset_highway": Color(0.32, 0.22, 0.26),
		"snow_ice": Color(0.76, 0.84, 0.94),
		"coastal_concrete": Color(0.58, 0.56, 0.46),
		"industrial_metal": Color(0.16, 0.18, 0.22)
	}
	var curb_colors: Dictionary = {
		"city_asphalt": Color(0.0, 0.88, 1.0),
		"desert_dirt": Color(1.0, 0.52, 0.12),
		"sunset_highway": Color(1.0, 0.32, 0.55),
		"snow_ice": Color(0.28, 0.86, 1.0),
		"coastal_concrete": Color(1.0, 0.82, 0.18),
		"industrial_metal": Color(1.0, 0.58, 0.08)
	}

	var g_mi: MeshInstance3D = MeshInstance3D.new()
	g_mi.name = "BiomeSideTerrain"
	g_mi.mesh = st_ground.commit()
	var g_mat: StandardMaterial3D = StandardMaterial3D.new()
	g_mat.albedo_color = ground_colors.get(current_biome, Color(0.14, 0.17, 0.24))
	var bdir: String = "res://assets/textures/biomes/%s/" % current_biome
	if ResourceLoader.exists(bdir + "albedo.jpg"):
		g_mat.albedo_texture = load(bdir + "albedo.jpg")
		g_mat.uv1_scale = Vector3(8.0, 4.0, 1.0)
	g_mat.roughness = 0.88
	g_mat.metallic = 0.05
	g_mi.material_override = g_mat
	_track_root.add_child(g_mi)

	var c_mi: MeshInstance3D = MeshInstance3D.new()
	c_mi.name = "BiomeRoadCurbs"
	c_mi.mesh = st_curb.commit()
	var c_mat: StandardMaterial3D = StandardMaterial3D.new()
	var c_col: Color = curb_colors.get(current_biome, Color(0.0, 0.88, 1.0))
	c_mat.albedo_color = c_col
	c_mat.roughness = 0.35
	c_mat.metallic = 0.35
	c_mat.emission_enabled = true
	c_mat.emission = c_col
	c_mat.emission_energy_multiplier = 0.85
	c_mi.material_override = c_mat
	_track_root.add_child(c_mi)

func _emit_quad(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, d: Vector3, v0: float, v1: float) -> void:
	st.set_normal(Vector3.UP)
	st.set_uv(Vector2(0.0, v0)); st.add_vertex(a)
	st.set_uv(Vector2(1.0, v0)); st.add_vertex(b)
	st.set_uv(Vector2(1.0, v1)); st.add_vertex(c)
	st.set_uv(Vector2(0.0, v0)); st.add_vertex(a)
	st.set_uv(Vector2(1.0, v1)); st.add_vertex(c)
	st.set_uv(Vector2(0.0, v1)); st.add_vertex(d)

func _apply_material_recursive(node: Node, mat: Material) -> void:
	if node is MeshInstance3D:
		(node as MeshInstance3D).material_override = mat
	for ch in node.get_children():
		_apply_material_recursive(ch, mat)

func _make_prop_material(rel_path: String) -> StandardMaterial3D:
	var p: String = rel_path.to_lower()
	var mat: StandardMaterial3D = StandardMaterial3D.new()
	mat.metallic = 0.35
	mat.roughness = 0.38
	var biome_neon: Dictionary = {
		"city_asphalt": Color(0.0, 0.90, 1.0),
		"desert_dirt": Color(1.0, 0.54, 0.14),
		"sunset_highway": Color(1.0, 0.25, 0.62),
		"snow_ice": Color(0.32, 0.92, 1.0),
		"coastal_concrete": Color(1.0, 0.84, 0.16),
		"industrial_metal": Color(1.0, 0.46, 0.08)
	}
	var accent: Color = biome_neon.get(current_biome, Color(0.0, 0.90, 1.0))

	if "streetlamp" in p:
		mat.albedo_color = Color(0.18, 0.22, 0.30)
		mat.metallic = 0.72
		mat.roughness = 0.25
		mat.emission_enabled = true
		mat.emission = accent.lerp(Color(1.0, 0.92, 0.65), 0.45)
		mat.emission_energy_multiplier = 1.9
	elif "led_billboard" in p:
		mat.albedo_color = Color(0.10, 0.14, 0.24)
		mat.emission_enabled = true
		mat.emission = accent
		mat.emission_energy_multiplier = 2.4
	elif "track_barrier" in p:
		mat.albedo_color = Color(0.16, 0.20, 0.28)
		mat.metallic = 0.55
		mat.roughness = 0.32
		mat.emission_enabled = true
		mat.emission = accent
		mat.emission_energy_multiplier = 1.15
	elif "neon_tunnel" in p:
		mat.albedo_color = Color(0.08, 0.10, 0.18)
		mat.metallic = 0.65
		mat.emission_enabled = true
		mat.emission = accent
		mat.emission_energy_multiplier = 2.6
	elif "finish_arch" in p:
		mat.albedo_color = Color(0.95, 0.78, 0.16)
		mat.metallic = 0.75
		mat.roughness = 0.22
		mat.emission_enabled = true
		mat.emission = Color(1.0, 0.82, 0.18)
		mat.emission_energy_multiplier = 2.1
	elif "jump_ramp" in p:
		mat.albedo_color = Color(0.96, 0.44, 0.10)
		mat.emission_enabled = true
		mat.emission = Color(1.0, 0.58, 0.12)
		mat.emission_energy_multiplier = 1.25
	elif "boost_pad" in p:
		mat.albedo_color = Color(0.05, 0.88, 1.0)
		mat.emission_enabled = true
		mat.emission = Color(0.0, 0.92, 1.0)
		mat.emission_energy_multiplier = 2.4
	elif "obstacle_cone" in p or "obstacle_spinner" in p:
		mat.albedo_color = Color(0.95, 0.18, 0.14)
		mat.emission_enabled = true
		mat.emission = Color(1.0, 0.26, 0.12)
		mat.emission_energy_multiplier = 1.35
	elif "palm_tree" in p or "pine_tree" in p:
		mat.albedo_color = Color(0.14, 0.48, 0.24) if "palm" in p else Color(0.12, 0.36, 0.22)
		mat.metallic = 0.05
		mat.roughness = 0.75
	elif "canyon_rock" in p:
		mat.albedo_color = Color(0.58, 0.36, 0.24) if current_biome != "snow_ice" else Color(0.68, 0.76, 0.86)
		mat.metallic = 0.05
		mat.roughness = 0.85
	elif "shipping_crate" in p:
		mat.albedo_color = Color(0.80, 0.34, 0.14)
		mat.metallic = 0.45
		mat.roughness = 0.48
	else:
		mat.albedo_color = accent.lerp(Color(0.25, 0.30, 0.40), 0.5)
	return mat

func _place_decal_strip(tex_rel: String, dist_m: float, lateral_x: float, size_xz: Vector2) -> void:
	var full: String = "res://assets/" + tex_rel
	if not ResourceLoader.exists(full):
		return
	var mi: MeshInstance3D = MeshInstance3D.new()
	var pm: PlaneMesh = PlaneMesh.new()
	pm.size = size_xz
	mi.mesh = pm
	var mat: StandardMaterial3D = StandardMaterial3D.new()
	mat.albedo_texture = load(full)
	mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mi.material_override = mat
	var xf: Transform3D = sample_track_transform(dist_m, lateral_x)
	mi.transform = Transform3D(xf.basis, xf.origin + Vector3(0.0, 0.06, 0.0))
	_track_root.add_child(mi)

func _place_road_decals(curve: Curve3D, rng: RandomNumberGenerator) -> void:
	# Lane markings + finish checkered + hazards (oil slick / black ice)
	var d: float = 20.0
	while d < track_length_m - 30.0:
		_place_decal_strip("textures/decals/road_lane_markings.png", d, 0.0, Vector2(ROAD_HALF_WIDTH * 1.85, 16.0))
		d += 38.0
	_place_decal_strip("textures/decals/finish_checkered.png", track_length_m - 20.0, 0.0, Vector2(ROAD_HALF_WIDTH * 1.9, 5.0))

	var haz_tex: String = "textures/decals/hazard_black_ice.png" if current_biome == "snow_ice" else "textures/decals/hazard_oil_slick.png"
	for i in range(4):
		var hd: float = rng.randf_range(110.0, track_length_m - 120.0)
		var hx: float = rng.randf_range(-4.2, 4.2)
		_place_decal_strip(haz_tex, hd, hx, Vector2(3.4, 5.2))
		hazards_data.append({"dist": hd, "lane_x": hx, "type": "ice" if current_biome == "snow_ice" else "oil"})

func _add_multimesh_batch(rel_path: String, transforms: Array[Transform3D], fallback_scale: float = 1.0) -> void:
	if transforms.is_empty():
		return
	var info: Dictionary = _extract_mesh_and_mat(rel_path)
	var mesh_res: Variant = info.get("mesh", null)
	if mesh_res == null or not (mesh_res is Mesh):
		return
	var mmi: MultiMeshInstance3D = MultiMeshInstance3D.new()
	var mm: MultiMesh = MultiMesh.new()
	mm.transform_format = MultiMesh.TRANSFORM_3D
	mm.mesh = mesh_res as Mesh
	mm.instance_count = transforms.size()
	for i in range(transforms.size()):
		var t: Transform3D = transforms[i]
		if fallback_scale != 1.0:
			t = Transform3D(t.basis.scaled(Vector3.ONE * fallback_scale), t.origin)
		mm.set_instance_transform(i, t)
	mmi.multimesh = mm
	var orig_m: Variant = info.get("mat", null)
	if orig_m is StandardMaterial3D and (orig_m as StandardMaterial3D).albedo_texture != null:
		mmi.material_override = orig_m as Material
	else:
		mmi.material_override = _make_prop_material(rel_path)
	_track_root.add_child(mmi)
	multimesh_batches_count += 1
	multimesh_total_instances += transforms.size()

func _build_multimesh_props(_curve: Curve3D, rng: RandomNumberGenerator) -> void:
	# Biome-specific roadside scenery batched in MultiMeshInstance3D
	var biome_props: Dictionary = {
		"city_asphalt": ["models/props/env/prop_streetlamp.glb", "models/props/env/prop_led_billboard.glb"],
		"desert_dirt": ["models/props/env/prop_canyon_rock.glb", "models/props/env/prop_led_billboard.glb"],
		"sunset_highway": ["models/props/env/prop_palm_tree.glb", "models/props/env/prop_streetlamp.glb"],
		"snow_ice": ["models/props/env/prop_pine_tree.glb", "models/props/env/prop_canyon_rock.glb"],
		"coastal_concrete": ["models/props/env/prop_palm_tree.glb", "models/props/env/prop_led_billboard.glb"],
		"industrial_metal": ["models/props/env/prop_shipping_crate.glb", "models/props/env/prop_neon_tunnel.glb"]
	}
	var env_pair: Array = biome_props.get(current_biome, biome_props["city_asphalt"])

	var barrier_xfs: Array[Transform3D] = []
	var prop_a_xfs: Array[Transform3D] = []
	var prop_b_xfs: Array[Transform3D] = []
	var d: float = 12.0
	var idx: int = 0
	while d < track_length_m - 10.0:
		barrier_xfs.append(sample_track_transform(d, -(ROAD_HALF_WIDTH + 0.6)))
		barrier_xfs.append(sample_track_transform(d, (ROAD_HALF_WIDTH + 0.6)))
		if idx % 2 == 0:
			prop_a_xfs.append(sample_track_transform(d, -(ROAD_HALF_WIDTH + 3.2)))
			prop_a_xfs.append(sample_track_transform(d, (ROAD_HALF_WIDTH + 3.2)))
		else:
			prop_b_xfs.append(sample_track_transform(d, -(ROAD_HALF_WIDTH + 4.4)))
			prop_b_xfs.append(sample_track_transform(d, (ROAD_HALF_WIDTH + 4.4)))
		d += 18.0
		idx += 1

	_add_multimesh_batch("models/props/prop_track_barrier.glb", barrier_xfs, 1.0)
	_add_multimesh_batch(str(env_pair[0]), prop_a_xfs, 1.25)
	_add_multimesh_batch(str(env_pair[1]), prop_b_xfs, 1.2)

	# Jump Ramps (31.3 deg), Boost Pads, Obstacles (Cones + Spinners)
	var ramp_count: int = clampi(int(current_level_cfg.get("ramps", 3)), 2, 6)
	var ramp_xfs: Array[Transform3D] = []
	for i in range(ramp_count):
		var rd: float = lerpf(100.0, track_length_m - 140.0, float(i + 1) / float(ramp_count + 1))
		var rx: float = rng.randf_range(-3.2, 3.2)
		ramp_xfs.append(sample_track_transform(rd, rx))
		ramps_data.append({"dist": rd, "lane_x": rx})
	_add_multimesh_batch("models/props/prop_jump_ramp.glb", ramp_xfs, 1.25)

	var boost_count: int = clampi(int(current_level_cfg.get("boost_pads", 4)), 3, 7)
	var boost_xfs: Array[Transform3D] = []
	for i in range(boost_count):
		var bd: float = lerpf(65.0, track_length_m - 95.0, float(i + 1) / float(boost_count + 1))
		var bx: float = rng.randf_range(-4.0, 4.0)
		boost_xfs.append(sample_track_transform(bd, bx))
		_place_decal_strip("textures/decals/boost_chevron.png", bd, bx, Vector2(2.8, 4.8))
		boost_pads_data.append({"dist": bd, "lane_x": bx})
	_add_multimesh_batch("models/props/prop_boost_pad.glb", boost_xfs, 1.15)

	var obs_count: int = clampi(int(current_level_cfg.get("obstacles", 4)), 3, 8)
	var cone_xfs: Array[Transform3D] = []
	var spin_xfs: Array[Transform3D] = []
	for i in range(obs_count):
		var od: float = lerpf(85.0, track_length_m - 110.0, float(i + 1) / float(obs_count + 1))
		var ox: float = rng.randf_range(-4.2, 4.2)
		if i % 2 == 0:
			cone_xfs.append(sample_track_transform(od, ox))
		else:
			spin_xfs.append(sample_track_transform(od, ox))
		obstacles_data.append({"dist": od, "lane_x": ox, "hit": false})
	_add_multimesh_batch("models/props/prop_obstacle_cone.glb", cone_xfs, 1.1)
	_add_multimesh_batch("models/props/prop_obstacle_spinner.glb", spin_xfs, 1.15)

func _place_pooled_pickups(_curve: Curve3D, rng: RandomNumberGenerator) -> void:
	var diamond_placed: bool = false
	var placed: int = 0
	for p in pickup_pool:
		if placed >= 26:
			break
		var kind: String = str(p["kind"])
		if kind == "diamond" and diamond_placed:
			continue
		if kind == "diamond":
			diamond_placed = true
		var pd: float = lerpf(45.0, track_length_m - 55.0, float(placed + 1) / 27.0)
		var px: float = rng.randf_range(-4.5, 4.5)
		var xf: Transform3D = sample_track_transform(pd, px)
		var node: Node3D = p["node"] as Node3D
		node.transform = Transform3D(xf.basis, xf.origin + Vector3(0.0, 0.9, 0.0))
		node.visible = true
		p["active"] = true
		p["dist"] = pd
		p["lane_x"] = px
		placed += 1
'''
    (proj_dir / "scripts" / "track_generator.gd").write_text(code, encoding="utf-8")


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
var _rivals: Array[Dictionary] = []

var active: bool = false
var paused: bool = false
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
	env.ambient_light_energy = 0.95
	env.tonemap_mode = Environment.TONE_MAPPER_ACES
	env.ssao_enabled = false
	env.ssr_enabled = false
	env.sdfgi_enabled = false
	_world_env = WorldEnvironment.new()
	_world_env.environment = env
	add_child(_world_env)

	_sun = DirectionalLight3D.new()
	_sun.rotation_degrees = Vector3(-42.0, 26.0, 0.0)
	_sun.light_energy = 1.45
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
	hero_lane_x = 0.0
	hero_target_x = 0.0
	hero_speed_mps = 24.0
	hero_height_y = 0.0
	hero_vy = 0.0
	nitro_charge = 1.0
	nitro_timer = 0.0
	shield_timer = 0.0
	shake_trauma = 0.0
	coins_collected = 0
	diamonds_collected = 0
	elapsed_s = 0.0

	_spawn_fair_rivals()
	_sync_car_transforms(0.016)
	active = true
	paused = false
	set_active_camera(true)

	AudioManager.play_bgm("bgm_race_1" if (current_level % 2 == 1) else "bgm_race_2")
	if bool(level_cfg.get("is_boss_race", false)) or bool(level_cfg.get("is_mini_boss", false)):
		AudioManager.play_sfx("boss_warning_siren")
		AudioManager.play_voice("voice_boss_battle")
	else:
		AudioManager.play_sfx("countdown_go")
		AudioManager.play_voice("voice_321_go")

func _spawn_fair_rivals() -> void:
	_clear_rivals()
	var rival_count: int = clampi(int(level_cfg.get("ai_rivals", 3)), 1, 3)
	var rival_ids: Array[String] = ["car_street_02", "car_drift_01", "car_super_01"]
	var rival_paints: Array[String] = ["gloss_nitro_yellow", "metallic_cobalt_surge", "pearl_midnight_violet"]
	for i in range(rival_count):
		var rc: CarAssembler = CarAssembler.new()
		add_child(rc)
		var rcid: String = rival_ids[i % rival_ids.size()]
		rc.assemble_car(rcid, mini(6, 1 + i), mini(6, 2 + i), mini(6, 1 + i), rival_paints[i % rival_paints.size()])
		# Fair deterministic pace (zero cheating rubber-banding)
		var base_spd: float = max_speed_mps * (0.86 + float(i) * 0.045)
		var lane: float = -3.4 + float(i) * 3.4
		_rivals.append({
			"car": rc,
			"dist": 24.0 + float(i) * 9.0,
			"lane_x": lane,
			"base_speed": base_spd,
			"phase": float(i) * 1.9
		})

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

	# Keyboard / Edge-Button / Autoplay steering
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
		"fps": int(Engine.get_frames_per_second())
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
		r["dist"] = float(r["dist"]) + float(r["base_speed"]) * delta
		var rlx: float = clampf(sin(elapsed_s * 0.75 + float(r["phase"])) * 3.6, -4.6, 4.6)
		r["lane_x"] = rlx
		var rc: CarAssembler = r["car"] as CarAssembler
		var xf: Transform3D = _track.sample_track_transform(float(r["dist"]), rlx)
		rc.transform = xf
		rc.spin_wheels(float(r["base_speed"]), 0.0, delta)
		if absf(hero_dist - float(r["dist"])) < 3.6 and absf(hero_lane_x - rlx) < 1.9:
			shake_trauma = 0.25
			AudioManager.play_sfx("car_to_car_hit")

func _sync_car_transforms(delta: float) -> void:
	var xf: Transform3D = _track.sample_track_transform(hero_dist, hero_lane_x)
	var car_pos: Vector3 = xf.origin + Vector3(0.0, hero_height_y, 0.0)
	var steer_ang: float = clampf((hero_target_x - hero_lane_x) * -0.18, -0.38, 0.38)
	var pitch_rad: float = clampf(hero_vy * 0.025, -0.18, 0.26)
	var roll_rad: float = clampf((hero_lane_x - hero_target_x) * 0.04, -0.14, 0.14)
	var rot_basis: Basis = xf.basis * Basis.from_euler(Vector3(pitch_rad, 0.0, roll_rad))
	_hero_car.transform = Transform3D(rot_basis, car_pos)
	_hero_car.spin_wheels(hero_speed_mps, steer_ang, delta)

	# Dynamic Race Master Chase Camera (elevated & pulled back so hero car bumper stays 100% clear)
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

	if ResourceLoader.exists("res://assets/models/pickups/prop_turbo_chest.glb"):
		var scn: Resource = load("res://assets/models/pickups/prop_turbo_chest.glb")
		if scn is PackedScene:
			_chest_node = (scn as PackedScene).instantiate() as Node3D
			if _chest_node != null:
				_chest_node.visible = false
				_chest_node.scale = Vector3.ONE * 1.4
				add_child(_chest_node)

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
		_chest_node.position = Vector3(2.2, 0.55, 1.2)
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


def write_all_gameplay_scripts(proj_dir: Path) -> None:
    (proj_dir / "scripts").mkdir(parents=True, exist_ok=True)
    write_car_assembler(proj_dir)
    write_garage_controller(proj_dir)
    write_track_generator(proj_dir)
    write_race_controller(proj_dir)
    write_celebration_vfx(proj_dir)
