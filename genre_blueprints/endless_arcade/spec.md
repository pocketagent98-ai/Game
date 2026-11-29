# Blueprint: Endless Arcade (`endless_arcade`)

High-replayability 3D/2.5D endless runner / dodger with object-pooled chunks, dynamic difficulty ramp, collectible coins, and tactile power-ups.

## Core Architecture
- **Chunk Pooler (`res://scripts/arcade/chunk_pooler.gd`)**:
  - Pre-instantiates 8–12 modular track/corridor chunks and recycles them seamlessly behind the player (zero runtime GC spikes).
  - Spawns obstacles, ramps, coin arcs, and power-ups (Magnet, Shield, Speed Boost) with guaranteed passable lane checks.
- **Player Controller (`res://scripts/arcade/arcade_runner.gd`)**:
  - Crisp 3-lane swipe/tap switching (or smooth horizontal steering), jump/slide with coyote-time and input buffering.
  - `Trail3D` speed ribbons, FOV boost on power-up, micro screen-shake on near-miss or shield break.
- **Difficulty Curve (`res://scripts/arcade/difficulty_curve.gd`)**:
  - Smoothly scales forward speed and obstacle density with distance traveled, capped at a fair human-playable maximum.

## Required Signals & Bot Hooks
- Gameplay root node exposes:
  - `get_player_node() -> Node3D`
  - `get_distance() -> float`
  - `get_score() -> int`
  - `set_bot_action(lane_delta: int, jump: bool, slide: bool)`
  - `trigger_finish(victory: bool)`
