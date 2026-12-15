"""SK Game Studio v6.2 — TrackGenerator GDScript generator."""

from __future__ import annotations

from pathlib import Path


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

	# 1. Apply Clean Biome ProceduralSkyMaterial + Exposure/Glow Lock (NO photo-studio HDRI outdoors!)
	if world_env != null and world_env.environment != null:
		var biome_sky_cfg: Dictionary = {
			"city_asphalt": {"top": Color(0.08, 0.22, 0.48), "hor": Color(0.36, 0.58, 0.82), "g_bot": Color(0.08, 0.10, 0.15), "fog": Color(0.30, 0.45, 0.65), "sun": 28.0},
			"desert_dirt": {"top": Color(0.14, 0.40, 0.72), "hor": Color(0.86, 0.68, 0.46), "g_bot": Color(0.45, 0.30, 0.18), "fog": Color(0.82, 0.66, 0.48), "sun": 34.0},
			"sunset_highway": {"top": Color(0.16, 0.14, 0.38), "hor": Color(0.92, 0.46, 0.28), "g_bot": Color(0.18, 0.12, 0.16), "fog": Color(0.78, 0.42, 0.34), "sun": 18.0},
			"snow_ice": {"top": Color(0.22, 0.46, 0.78), "hor": Color(0.74, 0.84, 0.94), "g_bot": Color(0.58, 0.68, 0.78), "fog": Color(0.72, 0.82, 0.92), "sun": 32.0},
			"coastal_concrete": {"top": Color(0.10, 0.44, 0.82), "hor": Color(0.58, 0.82, 0.94), "g_bot": Color(0.16, 0.36, 0.52), "fog": Color(0.58, 0.78, 0.90), "sun": 36.0},
			"industrial_metal": {"top": Color(0.14, 0.18, 0.26), "hor": Color(0.48, 0.44, 0.40), "g_bot": Color(0.12, 0.13, 0.16), "fog": Color(0.42, 0.40, 0.38), "sun": 24.0}
		}
		var sc: Dictionary = biome_sky_cfg.get(current_biome, biome_sky_cfg["city_asphalt"])
		var psky: ProceduralSkyMaterial = ProceduralSkyMaterial.new()
		psky.sky_top_color = sc["top"]
		psky.sky_horizon_color = sc["hor"]
		psky.ground_bottom_color = sc["g_bot"]
		psky.ground_horizon_color = sc["hor"]
		psky.sun_angle_max = float(sc["sun"])
		var sky: Sky = Sky.new()
		sky.sky_material = psky
		var env: Environment = world_env.environment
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
		env.fog_enabled = true
		env.fog_density = 0.0018
		env.fog_light_color = sc["fog"]
		env.ssao_enabled = false
		env.ssr_enabled = false
		env.sdfgi_enabled = false

	# 2. Build deterministic Path3D Spline with >= 95m flat straight Finish Run-Off
	track_path = Path3D.new()
	track_path.name = "RaceSpline"
	var curve: Curve3D = Curve3D.new()
	var seg_len: float = 36.0
	var race_pts: int = int(ceil(track_length_m / seg_len)) + 1
	var runoff_pts: int = 4  # +144m straight flat run-off past finish line so track NEVER cuts off in mid-air
	var num_pts: int = race_pts + runoff_pts
	var x_pos: float = 0.0
	var y_pos: float = 0.0
	for i in range(num_pts):
		var z_pos: float = -float(i) * seg_len
		if i > 2 and i < race_pts - 2:
			x_pos += sin(float(i) * 0.42 + float(level_num) * 0.7) * 14.0 * curv
			y_pos = sin(float(i) * 0.28) * 1.8 * curv
		else:
			y_pos = 0.0
		curve.add_point(Vector3(x_pos, y_pos, z_pos))
	track_path.curve = curve
	_track_root.add_child(track_path)

	# 3. Build smooth UV-mapped ArrayMesh Road Ribbon with real Poly Haven PBR
	_build_road_ribbon(curve)
	_build_side_terrain_and_curbs(curve)
	_place_road_decals(curve, rng)

	# 4. MultiMeshInstance3D Batched Roadside Props + Track Obstacles/Ramps (< 100 draw calls)
	_build_multimesh_props(curve, rng)

	# 5. Activate Pooled 3D Pickups (Coins, Rare Diamond, Nitro, Shield)
	_place_pooled_pickups(curve, rng)

	# 6. Finish Arch (AABB-normalized to span road cleanly at y=0)
	finish_transform = sample_track_transform(track_length_m - 20.0, 0.0)
	var arch_info: Dictionary = _extract_mesh_and_mat("models/props/prop_finish_arch.glb")
	var arch_scn: PackedScene = _load_glb("models/props/prop_finish_arch.glb")
	if arch_scn != null:
		var arch: Node3D = arch_scn.instantiate() as Node3D
		if arch != null:
			var ascale: Vector3 = Vector3.ONE
			var y_off: float = 0.0
			var amesh: Variant = arch_info.get("mesh", null)
			if amesh is Mesh:
				var norm: Dictionary = _compute_prop_norm(amesh as Mesh, 15.2, 6.8, 3.2)
				ascale = norm["scale"]
				y_off = float(norm["y_offset"])
			arch.transform = Transform3D(finish_transform.basis, finish_transform.origin + Vector3(0.0, y_off, 0.0))
			arch.scale = ascale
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
			# Left & right curbs
			_emit_quad(st_curb, p_lc, p_li, li, lc, prev_v, vc)
			_emit_quad(st_curb, p_ri, p_rc, rc, ri, prev_v, vc)
			# Left & right terrain shoulders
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

