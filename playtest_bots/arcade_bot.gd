# Endless Arcade Playtest Bot (Godot 4.8)
# Alternates lanes, jumps, and slides to verify object pooling and collision responses.
extends Node

var _timer: float = 0.0
var _step_idx: int = 0


func step_bot(scene: Node, delta: float) -> void:
	_timer += delta
	if _timer < 0.85:
		return
	_timer = 0.0
	_step_idx += 1
	var lane_delta := 0
	var jump := false
	var slide := false
	match _step_idx % 4:
		0:
			lane_delta = 1
		1:
			jump = true
		2:
			lane_delta = -1
		3:
			slide = true
	if scene.has_method("set_bot_action"):
		scene.call("set_bot_action", lane_delta, jump, slide)
	else:
		if lane_delta > 0:
			Input.action_press("ui_right")
			Input.action_release("ui_left")
		elif lane_delta < 0:
			Input.action_press("ui_left")
			Input.action_release("ui_right")
		if jump:
			Input.action_press("ui_up")
		else:
			Input.action_release("ui_up")
