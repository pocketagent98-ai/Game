"""NVIDIA NIM (build.nvidia.com) Live Model Benchmark & Deep Timeout Verifier.

Modes:
- Default (`--max-models 0`): Tests ALL live models from `/v1/models` at 30 RPM (25s timeout).
- Deep Flagship Check (`--max-models 2`): Deep-tests `moonshotai/kimi-k3.1-pro` and
  `z-ai/glm-5.3-flash` (plus `nvidia/nemotron-3.5-lightning-30b-a3b`) with a full
  120-second timeout, `max_tokens=512`, streaming TTFT measurement, and a real
  Godot 4.8 GDScript coding + reasoning prompt.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

BASE_URL = "https://integrate.api.nvidia.com/v1"
DEEP_TARGET_MODELS = [
    "moonshotai/kimi-k3.1-pro",
    "z-ai/glm-5.3-flash",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
]
NON_CHAT_HINTS = (
    "embed", "rerank", "transcribe", "asr", "tts", "parakeet", "canary", "whisper",
    "flux", "stable-diffusion", "sdxl", "cosmos", "edify", "parse", "ocr", "gliner",
    "bge-", "e5-", "clip", "dino", "sam", "trellis", "corrdiff", "fourcastnet",
    "alphafold", "esm", "molmim", "diffdock", "openfold", "evo2", "genmol",
    "bionemo", "guard", "safety", "shield", "reward",
)
VISION_HINTS = ("vl", "vision", "vlm", "multimodal", "pixtral", "llama-4", "gemma-3", "gemma-4", "mistral-large-4", "kimi-k3")
REASONING_HINTS = ("r1", "reason", "think", "qwq", "nemotron", "kimi", "deepseek-v3", "gpt-oss", "mistral-large-4", "qwen3", "gemma-4", "glm-5")
CODING_HINTS = ("coder", "code", "devstral", "codestral", "deepseek", "kimi", "qwen3", "mistral-large", "nemotron", "llama-4", "glm-5")


def classify_model(model_id: str) -> str:
    low = model_id.lower()
    if any(h in low for h in NON_CHAT_HINTS):
        return "Non-Chat (Embed/Audio/Image/Bio)"
    tags: list[str] = []
    if any(h in low for h in CODING_HINTS):
        tags.append("Coding")
    if any(h in low for h in REASONING_HINTS):
        tags.append("Reasoning")
    if any(h in low for h in VISION_HINTS):
        tags.append("Vision")
    return "/".join(tags) if tags else "General Chat"


def fetch_model_list(api_key: str) -> list[str]:
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    resp = requests.get(f"{BASE_URL}/models", headers=headers, timeout=30)
    resp.raise_for_status()
    payload = resp.json()
    items = payload.get("data", []) if isinstance(payload, dict) else []
    return sorted({str(m.get("id", "")).strip() for m in items if m.get("id")})


def deep_stream_test(api_key: str, model_id: str, timeout_s: float = 120.0) -> dict[str, Any]:
    """Run a 120s streaming Godot 4.8 GDScript + reasoning test to measure TTFT and real output."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    body = {
        "model": model_id,
        "messages": [
            {
                "role": "user",
                "content": (
                    "Write a concise Godot 4.8 GDScript function `compute_drift_boost(speed: float, steering: float) -> float` "
                    "that returns a nitro boost multiplier. Keep your reply short and clean."
                ),
            }
        ],
        "max_tokens": 512,
        "temperature": 0.2,
        "stream": True,
    }
    t0 = time.perf_counter()
    ttft: float | None = None
    content_chunks: list[str] = []
    reasoning_chunks: list[str] = []
    try:
        with requests.post(
            f"{BASE_URL}/chat/completions",
            headers=headers,
            json=body,
            timeout=(15.0, timeout_s),
            stream=True,
        ) as resp:
            if resp.status_code != 200:
                latency = round(time.perf_counter() - t0, 2)
                return {
                    "model": model_id,
                    "status": f"HTTP_{resp.status_code}",
                    "ttft_s": None,
                    "total_s": latency,
                    "reasoning_chars": 0,
                    "content_chars": 0,
                    "preview": "",
                    "error": resp.text.replace("\n", " ")[:200],
                }
            for raw_line in resp.iter_lines(decode_unicode=True):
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
                r = delta.get("reasoning_content") or ""
                if (c or r) and ttft is None:
                    ttft = round(time.perf_counter() - t0, 2)
                if c:
                    content_chunks.append(c)
                if r:
                    reasoning_chunks.append(r)

        total_s = round(time.perf_counter() - t0, 2)
        content_text = "".join(content_chunks).strip()
        reasoning_text = "".join(reasoning_chunks).strip()
        return {
            "model": model_id,
            "status": "OK" if (content_text or reasoning_text) else "EMPTY",
            "ttft_s": ttft,
            "total_s": total_s,
            "reasoning_chars": len(reasoning_text),
            "content_chars": len(content_text),
            "gdscript_ok": ("func compute_drift_boost" in content_text),
            "preview": (content_text or reasoning_text).replace("\n", " ")[:180],
            "error": "",
        }
    except requests.Timeout:
        total_s = round(time.perf_counter() - t0, 2)
        return {
            "model": model_id,
            "status": "TIMEOUT_120S",
            "ttft_s": ttft,
            "total_s": total_s,
            "reasoning_chars": sum(len(x) for x in reasoning_chunks),
            "content_chars": sum(len(x) for x in content_chunks),
            "gdscript_ok": False,
            "preview": "".join(content_chunks + reasoning_chunks).replace("\n", " ")[:140],
            "error": f"Timed out after {timeout_s}s",
        }
    except Exception as exc:
        total_s = round(time.perf_counter() - t0, 2)
        return {
            "model": model_id,
            "status": "ERROR",
            "ttft_s": ttft,
            "total_s": total_s,
            "reasoning_chars": 0,
            "content_chars": 0,
            "gdscript_ok": False,
            "preview": "",
            "error": str(exc)[:200],
        }


