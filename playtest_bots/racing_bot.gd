# 3D Arcade Racing Playtest Bot (Godot 4.8)
# Drives at high speed, weaves across lanes, triggers Nitro Trail3D bursts,
# and tests hard-braking nose dive & ramp-jump shocker compression.
extends Node

var _elapsed: float = 0.0


func step_bot(scene: Node, delta: float) -> void:
	_elapsed += delta
	var steer := sin(_elapsed * 1.45) * 0.55
	var braking := fmod(_elapsed, 5.0) > 4.4
	var throttle := 0.0 if braking else 1.0
	var nitro := (not braking) and fmod(_elapsed, 3.2) > 1.8

	if scene.has_method("set_bot_input"):
		scene.call("set_bot_input", steer, throttle, nitro)
	else:
		if braking:
			Input.action_release("ui_up")
			Input.action_press("ui_down")
		else:
			Input.action_release("ui_down")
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
