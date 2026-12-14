"""SK Game Studio v6.0 — Audio-Judged 138 BPM Racing BGM & Realistic Racing SFX (`studio/stage2_audio.py`).

ZERO sci-fi ambient drones, ZERO robotic sine-wave chirps.
Every BGM candidate (`bgm_main.mp3`) and key racing SFX (`engine.wav`, `drift.wav`) is audited
by Gemini Multimodal Audio Judge before acceptance.
"""

from __future__ import annotations

import logging
import math
import random
import shutil
import struct
import subprocess
import wave
from pathlib import Path
from typing import Any

from studio.router import StudioRouterV6

logger = logging.getLogger("studio.stage2_audio")

BGM_AUDIO_MIN_SCORE = 8.0
SFX_AUDIO_MIN_SCORE = 7.5
PYWEEK34_CC0_AUDIO_BASE = "https://raw.githubusercontent.com/MrTanoshii/PyWeek-34/main"
BORDERRUN_CC0_SFX_BASE = "https://raw.githubusercontent.com/yashimosh/border-run/main"


def _probe_audio_duration_s(audio_path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0.0
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    try:
        return round(float((proc.stdout or "").strip()), 2)
    except ValueError:
        return 0.0


def _judge_bgm_with_gemini_audio(router: StudioRouterV6, mp3_path: Path, candidate_label: str) -> dict[str, Any]:
    """Listen to bgm_main.mp3 via Gemini Multimodal Audio and REJECT any slow ambient drone or horror pad."""
    prompt = (
        "You are an Audio Director evaluating a racing game soundtrack (`bgm_main.mp3`) for a fast-paced mobile arcade supercar racing game like Race Master 3D.\n"
        "LISTEN CAREFULLY to the entire audio clip.\n"
        "- IMMEDIATELY REJECT (score <= 4.0, verdict='REJECT', is_ambient_drone_or_horror=true) if it sounds like a slow sci-fi ambient drone, "
        "space pad, horror atmosphere, minimalist soundscape, slow intro with no beat, or lacks driving rhythm.\n"
        "- APPROVE (score >= 8.0, verdict='PASS', is_upbeat_fast_racing=true, is_ambient_drone_or_horror=false) ONLY if it has energetic fast-paced arcade racing energy "
        "(upbeat punchy drums/beats, driving synthwave/electronic bassline, energetic momentum suitable for high-speed street racing).\n"
        "Return STRICT JSON ONLY:\n"
        '{"score": 8.7, "is_upbeat_fast_racing": true, "is_ambient_drone_or_horror": false, "has_energetic_drums_and_bass": true, "estimated_bpm_feel": "fast", "verdict": "PASS", "notes": "1-sentence audio audit"}'
    )
    verdict_json, model_used = router.generate_audio_json(prompt, mp3_path, max_tokens=512)
    score = float(verdict_json.get("score", 0.0))
    is_upbeat = bool(verdict_json.get("is_upbeat_fast_racing", False))
    is_drone = bool(verdict_json.get("is_ambient_drone_or_horror", True))
    has_drums = bool(verdict_json.get("has_energetic_drums_and_bass", False))
    verdict = str(verdict_json.get("verdict", "REJECT")).upper()
    passed = is_upbeat and (not is_drone) and has_drums and score >= BGM_AUDIO_MIN_SCORE and verdict == "PASS"

    logger.info(
        "[Audio Judge BGM] %s -> score=%.2f/10 | upbeat=%s | drone=%s | drums=%s | verdict=%s | %s",
        candidate_label,
        score,
        is_upbeat,
        is_drone,
        has_drums,
        "PASS" if passed else "REJECT",
        str(verdict_json.get("notes", ""))[:140],
    )
    return {
        "score": round(score, 2),
        "is_upbeat_fast_racing": is_upbeat,
        "is_ambient_drone_or_horror": is_drone,
        "has_energetic_drums_and_bass": has_drums,
        "estimated_bpm_feel": str(verdict_json.get("estimated_bpm_feel", "unknown")),
        "verdict": "PASS" if passed else "REJECT",
        "model_used": model_used,
        "notes": str(verdict_json.get("notes", "")),
        "passed": passed,
    }


def _synthesize_138bpm_outrun_synthwave_wav(out_wav: Path, bpm: int = 138, duration_s: float = 42.0) -> Path:
    """Synthesize a punchy 138 BPM Fast Arcade Racing Outrun Synthwave track (drums+bass+arp+lead, ZERO slow drone)."""
    sr = 44100
    n_samples = int(sr * duration_s)
    beat_s = 60.0 / bpm
    step_s = beat_s / 4.0
    rng = random.Random(138)

    chords = [
        (82.41, [329.63, 392.00, 493.88, 659.25]),
        (65.41, [261.63, 329.63, 392.00, 523.25]),
        (98.00, [293.66, 392.00, 493.88, 587.33]),
        (73.42, [293.66, 369.99, 440.00, 587.33]),
    ]
    lead_pattern = [0, 2, 3, 2, 1, 2, 3, 0, 3, 2, 1, 2, 3, 2, 1, 0]

    frames = bytearray()
    bass_lp = 0.0
    hat_prev = 0.0
    snare_lp = 0.0

    for i in range(n_samples):
        t = i / sr
        step_f = t / step_s
        step_idx = int(step_f)
        step_pos = (step_f - step_idx) * step_s
        step_in_bar = step_idx % 16
        bar_idx = (step_idx // 16) % 4
        beat_pos = t % beat_s
        root_hz, arp_notes = chords[bar_idx]

        kick = 0.0
        if beat_pos < 0.16:
            k_env = math.exp(-beat_pos * 24.0)
            k_freq = 48.0 + 155.0 * math.exp(-beat_pos * 42.0)
            kick = math.tanh(1.8 * math.sin(2.0 * math.pi * k_freq * beat_pos)) * k_env * 0.62

        snare = 0.0
        if step_in_bar in (4, 12):
            s_env = math.exp(-step_pos * 18.0)
            noise = rng.uniform(-1.0, 1.0)
            snare_lp = 0.45 * snare_lp + 0.55 * noise
            body = math.sin(2.0 * math.pi * (185.0 * math.exp(-step_pos * 12.0)) * step_pos)
            snare = (0.65 * snare_lp + 0.45 * body) * s_env * 0.44

        hat_noise = rng.uniform(-1.0, 1.0)
        hp_noise = hat_noise - 0.88 * hat_prev
        hat_prev = hat_noise
        hat_decay = 28.0 if (step_in_bar % 4 == 2) else 58.0
        hat_gain = 0.17 if (step_in_bar % 2 == 1) else 0.11
        hihat = hp_noise * math.exp(-step_pos * hat_decay) * hat_gain

        sidechain = min(1.0, 0.22 + beat_pos * 6.5)
        b_hz = root_hz * (2.0 if (step_in_bar % 2 == 1) else 1.0)
        bass_raw = 0.5 * ((2.0 * ((t * b_hz) % 1.0) - 1.0) + (2.0 * ((t * b_hz * 1.006) % 1.0) - 1.0))
        alpha = 0.12 + 0.38 * math.exp(-step_pos * 22.0)
        bass_lp = bass_lp + alpha * (bass_raw - bass_lp)
        bass = math.tanh(bass_lp * 1.7) * sidechain * 0.34

        arp_hz = arp_notes[step_in_bar % len(arp_notes)]
        arp_env = math.exp(-step_pos * 14.0)
        arp = (0.55 * (1.0 if ((t * arp_hz) % 1.0) < 0.42 else -1.0) + 0.45 * (2.0 * ((t * arp_hz * 0.997) % 1.0) - 1.0)) * arp_env * 0.16

        lead_hz = arp_notes[lead_pattern[step_in_bar]] * 2.0
        lead_gate = 1.0 if (step_in_bar % 2 == 0 or step_in_bar in (3, 7, 11, 15)) else 0.35
        lead_env = math.exp(-step_pos * 7.5) * lead_gate
        l1 = 2.0 * ((t * lead_hz) % 1.0) - 1.0
        l2 = 2.0 * ((t * lead_hz * 1.008) % 1.0) - 1.0
        l3 = 2.0 * ((t * lead_hz * 0.992) % 1.0) - 1.0
        lead = ((l1 + l2 + l3) / 3.0) * lead_env * 0.16

        mix = kick + snare + hihat + bass + arp + lead
        fade = (t / 0.25) if t < 0.25 else (max(0.0, (duration_s - t) / 1.0) if t > duration_s - 1.0 else 1.0)
        sample = math.tanh(mix * 1.15) * 0.88 * fade
        frames.extend(struct.pack("<h", int(max(-1.0, min(1.0, sample)) * 32767)))

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return out_wav


def generate_and_verify_racing_bgm(router: StudioRouterV6, audio_dir: Path, dl_tmp: Path, bpm: int = 138) -> dict[str, Any]:
    """Generate/fetch a high-energy 138 BPM Fast Arcade Racing BGM and verify via Gemini Multimodal Audio Judge (ZERO drone)."""
    from studio.stage2_assets import _http_get_bytes

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg missing in PATH for BGM encoding.")

    mp3_path = audio_dir / "bgm_main.mp3"
    ogg_path = audio_dir / "bgm_main.ogg"

    def encode_loop_mp3_ogg(src_file: Path, target_s: int = 45, tempo_mult: float = 1.0, start_s: float = 0.0) -> None:
        af_parts = []
        if abs(tempo_mult - 1.0) > 0.01:
            af_parts.append(f"atempo={tempo_mult:.3f}")
        af_parts.append("loudnorm=I=-14:TP=-1.5:LRA=9")
        af_parts.append(f"afade=t=in:st=0:d=0.35,afade=t=out:st={target_s - 1.2:.1f}:d=1.2")
        af_chain = ",".join(af_parts)

        cmd_mp3 = [
            ffmpeg_bin, "-y", "-stream_loop", "-1", "-ss", str(start_s), "-i", str(src_file),
            "-t", str(target_s), "-af", af_chain, "-vn", "-c:a", "libmp3lame", "-b:a", "128k", str(mp3_path),
        ]
        p1 = subprocess.run(cmd_mp3, capture_output=True, text=True, timeout=60, check=False)
        if p1.returncode != 0 or not mp3_path.is_file() or mp3_path.stat().st_size < 100_000:
            raise RuntimeError(f"ffmpeg MP3 encode failed: {(p1.stderr or '')[:260]}")

        cmd_ogg = [ffmpeg_bin, "-y", "-i", str(mp3_path), "-vn", "-c:a", "libvorbis", "-q:a", "4", str(ogg_path)]
        p2 = subprocess.run(cmd_ogg, capture_output=True, text=True, timeout=60, check=False)
        if p2.returncode != 0 or not ogg_path.is_file() or ogg_path.stat().st_size < 100_000:
            raise RuntimeError(f"ffmpeg OGG encode failed: {(p2.stderr or '')[:260]}")

    candidates: list[dict[str, Any]] = [
        {
            "kind": "lyria",
            "label": "Gemini Lyria 138 BPM Fast Arcade Racing Synthwave",
            "engine": "gemini_lyria",
            "license": "Original AI-Generated Instrumental Music (Gemini Lyria)",
            "source_url": "https://ai.google.dev/",
        },
        {
            "kind": "cc0_url",
            "label": "Circuit Synthwave (Doctor_Dreamchip, Freesound #460357, CC0 1.0)",
            "url": f"{PYWEEK34_CC0_AUDIO_BASE}/src/audio/sounds/460357__doctor-dreamchip__circuit-synthwave_trimmed.wav",
            "engine": "freesound_cc0_music",
            "license": "CC0 1.0 Universal (Doctor_Dreamchip — Circuit Synthwave, Freesound #460357)",
            "source_url": "https://freesound.org/people/Doctor_Dreamchip/sounds/460357/",
            "tempo_mult": 1.08,
            "start_s": 0.0,
        },
        {
            "kind": "cc0_url",
            "label": "Cosmic Dark Synthwave (Projecteur, Freesound #615546, CC0 1.0)",
            "url": f"{PYWEEK34_CC0_AUDIO_BASE}/src/audio/sounds/615546__projecteur__cosmic-dark-synthwave.mp3",
            "engine": "freesound_cc0_music",
            "license": "CC0 1.0 Universal (Projecteur — Cosmic Dark Synthwave, Freesound #615546)",
            "source_url": "https://freesound.org/people/Projecteur/sounds/615546/",
            "tempo_mult": 1.12,
            "start_s": 16.0,
        },
        {
            "kind": "outrun_synth_138bpm",
            "label": "SK Studio 138 BPM Outrun Arcade Racing Synthwave (Multi-Track Drums+Bass+Arp+Lead)",
            "engine": "sk_studio_outrun_138bpm_synthwave",
            "license": "Original Studio Electronic Composition (CC0)",
            "source_url": "https://github.com/pocketagent98-ai/Game",
        },
    ]

    rejection_log: list[str] = []
    for cand in candidates:
        try:
            if cand["kind"] == "lyria":
                prompt = (
                    f"Fast, high-energy {bpm} BPM arcade street racing synthwave instrumental soundtrack. "
                    "Immediate punchy 4-on-the-floor electronic drums, driving rolling synth bassline, bright neon lead melody, "
                    "turbo adrenaline rhythm. NO slow intro, NO ambient drone, NO horror/space pads, NO vocals."
                )
                lyria_raw = dl_tmp / "lyria_raw.mp3"
                info = router.generate_lyria_music(prompt, lyria_raw)
                encode_loop_mp3_ogg(lyria_raw, target_s=45)
                cand["engine"] = info["engine"]
            elif cand["kind"] == "cc0_url":
                raw_bytes = _http_get_bytes(cand["url"], timeout_s=90.0)
                if len(raw_bytes) < 200_000:
                    raise RuntimeError(f"CC0 track too small ({len(raw_bytes)} bytes)")
                raw_file = dl_tmp / Path(cand["url"]).name
                raw_file.write_bytes(raw_bytes)
                encode_loop_mp3_ogg(raw_file, target_s=45, tempo_mult=cand.get("tempo_mult", 1.0), start_s=cand.get("start_s", 0.0))
            elif cand["kind"] == "outrun_synth_138bpm":
                raw_wav = dl_tmp / "outrun_138bpm_raw.wav"
                _synthesize_138bpm_outrun_synthwave_wav(raw_wav, bpm=bpm, duration_s=45.0)
                encode_loop_mp3_ogg(raw_wav, target_s=45)

            audit = _judge_bgm_with_gemini_audio(router, mp3_path, cand["label"])
            if audit["passed"]:
                duration_s = _probe_audio_duration_s(mp3_path)
                logger.info(
                    "[BGM PASS] Accepted '%s' | mp3=%.1f KB | ogg=%.1f KB | duration=%.2fs | audio_judge=%.2f/10",
                    cand["label"],
                    mp3_path.stat().st_size / 1024.0,
                    ogg_path.stat().st_size / 1024.0,
                    duration_s,
                    audit["score"],
                )
                return {
                    "id": "bgm_main",
                    "engine": cand["engine"],
                    "model": cand["label"],
                    "source_url": cand["source_url"],
                    "license": cand["license"],
                    "mp3_file": f"audio/{mp3_path.name}",
                    "mp3_bytes": mp3_path.stat().st_size,
                    "ogg_file": f"audio/{ogg_path.name}",
                    "ogg_bytes": ogg_path.stat().st_size,
                    "duration_s": duration_s,
                    "bpm": bpm,
                    "audio_judge": audit,
                }
            rejection_log.append(f"{cand['label']} -> REJECT ({audit['score']}/10: {audit['notes'][:90]})")
        except Exception as exc:
            rejection_log.append(f"{cand['label']} -> ERROR ({str(exc)[:110]})")
            logger.warning("[BGM] Candidate '%s' skipped: %s", cand["label"], str(exc)[:180])

    raise RuntimeError(f"All BGM candidates failed Gemini Multimodal Audio Judge (ZERO drone fallback): {rejection_log}")


def _write_wav_samples(out_wav: Path, samples: list[float], sr: int = 22050) -> int:
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    for s in samples:
        frames.extend(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767)))
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return out_wav.stat().st_size


