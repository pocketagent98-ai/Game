"""Smart Multi-Model API Router with Official Google GenAI HttpRetryOptions, Gemma 4 High Thinking & Quota Guardrails.

Uses the official `google-genai` SDK (v1beta) with:
- 5-minute HTTP timeout (300,000 ms) so Gemma 4 `thinking_level="high"` completes deep reasoning without 504 timeouts.
- Built-in SDK `HttpRetryOptions(attempts=5, initial_delay=3.0, max_delay=60.0, http_status_codes=[408, 429, 500, 502, 503, 504])`.
- Automatic rotation between `gemma-4-31b-it` and `gemma-4-26b-a4b-it` before falling back to Gemini Flash-Lite,
  protecting Gemini daily quotas.
"""

from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import os
import re
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from google import genai
from google.genai import errors
from google.genai import types

logger = logging.getLogger("studio.router")


class ModelBlockedError(RuntimeError):
    """Raised when a caller attempts to invoke a model on the hard blocklist."""


class QuotaExhaustedError(RuntimeError):
    """Raised when all primary and fallback models for a pool are exhausted."""


@dataclass
class ModelUsageWindow:
    rpm_timestamps: deque[float] = field(default_factory=deque)
    tpm_entries: deque[tuple[float, int]] = field(default_factory=deque)
    rpd_count: int = 0
    rpd_day: str = ""


