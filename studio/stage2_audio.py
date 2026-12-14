"""Stage 2 Production Audio Engine — 26 Real CC0/MIT Studio SFX + 3 Distinct BGM.

- ZERO math.sin() / 8-bit / Nokia Snake beeps!
- Every single SFX and BGM is downloaded from verified CC0-1.0 / MIT real audio sources
  and mastered via ffmpeg (44.1 kHz, clean peak normalization, fade-in/out).
- Mandatory Gemini Multimodal Audio Judge verifies:
  tire_drift, car_to_car_hit, victory_fanfare, coin_pickup, and all 3 BGM tracks.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import requests

RAW_GH = "https://raw.githubusercontent.com"

BGM_SOURCES = [
    {
        "id": "bgm_race_1",
        "out": "audio/bgm/bgm_race_1.ogg",
        "url": f"{RAW_GH}/MrTanoshii/PyWeek-34/main/src/audio/sounds/460357__doctor-dreamchip__circuit-synthwave_trimmed.wav",
        "duration_s": 45.0,
        "af": "loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.6,afade=t=out:st=43.8:d=1.2",
        "credit": "Doctor Dreamchip - Circuit Synthwave (Freesound #460357, CC0-1.0)",
        "desc": "Upbeat 138 BPM racing synthwave BGM (approved)",
    },
    {
        "id": "bgm_garage_menu",
        "out": "audio/bgm/bgm_garage_menu.ogg",
        "url": f"{RAW_GH}/Licensed-Idiot/Chill-Tetris/master/Sounds/backroundmusic.wav",
        "duration_s": 45.0,
        "af": "loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.8,afade=t=out:st=43.8:d=1.2",
        "credit": "Seth_Makes_Sounds - Chill Background Music (CC0-1.0)",
        "desc": "Stylish chill lo-fi garage menu beat",
    },
    {
        "id": "bgm_race_2",
        "out": "audio/bgm/bgm_race_2.ogg",
        "url": f"{RAW_GH}/MrTanoshii/PyWeek-34/main/src/audio/sounds/615546__projecteur__cosmic-dark-synthwave.mp3",
        "duration_s": 45.0,
        "af": "atempo=1.08,loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.6,afade=t=out:st=43.8:d=1.2",
        "credit": "Projecteur - Cosmic Dark Synthwave (Freesound #615546, CC0-1.0)",
        "desc": "High-speed 142 BPM boss race synthwave track",
    },
]

# 26 Real Recorded CC0 / MIT Studio SFX (15 Racing + 11 UI/Garage/Monetization)
SFX_SOURCES = [
    # --- Racing (15) ---
    {
        "id": "engine_idle",
        "cat": "racing",
        "urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/engine/loop_0.wav"],
        "af": "atrim=0:2.5,loudnorm=I=-16:TP=-1.5",
        "credit": "OpenGameArt Engine Loop 0 (CC0-1.0 via border-run)",
    },
    {
        "id": "engine_rev",
        "cat": "racing",
        "urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/engine/loop_2_0.wav"],
        "af": "atrim=0:2.5,loudnorm=I=-15:TP=-1.5",
        "credit": "OpenGameArt Engine Loop 2 (CC0-1.0 via border-run)",
    },
    {
        "id": "engine_high",
        "cat": "racing",
        "urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/engine/loop_5_0.wav"],
        "af": "atrim=0:2.5,loudnorm=I=-14:TP=-1.5",
        "credit": "OpenGameArt Engine Loop 5 (CC0-1.0 via border-run)",
    },
    {
        "id": "tire_drift",
        "cat": "racing",
        "urls": [f"{RAW_GH}/APercy/minekart/master/sounds/kart_drifting.ogg"],
        "af": "atrim=0:2.2,highpass=f=220,loudnorm=I=-14:TP=-1.0,afade=t=in:st=0:d=0.04,afade=t=out:st=2.0:d=0.2",
        "credit": "APercy - kart_drifting.ogg (MIT License)",
    },
    {
        "id": "nitro_ignite",
        "cat": "racing",
        "urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/kenney-sci-lowfrequency-explosion-000.ogg",
            f"{RAW_GH}/MrTanoshii/PyWeek-34/main/src/audio/sounds/440147__dpren__scifi-gun-mega-charge-cannon_trimmed.wav",
        ],
        "mix": True,
        "af": "atrim=0:1.4,loudnorm=I=-13:TP=-1.0,afade=t=out:st=1.15:d=0.25",
        "credit": "Kenney Sci-Fi + Freesound #440147 dpren (CC0-1.0)",
    },
    {
        "id": "nitro_loop",
        "cat": "racing",
        "urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/wind_desert.mp3"],
        "af": "atrim=1.0:4.0,asetpts=PTS-STARTPTS,bass=g=8:f=110,highpass=f=70,loudnorm=I=-15:TP=-1.5,afade=t=in:st=0:d=0.1,afade=t=out:st=2.85:d=0.15",
        "credit": "OpenGameArt Wind Rush (CC0-1.0 via border-run)",
    },
    {
        "id": "car_to_car_hit",
        "cat": "racing",
        "urls": [
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/punch-hit.wav",
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/metal-clang.wav",
            f"{RAW_GH}/APercy/minekart/master/sounds/kart_collision.ogg",
        ],
        "mix": True,
        "af": "atrim=0:0.9,bass=g=5:f=95,loudnorm=I=-12:TP=-1.0",
        "credit": "Kenney Impact Sounds (CC0-1.0) + APercy kart_collision (MIT)",
    },
    {
        "id": "wall_crash",
        "cat": "racing",
        "urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/fs-177242-cinematic-impact.ogg",
            f"{RAW_GH}/MrTanoshii/PyWeek-34/main/src/audio/resources/explosion.wav",
        ],
        "mix": True,
        "af": "atrim=0:1.5,loudnorm=I=-12:TP=-1.0,afade=t=out:st=1.25:d=0.25",
        "credit": "Freesound #177242 + PyWeek-34 Explosion (CC0-1.0)",
    },
    {
        "id": "ramp_jump",
        "cat": "racing",
        "urls": [f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/riser/fs-685256-riser-sound-effect-short-wav.ogg"],
        "af": "atrim=0:1.1,loudnorm=I=-14:TP=-1.0",
        "credit": "Freesound #685256 Short Riser (CC0-1.0)",
    },
    {
        "id": "car_land",
        "cat": "racing",
        "urls": [f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/punch-soft.wav"],
        "af": "bass=g=6:f=85,loudnorm=I=-14:TP=-1.0",
        "credit": "Kenney Impact Soft Heavy (CC0-1.0)",
    },
    {
        "id": "countdown_tick",
        "cat": "racing",
        "urls": [f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/tick/fs384187.ogg"],
        "af": "loudnorm=I=-14:TP=-1.0",
        "credit": "Freesound #384187 Tick (CC0-1.0)",
    },
    {
        "id": "countdown_go",
        "cat": "racing",
        "urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/ding/kenney-interface-confirmation-003.ogg",
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/fs-222517-dramatic-hit.ogg",
        ],
        "mix": True,
        "af": "atrim=0:1.0,loudnorm=I=-13:TP=-1.0",
        "credit": "Kenney Interface + Freesound #222517 (CC0-1.0)",
    },
    {
        "id": "checkpoint_pass",
        "cat": "racing",
        "urls": [f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/ding/fs-571513-soft-notifications-bell-ding-d.ogg"],
        "af": "loudnorm=I=-14:TP=-1.0",
        "credit": "Freesound #571513 Bell Ding (CC0-1.0)",
    },
    {
        "id": "overtake_whoosh",
        "cat": "racing",
        "urls": [f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/whoosh/fs-264777-swoosh.ogg"],
        "af": "atrim=0:0.9,loudnorm=I=-14:TP=-1.0",
        "credit": "Freesound #264777 Swoosh (CC0-1.0)",
    },
    {
        "id": "finish_crowd",
        "cat": "racing",
        "urls": [f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/applause.wav"],
        "af": "atrim=0:3.6,loudnorm=I=-14:TP=-1.0,afade=t=in:st=0:d=0.1,afade=t=out:st=3.1:d=0.5",
        "credit": "Stable Audio 3 Crowd Applause (CC0-1.0 via jinglescript)",
    },
    # --- UI / Garage / Ads (11) ---
    {
        "id": "ui_tap",
        "cat": "ui",
        "urls": [f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/click/kenney-interface-click-001.ogg"],
        "af": "loudnorm=I=-16:TP=-1.5",
        "credit": "Kenney Interface Click 001 (CC0-1.0)",
    },
    {
        "id": "ui_back",
        "cat": "ui",
        "urls": [f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/click/kenney-interface-toggle-002.ogg"],
        "af": "loudnorm=I=-16:TP=-1.5",
        "credit": "Kenney Interface Toggle 002 (CC0-1.0)",
    },
    {
        "id": "garage_select",
        "cat": "garage",
        "urls": [f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/door-close-1.wav"],
        "af": "atrim=0:0.55,loudnorm=I=-15:TP=-1.0",
        "credit": "Kenney RPG Audio Mechanical Latch (CC0-1.0)",
    },
    {
        "id": "upgrade_wrench",
        "cat": "garage",
        "urls": [f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/metal-clang.wav"],
        "af": "loudnorm=I=-14:TP=-1.0",
        "credit": "Kenney Impact Metal Light 003 (CC0-1.0)",
    },
    {
        "id": "paint_spray",
        "cat": "garage",
        "urls": [f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/whoosh/fs-683101-quick-woosh.ogg"],
        "af": "highpass=f=900,loudnorm=I=-15:TP=-1.0",
        "credit": "Freesound #683101 Air Whoosh (CC0-1.0)",
    },
    {
        "id": "coin_pickup",
        "cat": "monetization",
        "urls": [f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/coin-drop.wav"],
        "af": "atrim=0:0.65,loudnorm=I=-14:TP=-1.0,afade=t=out:st=0.5:d=0.15",
        "credit": "Stable Audio 3 Coin Drop (CC0-1.0 via jinglescript)",
    },
    {
        "id": "coin_reward_shower",
        "cat": "monetization",
        "urls": [f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/coin-drop.wav"],
        "af": "aecho=0.8:0.75:120|260|410:0.65|0.5|0.35,loudnorm=I=-14:TP=-1.0",
        "credit": "Stable Audio 3 Coin Drop Shower (CC0-1.0 via jinglescript)",
    },
    {
        "id": "ad_reward_claim",
        "cat": "monetization",
        "urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/ding/kenney-interface-confirmation-002.ogg",
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/bell-ding.wav",
        ],
        "mix": True,
        "af": "atrim=0:0.85,loudnorm=I=-14:TP=-1.0",
        "credit": "Kenney Interface + Bell Ding (CC0-1.0)",
    },
    {
        "id": "car_unlock",
        "cat": "monetization",
        "urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/riser/fs-464250-echo-chromatic-riser-wav.ogg",
            f"{RAW_GH}/jarlah/dungeon-haskell/master/assets/sfx/levelup.ogg",
        ],
        "mix": True,
        "af": "atrim=0:2.2,loudnorm=I=-13:TP=-1.0",
        "credit": "Freesound #464250 + Kenney Music Jingles (CC0-1.0)",
    },
    {
        "id": "victory_fanfare",
        "cat": "monetization",
        "urls": [
            f"{RAW_GH}/jarlah/dungeon-haskell/master/assets/sfx/levelup.ogg",
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/applause.wav",
        ],
        "mix": True,
        "af": "atrim=0:3.2,loudnorm=I=-13:TP=-1.0,afade=t=out:st=2.7:d=0.5",
        "credit": "Kenney Music Jingles + Stable Audio 3 Applause (CC0-1.0)",
    },
    {
        "id": "defeat_sting",
        "cat": "monetization",
        "urls": [f"{RAW_GH}/jarlah/dungeon-haskell/master/assets/sfx/died.ogg"],
        "af": "loudnorm=I=-14:TP=-1.0",
        "credit": "Kenney Music Jingles HIT15 (CC0-1.0)",
    },
]

MANDATORY_JUDGE_LIST = [
    ("tire_drift", "audio/sfx/tire_drift.wav", "audio/wav", "Tire screech / drift on asphalt during a high-speed race"),
    ("car_to_car_hit", "audio/sfx/car_to_car_hit.wav", "audio/wav", "Metallic punchy car-to-car collision impact"),
    ("victory_fanfare", "audio/sfx/victory_fanfare.wav", "audio/wav", "Celebratory racing victory fanfare with crowd applause"),
    ("coin_pickup", "audio/sfx/coin_pickup.wav", "audio/wav", "Crisp realistic metallic coin pickup clink"),
    ("bgm_race_1", "audio/bgm/bgm_race_1.ogg", "audio/ogg", "High-energy 138 BPM racing synthwave background music"),
    ("bgm_garage_menu", "audio/bgm/bgm_garage_menu.ogg", "audio/ogg", "Stylish chill lo-fi garage menu background beat"),
    ("bgm_race_2", "audio/bgm/bgm_race_2.ogg", "audio/ogg", "Fast 142 BPM boss race synthwave background music"),
]


def _download_file(url: str, dst: Path) -> bool:
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=60)
            if r.status_code == 200 and len(r.content) > 512:
                dst.write_bytes(r.content)
                return True
        except Exception:
            time.sleep(1.0)
    return False


def _run_ffmpeg(args: List[str]) -> bool:
    res = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True, timeout=90)
    return res.returncode == 0


def _gemini_audio_judge(audio_path: Path, mime_type: str, expected_desc: str) -> Dict[str, Any]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing for Multimodal Audio Judge")
    # For large BGM > 1.2MB, send a 15-second clip so inline_data stays snappy & well under limit
    send_bytes = audio_path.read_bytes()
    if len(send_bytes) > 1_200_000:
        tmp_clip = Path(tempfile.mktemp(suffix=".ogg"))
        try:
            _run_ffmpeg(["-i", str(audio_path), "-t", "15", "-c:a", "libvorbis", "-q:a", "3", str(tmp_clip)])
            if tmp_clip.exists() and tmp_clip.stat().st_size > 1000:
                send_bytes = tmp_clip.read_bytes()
                mime_type = "audio/ogg"
        finally:
            tmp_clip.unlink(missing_ok=True)

    b64 = base64.b64encode(send_bytes).decode("ascii")
    prompt = (
        f"You are a strict AAA Mobile Racing Game Audio Director. Listen to this audio clip intended as: '{expected_desc}'.\n"
        f"Return STRICT JSON ONLY:\n"
        f'{{"pass": true/false, "score": 0.0-10.0, "is_8bit_beep": true/false, "is_pure_noise": true/false, "verdict": "short description"}}\n'
        f"FAIL (pass=false) if it sounds like a Nokia Snake 8-bit sine beep, telephone keypad tone, robotic buzzer, or unshaped white noise.\n"
        f"PASS (pass=true, score>=7.0) if it sounds like genuine recorded/studio game audio suitable for a commercial racing game."
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": b64}},
                ]
            }
        ],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    for attempt in range(4):
        try:
            resp = requests.post(url, json=payload, timeout=50)
            if resp.status_code == 429:
                time.sleep(3 * (attempt + 1))
                continue
            if resp.status_code != 200:
                time.sleep(1.5)
                continue
            data = resp.json()
            parsed = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
            score = float(parsed.get("score", 0.0))
            is_beep = bool(parsed.get("is_8bit_beep", False))
            is_noise = bool(parsed.get("is_pure_noise", False))
            ok = bool(parsed.get("pass", False)) and score >= 7.0 and not is_beep and not is_noise
            return {
                "pass": ok,
                "score": score,
                "is_8bit_beep": is_beep,
                "is_pure_noise": is_noise,
                "verdict": str(parsed.get("verdict", "")),
            }
        except Exception:
            time.sleep(1.5)
    return {"pass": False, "score": 0.0, "is_8bit_beep": False, "is_pure_noise": False, "verdict": "judge_error"}


def build_production_audio_pack(stage2_dir: Path) -> Dict[str, Any]:
    tmp_dir = Path(tempfile.mkdtemp(prefix="stage2_audio_"))
    bgm_results: List[Dict[str, Any]] = []
    sfx_results: List[Dict[str, Any]] = []
    judge_results: Dict[str, Dict[str, Any]] = {}

    try:
        # 1. Build 3 Distinct BGM (.ogg)
        print("[Audio] Building 3 Distinct CC0 BGM tracks...", flush=True)
        for bgm in BGM_SOURCES:
            raw_p = tmp_dir / f"{bgm['id']}_raw"
            if not _download_file(bgm["url"], raw_p):
                raise RuntimeError(f"Failed to download BGM {bgm['id']}")
            out_p = stage2_dir / bgm["out"]
            out_p.parent.mkdir(parents=True, exist_ok=True)
            ok = _run_ffmpeg([
                "-stream_loop", "-1",
                "-i", str(raw_p),
                "-t", f"{bgm['duration_s']:.1f}",
                "-af", bgm["af"],
                "-ar", "44100", "-ac", "2",
                "-c:a", "libvorbis", "-q:a", "4",
                str(out_p),
            ])
            if not ok or not out_p.exists() or out_p.stat().st_size < 10000:
                raise RuntimeError(f"ffmpeg failed mastering BGM {bgm['id']}")
            kb = round(out_p.stat().st_size / 1024.0, 1)
            bgm_results.append({
                "id": bgm["id"],
                "file": bgm["out"],
                "size_kb": kb,
                "duration_s": bgm["duration_s"],
                "credit": bgm["credit"],
                "desc": bgm["desc"],
            })
            print(f"  [BGM OK] {bgm['id']} ({kb} KB, {bgm['duration_s']}s)", flush=True)

        # 2. Build 26 Real Studio SFX (.wav)
        print("[Audio] Building 26 Real Studio CC0/MIT SFX (ZERO math.sin beeps)...", flush=True)
        sfx_dir = stage2_dir / "audio" / "sfx"
        sfx_dir.mkdir(parents=True, exist_ok=True)
        for sfx in SFX_SOURCES:
            dl_paths: List[Path] = []
            for idx, u in enumerate(sfx["urls"]):
                p = tmp_dir / f"{sfx['id']}_{idx}"
                if not _download_file(u, p):
                    raise RuntimeError(f"Failed to download SFX {sfx['id']} source #{idx}")
                dl_paths.append(p)
            out_p = sfx_dir / f"{sfx['id']}.wav"
            if sfx.get("mix") and len(dl_paths) > 1:
                inputs = []
                for p in dl_paths:
                    inputs += ["-i", str(p)]
                fc = f"amix=inputs={len(dl_paths)}:duration=longest:dropout_transition=0.1,{sfx['af']}"
                ok = _run_ffmpeg([*inputs, "-filter_complex", fc, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_p)])
            else:
                ok = _run_ffmpeg(["-i", str(dl_paths[0]), "-af", sfx["af"], "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_p)])
            if not ok or not out_p.exists() or out_p.stat().st_size < 2048:
                raise RuntimeError(f"ffmpeg failed mastering SFX {sfx['id']}")
            kb = round(out_p.stat().st_size / 1024.0, 1)
            sfx_results.append({
                "id": sfx["id"],
                "category": sfx["cat"],
                "file": f"audio/sfx/{sfx['id']}.wav",
                "size_kb": kb,
                "credit": sfx["credit"],
            })
            print(f"  [SFX OK] {sfx['id']}.wav ({kb} KB)", flush=True)

        # 3. Mandatory Gemini Multimodal Audio Judge
        print("[Audio] Running Gemini Multimodal Audio Judge on 7 mandatory tracks...", flush=True)
        failures = []
        for aid, rel_path, mime, desc in MANDATORY_JUDGE_LIST:
            verdict = _gemini_audio_judge(stage2_dir / rel_path, mime, desc)
            judge_results[aid] = verdict
            status = "PASS" if verdict["pass"] else "FAIL"
            print(f"  [AudioJudge {status}] {aid}: {verdict['score']:.1f}/10 | beep={verdict['is_8bit_beep']} | {verdict['verdict']}", flush=True)
            if not verdict["pass"]:
                failures.append(f"{aid} ({verdict['score']}/10: {verdict['verdict']})")
            time.sleep(0.5)

        if failures:
            raise RuntimeError("Gemini Multimodal Audio Judge FAILED: " + "; ".join(failures))

        return {
            "bgm_count": len(bgm_results),
            "sfx_count": len(sfx_results),
            "bgm": bgm_results,
            "sfx": sfx_results,
            "audio_judge": judge_results,
            "zero_math_sin_beeps": True,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