def _judge_sfx_with_gemini_audio(router: StudioRouterV6, wav_path: Path, sfx_role: str) -> dict[str, Any]:
    """Listen to drift.wav or engine.wav via Gemini Multimodal Audio Judge and reject robotic beeps/chirps."""
    if sfx_role == "drift":
        desc = "a continuous realistic car tire screech / asphalt drift skid sound (rubbery friction + screech on road)"
        key_flag = "sounds_like_tire_screech"
    else:
        desc = "a deep, realistic multi-cylinder sports car engine rumble / exhaust purr loop"
        key_flag = "sounds_like_car_engine"

    prompt = (
        f"You are an Audio Director inspecting `{wav_path.name}` for a 3D arcade supercar racing game.\n"
        f"Expected sound: {desc}.\n"
        "LISTEN CAREFULLY:\n"
        "- REJECT (score <= 4.0, verdict='REJECT', sounds_like_robotic_beep=true) if it sounds like a short robotic chirp, "
        "laser zap, pure sine-wave beep, video-game alarm, or empty silence.\n"
        "- APPROVE (score >= 7.5, verdict='PASS', sounds_like_robotic_beep=false) if it genuinely sounds realistic and usable in-game for that racing sound effect.\n"
        "Return STRICT JSON ONLY:\n"
        f'{{"score": 8.4, "{key_flag}": true, "sounds_like_robotic_beep": false, "verdict": "PASS", "notes": "1-sentence audio audit"}}'
    )
    verdict_json, model_used = router.generate_audio_json(prompt, wav_path, max_tokens=512)
    score = float(verdict_json.get("score", 0.0))
    matches_role = bool(verdict_json.get(key_flag, False))
    is_robotic = bool(verdict_json.get("sounds_like_robotic_beep", True))
    verdict = str(verdict_json.get("verdict", "REJECT")).upper()
    passed = matches_role and (not is_robotic) and score >= SFX_AUDIO_MIN_SCORE and verdict == "PASS"

    logger.info(
        "[Audio Judge SFX] %s -> score=%.2f/10 | match=%s | robotic=%s | verdict=%s | %s",
        wav_path.name,
        score,
        matches_role,
        is_robotic,
        "PASS" if passed else "REJECT",
        str(verdict_json.get("notes", ""))[:140],
    )
    return {
        "score": round(score, 2),
        key_flag: matches_role,
        "sounds_like_robotic_beep": is_robotic,
        "verdict": "PASS" if passed else "REJECT",
        "model_used": model_used,
        "notes": str(verdict_json.get("notes", "")),
        "passed": passed,
    }


