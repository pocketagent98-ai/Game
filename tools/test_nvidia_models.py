"""NVIDIA NIM (build.nvidia.com) Live Model Benchmark & Capability Scanner.

Tests every model returned by `GET https://integrate.api.nvidia.com/v1/models`
at a safe rate limit (default 30 requests/minute, under NVIDIA's 40 RPM cap)
to verify:
- Real working chat/completion reply (`OK` vs error status)
- Exact response latency (seconds)
- Reasoning / thinking support (`reasoning_content` or `<think>` tags)
- Vision / coding / non-chat classification

Outputs:
- `nvidia_test_report.md` (clean Markdown table + top recommendations)
- `nvidia_test_report.json` (full structured per-model telemetry)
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
NON_CHAT_HINTS = (
    "embed",
    "rerank",
    "transcribe",
    "asr",
    "tts",
    "parakeet",
    "canary",
    "whisper",
    "flux",
    "stable-diffusion",
    "sdxl",
    "cosmos",
    "edify",
    "parse",
    "ocr",
    "gliner",
    "bge-",
    "e5-",
    "clip",
    "dino",
    "sam",
    "trellis",
    "corrdiff",
    "fourcastnet",
    "alphafold",
    "esm",
    "molmim",
    "diffdock",
    "openfold",
    "evo2",
    "genmol",
    "bionemo",
    "guard",
    "safety",
    "shield",
    "reward",
)
VISION_HINTS = ("vl", "vision", "vlm", "multimodal", "pixtral", "phi-3.5-vision", "llama-3.2-11b-vision", "llama-3.2-90b-vision", "llama-4", "gemma-3", "gemma-4", "mistral-large-3", "mistral-large-4", "kimi-k2.5", "kimi-k3")
REASONING_HINTS = ("r1", "reason", "think", "qwq", "nemotron", "kimi", "deepseek-v3", "gpt-oss", "mistral-large-4", "qwen3", "gemma-4")
CODING_HINTS = ("coder", "code", "devstral", "codestral", "deepseek", "kimi", "qwen3", "qwen2.5-coder", "mistral-large", "nemotron", "llama-4")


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
    model_ids = sorted({str(m.get("id", "")).strip() for m in items if m.get("id")})
    return model_ids


def test_single_model(api_key: str, model_id: str, timeout_s: float = 25.0) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    body = {
        "model": model_id,
        "messages": [
            {
                "role": "user",
                "content": "Calculate 17 + 25 and reply with ONLY the final number.",
            }
        ],
        "max_tokens": 64,
        "temperature": 0.1,
        "stream": False,
    }
    category = classify_model(model_id)
    t0 = time.perf_counter()
    try:
        resp = requests.post(
            f"{BASE_URL}/chat/completions",
            headers=headers,
            json=body,
            timeout=timeout_s,
        )
        latency = round(time.perf_counter() - t0, 2)
        if resp.status_code == 200:
            data = resp.json()
            choices = data.get("choices") or []
            msg = choices[0].get("message", {}) if choices else {}
            content = (msg.get("content") or "").strip()
            reasoning_content = (msg.get("reasoning_content") or "").strip()
            has_reasoning = bool(reasoning_content) or ("<think>" in content.lower())
            reply_preview = (content or reasoning_content).replace("\n", " ")[:70]
            correct_math = "42" in content or "42" in reasoning_content
            return {
                "model": model_id,
                "status": "OK",
                "http_code": 200,
                "latency_s": latency,
                "reasoning_detected": has_reasoning,
                "math_42_ok": correct_math,
                "category": category,
                "reply_preview": reply_preview,
                "error": "",
            }
        else:
            err_msg = resp.text.replace("\n", " ")[:120]
            return {
                "model": model_id,
                "status": f"HTTP_{resp.status_code}",
                "http_code": resp.status_code,
                "latency_s": latency,
                "reasoning_detected": False,
                "math_42_ok": False,
                "category": category,
                "reply_preview": "",
                "error": err_msg,
            }
    except requests.Timeout:
        latency = round(time.perf_counter() - t0, 2)
        return {
            "model": model_id,
            "status": "TIMEOUT",
            "http_code": 0,
            "latency_s": latency,
            "reasoning_detected": False,
            "math_42_ok": False,
            "category": category,
            "reply_preview": "",
            "error": f"Timed out after {timeout_s}s",
        }
    except Exception as exc:
        latency = round(time.perf_counter() - t0, 2)
        return {
            "model": model_id,
            "status": "ERROR",
            "http_code": 0,
            "latency_s": latency,
            "reasoning_detected": False,
            "math_42_ok": False,
            "category": category,
            "reply_preview": "",
            "error": str(exc)[:120],
        }


def write_reports(results: list[dict[str, Any]], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    ok_models = sorted([r for r in results if r["status"] == "OK"], key=lambda x: x["latency_s"])
    reasoning_models = [r for r in ok_models if r["reasoning_detected"] or "Reasoning" in r["category"]]
    failed_models = [r for r in results if r["status"] != "OK"]

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_tested": len(results),
        "working_count": len(ok_models),
        "reasoning_capable_count": len(reasoning_models),
        "failed_or_non_chat_count": len(failed_models),
        "working_models": ok_models,
        "failed_models": failed_models,
    }
    (out_dir / "nvidia_test_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    lines = [
        "# NVIDIA NIM Live Model Verification Report",
        f"- **Generated (UTC):** `{summary['generated_at']}`",
        f"- **Total Models Tested:** `{len(results)}`",
        f"- **Working Chat/LLM Models (`HTTP 200`):** `{len(ok_models)}`",
        f"- **Reasoning-Capable Working Models:** `{len(reasoning_models)}`",
        f"- **Failed / Non-Chat / Restricted:** `{len(failed_models)}`",
        "",
        "## Working Models (Sorted by Fastest Latency)",
        "| # | Model ID | Latency (s) | Reasoning | Math(42) | Category | Reply Preview |",
        "|---|---|---:|---|---|---|---|",
    ]
    for idx, r in enumerate(ok_models, 1):
        reas = "YES (Live)" if r["reasoning_detected"] else ("Likely" if "Reasoning" in r["category"] else "No")
        math_ok = "OK" if r["math_42_ok"] else "-"
        preview = r["reply_preview"].replace("|", "/")
        lines.append(f"| {idx} | `{r['model']}` | {r['latency_s']}s | {reas} | {math_ok} | {r['category']} | {preview} |")

    lines.extend([
        "",
        "## Failed / Non-Chat Endpoints (Summary)",
        "| Model ID | Status | Latency (s) | Category | Error |",
        "|---|---|---:|---|---|",
    ])
    for r in failed_models[:60]:
        err = r["error"].replace("|", "/")[:80]
        lines.append(f"| `{r['model']}` | `{r['status']}` | {r['latency_s']}s | {r['category']} | {err} |")

    md_text = "\n".join(lines) + "\n"
    (out_dir / "nvidia_test_report.md").write_text(md_text, encoding="utf-8")
    print("\n" + "=" * 80)
    print(md_text)
    print("=" * 80)


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark all live NVIDIA NIM models safely at <=30 RPM.")
    parser.add_argument("--rpm", type=float, default=30.0, help="Max requests per minute (default 30; NVIDIA free cap is 40)")
    parser.add_argument("--timeout", type=float, default=25.0, help="Per-model HTTP timeout in seconds")
    parser.add_argument("--max-models", type=int, default=0, help="Optional cap on models to test (0 = test ALL)")
    parser.add_argument("--out-dir", type=str, default="nvidia_reports", help="Directory for output reports")
    args = parser.parse_args()

    api_key = (
        os.environ.get("NVIDIA_API_KEY")
        or os.environ.get("NVAPI_KEY")
        or ""
    ).strip()
    if not api_key:
        print("ERROR: NVIDIA_API_KEY secret is not set in environment!", file=sys.stderr)
        sys.exit(1)

    print(f"[NVIDIA-TEST] Fetching live model catalog from {BASE_URL}/models ...")
    models = fetch_model_list(api_key)
    print(f"[NVIDIA-TEST] Found {len(models)} total models in NVIDIA catalog.")
    if args.max_models > 0:
        models = models[: args.max_models]

    min_interval = 60.0 / max(1.0, args.rpm)
    results: list[dict[str, Any]] = []
    last_req_ts = 0.0

    for idx, model_id in enumerate(models, 1):
        # Pace strictly at <=30 RPM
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

    write_reports(results, Path(args.out_dir))


if __name__ == "__main__":
    main()
