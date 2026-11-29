# Blueprint: 3D Arcade Racing (`racing_3d`)

Inspired by **Race Master 3D**: high-energy, one-thumb or dual-thumb mobile arcade racing with bold sunlit/neon tracks, responsive drift handling, nitro boosts, and rubber-band AI rivals.

## Core Architecture
- **Track System (`res://scripts/racing/track_generator.gd`)**:
  - Builds curved tracks, elevation ramps, banked turns, boost pads, and glowing neon arches along a `Path3D` (`Curve3D`) using procedural `CSGPolygon3D` / `ArrayMesh` geometry + PBR asphalt/curb materials.
  - Emits checkpoints and finish-line triggers (`Area3D`) for lap/progress tracking.
- **Player Vehicle (`res://scripts/racing/arcade_car.gd`)**:
  - `CharacterBody3D` or tuned `RigidBody3D` using `RigidBody3D.get_velocity_at_position()` for lateral slip calculation and `cast_motion_into` for forward obstacle/wall lookahead.
  - Smooth arcade steering, visual body roll/drift tilt, `Trail3D` dual nitro exhaust ribbons, Compatibility Renderer `Decal` tire skid marks, and dynamic chase `Camera3D` FOV + micro screen-shake on boost/collision.
- **AI Opponents (`res://scripts/racing/ai_racer.gd`)**:
  - 3–5 rival vehicles following `PathFollow3D` with lateral lane-weaving offsets, overtake avoidance, and gentle rubber-banding so races stay exciting without unfair cheating.
- **Lighting & Polish**:
  - `WorldEnvironment` with ACES Tonemapping, Screen-Space Contact Shadows (Godot 4.8), subtle Glow/Bloom on nitro and neon arches, and distance Fog.

## Required Signals & Bot Hooks
- Gameplay root node exposes:
  - `get_player_node() -> Node3D`
  - `get_race_progress() -> float` (0.0 to 1.0)
  - `set_bot_input(steer: float, throttle: float, nitro: bool)`
  - `trigger_finish(victory: bool)` (for E2E flow verification if time expires)
- HUD exposes `SpeedLabel`, `PositionLabel`, `NitroBar`, `LeftButton`, `RightButton`, `NitroButton`.
