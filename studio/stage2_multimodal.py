"""Shared Multi-Provider Real Multimodal Helper (Gemini + NVIDIA NIM Vision/Audio).

Zero fake fallback: every Vision and Audio verdict comes strictly from a real
multimodal AI model (Gemini REST API first, with automatic failover to real
NVIDIA NIM multimodal models if a Gemini free-tier model hits its daily 429 cap).
Tracks exhausted models per process so daily-429 / 404 models are skipped in 0ms.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
NVIDIA_CHAT_URL = "https://integrate.api.nvidia.com/v1/chat/completions"

GEMINI_VISION_MODELS = (
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-3.1-flash-lite-preview",
    "gemini-2.5-flash-lite",
    "gemini-2.5-pro",
    "gemma-3-27b-it",
)

GEMINI_AUDIO_MODELS = (
    "gemini-2.5-flash",
    "gemini-3-flash-preview",
    "gemini-2.5-pro",
    "gemini-2.5-flash-lite",
    "gemini-3.1-flash-lite-preview",
)

NVIDIA_VISION_MODELS = (
    "meta/llama-3.2-90b-vision-instruct",
    "meta/llama-3.2-11b-vision-instruct",
    "mistralai/mistral-small-3.1-24b-instruct-2503",
    "qwen/qwen2.5-vl-7b-instruct",
)

NVIDIA_AUDIO_MODELS = (
    "microsoft/phi-4-multimodal-instruct",
)

_DEAD_MODELS: set[str] = set()


def extract_json(raw: str) -> Any:
    txt = (raw or "").strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    try:
        return json.loads(txt)
    except Exception:
        pass
    # Fallback: extract outermost JSON object or array
    start_obj = txt.find("{")
    end_obj = txt.rfind("}")
    if start_obj != -1 and end_obj > start_obj:
        return json.loads(txt[start_obj : end_obj + 1])
    start_arr = txt.find("[")
    end_arr = txt.rfind("]")
    if start_arr != -1 and end_arr > start_arr:
        return json.loads(txt[start_arr : end_arr + 1])
    raise ValueError(f"No JSON object found in model output: {txt[:120]}")


def _is_daily_quota_error(resp_text: str) -> bool:
    low = (resp_text or "").lower()
    return ("perday" in low) or ("daily" in low) or ("quota" in low and "free_tier" in low)


def _call_gemini(
    model_name: str, parts: List[Dict[str, Any]], tag: str, timeout: int = 65
) -> Tuple[Optional[Any], bool]:
    """Returns (parsed_json_or_None, should_mark_dead)."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None, False
    gen_cfg: Dict[str, Any] = {"temperature": 0.1}
    if not model_name.startswith("gemma-"):
        gen_cfg["responseMimeType"] = "application/json"
    payload = {"contents": [{"parts": parts}], "generationConfig": gen_cfg}
    url = f"{GEMINI_BASE}/{model_name}:generateContent?key={api_key}"

    for attempt in range(2):
        try:
            resp = requests.post(url, json=payload, timeout=timeout)
            if resp.status_code == 404:
                print(f"  [{tag} 404] {model_name} unavailable -> skipping", flush=True)
                return None, True
            if resp.status_code == 429:
                if _is_daily_quota_error(resp.text) or attempt == 1:
                    print(f"  [{tag} 429] {model_name} quota exhausted -> switching model", flush=True)
                    return None, True
                print(f"  [{tag} 429] {model_name} RPM backoff 4s...", flush=True)
                time.sleep(4.0)
                continue
            if resp.status_code != 200:
                snip = resp.text[:160].replace("\n", " ")
                print(f"  [{tag} HTTP {resp.status_code}] {model_name}: {snip}", flush=True)
                if resp.status_code in (400, 403):
                    return None, False
                time.sleep(2.0)
                continue
            raw_txt = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            parsed = extract_json(raw_txt)
            print(f"  [{tag} OK] provider=gemini model={model_name}", flush=True)
            return parsed, False
        except Exception as exc:
            print(f"  [{tag} EXC] {model_name}: {str(exc)[:140]}", flush=True)
            time.sleep(2.0)
    return None, False


