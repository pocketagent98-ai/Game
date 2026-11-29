# Blueprint: 3D Offline TPS / Combat Battle-Arena (`combat_tps_3d`)

Family-friendly, offline Free Fire-inspired 3D third-person tactical arena with smart AI bots, shrinking energy zone, loot pickups, and crisp mobile touch controls (zero gore/vulgarity; stylized sci-fi/paint/energy impacts).

## Core Architecture
- **Arena & Navigation (`res://scripts/combat/arena_manager.gd`)**:
  - Stylized island/compound with cover blocks, ramps, buildings, and baked/runtime `NavigationRegion3D`.
  - Shrinking `SafeZone` cylinder mesh with glowing Fresnel boundary shader; deals periodic shield/health drain outside radius.
- **Player TPS Controller (`res://scripts/combat/tps_player.gd`)**:
  - `CharacterBody3D` with over-the-shoulder `SpringArm3D` + `Camera3D`.
  - Left virtual joystick for movement; right-screen drag for camera yaw/pitch; dedicated `FireButton`, `AimButton`, `ReloadButton`, `JumpButton`.
  - Raycast + `cast_motion_into` zero-allocation weapon hits, `Trail3D` energy tracers, impact sparks, ammo & reload state machine.
- **Loot & Pickups (`res://scripts/combat/loot_pickup.gd`)**:
  - Floating rotating `Area3D` crates for medkits, shield cells, ammo packs, and weapon upgrades.
- **Offline AI Bots (`res://scripts/combat/ai_combatant.gd`)**:
  - `NavigationAgent3D` state machine: `LOOT` -> `ROTATE_TO_ZONE` -> `ENGAGE` -> `TAKE_COVER`.
  - Fair accuracy spread so players can outplay bots tactically.

## Required Signals & Bot Hooks
- Gameplay root node exposes:
  - `get_player_node() -> Node3D`
  - `get_alive_count() -> int`
  - `get_eliminations() -> int`
  - `set_bot_control(move_vec: Vector2, look_delta: Vector2, firing: bool)`
  - `trigger_finish(victory: bool)`
