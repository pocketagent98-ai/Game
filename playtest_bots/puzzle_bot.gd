# 2D/3D Puzzle Playtest Bot (Godot 4.8)
# Queries valid moves from the board controller and executes swaps on a steady cadence.
extends Node

var _cooldown: float = 0.0


func step_bot(scene: Node, delta: float) -> void:
	_cooldown -= delta
	if _cooldown > 0.0:
		return
	_cooldown = 0.75
	if scene.has_method("get_valid_move") and scene.has_method("execute_bot_move"):
		var move: Variant = scene.call("get_valid_move")
		if move is Dictionary and not (move as Dictionary).is_empty():
			scene.call("execute_bot_move", move)
