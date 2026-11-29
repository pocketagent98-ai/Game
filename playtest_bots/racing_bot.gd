# 3D Arcade Racing Playtest Bot (Godot 4.8)
# Drives the player vehicle smoothly along the track, tests drift steering and nitro boost.
extends Node

var _elapsed: float = 0.0


func step_bot(scene: Node, delta: float) -> void:
	_elapsed += delta
	var steer := sin(_elapsed * 1.35) * 0.45
	var throttle := 1.0
	var nitro := fmod(_elapsed, 3.5) > 2.2
	if scene.has_method("set_bot_input"):
		scene.call("set_bot_input", steer, throttle, nitro)
	else:
		Input.action_press("ui_up")
		if steer < -0.15:
			Input.action_press("ui_left")
			Input.action_release("ui_right")
		elif steer > 0.15:
			Input.action_press("ui_right")
			Input.action_release("ui_left")
		else:
			Input.action_release("ui_left")
			Input.action_release("ui_right")
