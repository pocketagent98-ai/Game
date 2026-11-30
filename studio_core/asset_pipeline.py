"""High-Quality 3D Asset, 45-Car Factory & Original Audio Pipeline.

- For `racing_3d`, runs `blender_scripts/car_factory.py` to generate all 45 rigged,
  LOD-optimized `.glb` cars (`ChassisBody`, `Wheel_FL/FR/RL/RR`, `Exhaust_L/R`,
  `Spoiler`, `UnderglowAnchor`) and copies `config/cars_catalog.json` to `data/`.
- Downloads permissive (CC0/MIT/Apache-2.0/BSD) .glb/PBR props from an optional
  Hugging Face Dataset vault (`HF_DATASET_REPO`, `HF_TOKEN`) with Blender fallback.
- Generates 3 looping BGM tracks (`lyria-realtime` + procedural synth fallback),
  5 announcer voice lines (Gemini TTS pool), and dynamic procedural WAV SFX
  (engine loop, turbo whoosh, shocker landing thud, tire screech, near-miss, coin, UI click).
"""

from __future__ import annotations

import logging
import math
import os
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np
from google.genai import types

from studio_core.router import ModelRouter

logger = logging.getLogger("studio.assets")

RACING_BGM_TRACKS = [
    ("bgm_garage_synth.wav", "Sleek sunlit synthwave garage showroom loop, upbeat 110 BPM"),
    ("bgm_highway_electro.wav", "High-energy highway electro-rock arcade racing loop, 132 BPM"),
    ("bgm_night_overdrive.wav", "Neon cyber city night overdrive racing synth loop, 138 BPM"),
]

RACING_VOICE_LINES = [
    {"id": "countdown_go", "text": "3, 2, 1, GO!"},
    {"id": "turbo_boost", "text": "TURBO BOOST!"},
    {"id": "air_stunt", "text": "AIR STUNT!"},
    {"id": "new_supercar", "text": "NEW SUPERCAR UNLOCKED!"},
    {"id": "victory", "text": "VICTORY!"},
]