class ModelRouter:
    """Rate-limit-aware router for Gemma 4 (High Thinking), Gemini, Live API, Lyria, and TTS models."""

    def __init__(
        self,
        config_path: str | Path = "config/models.json",
        state_path: str | Path = "state/quota_usage.json",
        api_key: str | None = None,
    ) -> None:
        self.config_path = Path(config_path)
        self.state_path = Path(state_path)
        with self.config_path.open("r", encoding="utf-8") as fh:
            self.config: dict[str, Any] = json.load(fh)

        self.blocklist: list[str] = self.config.get("hard_blocklist", [])
        self.models: dict[str, dict[str, Any]] = self.config.get("models", {})
        self.pools: dict[str, list[str]] = self.config.get("pools", {})
        self.fallbacks: dict[str, list[str]] = self.config.get("fallbacks", {})
        self._rr_counters: dict[str, int] = {}
        self._usage: dict[str, ModelUsageWindow] = {}
        self._unavailable_models: set[str] = set()
        self._cooldown_until: dict[str, float] = {}
        self._load_rpd_state()

        resolved_key = api_key or os.environ.get("GEMINI_API_KEY", "").strip()
        self._has_key = bool(resolved_key)
        if resolved_key:
            http_opts_kwargs: dict[str, Any] = {
                "api_version": "v1beta",
                "timeout": 300 * 1000,  # 5 minutes for Gemma 4 High Thinking
            }
            if hasattr(types, "HttpRetryOptions"):
                http_opts_kwargs["retry_options"] = types.HttpRetryOptions(
                    attempts=5,
                    initial_delay=3.0,
                    max_delay=60.0,
                    http_status_codes=[408, 429, 500, 502, 503, 504],
                )
            self.client = genai.Client(
                api_key=resolved_key,
                http_options=types.HttpOptions(**http_opts_kwargs),
            )
        else:
            self.client = None

    @staticmethod
    def _utc_day() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _load_rpd_state(self) -> None:
        today = self._utc_day()
        saved: dict[str, Any] = {}
        if self.state_path.is_file():
            try:
                saved = json.loads(self.state_path.read_text(encoding="utf-8"))
            except Exception:
                saved = {}
        for model_name in self.models:
            entry = saved.get(model_name, {})
            if entry.get("day") == today:
                self._usage[model_name] = ModelUsageWindow(
                    rpd_count=int(entry.get("rpd_count", 0)),
                    rpd_day=today,
                )
            else:
                self._usage[model_name] = ModelUsageWindow(rpd_count=0, rpd_day=today)

    def _persist_rpd_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            name: {"day": win.rpd_day, "rpd_count": win.rpd_count}
            for name, win in self._usage.items()
        }
        self.state_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def assert_not_blocked(self, model_name: str) -> None:
        for pattern in self.blocklist:
            if fnmatch.fnmatch(model_name, pattern):
                raise ModelBlockedError(
                    f"Model '{model_name}' is on the hard blocklist (matched '{pattern}')."
                )

    @staticmethod
    def estimate_tokens(prompt: str, system_instruction: str = "", media_items: int = 0) -> int:
        text_chars = len(prompt) + len(system_instruction)
        return max(1, int(text_chars / 3.7) + (media_items * 300))

    @staticmethod
    def truncate_to_token_budget(text: str, max_tokens: int) -> str:
        max_chars = int(max_tokens * 3.5)
        if len(text) <= max_chars:
            return text
        head = int(max_chars * 0.72)
        tail = max_chars - head - 80
        return (
            text[:head]
            + "\n\n# ... [TRUNCATED BY ROUTER TPM GUARD] ...\n\n"
            + (text[-tail:] if tail > 0 else "")
        )

    def _prune_window(self, model_name: str, now: float) -> ModelUsageWindow:
        win = self._usage.setdefault(model_name, ModelUsageWindow(rpd_day=self._utc_day()))
        if win.rpd_day != self._utc_day():
            win.rpd_day = self._utc_day()
            win.rpd_count = 0
        while win.rpm_timestamps and (now - win.rpm_timestamps[0]) >= 60.0:
            win.rpm_timestamps.popleft()
        while win.tpm_entries and (now - win.tpm_entries[0][0]) >= 60.0:
            win.tpm_entries.popleft()
        return win

    def _can_use_today(self, model_name: str) -> bool:
        spec = self.models.get(model_name, {})
        win = self._prune_window(model_name, time.monotonic())
        return win.rpd_count < int(spec.get("rpd", 10))

    def _is_in_cooldown(self, model_name: str) -> bool:
        until = self._cooldown_until.get(model_name, 0.0)
        if until > time.monotonic():
            return True
        if model_name in self._cooldown_until:
            del self._cooldown_until[model_name]
        return False

    def _wait_for_budget(self, model_name: str, estimated_tokens: int) -> None:
        spec = self.models[model_name]
        rpm_limit = int(spec.get("rpm", 5))
        safe_tpm = int(spec.get("safe_tpm_budget", spec.get("tpm", 16000)))

        for _ in range(12):
            now = time.monotonic()
            win = self._prune_window(model_name, now)
            used_tpm = sum(tok for _, tok in win.tpm_entries)
            rpm_ok = len(win.rpm_timestamps) < rpm_limit
            tpm_ok = (used_tpm + estimated_tokens) <= safe_tpm or len(win.tpm_entries) == 0

            if rpm_ok and tpm_ok:
                return

            sleep_rpm = (60.5 - (now - win.rpm_timestamps[0])) if (not rpm_ok and win.rpm_timestamps) else 0.0
            sleep_tpm = (60.5 - (now - win.tpm_entries[0][0])) if (not tpm_ok and win.tpm_entries) else 0.0
            sleep_sec = max(1.0, min(61.0, max(sleep_rpm, sleep_tpm)))
            logger.info(
                "[Router] Micro-sleep %.1fs for %s (RPM=%d/%d, TPM=%d+%d/%d)",
                sleep_sec,
                model_name,
                len(win.rpm_timestamps),
                rpm_limit,
                used_tpm,
                estimated_tokens,
                safe_tpm,
            )
            time.sleep(sleep_sec)

    def _record_usage(self, model_name: str, tokens_used: int) -> None:
        now = time.monotonic()
        win = self._prune_window(model_name, now)
        win.rpm_timestamps.append(now)
        win.tpm_entries.append((now, max(1, tokens_used)))
        win.rpd_count += 1
        self._persist_rpd_state()

    def _select_candidates(self, pool_name: str) -> list[str]:
        primary = list(self.pools.get(pool_name, []))
        if not primary:
            raise ValueError(f"Unknown model pool: {pool_name}")

        if len(primary) > 1:
            idx = self._rr_counters.get(pool_name, 0) % len(primary)
            self._rr_counters[pool_name] = idx + 1
            primary = primary[idx:] + primary[:idx]

        fallback = [m for m in self.fallbacks.get(pool_name, []) if m not in primary]
        ordered = primary + fallback
        healthy = [m for m in ordered if m not in self._unavailable_models and not self._is_in_cooldown(m)]
        cooled = [m for m in ordered if m not in self._unavailable_models and self._is_in_cooldown(m)]
        return healthy + cooled

    def generate_text(
        self,
        pool_name: str,
        prompt: str,
        system_instruction: str = "",
        media_parts: list[Any] | None = None,
        temperature: float = 0.2,
        json_mode: bool = False,
        use_search: bool = False,
        max_retries: int = 2,
    ) -> tuple[str, str]:
        """Generate text/JSON using the specified pool with SDK HttpRetryOptions & Gemma 4 High Thinking."""
        if not self._has_key or self.client is None:
            raise RuntimeError("GEMINI_API_KEY is not set in environment.")

        candidates = self._select_candidates(pool_name)
        last_error: Exception | None = None

        for model_name in candidates:
            self.assert_not_blocked(model_name)
            if model_name in self._unavailable_models:
                continue
            spec = self.models.get(model_name)
            if not spec:
                continue
            if not self._can_use_today(model_name):
                logger.warning("[Router] %s daily RPD limit reached; trying next candidate.", model_name)
                continue

            if spec.get("transport") == "websocket":
                try:
                    from studio_core.live_client import LiveAPIClient

                    live = LiveAPIClient(router=self)
                    text = asyncio.run(
                        live.generate_reasoning_text(
                            prompt=prompt,
                            system_instruction=system_instruction,
                            model_name=model_name,
                        )
                    )
                    return text, model_name
                except Exception as exc:
                    logger.warning("[Router] Live fallback %s failed (%s); continuing.", model_name, exc)
                    last_error = exc
                    continue

            max_in = int(spec.get("max_input_tokens", 5500))
            safe_prompt = self.truncate_to_token_budget(prompt, max_in)
            est_tokens = self.estimate_tokens(
                safe_prompt,
                system_instruction=system_instruction,
                media_items=len(media_parts or []),
            )

            for attempt in range(max_retries):
                self._wait_for_budget(model_name, est_tokens)
                try:
                    cfg_kwargs: dict[str, Any] = {"temperature": temperature}
                    if system_instruction:
                        cfg_kwargs["system_instruction"] = system_instruction
                    if json_mode:
                        cfg_kwargs["response_mime_type"] = "application/json"
                    if use_search and spec.get("supports_search"):
                        cfg_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
                    if spec.get("thinking_level"):
                        cfg_kwargs["thinking_config"] = types.ThinkingConfig(
                            thinking_level=str(spec["thinking_level"])
                        )

                    contents: list[Any] = [safe_prompt]
                    if media_parts:
                        contents.extend(media_parts)

                    response = self.client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(**cfg_kwargs),
                    )
                    actual_tokens = est_tokens
                    if getattr(response, "usage_metadata", None):
                        total = getattr(response.usage_metadata, "total_token_count", None)
                        if isinstance(total, int) and total > 0:
                            actual_tokens = total
                    self._record_usage(model_name, actual_tokens)
                    out_text = (response.text or "").strip()
                    if out_text:
                        return out_text, model_name
                    logger.warning("[Router] Empty response from %s; switching candidate.", model_name)
                    break
                except errors.APIError as e:
                    last_error = e
                    code = getattr(e, "code", None)
                    logger.warning("[Router] APIError on %s -> Code: %s, Message: %s", model_name, code, getattr(e, "message", str(e)))
                    if code in [401, 403]:
                        raise e
                    if code == 404:
                        logger.warning("[Router] %s returned 404; caching as unavailable for session.", model_name)
                        self._unavailable_models.add(model_name)
                        break
                    if code == 400:
                        logger.warning("[Router] 400 Bad Request on %s; trying next candidate.", model_name)
                        break
                    if code in [429, 500, 502, 503, 504]:
                        if code in [503, 504] or attempt + 1 >= max_retries:
                            logger.warning("[Router] %s returned %s after SDK retries; cooling down 180s & switching model.", model_name, code)
                            self._cooldown_until[model_name] = time.monotonic() + 180.0
                            break
                        time.sleep(5.0)
                    else:
                        break
                except Exception as exc:
                    last_error = exc
                    err_str = str(exc).lower()
                    if "404" in err_str or "not_found" in err_str or "not found" in err_str:
                        self._unavailable_models.add(model_name)
                        break
                    if any(tok in err_str for tok in ("503", "504", "500", "unavailable", "timeout", "deadline_exceeded")):
                        logger.warning("[Router] %s transient timeout/503 (%s); cooling down 180s & switching model.", model_name, exc)
                        self._cooldown_until[model_name] = time.monotonic() + 180.0
                        break
                    logger.warning("[Router] Model %s error: %s", model_name, exc)
                    break

        raise QuotaExhaustedError(f"All candidates failed for pool '{pool_name}': {last_error}")

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed text chunks using gemini-embedding-2 with 404 session caching."""
        if not self._has_key or self.client is None:
            raise RuntimeError("GEMINI_API_KEY is not set in environment.")

        candidates = self._select_candidates("embeddings")
        last_error: Exception | None = None
        for model_name in candidates:
            self.assert_not_blocked(model_name)
            if model_name in self._unavailable_models or not self._can_use_today(model_name):
                continue
            try:
                est_tokens = sum(self.estimate_tokens(t) for t in texts)
                self._wait_for_budget(model_name, est_tokens)
                resp = self.client.models.embed_content(model=model_name, contents=texts)
                self._record_usage(model_name, est_tokens)
                embeddings = getattr(resp, "embeddings", None) or []
                return [list(e.values) for e in embeddings]
            except Exception as exc:
                last_error = exc
                if "404" in str(exc).lower() or "not_found" in str(exc).lower():
                    self._unavailable_models.add(model_name)
                logger.warning("[Router] Embedding model %s failed: %s", model_name, exc)
        raise QuotaExhaustedError(f"Embedding failed across pool: {last_error}")

    @staticmethod
    def extract_json(raw_text: str) -> dict[str, Any]:
        """Parse JSON cleanly even if wrapped in Markdown fences."""
        cleaned = raw_text.strip()
        fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
        if fence:
            cleaned = fence.group(1).strip()
        try:
            data = json.loads(cleaned)
            return data if isinstance(data, dict) else {"items": data}
        except json.JSONDecodeError:
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start != -1 and end > start:
                return json.loads(cleaned[start : end + 1])
            raise

    def smoke_check(self) -> dict[str, Any]:
        """Lightweight connectivity + blocklist verification for smoke_test_env.yml."""
        blocked_ok = False
        try:
            self.assert_not_blocked("gemini-4-neon")
        except ModelBlockedError:
            blocked_ok = True

        result: dict[str, Any] = {
            "config_loaded": bool(self.models),
            "models_registered": len(self.models),
            "blocklist_enforced": blocked_ok,
            "api_key_present": self._has_key,
            "live_ping_ok": False,
            "ping_model": None,
        }
        if self._has_key:
            try:
                text, used = self.generate_text(
                    pool_name="gatekeeper",
                    prompt='Respond with strict JSON: {"status": "ok"}',
                    json_mode=True,
                    max_retries=2,
                )
                parsed = self.extract_json(text)
                result["live_ping_ok"] = parsed.get("status") == "ok"
                result["ping_model"] = used
            except Exception as exc:
                result["ping_error"] = str(exc)
        return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    router = ModelRouter()
    print(json.dumps(router.smoke_check(), indent=2))
