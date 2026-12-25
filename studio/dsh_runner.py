"""SK Game Studio v7.0 — Real DeepSeek Harness (`dsh`) & Multi-Turn Tool-Calling Runner (`studio/dsh_runner.py`).

Wires:
1. Real `dsh` (`@deepseek-ai/dsh` / `deepseek-harness-sdk`) binary verification (`dsh --version`),
   `$DSH_HOME/cordis.patch.yml` NVIDIA NIM provider configuration, and `dsh --profile headless` invocation.
2. Thread-safe OpenAI-compatible NVIDIA NIM multi-turn tool-calling loop with strict >= 2.05s (30 RPM) lock
   + Gemini (`gemini-2.5-flash`, `gemini-3.8-flash`, `gemini-3.5-flash-lite`) native function-calling fallback
   with exact `thoughtSignature` preservation and batched `functionResponse` parts.
3. Complete structured transcript capture for `agent_transcript.json` with ZERO secret/token leaks.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

from studio.agent_tools import AgentToolBelt
from studio.router import GEMINI_API_BASE, NIM_ENDPOINT, NIM_MIN_GAP_SECONDS, StudioRouterV6

logger = logging.getLogger("studio.dsh_runner")

CACHE_ROOT = Path.home() / ".cache" / "sk_studio_v6"
DSH_HOME_DIR = CACHE_ROOT / "dsh_home"

NIM_AGENT_MODELS = [
    "deepseek-ai/deepseek-v3.2",
    "deepseek-ai/deepseek-r1",
    "qwen/qwen3-235b-a22b",
]

GEMINI_AGENT_MODELS = [
    "gemini-4-hydrogen",
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
]


def find_dsh_binary() -> str | None:
    """Locate installed real `dsh` CLI binary."""
    candidates = [
        CACHE_ROOT / "bin" / "dsh",
        CACHE_ROOT / "dsh" / "node_modules" / ".bin" / "dsh",
        Path.home() / ".local" / "bin" / "dsh",
    ]
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return str(c)
    return shutil.which("dsh")


def ensure_dsh_provider_config(dsh_home: Path | None = None, model_ids: list[str] | None = None) -> Path:
    """Write `$DSH_HOME/cordis.patch.yml` configuring OpenAI-compatible NVIDIA NIM (uses env var only, never writes raw key)."""
    home = dsh_home or DSH_HOME_DIR
    home.mkdir(parents=True, exist_ok=True)
    patch_path = home / "cordis.patch.yml"
    models = (model_ids or [])[:4] or [
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
        "qwen/qwen4-35b-a3b",
    ]
    model_lines = []
    for mid in models:
        label = mid.split("/")[-1]
        model_lines.append(f"          - id: {mid}\n            name: {label} (NVIDIA NIM)\n")
    yaml_content = (
        "- id: llm-pi-ai\n"
        "  config:\n"
        "    providers:\n"
        "      nvidia-nim:\n"
        "        apiKeyEnv: NVIDIA_API_KEY\n"
        "        api: openai-completions\n"
        "        baseURL: https://integrate.api.nvidia.com/v1\n"
        "        models:\n"
        + "".join(model_lines)
    )
    patch_path.write_text(yaml_content, encoding="utf-8")
    return patch_path


def get_dsh_version() -> dict[str, Any]:
    """Check real `dsh` CLI presence and return `dsh --version` output."""
    dsh_bin = find_dsh_binary()
    if not dsh_bin:
        return {"installed": False, "binary": "", "version": "missing"}
    try:
        proc = subprocess.run([dsh_bin, "--version"], capture_output=True, text=True, timeout=20, check=False)
        out = ((proc.stdout or "") + " " + (proc.stderr or "")).strip().splitlines()
        ver = out[0][:120] if out else f"rc={proc.returncode}"
        return {"installed": proc.returncode == 0, "binary": dsh_bin, "version": ver}
    except Exception as exc:
        return {"installed": False, "binary": dsh_bin, "version": f"error: {exc}"}


def _ts_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DSHRunnerV7:
    """Executes CCGS specialist tasks via real `dsh` CLI and/or NVIDIA NIM + Gemini multi-turn tool loops."""

    _nim_lock = threading.Lock()
    _last_nim_ts: float = 0.0
    _gemini_lock = threading.Lock()
    _last_gemini_ts: float = 0.0
    _dead_providers: set[str] = set()
    _cooldown_until: dict[str, float] = {}
    _timeout_strikes: dict[str, int] = {}
    _discovered_nim_models: list[str] | None = None

    def __init__(self, router: StudioRouterV6 | None = None) -> None:
        self.router = router or StudioRouterV6()
        self.nvidia_api_key = os.environ.get("NVIDIA_API_KEY", "").strip()
        self.gemini_api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        self.dsh_patch_path = ensure_dsh_provider_config()
        self.transcript: list[dict[str, Any]] = []

    def _wait_nim_gap(self) -> None:
        with self._nim_lock:
            now = time.monotonic()
            elapsed = now - DSHRunnerV7._last_nim_ts
            if elapsed < NIM_MIN_GAP_SECONDS:
                time.sleep(NIM_MIN_GAP_SECONDS - elapsed)
            DSHRunnerV7._last_nim_ts = time.monotonic()

    def _wait_gemini_gap(self) -> None:
        with self._gemini_lock:
            now = time.monotonic()
            elapsed = now - DSHRunnerV7._last_gemini_ts
            if elapsed < 6.2:
                time.sleep(6.2 - elapsed)
            DSHRunnerV7._last_gemini_ts = time.monotonic()

    def _get_live_nim_models(self) -> list[str]:
        if DSHRunnerV7._discovered_nim_models is not None:
            return DSHRunnerV7._discovered_nim_models
        if not self.nvidia_api_key:
            DSHRunnerV7._discovered_nim_models = []
            return []
        try:
            req = urlrequest.Request(
                "https://integrate.api.nvidia.com/v1/models",
                headers={"Authorization": f"Bearer {self.nvidia_api_key}"},
                method="GET",
            )
            with urlrequest.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            all_ids = sorted(str(x.get("id", "")) for x in (data.get("data") or []) if isinstance(x, dict) and x.get("id"))
            logger.info("[dsh_runner] NIM full catalog (%d): %s", len(all_ids), all_ids)
            picks: list[str] = []
            skip_words = (
                "embed", "rerank", "guard", "safety", "pii", "detector", "calibration",
                "decider", "translate", "reward", "parse", "ocr", "vision", "clip",
                "flux", "sdxl", "audio", "whisper", "retriever", "bge", "e5", "nv-embed",
                "streampetr", "cosmos", "vila", "deplot", "paligemma", "tts", "asr",
                "riva", "parakeet", "canary", "diffusion", "stable-", "sd3", "starcoder2",
                "nvclip", "omni", "decision-", "bolt-e4b",
                "laguna", "kimi-k3.1", "glm-5.3-flash", "minimax-m3.1-flash", "step-5-preview",
            )
            priority_kws = (
                "deepseek-v3",
                "qwen3-coder",
                "nemotron-3.5-super-vl",
                "nemotron-3.5-lightning",
                "qwen4",
                "qwen3",
                "qwen2.5-coder",
                "inkling-2-small",
                "kimi",
                "glm-5",
                "glm",
                "minimax",
                "nemotron-3-ultra",
                "llama-4",
                "llama-3.3",
                "llama-3.1",
                "deepseek",
                "qwen",
                "mistral",
                "gemma-3-12b",
            )
            for kw in priority_kws:
                for mid in all_ids:
                    low = mid.lower()
                    if kw in low and not any(sw in low for sw in skip_words) and mid not in picks:
                        picks.append(mid)
            for mid in all_ids:
                low = mid.lower()
                if not any(sw in low for sw in skip_words) and mid not in picks:
                    picks.append(mid)
            DSHRunnerV7._discovered_nim_models = picks[:10]
            if DSHRunnerV7._discovered_nim_models:
                self.dsh_patch_path = ensure_dsh_provider_config(model_ids=DSHRunnerV7._discovered_nim_models)
            logger.info("[dsh_runner] Discovered live NIM models (%d total catalog): %s", len(all_ids), DSHRunnerV7._discovered_nim_models)
        except Exception as exc:
            logger.warning("[dsh_runner] NIM model discovery skipped: %s", exc)
            DSHRunnerV7._discovered_nim_models = []
        return DSHRunnerV7._discovered_nim_models

    def run_dsh_headless_probe(self, prompt: str, cwd: Path, timeout_s: int = 60) -> dict[str, Any]:
        """Run a real one-shot `dsh --profile headless` invocation in `cwd` (respecting NIM rate lock)."""
        dsh_bin = find_dsh_binary()
        if not dsh_bin:
            return {"ok": False, "engine": "dsh_cli", "error": "dsh binary not found"}
        self._wait_nim_gap()
        env = os.environ.copy()
        env["DSH_HOME"] = str(DSH_HOME_DIR)
        env["DSH_TELEMETRY_DISABLED"] = "1"
        env["DSH_PERMISSION_MODE"] = "danger-full-access"
        try:
            proc = subprocess.run(
                [dsh_bin, "--profile", "headless", prompt],
                cwd=str(cwd),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
            out = (proc.stdout or "").strip()
            err = (proc.stderr or "").strip()
            return {
                "ok": proc.returncode == 0 and bool(out),
                "engine": "dsh_cli",
                "returncode": proc.returncode,
                "stdout": out[:1500],
                "stderr": err[:600],
            }
        except Exception as exc:
            return {"ok": False, "engine": "dsh_cli", "error": str(exc)[:300]}

    def _call_nim_chat_tools(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int = 6144,
        timeout_s: float = 18.0,
        max_stream_s: float = 45.0,
    ) -> dict[str, Any]:
        if not self.nvidia_api_key:
            raise RuntimeError("NVIDIA_API_KEY not configured")
        self._wait_nim_gap()
        # Strip internal fields (e.g. gemini_parts) before sending to OpenAI-compatible NIM endpoint
        clean_msgs: list[dict[str, Any]] = []
        for m in messages:
            cm = {k: v for k, v in m.items() if k not in ("gemini_parts", "gemini_model")}
            clean_msgs.append(cm)

        def _post(payload_obj: dict[str, Any], use_stream: bool) -> dict[str, Any]:
            req = urlrequest.Request(
                NIM_ENDPOINT,
                data=json.dumps(payload_obj).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.nvidia_api_key}",
                },
                method="POST",
            )
            if not use_stream:
                with urlrequest.urlopen(req, timeout=max(timeout_s, 45.0)) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                choices = body.get("choices") or []
                if not choices:
                    raise RuntimeError(f"NIM {model} returned no choices")
                ch0 = choices[0]
                msg = dict(ch0.get("message") or {})
                msg["_finish_reason"] = str(ch0.get("finish_reason") or "")
                return msg

            t_start = time.monotonic()
            content_parts: list[str] = []
            tc_map: dict[int, dict[str, Any]] = {}
            finish_reason = ""
            with urlrequest.urlopen(req, timeout=timeout_s) as resp:
                for raw_line in resp:
                    if time.monotonic() - t_start > max_stream_s:
                        raise TimeoutError(f"NIM {model} SSE stream exceeded {max_stream_s:.0f}s cap")
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    if not data_str:
                        continue
                    try:
                        chunk = json.loads(data_str)
                    except Exception:
                        continue
                    ch_list = chunk.get("choices") or []
                    if not ch_list:
                        continue
                    ch0 = ch_list[0]
                    if ch0.get("finish_reason"):
                        finish_reason = str(ch0["finish_reason"])
                    delta = ch0.get("delta") or {}
                    if delta.get("content"):
                        content_parts.append(str(delta["content"]))
                    for tc in delta.get("tool_calls") or []:
                        idx = int(tc.get("index", 0))
                        entry = tc_map.setdefault(idx, {
                            "id": tc.get("id") or f"nim_tc_{idx}_{int(time.time() * 1000)}",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        })
                        if tc.get("id"):
                            entry["id"] = str(tc["id"])
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            entry["function"]["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            entry["function"]["arguments"] += str(fn["arguments"])
            tool_calls = [tc_map[k] for k in sorted(tc_map)]
            return {
                "role": "assistant",
                "content": "".join(content_parts),
                "tool_calls": tool_calls,
                "_finish_reason": finish_reason,
            }

        base_payload: dict[str, Any] = {
            "model": model,
            "messages": clean_msgs,
            "tools": tools,
            "tool_choice": "auto",
            "max_tokens": max_tokens,
            "temperature": 0.15,
            "stream": True,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        try:
            return _post(base_payload, use_stream=True)
        except urlerror.HTTPError as exc:
            if exc.code not in (400, 422):
                raise
            err_txt = ""
            try:
                err_txt = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            low = err_txt.lower()
            fallback_payload = dict(base_payload)
            if "chat_template" in low or "enable_thinking" in low or "extra" in low or "unknown" in low:
                fallback_payload.pop("chat_template_kwargs", None)
                try:
                    return _post(fallback_payload, use_stream=True)
                except urlerror.HTTPError as exc2:
                    if exc2.code not in (400, 422):
                        raise
                    err_txt = ""
                    try:
                        err_txt = exc2.read().decode("utf-8", errors="replace")
                    except Exception:
                        pass
                    low = err_txt.lower()
            if "stream" in low:
                fallback_payload.pop("stream", None)
                return _post(fallback_payload, use_stream=False)
            raise urlerror.HTTPError(exc.url, exc.code, err_txt[:200], exc.hdrs, None)

    def _call_gemini_tool_turn(
        self,
        model: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int = 8192,
        timeout_s: float = 60.0,
    ) -> dict[str, Any]:
        """Convert OpenAI-style messages+tools into Gemini function-calling REST payload."""
        if not self.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY not configured")
        self._wait_gemini_gap()

        func_decls = []
        for t in tools:
            fn = t.get("function") or {}
            func_decls.append({
                "name": fn.get("name"),
                "description": fn.get("description", ""),
                "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
            })

        contents: list[dict[str, Any]] = []
        i = 0
        while i < len(messages):
            m = messages[i]
            role = m.get("role")
            if role == "system":
                i += 1
                continue
            if role == "user":
                contents.append({"role": "user", "parts": [{"text": str(m.get("content", ""))}]})
                i += 1
            elif role == "assistant":
                if m.get("gemini_parts") and m.get("gemini_model") == model:
                    contents.append({"role": "model", "parts": m["gemini_parts"]})
                else:
                    parts: list[dict[str, Any]] = []
                    if m.get("content"):
                        parts.append({"text": str(m["content"])})
                    for tc in m.get("tool_calls") or []:
                        fn = tc.get("function") or {}
                        try:
                            args_obj = json.loads(fn.get("arguments") or "{}")
                        except Exception:
                            args_obj = {}
                        parts.append({
                            "functionCall": {"name": fn.get("name"), "args": args_obj},
                            "thoughtSignature": "skip_thought_signature_validator",
                        })
                    if parts:
                        contents.append({"role": "model", "parts": parts})
                i += 1
            elif role == "tool":
                # Batch all consecutive tool responses into a single Gemini user turn
                fr_parts: list[dict[str, Any]] = []
                while i < len(messages) and messages[i].get("role") == "tool":
                    tm = messages[i]
                    try:
                        resp_obj = json.loads(str(tm.get("content") or "{}"))
                    except Exception:
                        resp_obj = {"result": str(tm.get("content") or "")}
                    if not isinstance(resp_obj, dict):
                        resp_obj = {"result": resp_obj}
                    fr_parts.append({
                        "functionResponse": {
                            "name": str(tm.get("name", "tool")),
                            "response": resp_obj,
                        }
                    })
                    i += 1
                if fr_parts:
                    contents.append({"role": "user", "parts": fr_parts})
            else:
                i += 1

        url = f"{GEMINI_API_BASE}/{model}:generateContent?key={self.gemini_api_key}"
        payload: dict[str, Any] = {
            "contents": contents,
            "tools": [{"functionDeclarations": func_decls}],
            "generationConfig": {"temperature": 0.18, "maxOutputTokens": max_tokens, "thinkingConfig": {"thinkingBudget": 0}},
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        req = urlrequest.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlrequest.urlopen(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        cands = body.get("candidates") or []
        if not cands:
            raise RuntimeError(f"Gemini {model} returned no candidates")
        resp_parts = cands[0].get("content", {}).get("parts") or []

        text_chunks: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        for idx, p in enumerate(resp_parts):
            if not isinstance(p, dict):
                continue
            if p.get("thought"):
                continue
            if "text" in p and p["text"]:
                text_chunks.append(str(p["text"]))
            if "functionCall" in p:
                fc = p["functionCall"]
                tool_calls.append({
                    "id": f"gem_tc_{idx}_{int(time.time() * 1000)}",
                    "type": "function",
                    "function": {
                        "name": fc.get("name", ""),
                        "arguments": json.dumps(fc.get("args") or {}),
                    },
                })
        return {
            "role": "assistant",
            "content": "\n".join(text_chunks).strip(),
            "tool_calls": tool_calls,
            "gemini_parts": resp_parts,
            "gemini_model": model,
        }

    def run_agent_session(
        self,
        *,
        session_name: str,
        specialist_label: str,
        system_prompt: str,
        task_prompt: str,
        tool_belt: AgentToolBelt,
        max_turns: int = 16,
        prefer_nim: bool = True,
        require_write: bool = False,
        skip_models: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run an autonomous multi-turn specialist session using the Tool Belt until DONE or max_turns."""
        tools = tool_belt.get_openai_tool_schemas()
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": task_prompt},
        ]

        session_log: dict[str, Any] = {
            "session_name": session_name,
            "specialist": specialist_label,
            "started_at": _ts_now(),
            "turns": [],
            "files_written": [],
            "models_used": [],
            "status": "RUNNING",
        }

        live_nim = self._get_live_nim_models()
        providers: list[tuple[str, str]] = []
        if prefer_nim and live_nim:
            providers.extend(("nim", m) for m in live_nim)
        if self.gemini_api_key:
            providers.extend(("gemini", m) for m in GEMINI_AGENT_MODELS)
        if not prefer_nim and live_nim:
            providers.extend(("nim", m) for m in live_nim)

        skip_set = set(skip_models or [])
        if skip_set:
            filtered = [(k, m) for (k, m) in providers if f"{k}:{m}" not in skip_set]
            if filtered:
                providers = filtered

        if not providers:
            session_log["status"] = "FAIL"
            session_log["error"] = "Neither NVIDIA_API_KEY nor GEMINI_API_KEY is configured."
            self.transcript.append(session_log)
            return session_log

        session_bad_models: set[str] = set()
        model_truncations: dict[str, int] = {}
        seen_readonly_calls: set[tuple[str, str]] = set()
        read_only_turns = 0
        empty_or_len_retries = 0
        no_write_nudges = 0
        final_text = ""

        for turn_idx in range(1, max_turns + 1):
            msg: dict[str, Any] | None = None
            model_used = ""
            last_err = ""

            for _attempt in range(3):
                now_mono = time.monotonic()
                alive = [
                    (k, m) for (k, m) in providers
                    if f"{k}:{m}" not in DSHRunnerV7._dead_providers and f"{k}:{m}" not in session_bad_models
                ]
                if not alive:
                    alive = [(k, m) for (k, m) in providers if f"{k}:{m}" not in DSHRunnerV7._dead_providers]
                if not alive:
                    break
                ready = [(k, m) for (k, m) in alive if DSHRunnerV7._cooldown_until.get(f"{k}:{m}", 0.0) <= now_mono]
                if not ready:
                    soonest = min(DSHRunnerV7._cooldown_until.get(f"{k}:{m}", now_mono) for (k, m) in alive)
                    wait_s = max(2.0, min(65.0, soonest - now_mono + 1.5))
                    logger.info("[%s turn %d] All providers cooling down; waiting %.1fs...", session_name, turn_idx, wait_s)
                    time.sleep(wait_s)
                    ready = alive

                for kind, model in ready:
                    prov_key = f"{kind}:{model}"
                    try:
                        if kind == "nim":
                            msg = self._call_nim_chat_tools(model, messages, tools)
                        else:
                            msg = self._call_gemini_tool_turn(model, system_prompt, messages, tools)
                        model_used = prov_key
                        DSHRunnerV7._timeout_strikes[prov_key] = 0
                        break
                    except urlerror.HTTPError as exc:
                        err_body = ""
                        try:
                            err_body = exc.read().decode("utf-8", errors="replace")[:200]
                        except Exception:
                            pass
                        last_err = f"{prov_key} HTTP {exc.code} {err_body}".strip()
                        logger.warning("[%s turn %d] %s", session_name, turn_idx, last_err)
                        if exc.code in (404, 410) or (kind == "nim" and exc.code in (400, 403, 422)):
                            DSHRunnerV7._dead_providers.add(prov_key)
                        elif exc.code == 429:
                            cooldown = 120.0 if (kind == "gemini" and "quota" in err_body.lower()) else 55.0
                            DSHRunnerV7._cooldown_until[prov_key] = time.monotonic() + cooldown
                        elif exc.code in (500, 502, 503, 504, 529):
                            DSHRunnerV7._cooldown_until[prov_key] = time.monotonic() + (120.0 if exc.code == 529 else (15.0 if exc.code == 503 else 30.0))
                            time.sleep(1.0)
                    except Exception as exc:
                        last_err = f"{prov_key} {type(exc).__name__}: {exc}"
                        logger.warning("[%s turn %d] %s", session_name, turn_idx, last_err)
                        strikes = DSHRunnerV7._timeout_strikes.get(prov_key, 0) + 1
                        DSHRunnerV7._timeout_strikes[prov_key] = strikes
                        DSHRunnerV7._cooldown_until[prov_key] = time.monotonic() + (150.0 if strikes >= 2 else 60.0)
                if msg is not None:
                    break

            if msg is None:
                session_log["status"] = "FAIL"
                session_log["error"] = f"All providers failed on turn {turn_idx}: {last_err}"
                break

            if model_used not in session_log["models_used"]:
                session_log["models_used"].append(model_used)

            finish_reason = str(msg.pop("_finish_reason", "") or "")
            content = str(msg.get("content") or "").strip()
            tool_calls = msg.get("tool_calls") or []
            assistant_entry: dict[str, Any] = {"role": "assistant", "content": content}
            if tool_calls:
                assistant_entry["tool_calls"] = tool_calls
            if msg.get("gemini_parts"):
                assistant_entry["gemini_parts"] = msg["gemini_parts"]
            if msg.get("gemini_model"):
                assistant_entry["gemini_model"] = msg["gemini_model"]
            messages.append(assistant_entry)

            turn_record: dict[str, Any] = {
                "turn": turn_idx,
                "model": model_used,
                "finish_reason": finish_reason,
                "assistant_summary": content[:400],
                "tool_calls": [],
            }

            if not tool_calls:
                if (not content or finish_reason == "length") and empty_or_len_retries < 2:
                    empty_or_len_retries += 1
                    model_truncations[model_used] = model_truncations.get(model_used, 0) + 1
                    if model_truncations[model_used] >= 2:
                        session_bad_models.add(model_used)
                    messages.append({
                        "role": "user",
                        "content": (
                            "Your previous response was empty or truncated at token limit without executing any tool call. "
                            "Do NOT output empty text. Call `write_file` (1 file at a time) or `patch_file` now."
                        ),
                    })
                    turn_record["note"] = "empty_or_length_retry"
                    session_log["turns"].append(turn_record)
                    continue

                if require_write and not session_log["files_written"] and no_write_nudges < 2:
                    no_write_nudges += 1
                    messages.append({
                        "role": "user",
                        "content": (
                            "HOLD ON: You have written 0 files in this session, so you are NOT DONE yet! "
                            "Immediately call `write_file` or `patch_file` to create/update the required target files."
                        ),
                    })
                    turn_record["note"] = "require_write_nudge"
                    session_log["turns"].append(turn_record)
                    continue

                final_text = content
                session_log["turns"].append(turn_record)
                session_log["status"] = "DONE" if (content and (not require_write or session_log["files_written"])) else "EMPTY_OR_NO_WRITE"
                break

            turn_wrote_file = False
            readonly_this_turn = 0
            for tc in tool_calls:
                fn = tc.get("function") or {}
                fn_name = str(fn.get("name") or "")
                raw_args = fn.get("arguments")
                parse_err = ""
                if raw_args is None or raw_args == "":
                    args: dict[str, Any] = {}
                elif isinstance(raw_args, dict):
                    args = raw_args
                else:
                    try:
                        parsed_args = json.loads(str(raw_args))
                        if not isinstance(parsed_args, dict):
                            raise ValueError("Tool arguments must be a JSON object")
                        args = parsed_args
                    except Exception as exc:
                        args = {}
                        parse_err = str(exc)

                if parse_err:
                    model_truncations[model_used] = model_truncations.get(model_used, 0) + 1
                    if model_truncations[model_used] >= 2:
                        session_bad_models.add(model_used)
                    result = {
                        "ok": False,
                        "error": (
                            f"ERROR: Malformed or truncated JSON arguments for `{fn_name}` ({parse_err[:120]}). "
                            "Output likely hit max_tokens. Retry using `write_file` for 1 file at a time (or at most 2 smaller files per `write_files_batch`)."
                        ),
                    }
                else:
                    norm_fn = fn_name.lower().replace("_", "")
                    is_readonly = norm_fn in ("listfiles", "listdir", "ls", "readfile", "viewfile", "inspectglbbounds", "godotmcpinspect")
                    arg_path = str(args.get("rel_path") or args.get("rel_dir") or args.get("dir") or args.get("path") or ".").strip()
                    norm_arg_path = arg_path.removeprefix("res://").lstrip("./") or "."
                    call_sig = (norm_fn, f"{norm_arg_path}:{args.get('start_line', 1)}")
                    if is_readonly and require_write and call_sig in seen_readonly_calls:
                        result = {
                            "ok": False,
                            "error": (
                                f"DUPLICATE CALL BLOCKED: `{fn_name}({arg_path})` was already executed in this session. "
                                "STOP looping read/list calls and apply your edits immediately with `write_file` or `patch_file`!"
                            ),
                        }
                    elif is_readonly and readonly_this_turn >= 5:
                        result = {
                            "ok": False,
                            "error": (
                                "BATCH LIMIT: At most 5 read-only tool calls are allowed per turn. "
                                "Analyze the files already returned and start editing with `patch_file` or `write_file`!"
                            ),
                        }
                    else:
                        if is_readonly:
                            readonly_this_turn += 1
                            seen_readonly_calls.add(call_sig)
                        result = tool_belt.execute_tool(fn_name, args)

                if result.get("ok") and result.get("path") and any(w in fn_name.lower() for w in ("write", "patch", "create", "edit", "save", "update")):
                    fpath = str(result.get("path", "")).strip()
                    norm_fpath = fpath.removeprefix("res://").lstrip("./")
                    if fpath and fpath not in session_log["files_written"]:
                        session_log["files_written"].append(fpath)
                    if norm_fpath:
                        seen_readonly_calls = {sig for sig in seen_readonly_calls if not sig[1].startswith(norm_fpath + ":")}
                    turn_wrote_file = True
                elif result.get("written") and isinstance(result.get("written"), list):
                    for fpath in result.get("written", []):
                        fpath_s = str(fpath).strip()
                        norm_fpath = fpath_s.removeprefix("res://").lstrip("./")
                        if fpath_s and fpath_s not in session_log["files_written"]:
                            session_log["files_written"].append(fpath_s)
                        if norm_fpath:
                            seen_readonly_calls = {sig for sig in seen_readonly_calls if not sig[1].startswith(norm_fpath + ":")}
                    if result.get("written"):
                        turn_wrote_file = True
                elif not result.get("ok") and "old_text not found" in str(result.get("error", "")) and norm_arg_path:
                    seen_readonly_calls = {sig for sig in seen_readonly_calls if not sig[1].startswith(norm_arg_path + ":")}

                result_str = json.dumps(result, ensure_ascii=False)
                if len(result_str) > 12000:
                    result_str = json.dumps({
                        "ok": bool(result.get("ok", False)),
                        "truncated": True,
                        "preview": result_str[:11500],
                    }, ensure_ascii=False)

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", f"tc_{turn_idx}"),
                    "name": fn_name,
                    "content": result_str,
                })
                turn_record["tool_calls"].append({
                    "tool": fn_name,
                    "args_keys": sorted(args.keys()),
                    "path": args.get("rel_path") or args.get("rel_dir") or args.get("path") or "",
                    "ok": bool(result.get("ok", False)),
                })
                if not result.get("ok", False):
                    logger.warning(
                        "[dsh_runner] %s turn %d TOOL_FAIL %s(%s): %s",
                        session_name,
                        turn_idx,
                        fn_name,
                        str(args.get("rel_path") or args.get("path") or "")[:60],
                        str(result.get("error") or result.get("godot_syntax_errors") or "")[:180],
                    )

            if turn_wrote_file:
                read_only_turns = 0
            else:
                read_only_turns += 1
                if require_write and read_only_turns in (2, 5) and not session_log["files_written"]:
                    messages.append({
                        "role": "user",
                        "content": (
                            f"ANTI-LOOP NUDGE: You have used {read_only_turns} consecutive turns without writing or patching any file. "
                            "STOP calling `list_files` or `read_file`. On your NEXT turn, call `write_file` (1 file) or `patch_file` to make concrete progress!"
                        ),
                    })

            logger.info(
                "[dsh_runner] %s turn %d model=%s fr=%s tcs=%d written=%d",
                session_name,
                turn_idx,
                model_used,
                finish_reason or "?",
                len(turn_record["tool_calls"]),
                len(session_log["files_written"]),
            )
            session_log["turns"].append(turn_record)
        else:
            session_log["status"] = "MAX_TURNS_REACHED"

        session_log["finished_at"] = _ts_now()
        session_log["final_text"] = final_text[:1000]
        self.transcript.append(session_log)
        return session_log

    def self_test(self) -> dict[str, Any]:
        """Verify real `dsh` CLI + `$DSH_HOME/cordis.patch.yml` + live multi-turn tool-calling roundtrip."""
        dsh_info = get_dsh_version()
        tmp = Path(f"/tmp/sk_v7_dsh_selftest_{int(time.time())}")
        tmp.mkdir(parents=True, exist_ok=True)
        try:
            belt = AgentToolBelt(tmp / "godot_project", tmp / "screenshots")
            belt.write_file("data/hello.txt", "SK Game Studio v7.0 live tool-call test")
            session = self.run_agent_session(
                session_name="f7_live_tool_call_test",
                specialist_label="technical-director.md",
                system_prompt="You are a technical verification agent. Call read_file on data/hello.txt, then reply with DONE.",
                task_prompt="Call read_file(rel_path='data/hello.txt') and confirm what it says, then stop.",
                tool_belt=belt,
                max_turns=4,
                prefer_nim=True,
            )
            tool_called = any(
                tc.get("tool") == "read_file" and tc.get("ok")
                for t in session.get("turns", [])
                for tc in t.get("tool_calls", [])
            )
            session_done = session.get("status") == "DONE"
            ok = dsh_info.get("installed", False) and self.dsh_patch_path.is_file() and tool_called and session_done
            return {
                "component": "dsh_runner",
                "status": "PASS" if ok else "FAIL",
                "dsh_cli": dsh_info,
                "cordis_patch_yml": str(self.dsh_patch_path),
                "live_tool_call_ok": tool_called,
                "session_status": session.get("status"),
                "models_used": session.get("models_used", []),
                "turns_executed": len(session.get("turns", [])),
            }
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