def test_single_model(api_key: str, model_id: str, timeout_s: float = 25.0) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    body = {
        "model": model_id,
        "messages": [{"role": "user", "content": "Calculate 17 + 25 and reply with ONLY the final number."}],
        "max_tokens": 64,
        "temperature": 0.1,
        "stream": False,
    }
    category = classify_model(model_id)
    t0 = time.perf_counter()
    try:
        resp = requests.post(f"{BASE_URL}/chat/completions", headers=headers, json=body, timeout=timeout_s)
        latency = round(time.perf_counter() - t0, 2)
        if resp.status_code == 200:
            data = resp.json()
            choices = data.get("choices") or []
            msg = choices[0].get("message", {}) if choices else {}
            content = (msg.get("content") or "").strip()
            reasoning_content = (msg.get("reasoning_content") or "").strip()
            has_reasoning = bool(reasoning_content) or ("<think>" in content.lower())
            reply_preview = (content or reasoning_content).replace("\n", " ")[:70]
            return {
                "model": model_id,
                "status": "OK",
                "http_code": 200,
                "latency_s": latency,
                "reasoning_detected": has_reasoning,
                "math_42_ok": ("42" in content or "42" in reasoning_content),
                "category": category,
                "reply_preview": reply_preview,
                "error": "",
            }
        return {
            "model": model_id,
            "status": f"HTTP_{resp.status_code}",
            "http_code": resp.status_code,
            "latency_s": latency,
            "reasoning_detected": False,
            "math_42_ok": False,
            "category": category,
            "reply_preview": "",
            "error": resp.text.replace("\n", " ")[:120],
        }
    except requests.Timeout:
        return {
            "model": model_id,
            "status": "TIMEOUT",
            "http_code": 0,
            "latency_s": round(time.perf_counter() - t0, 2),
            "reasoning_detected": False,
            "math_42_ok": False,
            "category": category,
            "reply_preview": "",
            "error": f"Timed out after {timeout_s}s",
        }
    except Exception as exc:
        return {
            "model": model_id,
            "status": "ERROR",
            "http_code": 0,
            "latency_s": round(time.perf_counter() - t0, 2),
            "reasoning_detected": False,
            "math_42_ok": False,
            "category": category,
            "reply_preview": "",
            "error": str(exc)[:120],
        }