class AssetPipeline:
    """Builds 45 rigged cars, normalized 3D props, 3 BGM loops, TTS voices, and dynamic SFX."""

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

    def generate_45_cars(self, game_dir: Path) -> list[str]:
        """Run Headless Blender `car_factory.py` to build all 45 rigged `.glb` cars."""
        catalog_src = self.repo_root / "config" / "cars_catalog.json"
        if not catalog_src.is_file():
            return []

        data_dir = game_dir / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(catalog_src, data_dir / "cars_catalog.json")

        cars_out_dir = game_dir / "assets" / "models" / "cars"
        cars_out_dir.mkdir(parents=True, exist_ok=True)
        factory_script = self.repo_root / "blender_scripts" / "car_factory.py"

        cmd = [
            self.blender_bin,
            "--background",
            "--python",
            str(factory_script),
            "--",
            "--catalog",
            str(catalog_src),
            "--out-dir",
            str(cars_out_dir),
            "--limit",
            "45",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
            if proc.returncode != 0:
                logger.warning("[Assets] car_factory.py warning: %s", proc.stderr[-300:])
        except FileNotFoundError:
            logger.warning("[Assets] Blender binary '%s' not found; skipping 45-car generation.", self.blender_bin)
        except subprocess.TimeoutExpired:
            logger.warning("[Assets] car_factory.py timed out after 300s.")

        return [f"res://assets/models/cars/{p.name}" for p in sorted(cars_out_dir.glob("*.glb"))]

    def process_3d_models(self, manifest: dict[str, Any], game_dir: Path) -> list[str]:
        models_dir = game_dir / "assets" / "models"
        raw_cache = game_dir.parent / "raw_assets"
        models_dir.mkdir(parents=True, exist_ok=True)
        raw_cache.mkdir(parents=True, exist_ok=True)

        script_path = self.repo_root / "blender_scripts" / "normalize_asset.py"
        models_spec = manifest.get("models") or [
            {
                "name": "neon_arch",
                "category": "env",
                "procedural_kind": "arch",
                "target_height": 5.0,
                "max_tris": 4000,
                "primary_hex": "#1E88E5",
                "accent_hex": "#00E5FF",
                "hf_query": "highway arch neon",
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
        """Generate crisp procedural WAV SFX including engine loop, shocker landing, drift, near-miss."""
        sr = 22050
        required = [
            "ui_click",
            "victory",
            "coin",
            "engine_loop",
            "turbo_whoosh",
            "shocker_land",
            "tire_screech",
            "near_miss",
            "impact",
        ]
        created: list[str] = []
        for sfx in sorted(set(sfx_names + required)):
            slug = sfx.lower().replace(" ", "_")
            out_wav = audio_dir / f"sfx_{slug}.wav"
            if "click" in slug or "ui" in slug:
                t = np.linspace(0, 0.08, int(sr * 0.08), endpoint=False)
                sig = np.sin(2 * math.pi * (980 + 420 * np.exp(-t * 42)) * t) * np.exp(-t * 40)
            elif "coin" in slug:
                t = np.linspace(0, 0.22, int(sr * 0.22), endpoint=False)
                freq = np.where(t < 0.09, 987.77, 1318.51)
                sig = np.sin(2 * math.pi * freq * t) * np.exp(-t * 9)
            elif "engine" in slug:
                # Seamless 2-second multi-harmonic engine RPM base loop (pitch-modulated by Godot AudioBus)
                t = np.linspace(0, 2.0, int(sr * 2.0), endpoint=False)
                sig = (
                    0.45 * np.sin(2 * math.pi * 85.0 * t)
                    + 0.30 * np.sin(2 * math.pi * 170.0 * t)
                    + 0.15 * np.sin(2 * math.pi * 255.0 * t)
                ) * (0.85 + 0.15 * np.sin(2 * math.pi * 12.0 * t))
            elif "shocker" in slug:
                # Heavy suspension compression thud + damped spring rebound
                t = np.linspace(0, 0.34, int(sr * 0.34), endpoint=False)
                thud = np.sin(2 * math.pi * (120 * np.exp(-t * 16) + 38) * t) * np.exp(-t * 10)
                spring = 0.22 * np.sin(2 * math.pi * 210 * t) * np.exp(-t * 14)
                sig = thud + spring
            elif "screech" in slug or "drift" in slug:
                t = np.linspace(0, 0.45, int(sr * 0.45), endpoint=False)
                rng = np.random.default_rng(19)
                sig = (0.45 * np.sin(2 * math.pi * (1450 + 180 * np.sin(18 * t)) * t) + rng.normal(0, 0.18, len(t))) * np.exp(-t * 3.5)
            elif "near_miss" in slug:
                # Doppler whoosh sweep
                t = np.linspace(0, 0.35, int(sr * 0.35), endpoint=False)
                env = np.sin(math.pi * t / 0.35)
                freq = 520 - 340 * (t / 0.35)
                sig = (0.55 * np.sin(2 * math.pi * freq * t) + np.random.default_rng(5).normal(0, 0.22, len(t))) * env
            elif "turbo" in slug or "boost" in slug or "nitro" in slug:
                t = np.linspace(0, 0.6, int(sr * 0.6), endpoint=False)
                freq = 160 + 520 * (t / 0.6)
                sig = (0.6 * np.sin(2 * math.pi * freq * t) + np.random.default_rng(42).normal(0, 0.14, len(t))) * np.exp(-t * 2.0)
            elif "victory" in slug or "win" in slug:
                t = np.linspace(0, 0.72, int(sr * 0.72), endpoint=False)
                notes = np.where(t < 0.2, 523.25, np.where(t < 0.42, 659.25, 783.99))
                sig = (0.6 * np.sin(2 * math.pi * notes * t) + 0.3 * np.sin(4 * math.pi * notes * t)) * np.exp(-t * 2.4)
            else:
                t = np.linspace(0, 0.28, int(sr * 0.28), endpoint=False)
                freq = 160 * np.exp(-t * 14) + 45
                sig = (0.75 * np.sin(2 * math.pi * freq * t) + np.random.default_rng(7).normal(0, 0.25, len(t))) * np.exp(-t * 11)
            self._write_wav(out_wav, sig * 0.85, sr)
            created.append(f"res://assets/audio/{out_wav.name}")
        return created

    def generate_bgm_suite(self, bgm_prompt: str, audio_dir: Path, genre: str = "racing_3d") -> list[str]:
        """Generate 3 looping BGM tracks via Lyria Realtime with seamless procedural synth fallback."""
        tracks = RACING_BGM_TRACKS if genre == "racing_3d" else [("bgm_main.wav", bgm_prompt)]
        created: list[str] = []
        sr = 22050

        for idx, (filename, prompt) in enumerate(tracks):
            bgm_path = audio_dir / filename
            generated_live = False
            try:
                if self.router.client is not None:
                    self.router.assert_not_blocked("lyria-realtime")
                    resp = self.router.client.models.generate_content(
                        model="lyria-realtime",
                        contents=f"Generate a seamless 12-second looping game BGM track: {prompt}",
                    )
                    for cand in getattr(resp, "candidates", []) or []:
                        for part in getattr(cand.content, "parts", []) or []:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                bgm_path.parent.mkdir(parents=True, exist_ok=True)
                                bgm_path.write_bytes(inline.data)
                                generated_live = True
                                break
            except Exception as exc:
                logger.info("[Assets] Lyria unavailable for %s (%s); using procedural loop.", filename, exc)

            if not generated_live:
                dur = 8.0
                t = np.linspace(0, dur, int(sr * dur), endpoint=False)
                chords = [
                    [220.0, 261.63, 329.63, 293.66],
                    [261.63, 329.63, 392.00, 349.23],
                    [293.66, 349.23, 440.00, 392.00],
                ][idx % 3]
                step = (t * (2.0 + idx * 0.5)).astype(int) % len(chords)
                base = np.array([chords[i] for i in step])
                lead = 0.26 * np.sin(2 * math.pi * base * t) + 0.14 * np.sin(2 * math.pi * base * 2.0 * t)
                bass = 0.25 * np.sin(2 * math.pi * (base * 0.5) * t)
                pulse = 0.5 + 0.5 * np.sin(2 * math.pi * (4.0 + idx) * t)
                self._write_wav(bgm_path, (lead * pulse + bass) * 0.65, sr)

            created.append(f"res://assets/audio/{bgm_path.name}")
        return created

    def generate_voice_lines(self, voice_lines: list[dict[str, str]], audio_dir: Path, genre: str = "racing_3d") -> list[str]:
        lines = voice_lines or (RACING_VOICE_LINES if genre == "racing_3d" else [
            {"id": "countdown_go", "text": "3, 2, 1, GO!"},
            {"id": "victory", "text": "VICTORY!"},
        ])
        created: list[str] = []
        if self.router.client is None:
            return created

        tts_models = self.router.pools.get("tts", [])
        for idx, item in enumerate(lines[:6]):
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

    def generate_app_icon(self, game_dir: Path) -> str:
        """Generate a crisp 512x512 racing emblem App Icon (`res://assets/icon.png`) for Android export."""
        icon_path = game_dir / "assets" / "icon.png"
        icon_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            from PIL import Image, ImageDraw

            img = Image.new("RGBA", (512, 512), (12, 18, 34, 255))
            draw = ImageDraw.Draw(img)
            # Sunset racing horizon gradient bands
            for y in range(512):
                r = int(16 + (y / 512.0) * 35)
                g = int(24 + (y / 512.0) * 18)
                b = int(56 + (1.0 - y / 512.0) * 40)
                draw.line([(0, y), (512, y)], fill=(r, g, b, 255))
            # Outer neon cyan shield ring
            draw.rounded_rectangle([24, 24, 488, 488], radius=96, outline=(0, 229, 255, 255), width=14)
            # Crimson speed chevron / apex 'A' emblem
            draw.polygon([(256, 84), (420, 412), (344, 412), (256, 226), (168, 412), (92, 412)], fill=(230, 57, 70, 255))
            # Gold turbo stripe
            draw.polygon([(190, 326), (322, 326), (348, 372), (164, 372)], fill=(255, 195, 0, 255))
            # Cyan speed streaks
            draw.rectangle([76, 132, 170, 148], fill=(0, 229, 255, 255))
            draw.rectangle([342, 132, 436, 148], fill=(0, 229, 255, 255))
            img.save(icon_path, format="PNG")
            logger.info("[Assets] Generated 512x512 App Icon -> %s", icon_path)
            return "res://assets/icon.png"
        except Exception as exc:
            logger.warning("[Assets] App icon generation warning: %s", exc)
            return ""

    def run(self, assets_manifest: dict[str, Any], game_dir: Path, genre: str = "racing_3d") -> dict[str, Any]:
        audio_dir = game_dir / "assets" / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        app_icon = self.generate_app_icon(game_dir)
        cars = self.generate_45_cars(game_dir) if genre == "racing_3d" else []
        models = self.process_3d_models(assets_manifest, game_dir)
        sfx = self.synthesize_procedural_sfx(assets_manifest.get("sfx", []), audio_dir)
        bgm_tracks = self.generate_bgm_suite(
            str(assets_manifest.get("bgm_prompt", "Upbeat arcade racing electro")),
            audio_dir,
            genre=genre,
        )
        voices = self.generate_voice_lines(assets_manifest.get("voice_lines", []), audio_dir, genre=genre)
        return {
            "app_icon": app_icon,
            "cars_count": len(cars),
            "cars": cars[:10],
            "models": models,
            "sfx": sfx,
            "bgm_tracks": bgm_tracks,
            "voices": voices,
        }