func _compute_prop_norm(mesh: Mesh, max_w: float, max_h: float, max_l: float) -> Dictionary:
	var aabb: AABB = mesh.get_aabb()
	var sx: float = maxf(0.05, aabb.size.x)
	var sy: float = maxf(0.05, aabb.size.y)
	var sz: float = maxf(0.05, aabb.size.z)
	var u: float = minf(max_w / sx, minf(max_h / sy, max_l / sz))
	var scale_v: Vector3 = Vector3(
		minf(u, max_w / sx),
		minf(u, max_h / sy),
		minf(u, max_l / sz)
	)
	var y_off: float = -aabb.position.y * scale_v.y
	return {"scale": scale_v, "y_offset": y_off}

func _get_prop_target_bounds(rel_path: String) -> Vector3:
	var p: String = rel_path.to_lower()
	if "jump_ramp" in p:
		return Vector3(3.6, 1.05, 5.2)  # width <= 3.8m, height <= 1.1m (never blocks camera)
	if "boost_pad" in p:
		return Vector3(2.6, 0.16, 4.4)
	if "track_barrier" in p:
		return Vector3(1.1, 1.05, 4.2)
	if "led_billboard" in p:
		return Vector3(3.2, 3.2, 1.4)
	if "streetlamp" in p:
		return Vector3(1.8, 3.5, 1.8)
	if "palm_tree" in p or "pine_tree" in p:
		return Vector3(2.6, 3.5, 2.6)
	if "canyon_rock" in p:
		if current_biome == "snow_ice":
			return Vector3(2.8, 1.85, 2.8)  # subtle low snow banks, never giant egg spheres
		return Vector3(2.8, 2.6, 2.8)
	if "shipping_crate" in p:
		return Vector3(2.4, 2.2, 3.2)
	if "neon_tunnel" in p:
		return Vector3(15.2, 6.8, 5.0)
	if "obstacle_cone" in p:
		return Vector3(0.85, 0.92, 0.85)
	if "obstacle_spinner" in p:
		return Vector3(2.2, 1.05, 2.2)
	return Vector3(2.6, 2.6, 2.6)

