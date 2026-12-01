"""Hybrid NVIDIA NIM (SSE Streaming) + Google GenAI Multi-Model Router (V2.2).

Key Fix (V2.2):
- Uses `stream=True` (Server-Sent Events) for ALL NVIDIA NIM `/chat/completions` calls
  with per-model `max_wall_s` (75s for fast coders, 150s for 550B Architect) so Stage 3
  completes in ~3-5 minutes without ever stalling.
- Self-healing `extract_json()` strips trailing commas and balances truncated braces cleanly.
- Dynamically queries `GET https://integrate.api.nvidia.com/v1/models` on startup.
"""

from __future__ import annotations

import base64
import fnmatch
import io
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

import requests
from google import genai
from google.genai import errors
from google.genai import types

logger = logging.getLogger("studio.router")

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"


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
    """Rate-limit-aware hybrid router across NVIDIA NIM (Streaming, 40 RPM free) and Google Gemini."""

    def __init__(
        self,
        config_path: str | Path = "config/models.json",
        state_path: str | Path = "state/quota_usage.json",
        api_key: str | None = None,
        nvidia_api_key: str | None = None,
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
        self._nvidia_global_timestamps: deque[float] = deque()
        self._load_rpd_state()

        resolved_gemini_key = api_key or os.environ.get("GEMINI_API_KEY", "").strip()
        self._has_gemini_key = bool(resolved_gemini_key)
        if resolved_gemini_key:
            http_opts_kwargs: dict[str, Any] = {
                "api_version": "v1beta",
                "timeout": 90 * 1000,
            }
            if hasattr(types, "HttpRetryOptions"):
                http_opts_kwargs["retry_options"] = types.HttpRetryOptions(
                    attempts=2,
                    initial_delay=2.0,
                    max_delay=10.0,
                    http_status_codes=[408, 429, 500, 502, 503, 504],
                )
            self.client = genai.Client(
                api_key=resolved_gemini_key,
                http_options=types.HttpOptions(**http_opts_kwargs),
            )
        else:
            self.client = None

        self.nvidia_api_key = (
            nvidia_api_key
            or os.environ.get("NVIDIA_API_KEY")
            or os.environ.get("NVAPI_KEY")
            or ""
        ).strip()
        self._has_nvidia_key = bool(self.nvidia_api_key)
        self._has_key = self._has_gemini_key or self._has_nvidia_key
        self.live_nvidia_models: set[str] = set()
        if self._has_nvidia_key:
            self._discover_live_nvidia_models()

    def _discover_live_nvidia_models(self) -> None:
        try:
            resp = requests.get(
                f"{NVIDIA_BASE_URL}/models",
                headers={"Authorization": f"Bearer {self.nvidia_api_key}", "Accept": "application/json"},
                timeout=20,
            )
            if resp.status_code == 200:
                data = resp.json().get("data", [])
                self.live_nvidia_models = {str(m.get("id", "")).strip() for m in data if m.get("id")}
                logger.info(
                    "[Router] Discovered %d live NVIDIA NIM models at startup.",
                    len(self.live_nvidia_models),
                )
        except Exception as exc:
            logger.warning("[Router] NVIDIA live catalog check skipped (%s); using configured models.", exc)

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
        return win.rpd_count < int(spec.get("rpd", 100))

    def _is_in_cooldown(self, model_name: str) -> bool:
        until = self._cooldown_until.get(model_name, 0.0)
        if until > time.monotonic():
            return True
        if model_name in self._cooldown_until:
            del self._cooldown_until[model_name]
        return False

    def _wait_nvidia_global_rpm(self, max_rpm: int = 30) -> None:
        now = time.monotonic()
        while self._nvidia_global_timestamps and (now - self._nvidia_global_timestamps[0]) >= 60.0:
            self._nvidia_global_timestamps.popleft()
        if len(self._nvidia_global_timestamps) >= max_rpm:
            wait_s = max(0.5, 60.5 - (now - self._nvidia_global_timestamps[0]))
            logger.info("[Router] NVIDIA global RPM guard sleeping %.1fs (%d/%d RPM)", wait_s, len(self._nvidia_global_timestamps), max_rpm)
            time.sleep(wait_s)
        self._nvidia_global_timestamps.append(time.monotonic())

    def _wait_for_budget(self, model_name: str, estimated_tokens: int) -> None:
        spec = self.models[model_name]
        if spec.get("provider") == "nvidia":
            self._wait_nvidia_global_rpm(max_rpm=30)
            return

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
            logger.info("[Router] Micro-sleep %.1fs for %s", sleep_sec, model_name)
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

    @staticmethod
    def _encode_media_for_nvidia(media_parts: list[Any]) -> list[dict[str, Any]]:
        encoded: list[dict[str, Any]] = []
        for item in media_parts:
            try:
                if hasattr(item, "save"):
                    buf = io.BytesIO()
                    img = item.convert("RGB")
                    img.thumbnail((800, 450))
                    img.save(buf, format="JPEG", quality=78)
                    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                    encoded.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
                elif isinstance(item, Path) and item.is_file() and item.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    mime = "image/png" if item.suffix.lower() == ".png" else "image/jpeg"
                    b64 = base64.b64encode(item.read_bytes()).decode("ascii")
                    encoded.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
                elif hasattr(item, "inline_data") and item.inline_data is not None:
                    mime = getattr(item.inline_data, "mime_type", "") or ""
                    raw_bytes = getattr(item.inline_data, "data", None)
                    if mime.startswith("image/") and raw_bytes:
                        b64 = base64.b64encode(raw_bytes).decode("ascii")
                        encoded.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
            except Exception as exc:
                logger.warning("[Router] Skipped non-image media part for NVIDIA Vision: %s", exc)
        return encoded

    def _call_nvidia(
        self,
        model_name: str,
        spec: dict[str, Any],
        prompt: str,
        system_instruction: str,
        media_parts: list[Any] | None,
        temperature: float,
        json_mode: bool,
    ) -> str:
        messages: list[dict[str, Any]] = []
        sys_text = system_instruction.strip()
        if json_mode:
            sys_text = (sys_text + "\nReturn ONLY valid JSON without markdown commentary.").strip()
        if sys_text:
            messages.append({"role": "system", "content": sys_text})

        if media_parts and spec.get("supports_vision"):
            img_parts = self._encode_media_for_nvidia(media_parts)
            user_content: Any = [{"type": "text", "text": prompt}] + img_parts if img_parts else prompt
        else:
            user_content = prompt
        messages.append({"role": "user", "content": user_content})

        chunk_timeout_s = float(spec.get("timeout_s", 35.0))
        max_tokens = int(spec.get("max_output_tokens", 4096))
        payload: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        content_chunks: list[str] = []
        t0 = time.monotonic()
        max_wall_s = float(spec.get("max_wall_s", 75.0))

        with requests.post(
            f"{NVIDIA_BASE_URL}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.nvidia_api_key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
            json=payload,
            timeout=(12.0, chunk_timeout_s),
            stream=True,
        ) as resp:
            if resp.status_code == 404:
                self._unavailable_models.add(model_name)
                raise RuntimeError(f"NVIDIA 404 model unavailable: {model_name}")
            if resp.status_code in (429, 500, 502, 503, 504):
                self._cooldown_until[model_name] = time.monotonic() + 180.0
                raise RuntimeError(f"NVIDIA HTTP {resp.status_code}: {resp.text[:160]}")
            resp.raise_for_status()

            for raw_line in resp.iter_lines(decode_unicode=True):
                if (time.monotonic() - t0) > max_wall_s:
                    logger.warning("[Router] NVIDIA %s exceeded %.0fs wall cap; finalizing.", model_name, max_wall_s)
                    break
                if not raw_line or not raw_line.startswith("data:"):
                    continue
                data_str = raw_line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except Exception:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                c = delta.get("content") or ""
                if c:
                    content_chunks.append(c)

        content = "".join(content_chunks).strip()
        content = re.sub(r"<think>[\s\S]*?</think>", "", content, flags=re.IGNORECASE).strip()
        if not content:
            self._cooldown_until[model_name] = time.monotonic() + 120.0
            raise RuntimeError(f"NVIDIA empty content from {model_name} (reasoning consumed budget)")
        logger.info("[Router] NVIDIA %s streamed %d chars in %.1fs", model_name, len(content), time.monotonic() - t0)
        return content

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
        if not self._has_key:
            raise RuntimeError("Neither NVIDIA_API_KEY nor GEMINI_API_KEY is set in environment.")

        candidates = self._select_candidates(pool_name)
        last_error: Exception | None = None

        for model_name in candidates:
            self.assert_not_blocked(model_name)
            if model_name in self._unavailable_models:
                continue
            spec = self.models.get(model_name)
            if not spec:
                continue

            provider = spec.get("provider", "gemini")
            if provider == "nvidia":
                if not self._has_nvidia_key:
                    continue
                if self.live_nvidia_models and model_name not in self.live_nvidia_models:
                    self._unavailable_models.add(model_name)
                    continue
                if use_search:
                    continue
            else:
                if not self._has_gemini_key or self.client is None:
                    continue

            if not self._can_use_today(model_name):
                continue

            max_in = int(spec.get("max_input_tokens", 24000))
            safe_prompt = self.truncate_to_token_budget(prompt, max_in)
            est_tokens = self.estimate_tokens(
                safe_prompt,
                system_instruction=system_instruction,
                media_items=len(media_parts or []),
            )

            attempts_for_model = 1 if provider == "nvidia" else max_retries

            for attempt in range(attempts_for_model):
                self._wait_for_budget(model_name, est_tokens)
                try:
                    if provider == "nvidia":
                        out_text = self._call_nvidia(
                            model_name=model_name,
                            spec=spec,
                            prompt=safe_prompt,
                            system_instruction=system_instruction,
                            media_parts=media_parts,
                            temperature=temperature,
                            json_mode=json_mode,
                        )
                        self._record_usage(model_name, est_tokens)
                        return out_text, model_name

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
                    break
                except errors.APIError as e:
                    last_error = e
                    code = getattr(e, "code", None)
                    logger.warning("[Router] Gemini APIError on %s -> Code: %s", model_name, code)
                    if code in [401, 403]:
                        raise e
                    if code == 404:
                        self._unavailable_models.add(model_name)
                        break
                    if code in [429, 500, 502, 503, 504]:
                        self._cooldown_until[model_name] = time.monotonic() + 180.0
                        break
                    break
                except Exception as exc:
                    last_error = exc
                    logger.warning("[Router] %s failed (%s); cooling down & switching candidate.", model_name, exc)
                    if "404" in str(exc).lower():
                        self._unavailable_models.add(model_name)
                    else:
                        self._cooldown_until[model_name] = time.monotonic() + 180.0
                    break

        raise QuotaExhaustedError(f"All candidates failed for pool '{pool_name}': {last_error}")

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not self._has_gemini_key or self.client is None:
            raise RuntimeError("GEMINI_API_KEY is not set for embeddings.")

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
        """Parse JSON cleanly even if wrapped in Markdown fences or slightly truncated/trailing-comma."""
        cleaned = raw_text.strip()
        fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
        if fence:
            cleaned = fence.group(1).strip()
        cleaned_no_trailing = re.sub(r",\s*([}\]])", r"\1", cleaned)
        for candidate in (cleaned, cleaned_no_trailing):
            try:
                data = json.loads(candidate)
                return data if isinstance(data, dict) else {"items": data}
            except json.JSONDecodeError:
                pass
        start = cleaned_no_trailing.find("{")
        end = cleaned_no_trailing.rfind("}")
        if start != -1:
            snippet = cleaned_no_trailing[start : end + 1] if end > start else cleaned_no_trailing[start:]
            try:
                data = json.loads(snippet)
                return data if isinstance(data, dict) else {"items": data}
            except json.JSONDecodeError:
                stack: list[str] = []
                in_str = False
                esc = False
                for ch in snippet:
                    if esc:
                        esc = False
                        continue
                    if ch == "\\":
                        esc = True
                        continue
                    if ch == '"':
                        in_str = not in_str
                        continue
                    if not in_str:
                        if ch in "{[":
                            stack.append("}" if ch == "{" else "]")
                        elif ch in "}]" and stack and stack[-1] == ch:
                            stack.pop()
                repaired = snippet.rstrip(", \t\r\n")
                if in_str:
                    repaired += '"'
                repaired += "".join(reversed(stack))
                repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
                data = json.loads(repaired)
                return data if isinstance(data, dict) else {"items": data}
        raise json.JSONDecodeError("Could not extract JSON object", cleaned, 0)

    def smoke_check(self) -> dict[str, Any]:
        blocked_ok = False
        try:
            self.assert_not_blocked("gemini-4-neon")
        except ModelBlockedError:
            blocked_ok = True

        result: dict[str, Any] = {
            "config_loaded": bool(self.models),
            "models_registered": len(self.models),
            "blocklist_enforced": blocked_ok,
            "nvidia_key_present": self._has_nvidia_key,
            "nvidia_live_models_discovered": len(self.live_nvidia_models),
            "gemini_key_present": self._has_gemini_key,
            "live_ping_ok": False,
            "ping_model": None,
        }
        if self._has_key:
            try:
                text, used = self.generate_text(
                    pool_name="gatekeeper",
                    prompt='Respond with strict JSON: {"status": "ok"}',
                    json_mode=True,
                    max_retries=1,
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