def run_deep_check(api_key: str, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    print("[NVIDIA-DEEP-TEST] Testing Kimi K3.1 Pro, GLM-5.3-Flash & Nemotron Lightning with 120s streaming timeout...")
    for model_id in DEEP_TARGET_MODELS:
        print(f"\n>>> Testing {model_id} (timeout=120s, max_tokens=512, stream=True)...", flush=True)
        res = deep_stream_test(api_key, model_id, timeout_s=120.0)
        results.append(res)
        print(json.dumps(res, indent=2), flush=True)
        time.sleep(2.0)

    (out_dir / "nvidia_deep_test.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    lines = [
        "# NVIDIA Deep 120s Flagship Verification (Kimi K3.1 Pro & GLM-5.3-Flash)",
        "| Model ID | Status | TTFT (s) | Total (s) | Reasoning Chars | Code Chars | GDScript OK | Preview / Error |",
        "|---|---|---:|---:|---:|---:|---|---|",
    ]
    for r in results:
        pv = (r["preview"] or r["error"]).replace("|", "/")[:90]
        lines.append(
            f"| `{r['model']}` | `{r['status']}` | {r['ttft_s']} | {r['total_s']}s | "
            f"{r['reasoning_chars']} | {r['content_chars']} | {r.get('gdscript_ok', False)} | {pv} |"
        )
    md = "\n".join(lines) + "\n"
    (out_dir / "nvidia_deep_test.md").write_text(md, encoding="utf-8")
    print("\n" + "=" * 80)
    print(md)
    print("=" * 80)


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark NVIDIA NIM models safely at <=30 RPM.")
    parser.add_argument("--rpm", type=float, default=30.0)
    parser.add_argument("--timeout", type=float, default=25.0)
    parser.add_argument("--max-models", type=int, default=0)
    parser.add_argument("--out-dir", type=str, default="nvidia_reports")
    args = parser.parse_args()

    api_key = (os.environ.get("NVIDIA_API_KEY") or os.environ.get("NVAPI_KEY") or "").strip()
    if not api_key:
        print("ERROR: NVIDIA_API_KEY secret is not set in environment!", file=sys.stderr)
        sys.exit(1)

    # Special deep-check mode for Kimi K3.1 Pro & GLM-5.3-Flash when max_models == 2
    if args.max_models == 2:
        run_deep_check(api_key, Path(args.out_dir))
        return

    print(f"[NVIDIA-TEST] Fetching live model catalog from {BASE_URL}/models ...")
    models = fetch_model_list(api_key)
    print(f"[NVIDIA-TEST] Found {len(models)} total models in NVIDIA catalog.")
    if args.max_models > 0:
        models = models[: args.max_models]

    min_interval = 60.0 / max(1.0, args.rpm)
    results: list[dict[str, Any]] = []
    last_req_ts = 0.0
    for idx, model_id in enumerate(models, 1):
        elapsed = time.monotonic() - last_req_ts
        if last_req_ts > 0 and elapsed < min_interval:
            time.sleep(min_interval - elapsed)
        last_req_ts = time.monotonic()
        res = test_single_model(api_key, model_id, timeout_s=args.timeout)
        results.append(res)
        print(
            f"[{idx:03d}/{len(models):03d}] {res['status']:10s} | {res['latency_s']:5.2f}s | "
            f"reas={str(res['reasoning_detected']):5s} | {model_id} -> {res['reply_preview'] or res['error'][:50]}",
            flush=True,
        )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "nvidia_test_report.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
