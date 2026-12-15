"""SK Game Studio v6.2 — CarAssembler & GarageController GDScript generators."""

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
var _nitro_flame_left: MeshInstance3D
var _nitro_flame_right: MeshInstance3D
var _nitro_flame_mat: StandardMaterial3D
var _nitro_active: bool = false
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
	if _nitro_flame_mat == null:
		_nitro_flame_mat = StandardMaterial3D.new()
		_nitro_flame_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		_nitro_flame_mat.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
		_nitro_flame_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		_nitro_flame_mat.cull_mode = BaseMaterial3D.CULL_DISABLED
		_nitro_flame_mat.albedo_color = Color(1.0, 0.58, 0.10, 0.88)
		_nitro_flame_mat.emission_enabled = true
		_nitro_flame_mat.emission = Color(1.0, 0.58, 0.10)
		_nitro_flame_mat.emission_energy_multiplier = 2.6
	if _nitro_flame_left == null:
		var cone: CylinderMesh = CylinderMesh.new()
		cone.top_radius = 0.015
		cone.bottom_radius = 0.115
		cone.height = 1.25
		cone.radial_segments = 10
		_nitro_flame_left = MeshInstance3D.new()
		_nitro_flame_left.mesh = cone
		_nitro_flame_left.material_override = _nitro_flame_mat
		_nitro_flame_left.rotation_degrees = Vector3(90.0, 0.0, 0.0)
		_nitro_flame_left.position = Vector3(-0.42, 0.28, 2.55)
		_nitro_flame_left.visible = false
		add_child(_nitro_flame_left)
	if _nitro_flame_right == null:
		_nitro_flame_right = MeshInstance3D.new()
		_nitro_flame_right.mesh = _nitro_flame_left.mesh
		_nitro_flame_right.material_override = _nitro_flame_mat
		_nitro_flame_right.rotation_degrees = Vector3(90.0, 0.0, 0.0)
		_nitro_flame_right.position = Vector3(0.42, 0.28, 2.55)
		_nitro_flame_right.visible = false
		add_child(_nitro_flame_right)
	if _nitro_particles == null:
		_nitro_particles = CPUParticles3D.new()
		_nitro_particles.emitting = false
		_nitro_particles.amount = 18
		_nitro_particles.lifetime = 0.22
		_nitro_particles.direction = Vector3(0.0, 0.02, 1.0)
		_nitro_particles.spread = 8.0
		_nitro_particles.initial_velocity_min = 9.0
		_nitro_particles.initial_velocity_max = 15.0
		_nitro_particles.gravity = Vector3.ZERO
		var qm: QuadMesh = QuadMesh.new()
		qm.size = Vector2(0.14, 0.28)
		var pm: StandardMaterial3D = StandardMaterial3D.new()
		pm.billboard_mode = BaseMaterial3D.BILLBOARD_ENABLED
		pm.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		pm.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
		pm.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		pm.vertex_color_use_as_albedo = true
		if ResourceLoader.exists("res://assets/textures/vfx/vfx_firework_spark.png"):
			pm.albedo_texture = load("res://assets/textures/vfx/vfx_firework_spark.png")
		qm.material = pm
		_nitro_particles.mesh = qm
		_nitro_particles.position = Vector3(0.0, 0.28, 2.35)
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

