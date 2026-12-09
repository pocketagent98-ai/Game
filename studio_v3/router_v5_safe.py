"""SK Game Studio v5.0 — V5-UPG-2: Safe JSON Parser, 30 RPM Hard-Cap & Gemini Decision Router.

Implements Section 3 & Section 6 Playbook guarantees on top of StudioRouterV3:
1. Regex JSON extractor (`\\{[\\s\\S]*\\}` / `\\[[\\s\\S]*\\]`) stripping markdown fences & control chars.
2. Automatic backup-model fallback on empty responses (`Expecting value: line 1 column 1`).
3. Strict 30 RPM hard-cap (>= 2.0s minimum gap) + Exponential Backoff (5s -> 15s -> 30s) on HTTP 429/503.
4. High-limit Gemini Decision Router helpers:
   - `filter_error_logs(raw_log, max_lines=10)` (compresses 500-line CI/Godot logs to top 10 root-cause lines)
   - `select_godot_skills(task_desc, skill_names, max_skills=3)` (max 2-3 Godot-only skills per call)
   - `generate_strong_code(prompt, max_tokens=16384)` (high-precision Gemini 2.5 Flash / 3.8 Flash code generation
     for rich, complete Godot 4.8 games without slow timeout or barebones lite-model stubs)
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

from studio_v3.router_v3 import StudioRouterV3

logger = logging.getLogger("studio_v3.router_v5_safe")

BACKOFF_SCHEDULE_S = (5.0, 15.0, 30.0)
STRONG_CODE_MODELS = ("gemini-2.5-flash", "gemini-3.8-flash")


def safe_extract_json(raw_text: str) -> Any:
    """Extract and parse JSON safely even when wrapped in ```json fences or prose."""
    if not raw_text or not raw_text.strip():
        raise ValueError("Empty LLM response (cannot parse JSON)")

    cleaned = raw_text.strip()
    # Strip markdown code fences
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    # Try direct parse first
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Regex extraction of outermost JSON object or array
    for pattern in (r"\{[\s\S]*\}", r"\[[\s\S]*\]"):
        m = re.search(pattern, cleaned)
        if not m:
            continue
        candidate = m.group(0)
        # Remove trailing commas before } or ]
        candidate_fixed = re.sub(r",\s*([}\]])", r"\1", candidate)
        # Strip non-printable control chars except newline/tab
        candidate_fixed = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", candidate_fixed)
        try:
            return json.loads(candidate_fixed)
        except json.JSONDecodeError:
            continue

    raise ValueError(f"Failed to extract valid JSON from response ({len(raw_text)} chars)")


class StudioRouterV5(StudioRouterV3):
    """Backwards-compatible v5.0 upgrade of StudioRouterV3 with Playbook Section 6 guards."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.rpm_limit = min(30, max(1, getattr(self, "rpm_limit", 30)))
        self.min_gap_s = max(2.0, getattr(self, "min_gap_s", 2.0), 60.0 / self.rpm_limit)
        self._v5_last_nim_call_ts: float = 0.0

    def _enforce_v5_rpm_gap(self) -> None:
        now = time.monotonic()
        elapsed = now - self._v5_last_nim_call_ts
        if self._v5_last_nim_call_ts > 0.0 and elapsed < self.min_gap_s:
            sleep_s = self.min_gap_s - elapsed
            time.sleep(sleep_s)
        self._v5_last_nim_call_ts = time.monotonic()

    def generate_with_backoff(
        self,
        role: str,
        prompt: str,
        *,
        image_paths: list[Any] | None = None,
        max_tokens: int = 4096,
        max_wall_s: float = 60.0,
    ) -> tuple[str, str]:
        """Call router.generate with 2.0s RPM gap + 5s->15s->30s exponential backoff on 429/503."""
        last_err: Exception | None = None
        for attempt in range(len(BACKOFF_SCHEDULE_S) + 1):
            self._enforce_v5_rpm_gap()
            try:
                kwargs: dict[str, Any] = {"max_tokens": max_tokens, "max_wall_s": max_wall_s}
                if image_paths is not None:
                    kwargs["image_paths"] = image_paths
                raw, model_used = self.generate(role, prompt, **kwargs)
                if raw and raw.strip():
                    return raw, model_used
                raise RuntimeError(f"Empty response from role={role} model={model_used}")
            except Exception as exc:
                last_err = exc
                msg = str(exc)
                transient = any(code in msg for code in ("429", "503", "Overloaded", "Empty", "timeout", "Timeout"))
                if transient and attempt < len(BACKOFF_SCHEDULE_S):
                    wait_s = BACKOFF_SCHEDULE_S[attempt]
                    logger.warning(
                        "[RouterV5] Transient error on role=%s (attempt %d): %s — backing off %.1fs",
                        role,
                        attempt + 1,
                        msg[:160],
                        wait_s,
                    )
                    time.sleep(wait_s)
                    continue
                raise
        raise RuntimeError(f"RouterV5 exhausted retries for role={role}: {last_err}")

    def generate_strong_code(
        self,
        prompt: str,
        *,
        max_tokens: int = 16384,
        max_wall_s: float = 90.0,
    ) -> tuple[str, str]:
        """Generate high-quality Godot 4.8 code via Gemini 2.5 Flash / 3.8 Flash with safe router fallback."""
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if api_key:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=api_key)
                for model_name in STRONG_CODE_MODELS:
                    for attempt in range(2):
                        self._enforce_v5_rpm_gap()
                        try:
                            resp = client.models.generate_content(
                                model=model_name,
                                contents=prompt,
                                config=types.GenerateContentConfig(
                                    temperature=0.25,
                                    max_output_tokens=max_tokens,
                                ),
                            )
                            text = (getattr(resp, "text", None) or "").strip()
                            if text:
                                logger.info(
                                    "[RouterV5] generate_strong_code succeeded via %s (%d chars)",
                                    model_name,
                                    len(text),
                                )
                                return text, f"gemini-direct:{model_name}"
                            raise RuntimeError(f"Empty response from {model_name}")
                        except Exception as exc:
                            msg = str(exc)
                            transient = any(
                                code in msg for code in ("429", "503", "Overloaded", "Empty", "timeout", "Timeout")
                            )
                            if transient and attempt == 0:
                                logger.warning(
                                    "[RouterV5] %s transient error (%s) — backing off 10s",
                                    model_name,
                                    msg[:140],
                                )
                                time.sleep(10.0)
                                continue
                            logger.warning("[RouterV5] %s failed: %s", model_name, msg[:160])
                            break
            except Exception as exc:
                logger.warning("[RouterV5] Direct Gemini strong coder unavailable: %s", str(exc)[:160])

        # Fallback to standard router roles
        for fallback_role in ("godot_coder", "decision_router"):
            try:
                return self.generate_with_backoff(
                    fallback_role,
                    prompt,
                    max_tokens=max_tokens,
                    max_wall_s=max_wall_s,
                )
            except Exception as exc:
                logger.warning("[RouterV5] Fallback role=%s failed: %s", fallback_role, str(exc)[:160])
        raise RuntimeError("RouterV5 generate_strong_code failed across all direct and fallback models")

    def generate_json_safe(
        self,
        role: str,
        prompt: str,
        *,
        schema_hint: str = "",
        fallback_role: str = "decision_router",
        max_tokens: int = 4096,
        max_wall_s: float = 60.0,
    ) -> tuple[Any, str]:
        """Generate and parse JSON with automatic regex extraction and backup-role fallback."""
        roles_to_try = [role] if role == fallback_role else [role, fallback_role]
        last_err: Exception | None = None
        for r in roles_to_try:
            try:
                raw, model_used = self.generate_with_backoff(
                    r,
                    prompt,
                    max_tokens=max_tokens,
                    max_wall_s=max_wall_s,
                )
                try:
                    return safe_extract_json(raw), model_used
                except ValueError:
                    repaired = self.validate_json_payload(raw, schema_hint=schema_hint)
                    if repaired.get("valid") and repaired.get("data") is not None:
                        return repaired["data"], f"{model_used}+repaired"
            except Exception as exc:
                last_err = exc
                logger.warning("[RouterV5] JSON generation failed on role=%s: %s", r, str(exc)[:180])
        raise RuntimeError(f"RouterV5 failed to produce valid JSON across {roles_to_try}: {last_err}")

    def filter_error_logs(self, raw_log: str, max_lines: int = 10) -> list[str]:
        """Filter a verbose 500+ line Godot/CI log down to the top `max_lines` root-cause lines."""
        lines = [ln.strip() for ln in (raw_log or "").splitlines() if ln.strip()]
        if not lines:
            return []

        # Fast deterministic pre-filter for Godot / Python / CI errors
        err_patterns = re.compile(
            r"(SCRIPT ERROR|PARSE ERROR|ERROR:|Traceback|Exception|AssertionError|FAIL|Null|Invalid|HTTP\s+[45]\d\d)",
            flags=re.IGNORECASE,
        )
        matched = [ln for ln in lines if err_patterns.search(ln)]
        if len(matched) <= max_lines and matched:
            return matched[:max_lines]

        excerpt = "\n".join((matched or lines)[-120:])[:6000]
        prompt = (
            f"Extract the {max_lines} most important root-cause error lines from this build/Godot log. "
            'Return ONLY valid JSON: {"error_lines": ["line 1", ...]}.\n\n'
            f"LOG:\n{excerpt}"
        )
        try:
            data, _ = self.generate_json_safe("decision_router", prompt, max_tokens=1024, max_wall_s=25.0)
            out = data.get("error_lines") if isinstance(data, dict) else None
            if isinstance(out, list) and out:
                return [str(x).strip() for x in out[:max_lines] if str(x).strip()]
        except Exception as exc:
            logger.warning("[RouterV5] Gemini log filter fallback to deterministic regex: %s", exc)
        return (matched or lines)[-max_lines:]

    def select_godot_skills(
        self,
        task_description: str,
        available_skills: list[str],
        max_skills: int = 3,
    ) -> list[str]:
        """Use Gemini Decision Router to pick at most 2-3 Godot-only skills for a coding step."""
        godot_only = [s for s in available_skills if not any(b in s.lower() for b in ("unity", "unreal", "roblox"))]
        if len(godot_only) <= max_skills:
            return godot_only
        prompt = (
            f"Select the {max_skills} most relevant Godot 4.8 skills for this task.\n"
            f"Task: {task_description[:400]}\n"
            f"Skills: {json.dumps(godot_only[:40])}\n"
            'Return ONLY valid JSON: {"selected": ["skill1", "skill2"]}.'
        )
        try:
            data, _ = self.generate_json_safe("decision_router", prompt, max_tokens=512, max_wall_s=20.0)
            sel = data.get("selected") if isinstance(data, dict) else None
            if isinstance(sel, list):
                valid = [s for s in sel if s in godot_only][:max_skills]
                if valid:
                    return valid
        except Exception as exc:
            logger.warning("[RouterV5] Skill selection fallback: %s", exc)
        return godot_only[:max_skills]


def run_v5_upg2_self_test() -> dict[str, Any]:
    """Verify Safe JSON Parser, 30 RPM cap, and Gemini Decision Router."""
    # 1. Unit-test safe_extract_json on fenced + noisy + trailing-comma JSON
    samples = [
        '```json\n{"ok": true, "score": 8.5,}\n```',
        'Here is the output:\n{"status": "PASS", "items": [1, 2, 3,]}\nThanks!',
    ]
    parsed_ok = all(isinstance(safe_extract_json(s), dict) for s in samples)

    router = StudioRouterV5()
    rpm_ok = router.rpm_limit <= 30 and router.min_gap_s >= 2.0

    # 2. Test error log filtering
    synthetic_log = "\n".join(
        [f"INFO line {i}" for i in range(60)]
        + [
            "SCRIPT ERROR: Invalid get index 'velocity' (on base: 'null instance').",
            "   at: _physics_process (res://scripts/player_car.gd:42)",
            "ERROR: Resource not found: res://assets/road.glb",
        ]
    )
    filtered = router.filter_error_logs(synthetic_log, max_lines=5)

    # 3. Live JSON decision check
    live_data, model_used = router.generate_json_safe(
        "decision_router",
        'Return ONLY valid JSON: {"v5_router_ready": true, "rpm_cap": 30}',
        max_tokens=256,
        max_wall_s=25.0,
    )
    ok = parsed_ok and rpm_ok and len(filtered) >= 1 and isinstance(live_data, dict)
    report = {
        "task_id": "V5-UPG-2",
        "status": "PASS" if ok else "FAIL",
        "parsed_ok": parsed_ok,
        "rpm_limit": router.rpm_limit,
        "min_gap_s": router.min_gap_s,
        "filtered_error_lines": filtered,
        "live_model": model_used,
        "live_data": live_data,
    }
    logger.info("[V5-UPG-2] Self-test report: %s", json.dumps(report))
    return report
