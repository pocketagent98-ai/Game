# 3D Offline TPS / Combat Battle-Arena Playtest Bot (Godot 4.8)
# Moves tactically inside the safe zone, sweeps camera look, and fires bursts at targets.
extends Node

var _elapsed: float = 0.0


func step_bot(scene: Node, delta: float) -> void:
	_elapsed += delta
	var move_vec := Vector2(sin(_elapsed * 0.9), -1.0).normalized()
	var look_delta := Vector2(cos(_elapsed * 1.2) * 0.35, 0.0)
	var firing := fmod(_elapsed, 2.0) < 0.8
	if scene.has_method("set_bot_control"):
		scene.call("set_bot_control", move_vec, look_delta, firing)
	else:
		Input.action_press("ui_up")
		if firing:
			Input.action_press("ui_accept")
		else:
			Input.action_release("ui_accept")
