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
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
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


def ensure_dsh_provider_config(dsh_home: Path | None = None) -> Path:
    """Write `$DSH_HOME/cordis.patch.yml` configuring OpenAI-compatible NVIDIA NIM (uses env var only, never writes raw key)."""
    home = dsh_home or DSH_HOME_DIR
    home.mkdir(parents=True, exist_ok=True)
    patch_path = home / "cordis.patch.yml"
    yaml_content = (
        "- id: llm-pi-ai\n"
        "  config:\n"
        "    providers:\n"
        "      nvidia-nim:\n"
        "        apiKeyEnv: NVIDIA_API_KEY\n"
        "        api: openai-completions\n"
        "        baseURL: https://integrate.api.nvidia.com/v1\n"
        "        models:\n"
        "          - id: deepseek-ai/deepseek-v3.1\n"
        "            name: DeepSeek V3.1 (NVIDIA NIM)\n"
        "          - id: meta/llama-3.3-70b-instruct\n"
        "            name: Llama 3.3 70B Instruct (NVIDIA NIM)\n"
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
            if elapsed < 2.2:
                time.sleep(2.2 - elapsed)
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
            all_ids = [str(x.get("id", "")) for x in (data.get("data") or []) if isinstance(x, dict)]
            logger.info("[dsh_runner] NIM full catalog (%d): %s", len(all_ids), all_ids)
            picks: list[str] = []
            skip_words = (
                "embed", "rerank", "guard", "reward", "parse", "ocr", "vision", "clip",
                "flux", "sdxl", "audio", "whisper", "retriever", "bge", "e5", "nv-embed",
                "streampetr", "cosmos", "vila", "deplot", "paligemma", "tts", "asr",
                "riva", "parakeet", "canary", "diffusion", "stable-", "sd3",
            )
            priority_kws = (
                "deepseek-v3", "deepseek", "qwen3-coder", "qwen3", "qwen2.5-coder", "qwen",
                "kimi", "glm", "minimax", "llama-4", "llama-3.3", "llama-3.1", "llama",
                "nemotron", "mistral", "gemma", "gpt-oss", "phi", "granite", "step", "command",
            )
            for kw in priority_kws:
                for mid in all_ids:
                    low = mid.lower()
                    if kw in low and not any(sw in low for sw in skip_words) and mid not in picks:
                        picks.append(mid)
                        break
            if len(picks) < 5:
                for mid in all_ids:
                    low = mid.lower()
                    if not any(sw in low for sw in skip_words) and mid not in picks:
                        picks.append(mid)
                    if len(picks) >= 6:
                        break
            DSHRunnerV7._discovered_nim_models = picks[:6]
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
        max_tokens: int = 8192,
        timeout_s: float = 120.0,
    ) -> dict[str, Any]:
        if not self.nvidia_api_key:
            raise RuntimeError("NVIDIA_API_KEY not configured")
        self._wait_nim_gap()
        # Strip internal fields (e.g. gemini_parts) before sending to OpenAI-compatible NIM endpoint
        clean_msgs: list[dict[str, Any]] = []
        for m in messages:
            cm = {k: v for k, v in m.items() if k not in ("gemini_parts", "gemini_model")}
            clean_msgs.append(cm)
        payload: dict[str, Any] = {
            "model": model,
            "messages": clean_msgs,
            "tools": tools,
            "tool_choice": "auto",
            "max_tokens": max_tokens,
            "temperature": 0.18,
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
        return choices[0].get("message") or {}

    def _call_gemini_tool_turn(
        self,
        model: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int = 8192,
        timeout_s: float = 120.0,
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
            "generationConfig": {"temperature": 0.18, "maxOutputTokens": max_tokens},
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

        if not providers:
            session_log["status"] = "FAIL"
            session_log["error"] = "Neither NVIDIA_API_KEY nor GEMINI_API_KEY is configured."
            self.transcript.append(session_log)
            return session_log

        final_text = ""
        for turn_idx in range(1, max_turns + 1):
            msg: dict[str, Any] | None = None
            model_used = ""
            last_err = ""

            for _attempt in range(3):
                now_mono = time.monotonic()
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
                        elif exc.code in (500, 502, 503, 504):
                            DSHRunnerV7._cooldown_until[prov_key] = time.monotonic() + 15.0
                            time.sleep(1.5)
                    except Exception as exc:
                        last_err = f"{prov_key} {exc}"
                        logger.warning("[%s turn %d] %s", session_name, turn_idx, last_err)
                if msg is not None:
                    break

            if msg is None:
                session_log["status"] = "FAIL"
                session_log["error"] = f"All providers failed on turn {turn_idx}: {last_err}"
                break

            if model_used not in session_log["models_used"]:
                session_log["models_used"].append(model_used)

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
                "assistant_summary": content[:400],
                "tool_calls": [],
            }

            if not tool_calls:
                final_text = content
                session_log["turns"].append(turn_record)
                session_log["status"] = "DONE"
                break

            for tc in tool_calls:
                fn = tc.get("function") or {}
                fn_name = str(fn.get("name") or "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except Exception:
                    args = {}

                result = tool_belt.execute_tool(fn_name, args)
                if result.get("ok") and result.get("path") and ("write" in fn_name.lower() or fn_name == "patch_file"):
                    fpath = str(result.get("path", ""))
                    if fpath and fpath not in session_log["files_written"]:
                        session_log["files_written"].append(fpath)
                elif result.get("written") and isinstance(result.get("written"), list):
                    for fpath in result.get("written", []):
                        if fpath and fpath not in session_log["files_written"]:
                            session_log["files_written"].append(fpath)

                result_str = json.dumps(result, ensure_ascii=False)
                if len(result_str) > 12000:
                    result_str = result_str[:12000] + '...[truncated]"}'

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", f"tc_{turn_idx}"),
                    "name": fn_name,
                    "content": result_str,
                })
                turn_record["tool_calls"].append({
                    "tool": fn_name,
                    "args_keys": sorted(args.keys()),
                    "path": args.get("rel_path") or args.get("rel_dir") or "",
                    "ok": bool(result.get("ok", False)),
                })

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
