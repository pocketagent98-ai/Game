"""SK Game Studio v7.0 — `dsh` (DeepSeek Harness) & Multi-Provider Agent Runner (`studio/dsh_runner.py`).

Uses real `dsh` CLI when available or executes structured multi-turn tool-calling loops
backed by NVIDIA NIM (30 RPM hard-cap, live catalog discovery with broad coding/chat
matching & non-embedded fallback selection, instant skip on non-tool HTTP 400/403/422)
and Gemini API (reserved primarily for Vision Critic / decision routing to protect free quota).
Zero hardcoded game GDScript/scene code lives in this module.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

from studio.agent_tools import AgentToolBelt
from studio.router import GEMINI_API_BASE, NIM_ENDPOINT, safe_extract_json

logger = logging.getLogger("studio.dsh_runner")

NIM_MIN_GAP_SECONDS = 2.05

# Curated broad NIM fallback list if live /v1/models discovery returns empty or fails
FALLBACK_NIM_MODELS = [
    "deepseek-ai/deepseek-v3.2",
    "qwen/qwen3-coder-480b-a35b-instruct",
    "meta/llama-3.3-70b-instruct",
    "mistralai/mistral-large-2-instruct",
    "qwen/qwen2.5-coder-32b-instruct",
]

GEMINI_VISION_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]

TOOL_DECLARATIONS_TEXT = """
Available sandbox tools (return valid JSON tool_calls to execute):
1. list_files(path=".")
2. read_file(path, max_chars=24000)
3. write_file(path, content)
4. write_files_batch(files=[{"path": "...", "content": "..."}])
5. patch_file(path, old_text, new_text)
6. inspect_glb(path)
7. run_godot_import(timeout_s=90)
8. run_godot_smoke(frames=120, width=1280, height=720, timeout_s=60)
9. capture_visual_audit()
"""


class DshAgentRunner:
    """Executes specialist CCGS agents with `dsh` / NIM / Gemini tool-calling loops."""

    _nim_lock = threading.Lock()
    _last_nim_ts: float = 0.0
    _discovered_nim_models: list[str] | None = None
    _bad_tool_models: set[str] = set()

    def __init__(self, tool_belt: AgentToolBelt) -> None:
        self.tools = tool_belt
        self.nvidia_api_key = os.environ.get("NVIDIA_API_KEY", "").strip()
        self.gemini_api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        self.dsh_bin = shutil.which("dsh")

    def _pace_nim(self) -> None:
        with self._nim_lock:
            now = time.monotonic()
            gap = now - DshAgentRunner._last_nim_ts
            if gap < NIM_MIN_GAP_SECONDS:
                time.sleep(NIM_MIN_GAP_SECONDS - gap)
            DshAgentRunner._last_nim_ts = time.monotonic()

    def discover_nim_models(self) -> list[str]:
        """Discover all models from NIM /v1/models, log count, and rank coding/chat models."""
        if DshAgentRunner._discovered_nim_models is not None:
            return list(DshAgentRunner._discovered_nim_models)

        catalog_ids: list[str] = []
        if self.nvidia_api_key:
            try:
                req = urlrequest.Request(
                    "https://integrate.api.nvidia.com/v1/models",
                    headers={"Authorization": f"Bearer {self.nvidia_api_key}"},
                    method="GET",
                )
                with urlrequest.urlopen(req, timeout=20) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                data = body.get("data") if isinstance(body, dict) else []
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict) and item.get("id"):
                            catalog_ids.append(str(item["id"]).strip())
            except Exception as exc:
                logger.warning("NIM model discovery failed (%s); using curated fallback list", str(exc)[:140])

        logger.info("NIM catalog models discovered: %d", len(catalog_ids))

        if not catalog_ids:
            ranked = list(FALLBACK_NIM_MODELS)
        else:
            preferred_kw = ("deepseek", "coder", "qwen", "llama", "mistral", "nemotron", "gemma", "instruct", "chat")
            exclude_kw = ("embed", "rerank", "guard", "safety", "audio", "whisper", "tts", "clip", "sdxl", "flux")
            matched: list[str] = []
            others: list[str] = []
            for mid in catalog_ids:
                low = mid.lower()
                if any(ex in low for ex in exclude_kw):
                    continue
                if any(kw in low for kw in preferred_kw):
                    matched.append(mid)
                else:
                    others.append(mid)
            # Prioritize deepseek / coder / qwen / llama first
            priority_order = ("deepseek", "coder", "qwen3", "qwen2.5", "qwen", "llama-3.3", "llama", "mistral")

            def _prio(m: str) -> tuple[int, str]:
                ml = m.lower()
                for idx, tok in enumerate(priority_order):
                    if tok in ml:
                        return (idx, m)
                return (len(priority_order), m)

            matched.sort(key=_prio)
            ranked = matched + others[:12]

        for fb in FALLBACK_NIM_MODELS:
            if fb not in ranked:
                ranked.append(fb)

        DshAgentRunner._discovered_nim_models = ranked
        return list(ranked)

    def _call_nim_chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 4096,
        temperature: float = 0.2,
        timeout_s: float = 75.0,
    ) -> str:
        if not self.nvidia_api_key:
            raise RuntimeError("NVIDIA_API_KEY missing")
        self._pace_nim()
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
            raise RuntimeError(f"NIM {model} returned empty choices")
        msg = choices[0].get("message") or {}
        content = (msg.get("content") or msg.get("reasoning_content") or "").strip()
        if not content:
            raise RuntimeError(f"NIM {model} returned empty content")
        return content

    def _call_gemini_chat(
        self,
        model: str,
        prompt: str,
        *,
        system_instruction: str = "",
        image_paths: list[str] | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.2,
        timeout_s: float = 75.0,
    ) -> str:
        if not self.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY missing")
        parts: list[dict[str, Any]] = [{"text": prompt}]
        if image_paths:
            import base64
            from pathlib import Path

            for ip in image_paths[:4]:
                p = Path(ip)
                if p.is_file():
                    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                    parts.append({"inline_data": {"mime_type": "image/png", "data": b64}})

        url = f"{GEMINI_API_BASE}/{model}:generateContent?key={self.gemini_api_key}"
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        req = urlrequest.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlrequest.urlopen(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        candidates = body.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"Gemini {model} returned no candidates")
        cparts = (candidates[0].get("content") or {}).get("parts") or []
        out_txt = "".join(str(p.get("text", "")) for p in cparts if isinstance(p, dict) and p.get("text")).strip()
        if not out_txt:
            raise RuntimeError(f"Gemini {model} returned empty text")
        return out_txt

    def _parse_tool_calls(self, raw_text: str) -> list[dict[str, Any]]:
        """Extract `tool_calls` array from JSON or markdown blocks safely."""
        try:
            obj = safe_extract_json(raw_text)
        except Exception:
            return []
        if isinstance(obj, dict):
            tcs = obj.get("tool_calls") or obj.get("calls") or obj.get("actions")
            if isinstance(tcs, list):
                return [c for c in tcs if isinstance(c, dict)]
            if "tool" in obj or "name" in obj or "function" in obj:
                return [obj]
        elif isinstance(obj, list):
            return [c for c in obj if isinstance(c, dict)]
        return []

    def probe_dsh_and_providers(self) -> dict[str, Any]:
        """Verify `dsh` CLI presence, NIM catalog discovery, and Gemini availability."""
        nim_models = self.discover_nim_models()
        dsh_info: dict[str, Any] = {"available": bool(self.dsh_bin), "path": self.dsh_bin or ""}
        if self.dsh_bin:
            try:
                p = subprocess.run([self.dsh_bin, "--version"], capture_output=True, text=True, timeout=15, check=False)
                dsh_info["version_output"] = ((p.stdout or "") + " " + (p.stderr or "")).strip()[:160]
            except Exception as exc:
                dsh_info["version_error"] = str(exc)[:120]

        return {
            "dsh": dsh_info,
            "nim_configured": bool(self.nvidia_api_key),
            "nim_models_count": len(nim_models),
            "nim_top_models": nim_models[:6],
            "gemini_configured": bool(self.gemini_api_key),
            "gemini_vision_models": GEMINI_VISION_MODELS,
        }

    def run_agent_task(
        self,
        *,
        role_name: str,
        system_prompt: str,
        task_prompt: str,
        max_turns: int = 8,
        allow_gemini_fallback: bool = False,
        image_paths: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run a specialist agent in a multi-turn tool loop until completion or `max_turns`."""
        transcript: list[dict[str, Any]] = []
        final_text = ""
        model_used = "none"

        # Vision tasks with images use Gemini Vision directly
        if image_paths:
            for gmodel in GEMINI_VISION_MODELS:
                try:
                    out = self._call_gemini_chat(
                        gmodel,
                        task_prompt,
                        system_instruction=system_prompt[:6000],
                        image_paths=image_paths,
                        max_tokens=2048,
                        temperature=0.15,
                    )
                    return {
                        "ok": True,
                        "role": role_name,
                        "model_used": f"gemini:{gmodel}",
                        "turns_used": 1,
                        "tool_calls_count": 0,
                        "final_response": out,
                        "transcript": [{"turn": 1, "provider": f"gemini:{gmodel}", "reply_preview": out[:400]}],
                    }
                except Exception as exc:
                    logger.warning("Vision critic %s failed: %s", gmodel, str(exc)[:140])
            return {
                "ok": False,
                "role": role_name,
                "model_used": "gemini_vision_failed",
                "turns_used": 1,
                "tool_calls_count": 0,
                "final_response": "",
                "transcript": [],
            }

        nim_candidates = [m for m in self.discover_nim_models() if m not in DshAgentRunner._bad_tool_models]
        if not nim_candidates:
            nim_candidates = list(FALLBACK_NIM_MODELS)

        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": (
                    f"{system_prompt[:5500]}\n\n"
                    "You are operating inside SK Game Studio v7.0 (`dsh` agent harness).\n"
                    "Respond ONLY with JSON containing `tool_calls` (list of {\"tool\": \"...\", \"args\": {...}}) "
                    "and optional `done`: true + `summary`: \"...\" when your task is complete.\n"
                    f"{TOOL_DECLARATIONS_TEXT}"
                ),
            },
            {"role": "user", "content": task_prompt},
        ]

        total_tool_calls = 0
        active_nim_idx = 0

        for turn in range(1, max_turns + 1):
            reply = ""
            chosen_provider = ""

            while active_nim_idx < len(nim_candidates):
                cand = nim_candidates[active_nim_idx]
                if cand in DshAgentRunner._bad_tool_models:
                    active_nim_idx += 1
                    continue
                try:
                    reply = self._call_nim_chat(cand, messages, max_tokens=4096, temperature=0.2)
                    chosen_provider = f"nim:{cand}"
                    model_used = chosen_provider
                    break
                except urlerror.HTTPError as exc:
                    code = exc.code
                    err_body = ""
                    try:
                        err_body = exc.read().decode("utf-8", errors="ignore")[:180]
                    except Exception:
                        pass
                    if code in (400, 403, 404, 422):
                        logger.info("NIM model %s returned HTTP %d (%s); switching immediately", cand, code, err_body)
                        DshAgentRunner._bad_tool_models.add(cand)
                        active_nim_idx += 1
                        continue
                    if code == 429:
                        logger.warning("NIM model %s hit HTTP 429; cooling 8s then switching", cand)
                        time.sleep(8.0)
                        active_nim_idx += 1
                        continue
                    logger.warning("NIM model %s HTTP %d: %s", cand, code, err_body)
                    active_nim_idx += 1
                except Exception as exc:
                    logger.warning("NIM model %s error: %s", cand, str(exc)[:140])
                    active_nim_idx += 1

            if not reply and allow_gemini_fallback and self.gemini_api_key:
                for gmodel in ("gemini-2.5-flash-lite", "gemini-2.5-flash"):
                    try:
                        reply = self._call_gemini_chat(
                            gmodel,
                            "\n\n".join(f"[{m['role'].upper()}]: {m['content'][:6000]}" for m in messages[-4:]),
                            system_instruction="Return valid JSON with `tool_calls` and `done`.",
                            max_tokens=4096,
                            temperature=0.2,
                        )
                        chosen_provider = f"gemini:{gmodel}"
                        model_used = chosen_provider
                        break
                    except Exception as exc:
                        logger.warning("Gemini fallback %s failed: %s", gmodel, str(exc)[:140])

            if not reply:
                transcript.append({"turn": turn, "error": "All models exhausted or rate-limited"})
                break

            final_text = reply
            calls = self._parse_tool_calls(reply)
            done_flag = False
            try:
                parsed_obj = safe_extract_json(reply)
                if isinstance(parsed_obj, dict) and bool(parsed_obj.get("done")):
                    done_flag = True
                    if parsed_obj.get("summary"):
                        final_text = str(parsed_obj["summary"])
            except Exception:
                pass

            if not calls:
                transcript.append({"turn": turn, "provider": chosen_provider, "done": True, "reply_preview": reply[:350]})
                break

            messages.append({"role": "assistant", "content": reply[:8000]})
            tool_results: list[dict[str, Any]] = []
            for tc in calls[:8]:
                tname = str(tc.get("tool") or tc.get("name") or tc.get("function") or "")
                targs = tc.get("args") or tc.get("arguments") or tc.get("parameters") or {}
                if not isinstance(targs, dict):
                    targs = {}
                res = self.tools.execute_tool(tname, targs)
                total_tool_calls += 1
                compact_res = dict(res)
                if "content" in compact_res and isinstance(compact_res["content"], str) and len(compact_res["content"]) > 600:
                    compact_res["content"] = compact_res["content"][:600] + "...(truncated)"
                tool_results.append({"tool": tname, "result": compact_res})

            transcript.append(
                {
                    "turn": turn,
                    "provider": chosen_provider,
                    "tool_calls": [r["tool"] for r in tool_results],
                    "done": done_flag,
                }
            )
            messages.append(
                {
                    "role": "user",
                    "content": "TOOL_RESULTS:\n" + json.dumps(tool_results, ensure_ascii=False)[:9000],
                }
            )
            if done_flag:
                break

        return {
            "ok": bool(final_text),
            "role": role_name,
            "model_used": model_used,
            "turns_used": len(transcript),
            "tool_calls_count": total_tool_calls,
            "final_response": final_text,
            "transcript": transcript,
        }