func _add_multimesh_batch(rel_path: String, transforms: Array[Transform3D], _legacy_scale: float = 1.0) -> void:
	if transforms.is_empty():
		return
	var info: Dictionary = _extract_mesh_and_mat(rel_path)
	var mesh_res: Variant = info.get("mesh", null)
	if mesh_res == null or not (mesh_res is Mesh):
		return
	var mesh_obj: Mesh = mesh_res as Mesh
	var bounds: Vector3 = _get_prop_target_bounds(rel_path)
	var norm: Dictionary = _compute_prop_norm(mesh_obj, bounds.x, bounds.y, bounds.z)
	var nscale: Vector3 = norm["scale"]
	var y_off: float = float(norm["y_offset"])

	var mmi: MultiMeshInstance3D = MultiMeshInstance3D.new()
	var mm: MultiMesh = MultiMesh.new()
	mm.transform_format = MultiMesh.TRANSFORM_3D
	mm.mesh = mesh_obj
	mm.instance_count = transforms.size()
	for i in range(transforms.size()):
		var t: Transform3D = transforms[i]
		var scaled_basis: Basis = t.basis.scaled(nscale)
		var grounded_pos: Vector3 = t.origin + Vector3(0.0, y_off, 0.0)
		mm.set_instance_transform(i, Transform3D(scaled_basis, grounded_pos))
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
	# Biome-specific roadside scenery batched in MultiMeshInstance3D (strictly >= 2.5m outside road edge)
	var biome_props: Dictionary = {
		"city_asphalt": ["models/props/env/prop_streetlamp.glb", "models/props/env/prop_led_billboard.glb"],
		"desert_dirt": ["models/props/env/prop_canyon_rock.glb", "models/props/env/prop_led_billboard.glb"],
		"sunset_highway": ["models/props/env/prop_palm_tree.glb", "models/props/env/prop_streetlamp.glb"],
		"snow_ice": ["models/props/env/prop_pine_tree.glb", "models/props/env/prop_canyon_rock.glb"],
		"coastal_concrete": ["models/props/env/prop_palm_tree.glb", "models/props/env/prop_led_billboard.glb"],
		"industrial_metal": ["models/props/env/prop_shipping_crate.glb", "models/props/env/prop_streetlamp.glb"]
	}
	var env_pair: Array = biome_props.get(current_biome, biome_props["city_asphalt"])

	var barrier_xfs: Array[Transform3D] = []
	var prop_a_xfs: Array[Transform3D] = []
	var prop_b_xfs: Array[Transform3D] = []
	var d: float = 12.0
	var idx: int = 0
	var max_prop_d: float = track_length_m + 65.0
	while d < max_prop_d:
		barrier_xfs.append(sample_track_transform(d, -(ROAD_HALF_WIDTH + 0.9)))
		barrier_xfs.append(sample_track_transform(d, (ROAD_HALF_WIDTH + 0.9)))
		if idx % 2 == 0:
			prop_a_xfs.append(sample_track_transform(d, -(ROAD_HALF_WIDTH + 3.4)))
			prop_a_xfs.append(sample_track_transform(d, (ROAD_HALF_WIDTH + 3.4)))
		else:
			prop_b_xfs.append(sample_track_transform(d, -(ROAD_HALF_WIDTH + 4.8)))
			prop_b_xfs.append(sample_track_transform(d, (ROAD_HALF_WIDTH + 4.8)))
		d += 18.0
		idx += 1

	_add_multimesh_batch("models/props/prop_track_barrier.glb", barrier_xfs)
	_add_multimesh_batch(str(env_pair[0]), prop_a_xfs)
	_add_multimesh_batch(str(env_pair[1]), prop_b_xfs)

	# Jump Ramps (normalized <= 3.6m wide, <= 1.05m tall), Boost Pads, Obstacles
	var ramp_count: int = clampi(int(current_level_cfg.get("ramps", 3)), 2, 6)
	var ramp_xfs: Array[Transform3D] = []
	for i in range(ramp_count):
		var rd: float = lerpf(100.0, track_length_m - 140.0, float(i + 1) / float(ramp_count + 1))
		var rx: float = rng.randf_range(-3.0, 3.0)
		ramp_xfs.append(sample_track_transform(rd, rx))
		ramps_data.append({"dist": rd, "lane_x": rx})
	_add_multimesh_batch("models/props/prop_jump_ramp.glb", ramp_xfs)

	var boost_count: int = clampi(int(current_level_cfg.get("boost_pads", 4)), 3, 7)
	var boost_xfs: Array[Transform3D] = []
	for i in range(boost_count):
		var bd: float = lerpf(65.0, track_length_m - 95.0, float(i + 1) / float(boost_count + 1))
		var bx: float = rng.randf_range(-4.0, 4.0)
		boost_xfs.append(sample_track_transform(bd, bx))
		_place_decal_strip("textures/decals/boost_chevron.png", bd, bx, Vector2(2.8, 4.8))
		boost_pads_data.append({"dist": bd, "lane_x": bx})
	_add_multimesh_batch("models/props/prop_boost_pad.glb", boost_xfs)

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
	_add_multimesh_batch("models/props/prop_obstacle_cone.glb", cone_xfs)
	_add_multimesh_batch("models/props/prop_obstacle_spinner.glb", spin_xfs)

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
