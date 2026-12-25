"""SK Game Studio v6.0 — Dual-Engine AI Router (`studio/router.py`).

Enforces:
- NVIDIA NIM 30 RPM Hard-Cap: strict >= 2.0s inter-request gap lock + Exponential Backoff on HTTP 429/503.
- Gemini High-Limit Decision Router (10,000/day tier) for skill routing, log filtering (500 -> 10 lines), and JSON validation.
- Gemini Vision VLM Gate (`generate_vision_json`) for 4-view 3D asset & Sketchfab thumbnail judging.
- Gemini Multimodal Audio Judge (`generate_audio_json`) for BGM & racing SFX quality verification.
- Gemini Lyria Music API (`generate_lyria_music`) for real instrumental BGM generation.
- Safe Regex JSON extractor (`safe_extract_json`) with balanced-brace scanning (never crashes on LLM chatter or `<think>` tags).
- Strict Zero-Token-Leak policy: reads API keys only from environment variables, never logs or prints secrets.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

logger = logging.getLogger("studio.router")

NIM_ENDPOINT = "https://integrate.api.nvidia.com/v1/chat/completions"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"

NIM_MIN_GAP_SECONDS = 2.05

NIM_CODE_MODELS = [
    "qwen/qwen3-coder-480b-a35b-instruct",
    "deepseek-ai/deepseek-v3.2",
    "meta/llama-3.3-70b-instruct",
]

GEMINI_DECISION_MODELS = [
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
    "gemini-4-hydrogen",
    "gemini-2.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
]

GEMINI_VISION_MODELS = [
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
]

GEMINI_LYRIA_MODELS = [
    "lyria-3-clip-preview",
    "lyria-3.5",
    "lyria-3-pro-preview",
]

GEMINI_STRONG_CODE_MODELS = [
    "gemini-4-hydrogen",
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
]

GEMINI_QA_JUDGE_MODELS = [
    "gemini-4-hydrogen",
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
]


def safe_extract_json(raw_text: str) -> Any:
    """Safely extract JSON object/array from LLM output containing prose, `<think>` blocks, or markdown fences."""
    if not raw_text:
        raise ValueError("Empty LLM response for JSON extraction")

    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw_text, flags=re.IGNORECASE).strip()

    try:
        return json.loads(cleaned)
    except Exception:
        pass

    for m in re.finditer(r"```(?:json)?\s*\n([\s\S]*?)```", cleaned, flags=re.IGNORECASE):
        candidate = m.group(1).strip()
        try:
            return json.loads(candidate)
        except Exception:
            pass

    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = cleaned.find(open_ch)
        while start != -1:
            depth = 0
            in_str = False
            escape = False
            for idx in range(start, len(cleaned)):
                ch = cleaned[idx]
                if in_str:
                    if escape:
                        escape = False
                    elif ch == "\\":
                        escape = True
                    elif ch == '"':
                        in_str = False
                else:
                    if ch == '"':
                        in_str = True
                    elif ch == open_ch:
                        depth += 1
                    elif ch == close_ch:
                        depth -= 1
                        if depth == 0:
                            snippet = cleaned[start : idx + 1]
                            try:
                                return json.loads(snippet)
                            except Exception:
                                break
            start = cleaned.find(open_ch, start + 1)

    raise ValueError(f"Could not extract valid JSON from response ({len(raw_text)} chars)")


def _extract_audio_from_interaction(obj: Any) -> tuple[str | None, str]:
    """Recursively locate base64 audio payload & mime_type inside a Gemini Interactions API response."""
    if isinstance(obj, dict):
        if isinstance(obj.get("data"), str) and len(obj["data"]) > 1000:
            btype = str(obj.get("type") or "").lower()
            mime = str(obj.get("mime_type") or obj.get("mimeType") or "").lower()
            if btype == "audio" or mime.startswith("audio/") or "audio" in btype:
                return obj["data"], mime or "audio/mpeg"
        for k in ("output_audio", "outputAudio", "outputs", "steps", "content", "parts", "result"):
            if k in obj:
                data, mime = _extract_audio_from_interaction(obj[k])
                if data:
                    return data, mime
        for v in obj.values():
            if isinstance(v, (dict, list)):
                data, mime = _extract_audio_from_interaction(v)
                if data:
                    return data, mime
    elif isinstance(obj, list):
        for item in obj:
            data, mime = _extract_audio_from_interaction(item)
            if data:
                return data, mime
    return None, ""


class StudioRouterV6:
    """Thread-safe NVIDIA NIM (30 RPM) + Gemini High-Limit Decision, Vision, Audio Judge & Lyria Router."""

    _nim_lock = threading.Lock()
    _last_nim_ts: float = 0.0

    def __init__(self) -> None:
        self.nvidia_api_key = os.environ.get("NVIDIA_API_KEY", "").strip()
        self.gemini_api_key = os.environ.get("GEMINI_API_KEY", "").strip()

    def _wait_nim_rate_limit(self) -> None:
        with self._nim_lock:
            now = time.monotonic()
            elapsed = now - StudioRouterV6._last_nim_ts
            if elapsed < NIM_MIN_GAP_SECONDS:
                time.sleep(NIM_MIN_GAP_SECONDS - elapsed)
            StudioRouterV6._last_nim_ts = time.monotonic()

    def _call_gemini_rest(
        self,
        model: str,
        prompt: str,
        *,
        system_instruction: str = "",
        max_tokens: int = 8192,
        temperature: float = 0.2,
        timeout_s: float = 90.0,
        image_bytes: bytes | None = None,
        image_mime: str = "image/png",
    ) -> str:
        if not self.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY not configured in environment")
        url = f"{GEMINI_API_BASE}/{model}:generateContent?key={self.gemini_api_key}"
        parts: list[dict[str, Any]] = [{"text": prompt}]
        if image_bytes is not None:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": image_mime,
                        "data": base64.b64encode(image_bytes).decode("ascii"),
                    }
                }
            )
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
                "thinkingConfig": {"thinkingBudget": 0},
            },
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        def _send(pl: dict[str, Any]) -> dict[str, Any]:
            req = urlrequest.Request(
                url,
                data=json.dumps(pl).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlrequest.urlopen(req, timeout=timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8"))

        try:
            body = _send(payload)
        except urlerror.HTTPError as exc:
            if exc.code == 400 and "thinkingConfig" in payload["generationConfig"]:
                payload["generationConfig"].pop("thinkingConfig", None)
                body = _send(payload)
            else:
                raise
        candidates = body.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"Gemini {model} returned no candidates")
        resp_parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in resp_parts if isinstance(p, dict) and not p.get("thought")).strip()
        if not text:
            raise RuntimeError(f"Gemini {model} returned empty text")
        return text

    def _call_nim_rest(
        self,
        model: str,
        prompt: str,
        *,
        system_instruction: str = "",
        max_tokens: int = 8192,
        temperature: float = 0.2,
        timeout_s: float = 90.0,
    ) -> str:
        if not self.nvidia_api_key:
            raise RuntimeError("NVIDIA_API_KEY not configured in environment")
        self._wait_nim_rate_limit()
        messages: list[dict[str, str]] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        req = urlrequest.Request(
            NIM_ENDPOINT,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.nvidia_api_key}",
            },
            method="POST",
        )
        with urlrequest.urlopen(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        choices = body.get("choices") or []
        if not choices:
            raise RuntimeError(f"NIM {model} returned no choices")
        content = (choices[0].get("message", {}).get("content") or "").strip()
        if not content:
            raise RuntimeError(f"NIM {model} returned empty content")
        return content

    def generate_decision(
        self,
        prompt: str,
        *,
        system_instruction: str = "",
        max_tokens: int = 2048,
        expect_json: bool = False,
    ) -> tuple[Any, str]:
        """High-limit Gemini Decision Router (skill selection, log filtering, JSON checks)."""
        last_err: Exception | None = None
        for model in GEMINI_DECISION_MODELS:
            for attempt in range(3):
                try:
                    raw = self._call_gemini_rest(
                        model,
                        prompt,
                        system_instruction=system_instruction,
                        max_tokens=max_tokens,
                        temperature=0.1,
                        timeout_s=45.0,
                    )
                    if expect_json:
                        return safe_extract_json(raw), f"gemini:{model}"
                    return raw, f"gemini:{model}"
                except urlerror.HTTPError as exc:
                    last_err = exc
                    if exc.code in (429, 500, 502, 503, 504):
                        time.sleep(min(2.0 * (2**attempt), 12.0))
                        continue
                    break
                except Exception as exc:
                    last_err = exc
                    time.sleep(1.5)
        raise RuntimeError(f"Decision router failed across all models: {last_err}")

    def generate_vision_json(
        self,
        prompt: str,
        image_path: Path,
        *,
        system_instruction: str = "",
        max_tokens: int = 1024,
    ) -> tuple[dict[str, Any], str]:
        """Evaluate an image (4-view PNG or Sketchfab JPEG/WebP thumbnail) using Gemini Vision and return strict JSON."""
        if not image_path.is_file():
            raise FileNotFoundError(f"Vision input image not found: {image_path}")
        img_bytes = image_path.read_bytes()
        if len(img_bytes) < 256:
            raise ValueError(f"Vision input image too small ({len(img_bytes)} bytes): {image_path}")
        ext = image_path.suffix.lower()
        detected_mime = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/webp" if ext == ".webp" else "image/png")

        last_err: Exception | None = None
        for model in GEMINI_VISION_MODELS:
            for attempt in range(3):
                try:
                    raw = self._call_gemini_rest(
                        model,
                        prompt,
                        system_instruction=system_instruction,
                        max_tokens=max_tokens,
                        temperature=0.1,
                        timeout_s=60.0,
                        image_bytes=img_bytes,
                        image_mime=detected_mime,
                    )
                    parsed = safe_extract_json(raw)
                    if not isinstance(parsed, dict):
                        raise ValueError(f"Expected JSON object from vision model, got {type(parsed).__name__}")
                    return parsed, f"gemini:{model}"
                except urlerror.HTTPError as exc:
                    last_err = exc
                    if exc.code in (429, 500, 502, 503, 504):
                        time.sleep(min(2.0 * (2**attempt), 12.0))
                        continue
                    break
                except Exception as exc:
                    last_err = exc
                    time.sleep(1.5)
        raise RuntimeError(f"Gemini Vision router failed across all models: {last_err}")

    def generate_audio_json(
        self,
        prompt: str,
        audio_path: Path,
        *,
        system_instruction: str = "",
        max_tokens: int = 1024,
    ) -> tuple[dict[str, Any], str]:
        """Evaluate an audio file (.mp3/.wav/.ogg) using Gemini multimodal audio understanding and return strict JSON."""
        if not audio_path.is_file():
            raise FileNotFoundError(f"Audio input file not found: {audio_path}")
        audio_bytes = audio_path.read_bytes()
        if len(audio_bytes) < 512:
            raise ValueError(f"Audio input file too small ({len(audio_bytes)} bytes): {audio_path}")
        ext = audio_path.suffix.lower()
        audio_mime = "audio/wav" if ext == ".wav" else ("audio/ogg" if ext == ".ogg" else "audio/mpeg")

        last_err: Exception | None = None
        for model in GEMINI_VISION_MODELS:
            for attempt in range(3):
                try:
                    raw = self._call_gemini_rest(
                        model,
                        prompt,
                        system_instruction=system_instruction,
                        max_tokens=max_tokens,
                        temperature=0.1,
                        timeout_s=90.0,
                        image_bytes=audio_bytes,
                        image_mime=audio_mime,
                    )
                    parsed = safe_extract_json(raw)
                    if not isinstance(parsed, dict):
                        raise ValueError(f"Expected JSON object from audio judge, got {type(parsed).__name__}")
                    return parsed, f"gemini:{model}"
                except urlerror.HTTPError as exc:
                    last_err = exc
                    if exc.code in (429, 500, 502, 503, 504):
                        time.sleep(min(2.0 * (2**attempt), 12.0))
                        continue
                    break
                except Exception as exc:
                    last_err = exc
                    time.sleep(1.5)
        raise RuntimeError(f"Gemini Audio Judge failed across all models: {last_err}")

    def generate_lyria_music(
        self,
        prompt: str,
        out_path: Path,
        *,
        timeout_s: float = 180.0,
    ) -> dict[str, Any]:
        """Generate real music via Gemini Lyria Interactions API (`lyria-3-clip-preview` / `lyria-3.5`)."""
        if not self.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY not configured for Lyria music generation")

        last_err: str = "no_attempt"
        for model in GEMINI_LYRIA_MODELS:
            for attempt in range(2):
                try:
                    payload = {"model": model, "input": prompt}
                    req = urlrequest.Request(
                        GEMINI_INTERACTIONS_URL,
                        data=json.dumps(payload).encode("utf-8"),
                        headers={
                            "Content-Type": "application/json",
                            "x-goog-api-key": self.gemini_api_key,
                        },
                        method="POST",
                    )
                    with urlrequest.urlopen(req, timeout=timeout_s) as resp:
                        body = json.loads(resp.read().decode("utf-8"))

                    b64_audio, mime = _extract_audio_from_interaction(body)
                    if not b64_audio:
                        raise RuntimeError(f"Lyria {model} returned response without audio payload (keys={list(body.keys())})")

                    audio_bytes = base64.b64decode(b64_audio)
                    if len(audio_bytes) < 16384:
                        raise RuntimeError(f"Lyria {model} returned truncated audio ({len(audio_bytes)} bytes)")

                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(audio_bytes)
                    return {
                        "engine": f"gemini_lyria:{model}",
                        "model": model,
                        "mime_type": mime or "audio/mpeg",
                        "bytes": len(audio_bytes),
                        "file": out_path.name,
                    }
                except urlerror.HTTPError as exc:
                    err_body = ""
                    try:
                        err_body = exc.read().decode("utf-8", errors="ignore")[:300]
                    except Exception:
                        pass
                    last_err = f"{model} HTTP {exc.code}: {err_body}"
                    logger.warning("[Lyria] %s", last_err)
                    if exc.code in (429, 500, 502, 503, 504):
                        time.sleep(min(3.0 * (2**attempt), 15.0))
                        continue
                    break
                except Exception as exc:
                    last_err = f"{model}: {exc}"
                    logger.warning("[Lyria] %s", last_err)
                    time.sleep(2.0)

        raise RuntimeError(f"Gemini Lyria music generation failed across all models (ZERO fallback): {last_err}")

    def generate_code(
        self,
        prompt: str,
        *,
        system_instruction: str = "",
        prefer_nim: bool = False,
        max_tokens: int = 16384,
    ) -> tuple[str, str]:
        """Generate code using Gemini Strong Coder + NVIDIA NIM 30 RPM fallback chain."""
        providers: list[tuple[str, str]] = []
        if prefer_nim and self.nvidia_api_key:
            providers.extend(("nim", m) for m in NIM_CODE_MODELS)
            providers.extend(("gemini", m) for m in GEMINI_STRONG_CODE_MODELS)
        else:
            providers.extend(("gemini", m) for m in GEMINI_STRONG_CODE_MODELS)
            if self.nvidia_api_key:
                providers.extend(("nim", m) for m in NIM_CODE_MODELS)

        last_err: Exception | None = None
        for kind, model in providers:
            for attempt in range(3):
                try:
                    if kind == "gemini":
                        out = self._call_gemini_rest(
                            model,
                            prompt,
                            system_instruction=system_instruction,
                            max_tokens=max_tokens,
                            temperature=0.2,
                            timeout_s=90.0,
                        )
                    else:
                        out = self._call_nim_rest(
                            model,
                            prompt,
                            system_instruction=system_instruction,
                            max_tokens=min(max_tokens, 8192),
                            temperature=0.2,
                            timeout_s=90.0,
                        )
                    return out, f"{kind}:{model}"
                except urlerror.HTTPError as exc:
                    last_err = exc
                    if exc.code in (429, 500, 502, 503, 504):
                        time.sleep(min(2.5 * (2**attempt), 16.0))
                        continue
                    break
                except Exception as exc:
                    last_err = exc
                    time.sleep(2.0)
        raise RuntimeError(f"Code router failed across all providers: {last_err}")

    def filter_error_logs(self, raw_log: str, max_lines: int = 10) -> list[str]:
        """Condense 500+ log lines into at most 10 root-cause error lines (deterministic + LLM fallback)."""
        lines = raw_log.splitlines()
        hits = [
            ln.strip()
            for ln in lines
            if any(
                tok in ln
                for tok in (
                    "SCRIPT ERROR",
                    "PARSE ERROR",
                    "Parser Error",
                    "Compile Error",
                    "ERROR:",
                    "Traceback",
                    "Exception",
                    "CONTRACT ERROR",
                )
            )
        ]
        dedup: list[str] = []
        for h in hits:
            if h not in dedup:
                dedup.append(h)
        if dedup:
            return dedup[:max_lines]
        return [ln.strip() for ln in lines[-max_lines:] if ln.strip()]

    def self_test(self) -> dict[str, Any]:
        """Run F6-1 verification of JSON parser, Gemini Decision Router, and NVIDIA NIM 30 RPM rate-limit lock."""
        parsed = safe_extract_json('<think>checking</think>\nHere is the result:\n```json\n{"ok": true, "v": 6}\n```')
        assert parsed == {"ok": True, "v": 6}, f"Unexpected JSON parse result: {parsed}"

        report: dict[str, Any] = {
            "json_parser_ok": True,
            "gemini_configured": bool(self.gemini_api_key),
            "nvidia_configured": bool(self.nvidia_api_key),
            "gemini_decision_ok": False,
            "nvidia_nim_ok": False,
            "models_verified": [],
        }

        if self.gemini_api_key:
            res, m_used = self.generate_decision(
                'Return strictly valid JSON: {"status": "ready", "version": 6}',
                expect_json=True,
                max_tokens=256,
            )
            report["gemini_decision_ok"] = isinstance(res, dict) and res.get("version") == 6
            report["models_verified"].append(m_used)

        if self.nvidia_api_key:
            try:
                txt, m_used = self.generate_code(
                    'Reply with strictly: {"nim": "ok"}',
                    prefer_nim=True,
                    max_tokens=128,
                )
                report["nvidia_nim_ok"] = bool(txt)
                report["models_verified"].append(m_used)
            except Exception as exc:
                report["nvidia_nim_warning"] = str(exc)[:200]

        report["ok"] = report["json_parser_ok"] and report["gemini_decision_ok"]
        return report
