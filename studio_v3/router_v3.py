"""Studio V3.2 Hybrid Router (UPG-1: Strict 30 RPM NVIDIA NIM Hard-Cap + 2.0s Gap + 429 Backoff
+ High-Limit Gemini Decision/Log-Filter Router + Lyria 3.5 / TTS v1beta).

Key guarantees:
1. Strict 30 RPM hard-cap for NVIDIA NIM using BOTH a >=2.0s inter-call gap AND a 60s sliding-window
   deque, plus HTTP 429 exponential backoff with jitter (never crosses 40 RPM limit).
2. High-limit Gemini `decision_router` (decide_route, filter_error_log, validate_json_payload)
   handles skill routing, agent selection, 500-line error log distillation, and JSON repair
   without consuming NVIDIA NIM RPM quota.
3. Dynamic NVIDIA `/v1/models` startup discovery so retired models are skipped automatically.
4. 180s failure cooldown NEVER blocks execution — failed models are skipped in <1ms and the router
   immediately jumps to the next fallback.
5. Official Gemini API endpoints:
   - Text / Reasoning: `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.5-flash-lite`
   - Music (Copyright-free BGM): `lyria-3.5` (v1beta Interactions API) -> `models/lyria-realtime-exp` -> procedural WAV.
   - TTS (Voices, max 3-4 lines/game): `gemini-3.8-flash-tts` -> `gemini-3.8-flash-lite-tts` (`api_version="v1beta"`).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import random
import re
import threading
import time
import wave
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
import requests

logger = logging.getLogger("studio_v3.router")


class StudioRouterV3:
    """NVIDIA-first coding router (strict 30 RPM cap + 429 backoff) + Gemini high-limit decision router."""

    def __init__(self, config_path: str | Path | None = None) -> None:
        cfg_file = Path(config_path) if config_path else Path(__file__).parent / "config_v3.json"
        self.config: dict[str, Any] = json.loads(cfg_file.read_text(encoding="utf-8"))
        self.nvidia_base: str = self.config.get("nvidia_base_url", "https://integrate.api.nvidia.com/v1").rstrip("/")
        self.nvidia_key: str = os.environ.get("NVIDIA_API_KEY", "").strip()
        self.gemini_key: str = os.environ.get("GEMINI_API_KEY", "").strip()

        # UPG-1: Strict 30 RPM Hard-Cap + >=2.0s gap + 429 backoff
        self.rpm_limit: int = min(30, max(1, int(self.config.get("nvidia_rpm_limit", 30))))
        self.min_gap_s: float = max(2.0, float(self.config.get("nvidia_min_gap_s", 2.0)), 60.0 / self.rpm_limit)
        self.max_429_retries: int = int(self.config.get("nvidia_429_max_retries", 3))
        self.base_429_backoff_s: float = float(self.config.get("nvidia_429_base_backoff_s", 2.5))
        self.cooldown_s: float = float(self.config.get("failure_cooldown_s", 180.0))

        self._nv_lock = threading.Lock()
        self._last_nv_call: float = 0.0
        self._nv_window: deque[float] = deque()
        self._nv_429_count: int = 0
        self._cooldown_until: dict[str, float] = {}
        self.live_nvidia_models: set[str] = set()
        self.call_stats: list[dict[str, Any]] = []

        if self.nvidia_key:
            self.discover_nvidia_models()

    def get_nim_rpm_metrics(self) -> dict[str, Any]:
        """Return live NVIDIA NIM hard-cap rate limiter telemetry."""
        with self._nv_lock:
            now = time.monotonic()
            while self._nv_window and (now - self._nv_window[0]) >= 60.0:
                self._nv_window.popleft()
            return {
                "rpm_hard_cap": self.rpm_limit,
                "min_gap_s": round(self.min_gap_s, 2),
                "calls_in_last_60s": len(self._nv_window),
                "max_429_retries": self.max_429_retries,
                "base_429_backoff_s": self.base_429_backoff_s,
                "total_429_events": self._nv_429_count,
                "active_cooldown_models": [m for m, until in self._cooldown_until.items() if now < until],
            }

    def discover_nvidia_models(self) -> set[str]:
        """Query GET /v1/models at startup so retired models are cleanly skipped."""
        try:
            resp = requests.get(
                f"{self.nvidia_base}/models",
                headers={"Authorization": f"Bearer {self.nvidia_key}"},
                timeout=20,
            )
            if resp.status_code == 200:
                data = resp.json().get("data", [])
                self.live_nvidia_models = {str(m.get("id", "")) for m in data if m.get("id")}
                logger.info("[RouterV3] Discovered %d live NVIDIA NIM models.", len(self.live_nvidia_models))
            else:
                logger.warning("[RouterV3] NVIDIA /models returned HTTP %s", resp.status_code)
        except Exception as exc:
            logger.warning("[RouterV3] NVIDIA /models discovery skipped: %s", exc)
        return self.live_nvidia_models

    def _pace_nvidia(self) -> None:
        """Enforce BOTH >=2.0s spacing AND <=30 requests per rolling 60s window."""
        with self._nv_lock:
            now = time.monotonic()
            while self._nv_window and (now - self._nv_window[0]) >= 60.0:
                self._nv_window.popleft()

            if len(self._nv_window) >= self.rpm_limit:
                window_wait = 60.05 - (now - self._nv_window[0])
                if window_wait > 0:
                    logger.info("[RouterV3] 30 RPM window full; sleeping %.2fs to stay under cap.", window_wait)
                    time.sleep(window_wait)
                now = time.monotonic()
                while self._nv_window and (now - self._nv_window[0]) >= 60.0:
                    self._nv_window.popleft()

            if self._last_nv_call > 0:
                gap_wait = self.min_gap_s - (now - self._last_nv_call)
                if gap_wait > 0:
                    time.sleep(gap_wait)

            ts = time.monotonic()
            self._last_nv_call = ts
            self._nv_window.append(ts)

    def _is_cooling_down(self, model_id: str) -> bool:
        until = self._cooldown_until.get(model_id, 0.0)
        return time.monotonic() < until

    def _mark_failed(self, model_id: str, reason: str) -> None:
        self._cooldown_until[model_id] = time.monotonic() + self.cooldown_s
        logger.warning(
            "[RouterV3] %s failed (%s). Put on %.0fs skip-list; jumping immediately to next fallback.",
            model_id,
            reason,
            self.cooldown_s,
        )

    def _call_nvidia_sse(
        self,
        model_id: str,
        prompt: str,
        system_prompt: str = "",
        max_tokens: int = 4096,
        max_wall_s: float = 75.0,
        image_paths: list[str | Path] | None = None,
    ) -> str:
        if not self.nvidia_key:
            raise RuntimeError("NVIDIA_API_KEY not set")
        if self.live_nvidia_models and model_id not in self.live_nvidia_models:
            raise RuntimeError(f"Model {model_id} not in live NVIDIA /v1/models catalog")

        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        if image_paths:
            content_parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
            for img_p in image_paths:
                p = Path(img_p)
                if p.is_file():
                    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
                    content_parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
            messages.append({"role": "user", "content": content_parts})
        else:
            messages.append({"role": "user", "content": prompt})

        payload = {
            "model": model_id,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.4,
            "stream": True,
        }
        headers = {
            "Authorization": f"Bearer {self.nvidia_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }

        last_err: Exception | None = None
        for attempt in range(self.max_429_retries + 1):
            self._pace_nvidia()
            t0 = time.monotonic()
            chunks: list[str] = []
            reasoning_chunks: list[str] = []
            read_timeout = min(max_wall_s, 180.0)
            with requests.post(
                f"{self.nvidia_base}/chat/completions",
                headers=headers,
                json=payload,
                stream=True,
                timeout=(15.0, read_timeout),
            ) as resp:
                if resp.status_code == 429:
                    self._nv_429_count += 1
                    retry_after = resp.headers.get("Retry-After", "").strip()
                    backoff = self.base_429_backoff_s * (2 ** attempt) + random.uniform(0.2, 0.8)
                    if retry_after.isdigit():
                        backoff = max(backoff, float(retry_after))
                    backoff = min(backoff, 25.0)
                    last_err = RuntimeError(f"HTTP 429 Rate Limited (attempt {attempt + 1}/{self.max_429_retries + 1})")
                    if attempt < self.max_429_retries:
                        logger.warning("[RouterV3] %s HTTP 429; backing off %.2fs...", model_id, backoff)
                        time.sleep(backoff)
                        continue
                    raise last_err
                if resp.status_code != 200:
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:240]}")

                for raw_line in resp.iter_lines(decode_unicode=True):
                    if time.monotonic() - t0 > max_wall_s:
                        if chunks:
                            logger.warning(
                                "[RouterV3] %s hit wall cap %.1fs with %d chunks; returning partial.",
                                model_id,
                                max_wall_s,
                                len(chunks),
                            )
                            break
                        raise TimeoutError(f"Exceeded wall cap {max_wall_s}s with 0 tokens")
                    if not raw_line or not raw_line.startswith("data:"):
                        continue
                    data_str = raw_line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        ev = json.loads(data_str)
                        delta = (ev.get("choices") or [{}])[0].get("delta") or {}
                        tok = delta.get("content")
                        if tok:
                            chunks.append(tok)
                        else:
                            rtok = delta.get("reasoning_content")
                            if rtok:
                                reasoning_chunks.append(rtok)
                    except json.JSONDecodeError:
                        continue

            text = "".join(chunks).strip()
            if not text and reasoning_chunks:
                raise RuntimeError("Reasoning-only SSE response (0 content tokens); falling back")
            if not text:
                raise RuntimeError("Empty SSE response (0 content tokens)")
            return text

        raise last_err or RuntimeError(f"NVIDIA NIM call failed for {model_id}")

    def _call_gemini(
        self,
        model_id: str,
        prompt: str,
        system_prompt: str = "",
        max_tokens: int = 4096,
        thinking: str | None = None,
        image_paths: list[str | Path] | None = None,
    ) -> str:
        if not self.gemini_key:
            raise RuntimeError("GEMINI_API_KEY not set")
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.gemini_key, http_options={"timeout": 45000})
        full_prompt = f"{system_prompt}\n\n{prompt}".strip() if system_prompt else prompt

        contents: list[Any] = [full_prompt]
        if image_paths:
            for img_p in image_paths:
                p = Path(img_p)
                if p.is_file():
                    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
                    contents.append(types.Part.from_bytes(data=p.read_bytes(), mime_type=mime))

        cfg_kwargs: dict[str, Any] = {"max_output_tokens": max_tokens, "temperature": 0.3}
        if thinking:
            try:
                cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking)
            except Exception:
                pass
        resp = None
        for gem_try in range(2):
            try:
                resp = client.models.generate_content(
                    model=model_id,
                    contents=contents,
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
                break
            except Exception as gexc:
                if gem_try == 0 and ("503" in str(gexc) or "UNAVAILABLE" in str(gexc)):
                    time.sleep(2.5)
                    continue
                raise
        text = (resp.text or "").strip() if resp else ""
        if not text:
            raise RuntimeError(f"Empty Gemini response from {model_id}")
        return text

    def generate(
        self,
        role: str,
        prompt: str,
        system_prompt: str = "",
        image_paths: list[str | Path] | None = None,
        max_tokens: int | None = None,
        max_wall_s: float | None = None,
    ) -> tuple[str, str]:
        """Run a role through its configured multi-tier fallback chain. Returns (text, used_model)."""
        role_cfg = self.config["roles"].get(role)
        if not role_cfg:
            raise ValueError(f"Unknown router role: {role}")

        toks = max_tokens or int(role_cfg.get("max_tokens", 4096))
        wall = max_wall_s or float(role_cfg.get("max_wall_s", 75.0))
        errors: list[str] = []

        for entry in role_cfg["models"]:
            provider = entry["provider"]
            model_id = entry["id"]
            if self._is_cooling_down(model_id):
                logger.info("[RouterV3] Skipping %s (on 180s cooldown, 0ms delay).", model_id)
                continue

            t0 = time.monotonic()
            try:
                if provider == "nvidia":
                    out = self._call_nvidia_sse(
                        model_id=model_id,
                        prompt=prompt,
                        system_prompt=system_prompt,
                        max_tokens=toks,
                        max_wall_s=wall,
                        image_paths=image_paths,
                    )
                else:
                    out = self._call_gemini(
                        model_id=model_id,
                        prompt=prompt,
                        system_prompt=system_prompt,
                        max_tokens=toks,
                        thinking=entry.get("thinking"),
                        image_paths=image_paths,
                    )
                elapsed = round(time.monotonic() - t0, 2)
                self.call_stats.append(
                    {"role": role, "model": model_id, "provider": provider, "status": "ok", "elapsed_s": elapsed}
                )
                return out, model_id
            except Exception as exc:
                elapsed = round(time.monotonic() - t0, 2)
                err_msg = f"{model_id}: {exc}"
                errors.append(err_msg)
                self.call_stats.append(
                    {
                        "role": role,
                        "model": model_id,
                        "provider": provider,
                        "status": "fail",
                        "elapsed_s": elapsed,
                        "error": str(exc)[:200],
                    }
                )
                self._mark_failed(model_id, str(exc)[:140])

        raise RuntimeError(f"All models failed for role '{role}': " + " | ".join(errors))

    def decide_route(
        self,
        task_description: str,
        candidates: list[str],
        max_pick: int = 3,
    ) -> dict[str, Any]:
        """Select up to `max_pick` best candidates (e.g. Godot skills or agents) using Gemini decision_router."""
        capped = max(1, min(int(max_pick), 3))
        prompt = (
            "You are the SK Game Studio lean decision router. "
            f"Pick at most {capped} most relevant items from the candidate list for the task.\n"
            f"Task: {task_description}\n"
            f"Candidates: {json.dumps(candidates, ensure_ascii=False)}\n"
            'Return ONLY valid JSON: {"selected": ["..."], "reason": "short reason"}'
        )
        raw, used = self.generate("decision_router", prompt, max_tokens=512, max_wall_s=25.0)
        parsed = self.extract_json(raw)
        selected = [s for s in (parsed.get("selected") or []) if s in candidates][:capped]
        if not selected and candidates:
            selected = candidates[:capped]
        return {"selected": selected, "reason": str(parsed.get("reason", "")), "model_used": used}

    def filter_error_log(self, raw_log: str, max_lines: int = 10) -> dict[str, Any]:
        """Distill a verbose 500+ line build/runtime log into the exact <=10 root-cause lines via Gemini decision_router."""
        lines = raw_log.splitlines()
        snippet = "\n".join(lines[-250:]) if len(lines) > 250 else raw_log
        prompt = (
            "Extract the real root-cause error lines from this build/Godot log. "
            f"Return at most {max_lines} exact lines and a 1-sentence fix hint.\n"
            'Return ONLY valid JSON: {"error_lines": ["..."], "root_cause": "...", "fix_hint": "..."}\n\n'
            f"LOG:\n{snippet[:12000]}"
        )
        try:
            raw, used = self.generate("decision_router", prompt, max_tokens=768, max_wall_s=25.0)
            parsed = self.extract_json(raw)
            err_lines = [str(x) for x in (parsed.get("error_lines") or [])][:max_lines]
            return {
                "error_lines": err_lines,
                "root_cause": str(parsed.get("root_cause", "")),
                "fix_hint": str(parsed.get("fix_hint", "")),
                "model_used": used,
            }
        except Exception as exc:
            pat = re.compile(r"(SCRIPT ERROR|ERROR:|Parse Error|Traceback|Exception|FAILED|exit code [1-9])", re.I)
            hits = [ln.strip() for ln in lines if pat.search(ln)][:max_lines]
            return {
                "error_lines": hits or lines[-min(max_lines, len(lines)):],
                "root_cause": f"Fallback regex extraction ({exc})",
                "fix_hint": "Inspect extracted error lines.",
                "model_used": "local_regex_fallback",
            }

    def validate_json_payload(self, raw_text: str, schema_hint: str = "") -> dict[str, Any]:
        """Parse JSON locally first; if malformed, repair via Gemini decision_router."""
        try:
            return {"valid": True, "data": self.extract_json(raw_text), "repaired": False, "model_used": "local_parser"}
        except Exception:
            prompt = (
                "Fix the following malformed JSON and return ONLY valid JSON.\n"
                f"Schema hint: {schema_hint}\n\nRAW:\n{raw_text[:8000]}"
            )
            repaired_raw, used = self.generate("decision_router", prompt, max_tokens=2048, max_wall_s=25.0)
            return {"valid": True, "data": self.extract_json(repaired_raw), "repaired": True, "model_used": used}

    def generate_music_lyria(self, prompt: str, out_path: str | Path, duration_s: int = 12) -> dict[str, Any]:
        """Generate original copyright-free BGM using official Lyria 3.5 Interactions API (v1beta),
        with fallback to Lyria RealTime WebSockets and local procedural WAV."""
        out_p = Path(out_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        audio_cfg = self.config.get("audio", {})
        primary_model = audio_cfg.get("music_primary", "lyria-3.5")
        rt_model = audio_cfg.get("music_realtime_fallback", "models/lyria-realtime-exp")

        if self.gemini_key:
            try:
                resp = requests.post(
                    "https://generativelanguage.googleapis.com/v1beta/interactions",
                    headers={"x-goog-api-key": self.gemini_key, "Content-Type": "application/json"},
                    json={"model": primary_model, "input": prompt},
                    timeout=(10.0, 25.0),
                )
                if resp.status_code == 200:
                    data = resp.json()
                    audio_bytes: bytes | None = None
                    mime_type = "audio/mpeg"
                    for step in data.get("steps") or data.get("outputs") or []:
                        blocks = step.get("content") if isinstance(step, dict) else []
                        if isinstance(blocks, list):
                            for blk in blocks:
                                if isinstance(blk, dict) and blk.get("type") == "audio" and blk.get("data"):
                                    audio_bytes = base64.b64decode(blk["data"])
                                    mime_type = blk.get("mime_type") or mime_type
                                    break
                        if audio_bytes:
                            break
                    if audio_bytes:
                        final_path = out_p.with_suffix(".mp3" if "mpeg" in mime_type or "mp3" in mime_type else ".wav")
                        final_path.write_bytes(audio_bytes)
                        return {
                            "status": "ok",
                            "model": primary_model,
                            "method": "interactions_rest_v1beta",
                            "path": str(final_path),
                            "bytes": len(audio_bytes),
                        }
                    logger.warning("[RouterV3] Lyria 3.5 returned HTTP 200 without audio block; jumping to WebSocket.")
                else:
                    logger.warning("[RouterV3] Lyria 3.5 HTTP %s (0ms skip to WebSocket).", resp.status_code)
            except Exception as exc:
                logger.warning("[RouterV3] Lyria 3.5 REST call failed: %s", exc)

            try:
                pcm_bytes = asyncio.run(asyncio.wait_for(self._capture_lyria_realtime_pcm(rt_model, prompt, duration_s=duration_s), timeout=30.0))
                if pcm_bytes:
                    wav_path = out_p.with_suffix(".wav")
                    with wave.open(str(wav_path), "wb") as wf:
                        wf.setnchannels(2)
                        wf.setsampwidth(2)
                        wf.setframerate(48000)
                        wf.writeframes(pcm_bytes)
                    return {
                        "status": "ok",
                        "model": rt_model,
                        "method": "websocket_live_music",
                        "path": str(wav_path),
                        "bytes": wav_path.stat().st_size,
                    }
            except Exception as exc:
                logger.warning("[RouterV3] Lyria RealTime WebSocket fallback failed: %s", exc)

        wav_path = out_p.with_suffix(".wav")
        self._write_procedural_bgm(wav_path, duration_s=max(6, min(duration_s, 15)))
        return {
            "status": "fallback_procedural",
            "model": "local_procedural_wav",
            "method": "numpy_synth",
            "path": str(wav_path),
            "bytes": wav_path.stat().st_size,
        }

    async def _capture_lyria_realtime_pcm(self, model_id: str, prompt: str, duration_s: int = 8) -> bytes:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.gemini_key, http_options={"api_version": "v1alpha"})
        pcm_chunks: list[bytes] = []
        target_bytes = 48000 * 2 * 2 * max(4, min(duration_s, 12))

        async with client.aio.live.music.connect(model=model_id) as session:
            await session.set_weighted_prompts(prompts=[types.WeightedPrompt(text=prompt, weight=1.0)])
            await session.set_music_generation_config(
                config=types.LiveMusicGenerationConfig(bpm=128, temperature=1.0)
            )
            await session.play()
            t0 = time.monotonic()
            async for message in session.receive():
                sc = getattr(message, "server_content", None)
                if sc and getattr(sc, "audio_chunks", None):
                    for chunk in sc.audio_chunks:
                        if getattr(chunk, "data", None):
                            pcm_chunks.append(bytes(chunk.data))
                if sum(len(c) for c in pcm_chunks) >= target_bytes or (time.monotonic() - t0) > 25.0:
                    await session.stop()
                    break
        return b"".join(pcm_chunks)

    def generate_tts_v1beta(self, text: str, out_wav: str | Path, voice_name: str = "Kore") -> dict[str, Any]:
        """Generate studio voiceover using official Gemini 3.8 TTS on mandatory v1beta API."""
        out_p = Path(out_wav).with_suffix(".wav")
        out_p.parent.mkdir(parents=True, exist_ok=True)
        audio_cfg = self.config.get("audio", {})
        models_to_try = [
            audio_cfg.get("tts_primary", "gemini-3.8-flash-tts"),
            audio_cfg.get("tts_fallback", "gemini-3.8-flash-lite-tts"),
            "gemini-2.5-flash-preview-tts",
        ]
        errors: list[str] = []

        if self.gemini_key:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=self.gemini_key, http_options={"api_version": "v1beta", "timeout": 30000})
            for m_id in models_to_try:
                try:
                    resp = client.models.generate_content(
                        model=m_id,
                        contents=text,
                        config=types.GenerateContentConfig(
                            response_modalities=["AUDIO"],
                            speech_config=types.SpeechConfig(
                                voice_config=types.VoiceConfig(
                                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                                )
                            ),
                        ),
                    )
                    for cand in getattr(resp, "candidates", []) or []:
                        for part in getattr(cand.content, "parts", []) or []:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                raw = inline.data
                                pcm = base64.b64decode(raw) if isinstance(raw, str) else bytes(raw)
                                if pcm[:4] == b"RIFF":
                                    out_p.write_bytes(pcm)
                                else:
                                    with wave.open(str(out_p), "wb") as wf:
                                        wf.setnchannels(1)
                                        wf.setsampwidth(2)
                                        wf.setframerate(24000)
                                        wf.writeframes(pcm)
                                return {
                                    "status": "ok",
                                    "model": m_id,
                                    "api_version": "v1beta",
                                    "path": str(out_p),
                                    "bytes": out_p.stat().st_size,
                                }
                    errors.append(f"{m_id}: no audio part returned")
                except Exception as exc:
                    errors.append(f"{m_id}: {exc}")

        return {"status": "failed", "errors": errors, "path": str(out_p)}

    @staticmethod
    def _write_procedural_bgm(wav_path: Path, duration_s: int = 8) -> None:
        sr = 22050
        t = np.linspace(0, duration_s, int(sr * duration_s), endpoint=False)
        sig = (
            0.35 * np.sin(2 * math.pi * 110.0 * t)
            + 0.25 * np.sin(2 * math.pi * 220.0 * t) * (0.5 + 0.5 * np.sin(2 * math.pi * 2.0 * t))
            + 0.15 * np.sin(2 * math.pi * 330.0 * t) * (0.5 + 0.5 * np.sin(2 * math.pi * 4.0 * t))
        )
        pcm = (np.clip(sig, -1.0, 1.0) * 32767.0).astype(np.int16)
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())

    @staticmethod
    def extract_json(raw: str) -> Any:
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE | re.MULTILINE)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            match = re.search(r"(\{.*\}|\[.*\])", cleaned, flags=re.DOTALL)
            if match:
                candidate = re.sub(r",\s*([}\]])", r"\1", match.group(1))
                return json.loads(candidate)
            raise