def _build_realistic_engine_wav(engine_wav: Path, dl_tmp: Path, attempt: int = 0) -> tuple[str, str]:
    from studio.stage2_assets import _http_get_bytes

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg missing in PATH for engine.wav processing.")

    loop_files = ["loop_2_0.wav", "loop_3_0.wav", "loop_1_0.wav"]
    chosen = loop_files[attempt % len(loop_files)]
    try:
        raw_bytes = _http_get_bytes(f"{BORDERRUN_CC0_SFX_BASE}/public/sfx/engine/{chosen}", timeout_s=30.0)
        if len(raw_bytes) > 20_000 and raw_bytes[:4] == b"RIFF":
            raw_path = dl_tmp / f"cc0_engine_{chosen}"
            raw_path.write_bytes(raw_bytes)
            proc = subprocess.run(
                [
                    ffmpeg_bin, "-y", "-stream_loop", "4", "-i", str(raw_path),
                    "-t", "2.4",
                    "-af", "lowpass=f=2400,equalizer=f=95:t=q:w=1.2:g=5,afade=t=in:st=0:d=0.08,afade=t=out:st=2.3:d=0.1,alimiter=limit=0.9",
                    "-ar", "22050", "-ac", "1", str(engine_wav),
                ],
                capture_output=True, text=True, timeout=30, check=False,
            )
            if proc.returncode == 0 and engine_wav.is_file() and engine_wav.stat().st_size > 40_000:
                return (f"OpenGameArt CC0 Racing Engine Loop ({chosen})", "CC0 1.0 Universal (OpenGameArt Racing Car Engine Loops)")
    except Exception as exc:
        logger.warning("[SFX Engine] CC0 download failed (%s), using V8 synthesis: %s", chosen, exc)

    sr = 22050
    dur = 2.4
    n = int(sr * dur)
    rng = random.Random(77 + attempt)
    samples = []
    ph = 0.0
    lp = 0.0
    for i in range(n):
        t = i / sr
        f0 = 46.0 + 14.0 * math.sin(2.0 * math.pi * t / dur)
        ph += f0 / sr
        raw = 0.55 * (2.0 * (ph % 1.0) - 1.0) + 0.35 * math.sin(2.0 * math.pi * ph * 0.5) + rng.uniform(-0.18, 0.18)
        lp = 0.78 * lp + 0.22 * raw
        samples.append(math.tanh(lp * 2.2) * 0.82)
    _write_wav_samples(engine_wav, samples, sr=sr)
    return ("SK Studio V8 Multi-Cylinder Exhaust Synth", "Original Studio SFX (CC0)")