def _call_nvidia_vision(prompt: str, jpeg_b64: str, tag: str, timeout: int = 75) -> Optional[Any]:
    nv_key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not nv_key:
        return None
    headers = {
        "Authorization": f"Bearer {nv_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    for model_name in NVIDIA_VISION_MODELS:
        if model_name in _DEAD_MODELS:
            continue
        payload = {
            "model": model_name,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}},
                    ],
                }
            ],
            "temperature": 0.1,
            "max_tokens": 1200,
            "stream": False,
        }
        for attempt in range(2):
            try:
                resp = requests.post(NVIDIA_CHAT_URL, headers=headers, json=payload, timeout=timeout)
                if resp.status_code == 404:
                    _DEAD_MODELS.add(model_name)
                    print(f"  [{tag} NVIDIA 404] {model_name} -> skipping", flush=True)
                    break
                if resp.status_code == 429:
                    print(f"  [{tag} NVIDIA 429] {model_name} attempt {attempt + 1}", flush=True)
                    time.sleep(4.0 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    snip = resp.text[:160].replace("\n", " ")
                    print(f"  [{tag} NVIDIA HTTP {resp.status_code}] {model_name}: {snip}", flush=True)
                    if resp.status_code in (400, 403, 422):
                        break
                    time.sleep(2.0)
                    continue
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = extract_json(content)
                print(f"  [{tag} OK] provider=nvidia model={model_name}", flush=True)
                return parsed
            except Exception as exc:
                print(f"  [{tag} NVIDIA EXC] {model_name}: {str(exc)[:140]}", flush=True)
                time.sleep(2.0)
    return None


def _call_nvidia_audio(prompt: str, wav_b64: str, tag: str, timeout: int = 75) -> Optional[Any]:
    nv_key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not nv_key:
        return None
    headers = {
        "Authorization": f"Bearer {nv_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    for model_name in NVIDIA_AUDIO_MODELS:
        if model_name in _DEAD_MODELS:
            continue
        payload = {
            "model": model_name,
            "messages": [
                {
                    "role": "user",
                    "content": f'{prompt}\n<audio src="data:audio/wav;base64,{wav_b64}" />',
                }
            ],
            "temperature": 0.1,
            "max_tokens": 512,
            "stream": False,
        }
        for attempt in range(2):
            try:
                resp = requests.post(NVIDIA_CHAT_URL, headers=headers, json=payload, timeout=timeout)
                if resp.status_code == 404:
                    _DEAD_MODELS.add(model_name)
                    print(f"  [{tag} NVIDIA-Audio 404] {model_name} -> skipping", flush=True)
                    break
                if resp.status_code == 429:
                    time.sleep(4.0 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    snip = resp.text[:160].replace("\n", " ")
                    print(f"  [{tag} NVIDIA-Audio HTTP {resp.status_code}] {model_name}: {snip}", flush=True)
                    break
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = extract_json(content)
                print(f"  [{tag} OK] provider=nvidia model={model_name}", flush=True)
                return parsed
            except Exception as exc:
                print(f"  [{tag} NVIDIA-Audio EXC] {model_name}: {str(exc)[:140]}", flush=True)
                time.sleep(2.0)
    return None


def call_vision_json(prompt: str, jpeg_b64: str, tag: str = "VLM") -> Optional[Any]:
    """Call real Gemini Vision first; if quota-exhausted, fail over to real NVIDIA NIM Vision."""
    parts = [{"text": prompt}, {"inline_data": {"mime_type": "image/jpeg", "data": jpeg_b64}}]
    for model_name in GEMINI_VISION_MODELS:
        if model_name in _DEAD_MODELS:
            continue
        parsed, mark_dead = _call_gemini(model_name, parts, tag=tag, timeout=60)
        if mark_dead:
            _DEAD_MODELS.add(model_name)
        if parsed is not None:
            return parsed
    return _call_nvidia_vision(prompt, jpeg_b64, tag=tag, timeout=75)


def call_audio_json(
    parts: List[Dict[str, Any]],
    tag: str = "AudioJudge",
    fallback_prompt: Optional[str] = None,
    fallback_wav_b64: Optional[str] = None,
) -> Optional[Any]:
    """Call real Gemini Multimodal Audio first; if quota-exhausted, fail over to real NVIDIA Phi-4 Multimodal."""
    for model_name in GEMINI_AUDIO_MODELS:
        if model_name in _DEAD_MODELS:
            continue
        parsed, mark_dead = _call_gemini(model_name, parts, tag=tag, timeout=75)
        if mark_dead:
            _DEAD_MODELS.add(model_name)
        if parsed is not None:
            return parsed
    if fallback_prompt and fallback_wav_b64:
        return _call_nvidia_audio(fallback_prompt, fallback_wav_b64, tag=tag, timeout=75)
    return None
