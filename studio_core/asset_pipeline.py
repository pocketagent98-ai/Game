"""High-Quality 3D Asset & Audio Pipeline.

- Downloads permissive (CC0/MIT/Apache-2.0/BSD) .glb/PBR assets from an optional
  Hugging Face Dataset vault (`HF_DATASET_REPO`, `HF_TOKEN`).
- Falls back cleanly to Headless Blender procedural 3D assets (`blender_scripts/normalize_asset.py`).
- Normalizes scale, bottom-center origin, -Z forward axis, stylized PBR materials,
  and mobile triangle budgets into `workspace/game/assets/models/`.
- Generates looping BGM (`lyria-realtime` with procedural synth fallback),
  announcer voice lines (Gemini TTS pool), and procedural WAV SFX into
  `workspace/game/assets/audio/`.
"""

from __future__ import annotations

import logging
import math
import os
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np
from google.genai import types

from studio_core.router import ModelRouter

logger = logging.getLogger("studio.assets")


class AssetPipeline:
    """Builds normalized 3D models, BGM, TTS voiceovers, and procedural SFX."""

    def __init__(
        self,
        router: ModelRouter,
        repo_root: str | Path = ".",
        blender_bin: str = "blender",
    ) -> None:
        self.router = router
        self.repo_root = Path(repo_root)
        self.blender_bin = blender_bin
        self.hf_repo = os.environ.get("HF_DATASET_REPO", "").strip()
        self.hf_token = os.environ.get("HF_TOKEN", "").strip() or None

    def _try_fetch_hf_model(self, query: str, cache_dir: Path) -> Path | None:
        if not self.hf_repo:
            return None
        try:
            from huggingface_hub import HfApi, hf_hub_download

            api = HfApi(token=self.hf_token)
            files = api.list_repo_files(repo_id=self.hf_repo, repo_type="dataset")
            tokens = [t.lower() for t in query.split() if len(t) > 2]
            candidates = [f for f in files if f.lower().endswith((".glb", ".gltf", ".obj"))]
            best = None
            best_score = 0
            for path_str in candidates:
                low = path_str.lower()
                score = sum(1 for t in tokens if t in low)
                if score > best_score:
                    best_score = score
                    best = path_str
            if best:
                local_path = hf_hub_download(
                    repo_id=self.hf_repo,
                    filename=best,
                    repo_type="dataset",
                    token=self.hf_token,
                    local_dir=str(cache_dir),
                )
                return Path(local_path)
        except Exception as exc:
            logger.warning("[Assets] HF dataset fetch skipped for '%s': %s", query, exc)
        return None

    def process_3d_models(self, manifest: dict[str, Any], game_dir: Path) -> list[str]:
        models_dir = game_dir / "assets" / "models"
        raw_cache = game_dir.parent / "raw_assets"
        models_dir.mkdir(parents=True, exist_ok=True)
        raw_cache.mkdir(parents=True, exist_ok=True)

        script_path = self.repo_root / "blender_scripts" / "normalize_asset.py"
        models_spec = manifest.get("models") or [
            {
                "name": "hero_main",
                "category": "hero",
                "procedural_kind": "car",
                "target_height": 1.4,
                "max_tris": 10000,
                "primary_hex": "#FF5722",
                "accent_hex": "#00E5FF",
                "hf_query": "sports car low poly",
            }
        ]

        exported: list[str] = []
        for item in models_spec[:12]:
            name = str(item.get("name", "asset")).replace(" ", "_").lower()
            out_glb = models_dir / f"{name}.glb"
            raw_path = self._try_fetch_hf_model(str(item.get("hf_query", name)), raw_cache)

            cmd = [
                self.blender_bin,
                "--background",
                "--python",
                str(script_path),
                "--",
                "--output",
                str(out_glb),
                "--category",
                str(item.get("category", "prop")),
                "--target-height",
                str(item.get("target_height", 1.5)),
                "--max-tris",
                str(item.get("max_tris", 8000)),
                "--procedural-kind",
                str(item.get("procedural_kind", "crate")),
                "--primary-hex",
                str(item.get("primary_hex", "#FF5722")),
                "--accent-hex",
                str(item.get("accent_hex", "#00E5FF")),
            ]
            if raw_path and raw_path.is_file():
                cmd.extend(["--input", str(raw_path)])

            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
                if proc.returncode == 0 and out_glb.is_file():
                    exported.append(f"res://assets/models/{out_glb.name}")
                else:
                    logger.warning("[Assets] Blender failed for %s: %s", name, proc.stderr[-300:])
            except FileNotFoundError:
                logger.warning("[Assets] Blender binary '%s' not installed; skipping 3D export.", self.blender_bin)
                break
            except subprocess.TimeoutExpired:
                logger.warning("[Assets] Blender timed out on %s", name)
        return exported

    @staticmethod
    def _write_wav(path: Path, samples: np.ndarray, sample_rate: int = 22050) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        clipped = np.clip(samples, -1.0, 1.0)
        pcm = (clipped * 32767.0).astype(np.int16)
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm.tobytes())

    def synthesize_procedural_sfx(self, sfx_names: list[str], audio_dir: Path) -> list[str]:
        sr = 22050
        created: list[str] = []
        for sfx in set(sfx_names + ["ui_click", "victory", "coin", "boost", "impact"]):
            slug = sfx.lower().replace(" ", "_")
            out_wav = audio_dir / f"sfx_{slug}.wav"
            if "click" in slug or "ui" in slug:
                t = np.linspace(0, 0.09, int(sr * 0.09), endpoint=False)
                sig = np.sin(2 * math.pi * (950 + 450 * np.exp(-t * 40)) * t) * np.exp(-t * 38)
            elif "coin" in slug or "pickup" in slug:
                t = np.linspace(0, 0.22, int(sr * 0.22), endpoint=False)
                freq = np.where(t < 0.09, 987.77, 1318.51)
                sig = np.sin(2 * math.pi * freq * t) * np.exp(-t * 9)
            elif "boost" in slug or "nitro" in slug or "engine" in slug:
                t = np.linspace(0, 0.55, int(sr * 0.55), endpoint=False)
                freq = 140 + 420 * (t / 0.55)
                noise = np.random.default_rng(42).normal(0, 0.12, len(t))
                sig = (0.65 * np.sin(2 * math.pi * freq * t) + noise) * np.exp(-t * 2.2)
            elif "victory" in slug or "win" in slug:
                t = np.linspace(0, 0.7, int(sr * 0.7), endpoint=False)
                notes = np.where(t < 0.2, 523.25, np.where(t < 0.4, 659.25, 783.99))
                sig = (0.6 * np.sin(2 * math.pi * notes * t) + 0.3 * np.sin(4 * math.pi * notes * t)) * np.exp(-t * 2.5)
            else:
                t = np.linspace(0, 0.28, int(sr * 0.28), endpoint=False)
                freq = 160 * np.exp(-t * 14) + 45
                noise = np.random.default_rng(7).normal(0, 0.25, len(t))
                sig = (0.75 * np.sin(2 * math.pi * freq * t) + noise) * np.exp(-t * 11)
            self._write_wav(out_wav, sig * 0.85, sr)
            created.append(f"res://assets/audio/{out_wav.name}")
        return created

    def generate_bgm(self, bgm_prompt: str, audio_dir: Path) -> str:
        bgm_path = audio_dir / "bgm_main.wav"
        try:
            if self.router.client is not None:
                self.router.assert_not_blocked("lyria-realtime")
                resp = self.router.client.models.generate_content(
                    model="lyria-realtime",
                    contents=f"Generate a 12-second seamless upbeat game music loop: {bgm_prompt}",
                )
                for cand in getattr(resp, "candidates", []) or []:
                    for part in getattr(cand.content, "parts", []) or []:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            bgm_path.parent.mkdir(parents=True, exist_ok=True)
                            bgm_path.write_bytes(inline.data)
                            logger.info("[Assets] Generated BGM via lyria-realtime")
                            return f"res://assets/audio/{bgm_path.name}"
        except Exception as exc:
            logger.info("[Assets] Lyria Realtime unavailable (%s); synthesizing procedural BGM loop.", exc)

        sr = 22050
        dur = 8.0
        t = np.linspace(0, dur, int(sr * dur), endpoint=False)
        chord_freqs = [261.63, 329.63, 392.00, 349.23]
        step = (t * 2.0).astype(int) % len(chord_freqs)
        base = np.array([chord_freqs[i] for i in step])
        lead = 0.28 * np.sin(2 * math.pi * base * t) + 0.14 * np.sin(2 * math.pi * base * 2.0 * t)
        bass = 0.25 * np.sin(2 * math.pi * (base * 0.5) * t)
        pulse = 0.5 + 0.5 * np.sin(2 * math.pi * 4.0 * t)
        loop = (lead * pulse + bass) * 0.65
        self._write_wav(bgm_path, loop, sr)
        return f"res://assets/audio/{bgm_path.name}"

    def generate_voice_lines(self, voice_lines: list[dict[str, str]], audio_dir: Path) -> list[str]:
        lines = voice_lines or [
            {"id": "countdown_go", "text": "3, 2, 1, GO!"},
            {"id": "victory", "text": "VICTORY!"},
            {"id": "level_complete", "text": "LEVEL COMPLETE!"},
        ]
        created: list[str] = []
        if self.router.client is None:
            return created

        tts_models = self.router.pools.get("tts", [])
        for idx, item in enumerate(lines[:5]):
            vid = str(item.get("id", f"voice_{idx}")).lower().replace(" ", "_")
            text = str(item.get("text", "GO!"))
            out_wav = audio_dir / f"voice_{vid}.wav"
            for model_name in tts_models:
                try:
                    self.router.assert_not_blocked(model_name)
                    if not self.router._can_use_today(model_name):
                        continue
                    self.router._wait_for_budget(model_name, 120)
                    resp = self.router.client.models.generate_content(
                        model=model_name,
                        contents=text,
                        config=types.GenerateContentConfig(response_modalities=["AUDIO"]),
                    )
                    self.router._record_usage(model_name, 120)
                    for cand in getattr(resp, "candidates", []) or []:
                        for part in getattr(cand.content, "parts", []) or []:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                out_wav.parent.mkdir(parents=True, exist_ok=True)
                                out_wav.write_bytes(inline.data)
                                created.append(f"res://assets/audio/{out_wav.name}")
                                break
                    if out_wav.is_file():
                        break
                except Exception as exc:
                    logger.warning("[Assets] TTS %s failed for '%s': %s", model_name, vid, exc)
        return created

    def run(self, assets_manifest: dict[str, Any], game_dir: Path) -> dict[str, Any]:
        audio_dir = game_dir / "assets" / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        models = self.process_3d_models(assets_manifest, game_dir)
        sfx = self.synthesize_procedural_sfx(assets_manifest.get("sfx", []), audio_dir)
        bgm = self.generate_bgm(str(assets_manifest.get("bgm_prompt", "Upbeat arcade synth")), audio_dir)
        voices = self.generate_voice_lines(assets_manifest.get("voice_lines", []), audio_dir)
        return {"models": models, "sfx": sfx, "bgm": bgm, "voices": voices}