func _compute_local_aabb(root_node: Node) -> AABB:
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
	var has_sep_wheels: bool = bool(rig.get("has_separate_wheel_nodes", false))
	var dims: Dictionary = rig.get("normalized_dimensions_m", {})
	var car_width_x: float = float(dims.get("width_x", 1.96))
	var car_length_z: float = float(dims.get("length_z", 4.40))
	if car_width_x <= 0.5 or car_length_z <= 1.0:
		var body_aabb: AABB = _compute_local_aabb(car_inst)
		if body_aabb.size.x > 0.5:
			car_width_x = body_aabb.size.x
		if body_aabb.size.z > 1.0:
			car_length_z = body_aabb.size.z
	var car_half_width: float = clampf(car_width_x * 0.5, 0.85, 1.15)
	var car_len: float = clampf(car_length_z, 3.80, 5.20)

	# Keep real fitted stock wheels at Lv 1 if car already has separate wheel nodes; replace only on upgrades (Lv 2+)
	var mount_custom_wheels: bool = (wheel_lv > 1) or (not has_sep_wheels)
	if has_sep_wheels and mount_custom_wheels:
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

	# Mount AABB-normalized Alloy Wheels (wheel_lv1..lv6) strictly inside wheel wells
	var mp: Dictionary = rig.get("mount_points", {})
	var wheel_x: float = maxf(0.55, car_half_width - 0.16)
	var wheel_y: float = 0.34
	var wheel_z: float = car_len * 0.31
	var exact_wcoords: Dictionary = {
		"front_left": Vector3(-wheel_x, wheel_y, -wheel_z),
		"front_right": Vector3(wheel_x, wheel_y, -wheel_z),
		"rear_left": Vector3(-wheel_x, wheel_y, wheel_z),
		"rear_right": Vector3(wheel_x, wheel_y, wheel_z)
	}

	if mount_custom_wheels:
		var wheel_spec: Dictionary = EconomyManager.get_upgrade_spec("wheels", clampi(wheel_lv, 1, 6))
		var wheel_rel: String = str(wheel_spec.get("mesh", "models/wheels/wheel_lv1_matte_stock.glb"))
		var wheel_scene: PackedScene = _load_glb_scene("res://assets/" + wheel_rel)
		if wheel_scene != null:
			for wkey in ["front_left", "front_right", "rear_left", "rear_right"]:
				var wpos: Vector3 = exact_wcoords[wkey]
				var steer_piv: Node3D = Node3D.new()
				steer_piv.name = "Steer_" + wkey
				steer_piv.position = wpos
				_wheels_root.add_child(steer_piv)
				if wkey.begins_with("front"):
					_front_steer_pivots.append(steer_piv)

				var spin_piv: Node3D = Node3D.new()
				spin_piv.name = "Spin_" + wkey
				steer_piv.add_child(spin_piv)
				_wheel_pivots.append(spin_piv)

				var w_inst: Node3D = wheel_scene.instantiate() as Node3D
				if w_inst != null:
					var w_aabb: AABB = _compute_local_aabb(w_inst)
					var needs_rot_y: bool = w_aabb.size.z < (w_aabb.size.x * 0.85)
					var raw_diam: float = maxf(w_aabb.size.y, w_aabb.size.x if needs_rot_y else w_aabb.size.z)
					var norm_scale: float = 0.68 / maxf(0.05, raw_diam)
					var align_piv: Node3D = Node3D.new()
					align_piv.name = "Align_" + wkey
					var base_yaw: float = 90.0 if needs_rot_y else 0.0
					if wkey.ends_with("right"):
						base_yaw += 180.0
					align_piv.rotation_degrees.y = base_yaw
					w_inst.scale = Vector3.ONE * norm_scale
					w_inst.position = -w_aabb.get_center() * norm_scale
					align_piv.add_child(w_inst)
					spin_piv.add_child(align_piv)

	# SK_WHEEL_FIT_AUDIT=1 automatic wheel-well verification
	if OS.get_environment("SK_WHEEL_FIT_AUDIT") == "1":
		var violations: int = 0
		for ch in _wheels_root.get_children():
			if ch is Node3D:
				var wp: Vector3 = (ch as Node3D).position
				if absf(wp.x) > (car_half_width + 0.005) or wp.y > 0.50 or wp.y < 0.15:
					violations += 1
					push_error("[SK_WHEEL_FIT_AUDIT] Wheel out of wheel-well bounds for %s (%s): pos=%s half_w=%.3f" % [car_id, ch.name, str(wp), car_half_width])
		if violations == 0:
			print("SK_WHEEL_FIT_AUDIT_PASS:%s:lv%d:half_w=%.3f:wx=%.3f:wy=%.3f:wz=%.3f" % [car_id, wheel_lv, car_half_width, wheel_x, wheel_y, wheel_z])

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

	var flame_col: Color = Color.html("#FF8C00")
	if nitro_lv >= 6:
		flame_col = Color.html("#D500F9").lerp(Color.html("#FFD700"), 0.38)
	elif nitro_lv == 5:
		flame_col = Color.html("#00F5FF")
	elif nitro_lv >= 3:
		flame_col = Color.html("#00A8FF")
	var ex_l: Array = ex_map.get("left", [-0.42, 0.28, car_len * 0.5])
	var ex_r: Array = ex_map.get("right", [0.42, 0.28, car_len * 0.5])
	var rear_z: float = maxf(car_len * 0.48, float(ex_l[2]))
	_nitro_flame_left.position = Vector3(float(ex_l[0]), maxf(0.22, float(ex_l[1])), rear_z + 0.56)
	_nitro_flame_right.position = Vector3(float(ex_r[0]), maxf(0.22, float(ex_r[1])), rear_z + 0.56)
	_nitro_flame_mat.albedo_color = Color(flame_col.r, flame_col.g, flame_col.b, 0.88)
	_nitro_flame_mat.emission = flame_col
	_nitro_particles.position = Vector3(0.0, maxf(0.24, float(ex_l[1])), rear_z + 0.25)
	_nitro_particles.color = flame_col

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
	_nitro_active = active
	if _nitro_particles != null:
		_nitro_particles.emitting = active
	if _nitro_flame_left != null:
		_nitro_flame_left.visible = active
	if _nitro_flame_right != null:
		_nitro_flame_right.visible = active

func _process(delta: float) -> void:
	_pulse_time += delta * 4.2
	if _underglow_ring != null and _underglow_ring.visible:
		var pulse: float = 0.78 + 0.22 * sin(_pulse_time)
		_underglow_light.light_energy = 1.65 * pulse
		_underglow_mat.emission_energy_multiplier = 1.5 * pulse
	if _nitro_active and _nitro_flame_left != null and _nitro_flame_right != null:
		var flicker: float = 0.88 + 0.26 * sin(_pulse_time * 7.5)
		var fscale: Vector3 = Vector3(1.0, flicker, 1.0)
		_nitro_flame_left.scale = fscale
		_nitro_flame_right.scale = fscale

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
	_sun.rotation_degrees = Vector3(-48.0, 32.0, 0.0)
	_sun.light_energy = 1.05
	add_child(_sun)

	var fill_spot: SpotLight3D = SpotLight3D.new()
	fill_spot.position = Vector3(0.0, 6.2, 1.5)
	fill_spot.rotation_degrees = Vector3(-78.0, 0.0, 0.0)
	fill_spot.spot_range = 16.0
	fill_spot.spot_angle = 48.0
	fill_spot.light_energy = 1.15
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