def _build_realistic_drift_wav(drift_wav: Path, dl_tmp: Path, attempt: int = 0) -> tuple[str, str]:
    """Engineer a continuous 2.2s realistic asphalt tire screech using filtered noise formants (ZERO robotic sine chirps)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg missing in PATH for drift.wav synthesis.")

    f1, f2 = (2050, 3250) if attempt == 0 else ((1650, 2750) if attempt == 1 else (1880, 2980))
    filter_complex = (
        f"[0:a]bandpass=f={f1}:t=q:w=7.5,volume=2.6[s1];"
        f"[1:a]bandpass=f={f2}:t=q:w=8.5,volume=2.1[s2];"
        f"[2:a]bandpass=f=920:t=q:w=1.4,volume=1.1[grit];"
        f"[s1][s2][grit]amix=inputs=3:normalize=0,"
        f"tremolo=f=7.5:d=0.22,"
        f"highpass=f=420,lowpass=f=5200,"
        f"compand=attacks=0.02:decays=0.15:points=-80/-80|-20/-12|0/-3,"
        f"afade=t=in:st=0:d=0.18,afade=t=out:st=1.92:d=0.28,"
        f"alimiter=limit=0.92[out]"
    )
    cmd = [
        ffmpeg_bin, "-y",
        "-f", "lavfi", "-i", f"anoisesrc=d=2.2:c=pink:r=22050:s={101 + attempt}",
        "-f", "lavfi", "-i", f"anoisesrc=d=2.2:c=white:r=22050:s={202 + attempt}",
        "-f", "lavfi", "-i", f"anoisesrc=d=2.2:c=brown:r=22050:s={303 + attempt}",
        "-filter_complex", filter_complex,
        "-map", "[out]", "-ar", "22050", "-ac", "1", str(drift_wav),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    if proc.returncode != 0 or not drift_wav.is_file() or drift_wav.stat().st_size < 40_000:
        raise RuntimeError(f"ffmpeg drift.wav synthesis failed: {(proc.stderr or '')[:260]}")
    return (f"SK Studio Filtered-Noise Asphalt Tire Screech (formants {f1}/{f2} Hz)", "Original Studio Filtered-Noise SFX (CC0)")


def _build_realistic_nitro_and_collision(audio_dir: Path) -> list[dict[str, Any]]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg missing in PATH for nitro/collision SFX.")
    out_items: list[dict[str, Any]] = []

    nitro_wav = audio_dir / "nitro.wav"
    nitro_fc = (
        "[0:a]bandpass=f=950:t=q:w=1.1,highpass=f=240,volume=1.8[jet];"
        "[1:a]lowpass=f=180,volume=2.2[sub];"
        "[jet][sub]amix=inputs=2:normalize=0,afade=t=in:st=0:d=0.14,afade=t=out:st=0.85:d=0.55,alimiter=limit=0.92[out]"
    )
    subprocess.run(
        [ffmpeg_bin, "-y", "-f", "lavfi", "-i", "anoisesrc=d=1.4:c=pink:r=22050:s=404", "-f", "lavfi", "-i", "anoisesrc=d=1.4:c=brown:r=22050:s=505", "-filter_complex", nitro_fc, "-map", "[out]", "-ar", "22050", "-ac", "1", str(nitro_wav)],
        capture_output=True, text=True, timeout=30, check=True,
    )
    out_items.append({"id": "nitro", "file": "audio/nitro.wav", "bytes": nitro_wav.stat().st_size, "duration_s": _probe_audio_duration_s(nitro_wav), "source": "SK Studio Jet Afterburner Filtered-Noise SFX", "license": "Original Studio SFX (CC0)"})

    coll_wav = audio_dir / "collision.wav"
    coll_fc = (
        "[0:a]lowpass=f=220,volume=3.2,afade=t=out:st=0.05:d=0.35[thud];"
        "[1:a]bandpass=f=1800:t=q:w=0.9,volume=2.0,afade=t=out:st=0.04:d=0.45[crunch];"
        "[thud][crunch]amix=inputs=2:normalize=0,alimiter=limit=0.95[out]"
    )
    subprocess.run(
        [ffmpeg_bin, "-y", "-f", "lavfi", "-i", "anoisesrc=d=0.65:c=brown:r=22050:s=606", "-f", "lavfi", "-i", "anoisesrc=d=0.65:c=white:r=22050:s=707", "-filter_complex", coll_fc, "-map", "[out]", "-ar", "22050", "-ac", "1", str(coll_wav)],
        capture_output=True, text=True, timeout=30, check=True,
    )
    out_items.append({"id": "collision", "file": "audio/collision.wav", "bytes": coll_wav.stat().st_size, "duration_s": _probe_audio_duration_s(coll_wav), "source": "SK Studio Heavy Crash Filtered-Noise SFX", "license": "Original Studio SFX (CC0)"})
    return out_items


def build_and_verify_racing_sfx_pack(router: StudioRouterV6, audio_dir: Path, dl_tmp: Path) -> list[dict[str, Any]]:
    sfx_list: list[dict[str, Any]] = []

    engine_wav = audio_dir / "engine.wav"
    engine_audit: dict[str, Any] = {}
    engine_src, engine_lic = "", ""
    for attempt in range(3):
        engine_src, engine_lic = _build_realistic_engine_wav(engine_wav, dl_tmp, attempt=attempt)
        engine_audit = _judge_sfx_with_gemini_audio(router, engine_wav, "engine")
        if engine_audit["passed"]:
            break
    if not engine_audit.get("passed"):
        raise RuntimeError(f"engine.wav failed Gemini Multimodal Audio Judge after 3 attempts: {engine_audit}")
    sfx_list.append({"id": "engine", "file": "audio/engine.wav", "bytes": engine_wav.stat().st_size, "duration_s": _probe_audio_duration_s(engine_wav), "source": engine_src, "license": engine_lic, "audio_judge": engine_audit})

    drift_wav = audio_dir / "drift.wav"
    drift_audit: dict[str, Any] = {}
    drift_src, drift_lic = "", ""
    for attempt in range(3):
        drift_src, drift_lic = _build_realistic_drift_wav(drift_wav, dl_tmp, attempt=attempt)
        drift_audit = _judge_sfx_with_gemini_audio(router, drift_wav, "drift")
        if drift_audit["passed"]:
            break
    if not drift_audit.get("passed"):
        raise RuntimeError(f"drift.wav failed Gemini Multimodal Audio Judge after 3 attempts: {drift_audit}")
    sfx_list.append({"id": "drift", "file": "audio/drift.wav", "bytes": drift_wav.stat().st_size, "duration_s": _probe_audio_duration_s(drift_wav), "source": drift_src, "license": drift_lic, "audio_judge": drift_audit})

    sfx_list.extend(_build_realistic_nitro_and_collision(audio_dir))

    sr = 22050
    def add_arcade_sfx(name: str, samples: list[float]) -> None:
        wp = audio_dir / f"{name}.wav"
        nbytes = _write_wav_samples(wp, samples, sr=sr)
        sfx_list.append({"id": name, "file": f"audio/{name}.wav", "bytes": nbytes, "duration_s": round(len(samples) / sr, 2), "source": "SK Studio Arcade DSP", "license": "Original Studio SFX (CC0)"})

    n = int(sr * 0.28)
    add_arcade_sfx("coin", [(0.6 * math.sin(2 * math.pi * (987.77 if (i / n) < 0.32 else 1318.51) * (i / sr))) * math.exp(-max(0.0, (i / n) - (0.0 if (i / n) < 0.32 else 0.32)) * 8.0) * 0.65 for i in range(n)])
    n = int(sr * 0.08)
    add_arcade_sfx("ui_click", [0.7 * math.sin(2 * math.pi * (820.0 + 380.0 * (i / n)) * (i / sr)) * math.exp(-(i / n) * 28.0) * 0.6 for i in range(n)])
    n = int(sr * 0.95)
    notes = [523.25, 659.25, 783.99, 1046.50]
    add_arcade_sfx("victory", [(0.55 * math.sin(2 * math.pi * notes[min(3, int((i / n) * 4.0))] * (i / sr)) + 0.25 * math.sin(3 * math.pi * notes[min(3, int((i / n) * 4.0))] * (i / sr))) * math.exp(-(((i / n) * 4.0) - min(3, int((i / n) * 4.0))) * 3.5) * 0.68 for i in range(n)])
    n = int(sr * 0.75)
    lose, ph = [], 0.0
    for i in range(n):
        t = i / n
        ph += 2 * math.pi * (340.0 * (1.0 - 0.68 * t)) / sr
        lose.append((0.55 * math.sin(ph) + 0.2 * math.sin(ph * 2.0)) * (1.0 - t * 0.85) * 0.62)
    add_arcade_sfx("lose", lose)

    return sfx_list
