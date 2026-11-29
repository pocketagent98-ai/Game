# Blueprint: 2D / 3D Tactile Puzzle (`puzzle_2d_3d`)

Clean, juicy mobile puzzle architecture supporting match-3, block-blast, pipe/path, or 3D tile-sorting games with guaranteed solvable procedural levels.

## Core Architecture
- **Board State Machine (`res://scripts/puzzle/board_controller.gd`)**:
  - Explicit states: `IDLE`, `SWAPPING`, `RESOLVING`, `CASCADING`, `LEVEL_COMPLETE`, `OUT_OF_MOVES`.
  - Input lock during `RESOLVING`/`CASCADING` to prevent desync.
- **Solvable Level Generator (`res://scripts/puzzle/level_generator.gd`)**:
  - Loads deterministic seeds and board parameters from `res://data/levels.json`.
  - Verifies at least one valid move exists on spawn; auto-shuffles with visual notification if deadlock occurs.
- **Touch / Swipe Input (`res://scripts/puzzle/touch_input.gd`)**:
  - Supports tap-to-select + tap-to-swap AND drag/swipe gestures with a configurable deadzone (`18px`).
- **Visual Juice**:
  - Spring-eased `Tween` tile swaps, combo multiplier popups (`Auto Font Sizing`), GPU particle bursts (`GPUParticles2D` or `GPUParticles3D`), escalating pitch SFX per cascade step.

## Required Signals & Bot Hooks
- Gameplay root node exposes:
  - `get_valid_move() -> Dictionary` (`{"from": Vector2i, "to": Vector2i}`)
  - `execute_bot_move(move: Dictionary) -> bool`
  - `get_score() -> int`
  - `get_moves_left() -> int`
  - `trigger_finish(victory: bool)`
