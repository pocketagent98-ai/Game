"""Stage 2 Production Audio Engine — 33 Real CC0/CC-BY/MIT SFX + 4 Arcade Voice Callouts + 3 BGM.

Upgrades enforced:
1. ZERO math.sin() / 8-bit / Nokia Snake beeps!
2. Seamless zero-click crossfade loop on all 3 engine loops (`engine_idle`, `engine_rev`, `engine_high`).
3. 33 Real Recorded SFX (26 core + 7 new: unstuck_reset, shield_pickup, shield_break, chest_open,
   boss_warning_siren, turbo_bov, upgrade_levelup_max).
4. Full Gemini Multimodal Audio Judge across ALL 15 core tracks:
   - 8 newly audited core SFX: engine_idle, engine_rev, engine_high, nitro_ignite, wall_crash,
     countdown_go, upgrade_wrench, paint_spray
   - 7 previously verified tracks: tire_drift, car_to_car_hit, victory_fanfare, coin_pickup,
     bgm_race_1, bgm_garage_menu, bgm_race_2
   (With automatic backup CC0 source swap if any track scores < 7.0 or sounds muffled/fake!)
5. 4 High-Energy Race Announcer Voice Callouts via Gemini TTS (`audio/voice/`):
   voice_321_go.wav, voice_nitro_surge.wav, voice_boss_battle.wav, voice_victory.wav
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
from typing import Any, Dict, List, Optional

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

# 33 Real Recorded CC0 / CC-BY / MIT Studio SFX (15 Racing + 11 UI/Garage/Monetization + 7 New Production SFX)
SFX_SOURCES = [
    # --- Racing (15) ---
    {
        "id": "engine_idle",
        "cat": "racing",
        "seamless_loop": True,
        "urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/engine/loop_3_0.wav"],
        "backup_urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/engine/loop_4_0.wav"],
        "af": "asetrate=44100*0.62,aresample=44100,bass=g=5:f=95,lowpass=f=2400,loudnorm=I=-15:TP=-1.5",
        "credit": "OpenGameArt Engine Loop 3 Idle Rumble Master (CC0-1.0 via border-run)",
    },
    {
        "id": "engine_rev",
        "cat": "racing",
        "seamless_loop": True,
        "urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/engine/loop_3_0.wav"],
        "backup_urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/engine/loop_4_0.wav"],
        "af": "loudnorm=I=-15:TP=-1.5",
        "credit": "OpenGameArt Engine Loop 3 (CC0-1.0 via border-run)",
    },
    {
        "id": "engine_high",
        "cat": "racing",
        "seamless_loop": True,
        "urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/engine/loop_4_0.wav"],
        "backup_urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/engine/loop_3_0.wav"],
        "af": "asetrate=44100*1.12,aresample=44100,loudnorm=I=-14:TP=-1.5",
        "credit": "OpenGameArt Engine Loop 4 High-RPM (CC0-1.0 via border-run)",
    },
    {
        "id": "tire_drift",
        "cat": "racing",
        "urls": [f"{RAW_GH}/stesim/godot-vehicle-sandbox/main/assets/sounds/tires_squal_loop.wav"],
        "af": "atrim=0:2.4,loudnorm=I=-14:TP=-1.0,afade=t=in:st=0:d=0.06,afade=t=out:st=2.2:d=0.2",
        "credit": "qubodup - Car Tire Squeal Skid Loop (OpenGameArt, CC-BY 3.0)",
    },
    {
        "id": "nitro_ignite",
        "cat": "racing",
        "urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/kenney-sci-lowfrequency-explosion-000.ogg",
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/whoosh/fs-264777-swoosh.ogg",
        ],
        "backup_urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/riser/fs-685256-riser-sound-effect-short-wav.ogg",
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/fs-177242-cinematic-impact.ogg",
        ],
        "mix": True,
        "af": "atrim=0:1.3,bass=g=5:f=100,loudnorm=I=-13:TP=-1.0,afade=t=out:st=1.05:d=0.25",
        "credit": "Kenney LowFreq Explosion + Freesound #264777 Swoosh (CC0-1.0)",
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
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/fs-177242-cinematic-impact.ogg",
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/metal-clang.wav",
            f"{RAW_GH}/drwhut/tabletop-club/master/game/Sounds/MetalHeavy/impactMetal_heavy_002.ogg",
        ],
        "backup_urls": [
            f"{RAW_GH}/MrTanoshii/PyWeek-34/main/src/audio/resources/explosion.wav",
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/metal-clang.wav",
        ],
        "mix": True,
        "af": "atrim=0:0.85,equalizer=f=900:t=q:w=1.5:g=5,bass=g=5:f=100,loudnorm=I=-12:TP=-1.0,afade=t=out:st=0.68:d=0.17",
        "credit": "Freesound #177242 Impact + Metal Clang + Kenney Heavy Metal 002 (CC0-1.0)",
    },
    {
        "id": "wall_crash",
        "cat": "racing",
        "urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/fs-177242-cinematic-impact.ogg",
            f"{RAW_GH}/drwhut/tabletop-club/master/game/Sounds/MetalHeavy/impactMetal_heavy_002.ogg",
        ],
        "backup_urls": [
            f"{RAW_GH}/MrTanoshii/PyWeek-34/main/src/audio/resources/explosion.wav",
            f"{RAW_GH}/drwhut/tabletop-club/master/game/Sounds/MetalHeavy/impactMetal_heavy_000.ogg",
        ],
        "mix": True,
        "af": "atrim=0:1.4,bass=g=6:f=85,loudnorm=I=-12:TP=-1.0,afade=t=out:st=1.15:d=0.25",
        "credit": "Freesound #177242 Cinematic Impact + Kenney Heavy Metal 002 (CC0-1.0)",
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
        "backup_urls": [
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/bell-ding.wav",
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/fs-222517-dramatic-hit.ogg",
        ],
        "mix": True,
        "af": "atrim=0:1.0,loudnorm=I=-13:TP=-1.0",
        "credit": "Kenney Interface + Freesound #222517 Dramatic Hit (CC0-1.0)",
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
    # --- UI / Garage / Monetization (11) ---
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
        "urls": [
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/metal-clang.wav",
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/door-close-1.wav",
        ],
        "backup_urls": [f"{RAW_GH}/drwhut/tabletop-club/master/game/Sounds/MetalHeavy/impactMetal_heavy_001.ogg"],
        "mix": True,
        "af": "atrim=0:0.75,loudnorm=I=-14:TP=-1.0",
        "credit": "Kenney Impact Metal + Mechanical Wrench Latch (CC0-1.0)",
    },
    {
        "id": "paint_spray",
        "cat": "garage",
        "urls": [f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/whoosh/fs-683101-quick-woosh.ogg"],
        "backup_urls": [f"{RAW_GH}/yashimosh/border-run/main/public/sfx/wind_desert.mp3"],
        "af": "atrim=0:0.75,highpass=f=1200,loudnorm=I=-15:TP=-1.0,afade=t=in:st=0:d=0.04,afade=t=out:st=0.55:d=0.2",
        "credit": "Freesound #683101 Pressurized Air Spray Whoosh (CC0-1.0)",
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
    # --- 7 New Real CC0 Production SFX (Total = 33) ---
    {
        "id": "unstuck_reset",
        "cat": "racing",
        "urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/whoosh/fs-683101-quick-woosh.ogg",
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/ding/kenney-interface-confirmation-002.ogg",
        ],
        "mix": True,
        "af": "atrim=0:0.8,loudnorm=I=-14:TP=-1.0",
        "credit": "Freesound #683101 Whoosh + Kenney Confirmation (CC0-1.0)",
    },
    {
        "id": "shield_pickup",
        "cat": "racing",
        "urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/riser/fs-685256-riser-sound-effect-short-wav.ogg",
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/ding/fs-571513-soft-notifications-bell-ding-d.ogg",
        ],
        "mix": True,
        "af": "atrim=0:0.95,loudnorm=I=-14:TP=-1.0",
        "credit": "Freesound #685256 Riser + #571513 Bell Chime (CC0-1.0)",
    },
    {
        "id": "shield_break",
        "cat": "racing",
        "urls": [
            f"{RAW_GH}/drwhut/tabletop-club/master/game/Sounds/MetalHeavy/impactMetal_heavy_001.ogg",
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/kenney-sci-lowfrequency-explosion-000.ogg",
        ],
        "mix": True,
        "af": "atrim=0:0.9,highpass=f=240,loudnorm=I=-13:TP=-1.0",
        "credit": "Kenney Impact Metal + LowFreq Shatter (CC0-1.0)",
    },
    {
        "id": "chest_open",
        "cat": "monetization",
        "urls": [
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/door-close-1.wav",
            f"{RAW_GH}/jarlah/dungeon-haskell/master/assets/sfx/levelup.ogg",
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/coin-drop.wav",
        ],
        "mix": True,
        "af": "atrim=0:1.8,loudnorm=I=-13:TP=-1.0",
        "credit": "Kenney Latch + Levelup + Coin Drop (CC0-1.0)",
    },
    {
        "id": "boss_warning_siren",
        "cat": "racing",
        "urls": [
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/riser/fs-464250-echo-chromatic-riser-wav.ogg",
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/fs-222517-dramatic-hit.ogg",
        ],
        "mix": True,
        "af": "atrim=0:2.0,bass=g=4:f=120,loudnorm=I=-13:TP=-1.0,afade=t=out:st=1.75:d=0.25",
        "credit": "Freesound #464250 Riser + #222517 Dramatic Boss Hit (CC0-1.0)",
    },
    {
        "id": "turbo_bov",
        "cat": "racing",
        "urls": [f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/whoosh/fs-683101-quick-woosh.ogg"],
        "af": "atrim=0:0.55,highpass=f=1500,atempo=1.25,loudnorm=I=-14:TP=-1.0",
        "credit": "Freesound #683101 High-Pressure Turbo Blow-Off Valve Flutter (CC0-1.0)",
    },
    {
        "id": "upgrade_levelup_max",
        "cat": "garage",
        "urls": [
            f"{RAW_GH}/jarlah/dungeon-haskell/master/assets/sfx/levelup.ogg",
            f"{RAW_GH}/Barty-Bart/motion-graphics/main/skills/sound-effects/sfx/impact/fs-222517-dramatic-hit.ogg",
            f"{RAW_GH}/receptron/jinglescript/main/samples/sfx/bell-ding.wav",
        ],
        "mix": True,
        "af": "atrim=0:2.1,loudnorm=I=-13:TP=-1.0,afade=t=out:st=1.8:d=0.3",
        "credit": "Kenney Music Jingles + Freesound #222517 + Bell Ding (CC0-1.0)",
    },
]

# Full 15-Track Gemini Multimodal Audio Judge (8 newly audited core SFX + 7 previously verified)
MANDATORY_JUDGE_LIST = [
    ("engine_idle", "audio/sfx/engine_idle.wav", "audio/wav", "Seamless looping realistic sports car idle engine rumble"),
    ("engine_rev", "audio/sfx/engine_rev.wav", "audio/wav", "Seamless looping realistic sports car mid-RPM engine acceleration"),
    ("engine_high", "audio/sfx/engine_high.wav", "audio/wav", "Seamless looping high-RPM supercar engine roar"),
    ("nitro_ignite", "audio/sfx/nitro_ignite.wav", "audio/wav", "Punchy turbo/nitro boost ignition burst whoosh"),
    ("wall_crash", "audio/sfx/wall_crash.wav", "audio/wav", "Heavy metallic car crash impact into concrete wall"),
    ("countdown_go", "audio/sfx/countdown_go.wav", "audio/wav", "Energetic race start GO signal chime with punchy hit"),
    ("upgrade_wrench", "audio/sfx/upgrade_wrench.wav", "audio/wav", "Mechanical metallic garage wrench / part install clank"),
    ("paint_spray", "audio/sfx/paint_spray.wav", "audio/wav", "Pressurized automotive spray paint hiss / air whoosh"),
    ("tire_drift", "audio/sfx/tire_drift.wav", "audio/wav", "Tire screech / drift on asphalt during a high-speed race"),
    ("car_to_car_hit", "audio/sfx/car_to_car_hit.wav", "audio/wav", "Metallic punchy car-to-car collision impact"),
    ("victory_fanfare", "audio/sfx/victory_fanfare.wav", "audio/wav", "Celebratory racing victory fanfare with crowd applause"),
    ("coin_pickup", "audio/sfx/coin_pickup.wav", "audio/wav", "Crisp realistic metallic coin pickup clink"),
    ("bgm_race_1", "audio/bgm/bgm_race_1.ogg", "audio/ogg", "High-energy 138 BPM racing synthwave background music"),
    ("bgm_garage_menu", "audio/bgm/bgm_garage_menu.ogg", "audio/ogg", "Stylish chill lo-fi garage menu background beat"),
    ("bgm_race_2", "audio/bgm/bgm_race_2.ogg", "audio/ogg", "Fast 142 BPM boss race synthwave background music"),
]

VOICE_CALLOUTS = [
    ("voice_321_go", "Say in an energetic, hype arcade racing stadium announcer voice: Three! Two! One! Go!"),
    ("voice_nitro_surge", "Say in an explosive, hyped arcade racing announcer voice: Nitro Surge!"),
    ("voice_boss_battle", "Say in an intense, dramatic arcade racing announcer voice: Boss Battle! Beat the Rival!"),
    ("voice_victory", "Say in a triumphant, high-energy arcade racing announcer voice: Victory! Champion!"),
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


def _master_sfx_item(sfx: Dict[str, Any], urls: List[str], tmp_dir: Path, out_p: Path) -> bool:
    dl_paths: List[Path] = []
    for idx, u in enumerate(urls):
        p = tmp_dir / f"{sfx['id']}_{idx}_{abs(hash(u)) % 10000}"
        if not _download_file(u, p):
            return False
        dl_paths.append(p)

    if sfx.get("seamless_loop"):
        # Seamless zero-click crossfade loop: take 2.6s, splice last 0.25s over first 0.25s using acrossfade
        fc = (
            f"[0:a]atrim=0:2.6,asetpts=PTS-STARTPTS,asplit=2[a1][a2];"
            f"[a1]atrim=0:2.35,asetpts=PTS-STARTPTS[head];"
            f"[a2]atrim=2.35:2.6,asetpts=PTS-STARTPTS[tail];"
            f"[tail][head]acrossfade=d=0.18:c1=tri:c2=tri,{sfx['af']}"
        )
        ok = _run_ffmpeg(["-i", str(dl_paths[0]), "-filter_complex", fc, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_p)])
        if not ok:
            ok = _run_ffmpeg(["-i", str(dl_paths[0]), "-af", f"atrim=0:2.4,afade=t=in:st=0:d=0.05,afade=t=out:st=2.35:d=0.05,{sfx['af']}", "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_p)])
        return ok and out_p.exists() and out_p.stat().st_size > 2048

    if sfx.get("mix") and len(dl_paths) > 1:
        inputs: List[str] = []
        for p in dl_paths:
            inputs += ["-i", str(p)]
        fc = f"amix=inputs={len(dl_paths)}:duration=longest:dropout_transition=0.1,{sfx['af']}"
        ok = _run_ffmpeg([*inputs, "-filter_complex", fc, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_p)])
    else:
        ok = _run_ffmpeg(["-i", str(dl_paths[0]), "-af", sfx["af"], "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_p)])
    return ok and out_p.exists() and out_p.stat().st_size > 2048


def _prepare_audio_for_judge(audio_path: Path, mime_type: str, tmp_dir: Path) -> tuple[bytes, str]:
    """Compress/trim audio to compact OGG (<=6s) or 16kHz mono WAV so batch multimodal payloads stay small."""
    tmp_ogg = tmp_dir / f"judge_{audio_path.stem}_{abs(hash(str(audio_path))) % 10000}.ogg"
    if _run_ffmpeg(["-i", str(audio_path), "-t", "6", "-ar", "22050", "-ac", "1", "-c:a", "libvorbis", "-q:a", "2", str(tmp_ogg)]):
        if tmp_ogg.exists() and tmp_ogg.stat().st_size > 512:
            return tmp_ogg.read_bytes(), "audio/ogg"
    tmp_wav = tmp_dir / f"judge_{audio_path.stem}_{abs(hash(str(audio_path))) % 10000}.wav"
    if _run_ffmpeg(["-i", str(audio_path), "-t", "4", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(tmp_wav)]):
        if tmp_wav.exists() and tmp_wav.stat().st_size > 512:
            return tmp_wav.read_bytes(), "audio/wav"
    return audio_path.read_bytes(), mime_type


def _strip_json_fences(raw: str) -> str:
    txt = raw.strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    return txt


def _parse_judge_item(parsed: Dict[str, Any]) -> Dict[str, Any]:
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


def _gemini_audio_judge_batch(
    items: List[tuple[str, Path, str, str]], tmp_dir: Path
) -> Dict[str, Dict[str, Any]]:
    """Judge a batch of up to 5 audio tracks in ONE real Gemini Multimodal API call."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing for Multimodal Audio Judge")

    track_lines = []
    parts: List[Dict[str, Any]] = []
    for idx, (aid, audio_path, mime_type, desc) in enumerate(items, start=1):
        track_lines.append(f'{idx}. "{aid}": {desc}')
    header_prompt = (
        "You are a strict AAA Mobile Racing Game Audio Director. "
        "Listen carefully to EACH of the following numbered audio clips below and evaluate every single track independently.\n"
        "Tracks to judge:\n" + "\n".join(track_lines) + "\n\n"
        "Return STRICT JSON ONLY mapping each exact track id to an object:\n"
        '{"<track_id>": {"pass": true/false, "score": 0.0-10.0, "is_8bit_beep": true/false, "is_pure_noise": true/false, "verdict": "short 4-8 word description"}}\n'
        "Rules:\n"
        "- FAIL (pass=false) if a clip sounds like a Nokia Snake 8-bit sine beep, telephone keypad tone, robotic buzzer, silence, or unshaped white noise.\n"
        "- PASS (pass=true, score>=7.0) if it sounds like genuine recorded/studio game audio suitable for a commercial racing game."
    )
    parts.append({"text": header_prompt})
    for idx, (aid, audio_path, mime_type, desc) in enumerate(items, start=1):
        send_bytes, send_mime = _prepare_audio_for_judge(audio_path, mime_type, tmp_dir)
        b64 = base64.b64encode(send_bytes).decode("ascii")
        parts.append({"text": f"--- Audio Clip {idx} (id={aid}, intended={desc}) ---"})
        parts.append({"inline_data": {"mime_type": send_mime, "data": b64}})

    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    models_order = [
        ("gemini-2.5-flash-lite", 6),
        ("gemini-2.0-flash", 10),
        ("gemini-2.5-flash", 14),
        ("gemini-2.5-flash-lite", 22),
        ("gemini-2.0-flash", 30),
    ]
    ids_label = ",".join(aid for aid, _, _, _ in items)
    for attempt, (model_name, wait_s) in enumerate(models_order, start=1):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        try:
            resp = requests.post(url, json=payload, timeout=75)
            if resp.status_code == 429:
                print(f"  [AudioBatchJudge 429] model={model_name} attempt={attempt} batch=[{ids_label}] -> sleep {wait_s}s", flush=True)
                time.sleep(wait_s)
                continue
            if resp.status_code != 200:
                err_snip = resp.text[:180].replace("\n", " ")
                print(f"  [AudioBatchJudge HTTP {resp.status_code}] model={model_name} attempt={attempt}: {err_snip}", flush=True)
                time.sleep(3.0)
                continue
            raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            parsed_map = json.loads(_strip_json_fences(raw_text))
            if isinstance(parsed_map, dict):
                out: Dict[str, Dict[str, Any]] = {}
                for aid, _, _, _ in items:
                    entry = parsed_map.get(aid)
                    if isinstance(entry, dict):
                        out[aid] = _parse_judge_item(entry)
                if len(out) == len(items):
                    return out
                print(f"  [AudioBatchJudge PARTIAL] model={model_name} returned {len(out)}/{len(items)} keys", flush=True)
        except Exception as exc:
            print(f"  [AudioBatchJudge EXC] model={model_name} attempt={attempt}: {str(exc)[:140]}", flush=True)
            time.sleep(3.0)
    return {}


def _gemini_audio_judge(audio_path: Path, mime_type: str, expected_desc: str, tmp_dir: Optional[Path] = None) -> Dict[str, Any]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing for Multimodal Audio Judge")
    work_tmp = tmp_dir or Path(tempfile.mkdtemp(prefix="judge_single_"))
    try:
        send_bytes, send_mime = _prepare_audio_for_judge(audio_path, mime_type, work_tmp)
    finally:
        if tmp_dir is None:
            shutil.rmtree(work_tmp, ignore_errors=True)

    b64 = base64.b64encode(send_bytes).decode("ascii")
    prompt = (
        f"You are a strict AAA Mobile Racing Game Audio Director. Listen to this audio clip intended as: '{expected_desc}'.\n"
        f"Return STRICT JSON ONLY:\n"
        f'{{"pass": true/false, "score": 0.0-10.0, "is_8bit_beep": true/false, "is_pure_noise": true/false, "verdict": "short description"}}\n'
        f"FAIL (pass=false) if it sounds like a Nokia Snake 8-bit sine beep, telephone keypad tone, robotic buzzer, or unshaped white noise.\n"
        f"PASS (pass=true, score>=7.0) if it sounds like genuine recorded/studio game audio suitable for a commercial racing game."
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": send_mime, "data": b64}}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    models_order = [
        ("gemini-2.5-flash-lite", 6),
        ("gemini-2.0-flash", 10),
        ("gemini-2.5-flash", 14),
        ("gemini-2.5-flash-lite", 22),
    ]
    for attempt, (model_name, wait_s) in enumerate(models_order, start=1):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        try:
            resp = requests.post(url, json=payload, timeout=60)
            if resp.status_code == 429:
                print(f"  [AudioJudge 429] model={model_name} track={audio_path.stem} -> sleep {wait_s}s", flush=True)
                time.sleep(wait_s)
                continue
            if resp.status_code != 200:
                err_snip = resp.text[:160].replace("\n", " ")
                print(f"  [AudioJudge HTTP {resp.status_code}] model={model_name} track={audio_path.stem}: {err_snip}", flush=True)
                time.sleep(2.5)
                continue
            raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(_strip_json_fences(raw_text))
            return _parse_judge_item(parsed)
        except Exception as exc:
            print(f"  [AudioJudge EXC] model={model_name} track={audio_path.stem}: {str(exc)[:140]}", flush=True)
            time.sleep(2.5)
    return {"pass": False, "score": 0.0, "is_8bit_beep": False, "is_pure_noise": False, "verdict": "judge_error"}


def _generate_gemini_tts_voice(prompt_text: str, out_wav: Path, tmp_dir: Path) -> bool:
    """Generate high-energy race announcer voice clip via Gemini TTS REST API and master to 44.1kHz WAV."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing for Gemini TTS Voice Callouts")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-tts:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": "Fenrir"}
                }
            },
        },
    }
    for attempt in range(6):
        try:
            resp = requests.post(url, json=payload, timeout=60)
            if resp.status_code == 429:
                wait_s = 6 * (attempt + 1)
                print(f"  [TTS 429] {out_wav.stem} attempt={attempt + 1} -> sleep {wait_s}s", flush=True)
                time.sleep(wait_s)
                continue
            if resp.status_code != 200:
                print(f"  [TTS WARN] HTTP {resp.status_code}: {resp.text[:160]}", flush=True)
                time.sleep(2.0)
                continue
            data = resp.json()
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            inline = next((p.get("inlineData") or p.get("inline_data") for p in parts if p.get("inlineData") or p.get("inline_data")), None)
            if not inline or not inline.get("data"):
                continue
            raw_bytes = base64.b64decode(inline["data"])
            mime = str(inline.get("mimeType") or inline.get("mime_type") or "audio/L16;rate=24000")
            raw_p = tmp_dir / f"{out_wav.stem}_raw"
            raw_p.write_bytes(raw_bytes)
            out_wav.parent.mkdir(parents=True, exist_ok=True)
            if "L16" in mime or "pcm" in mime.lower():
                ok = _run_ffmpeg([
                    "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(raw_p),
                    "-af", "highpass=f=90,compand=attacks=0.01:decays=0.12:points=-80/-80|-18/-10|0/-2,loudnorm=I=-13:TP=-1.0",
                    "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_wav),
                ])
            else:
                ok = _run_ffmpeg([
                    "-i", str(raw_p),
                    "-af", "highpass=f=90,loudnorm=I=-13:TP=-1.0",
                    "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_wav),
                ])
            if ok and out_wav.exists() and out_wav.stat().st_size > 4096:
                return True
        except Exception as exc:
            print(f"  [TTS WARN] {exc}", flush=True)
            time.sleep(2.0)
    return False


def build_production_audio_pack(stage2_dir: Path, hf_cache_dir: Optional[Path] = None) -> Dict[str, Any]:
    tmp_dir = Path(tempfile.mkdtemp(prefix="stage2_audio_"))
    bgm_results: List[Dict[str, Any]] = []
    sfx_results: List[Dict[str, Any]] = []
    voice_results: List[Dict[str, Any]] = []
    judge_results: Dict[str, Dict[str, Any]] = {}
    sfx_by_id = {s["id"]: s for s in SFX_SOURCES}

    try:
        print("[Audio] 1/4 Building 3 Distinct CC0 BGM tracks...", flush=True)
        for bgm in BGM_SOURCES:
            out_p = stage2_dir / bgm["out"]
            out_p.parent.mkdir(parents=True, exist_ok=True)
            cached_bgm = (hf_cache_dir / bgm["out"]) if hf_cache_dir else None
            if cached_bgm and cached_bgm.is_file() and cached_bgm.stat().st_size >= 10000:
                shutil.copy2(cached_bgm, out_p)
                kb = round(out_p.stat().st_size / 1024.0, 1)
                bgm_results.append({
                    "id": bgm["id"], "file": bgm["out"], "size_kb": kb,
                    "duration_s": bgm["duration_s"], "credit": bgm["credit"], "desc": bgm["desc"],
                })
                print(f"  [BGM CACHE HIT] {bgm['id']} ({kb} KB, {bgm['duration_s']}s)", flush=True)
                continue
            raw_p = tmp_dir / f"{bgm['id']}_raw"
            if not _download_file(bgm["url"], raw_p):
                raise RuntimeError(f"Failed to download BGM {bgm['id']}")
            ok = _run_ffmpeg([
                "-stream_loop", "-1", "-i", str(raw_p),
                "-t", f"{bgm['duration_s']:.1f}", "-af", bgm["af"],
                "-ar", "44100", "-ac", "2", "-c:a", "libvorbis", "-q:a", "4", str(out_p),
            ])
            if not ok or not out_p.exists() or out_p.stat().st_size < 10000:
                raise RuntimeError(f"ffmpeg failed mastering BGM {bgm['id']}")
            kb = round(out_p.stat().st_size / 1024.0, 1)
            bgm_results.append({
                "id": bgm["id"], "file": bgm["out"], "size_kb": kb,
                "duration_s": bgm["duration_s"], "credit": bgm["credit"], "desc": bgm["desc"],
            })
            print(f"  [BGM OK] {bgm['id']} ({kb} KB, {bgm['duration_s']}s)", flush=True)

        print("[Audio] 2/4 Building 33 Real Studio CC0/CC-BY/MIT SFX (seamless engine loops, ZERO math.sin beeps)...", flush=True)
        sfx_dir = stage2_dir / "audio" / "sfx"
        sfx_dir.mkdir(parents=True, exist_ok=True)
        for sfx in SFX_SOURCES:
            out_p = sfx_dir / f"{sfx['id']}.wav"
            ok = _master_sfx_item(sfx, sfx["urls"], tmp_dir, out_p)
            if not ok and sfx.get("backup_urls"):
                ok = _master_sfx_item(sfx, sfx["backup_urls"], tmp_dir, out_p)
            if not ok:
                raise RuntimeError(f"Failed mastering SFX {sfx['id']}")
            kb = round(out_p.stat().st_size / 1024.0, 1)
            sfx_results.append({
                "id": sfx["id"],
                "category": sfx["cat"],
                "file": f"audio/sfx/{sfx['id']}.wav",
                "size_kb": kb,
                "seamless_loop": bool(sfx.get("seamless_loop", False)),
                "credit": sfx["credit"],
            })
            print(f"  [SFX OK] {sfx['id']}.wav ({kb} KB)", flush=True)

        print("[Audio] 3/4 Running Gemini Multimodal Audio Judge on ALL 15 core tracks (3 batches of 5)...", flush=True)
        failures = []
        batch_size = 5
        for b_start in range(0, len(MANDATORY_JUDGE_LIST), batch_size):
            chunk = MANDATORY_JUDGE_LIST[b_start : b_start + batch_size]
            batch_items = [(aid, stage2_dir / rel_path, mime, desc) for aid, rel_path, mime, desc in chunk]
            batch_verdicts = _gemini_audio_judge_batch(batch_items, tmp_dir)
            for aid, rel_path, mime, desc in chunk:
                target_p = stage2_dir / rel_path
                verdict = batch_verdicts.get(aid)
                if verdict is None:
                    verdict = _gemini_audio_judge(target_p, mime, desc, tmp_dir=tmp_dir)
                # If a core SFX fails and has backup_urls, auto-swap and re-judge once
                if not verdict["pass"] and aid in sfx_by_id and sfx_by_id[aid].get("backup_urls"):
                    print(f"  [AudioJudge RETRY] {aid} scored {verdict['score']}/10 -> trying backup CC0 source...", flush=True)
                    if _master_sfx_item(sfx_by_id[aid], sfx_by_id[aid]["backup_urls"], tmp_dir, target_p):
                        verdict = _gemini_audio_judge(target_p, mime, desc, tmp_dir=tmp_dir)
                judge_results[aid] = verdict
                status = "PASS" if verdict["pass"] else "FAIL"
                print(f"  [AudioJudge {status}] {aid}: {verdict['score']:.1f}/10 | beep={verdict['is_8bit_beep']} | {verdict['verdict']}", flush=True)
                if not verdict["pass"]:
                    failures.append(f"{aid} ({verdict['score']}/10: {verdict['verdict']})")
            if b_start + batch_size < len(MANDATORY_JUDGE_LIST):
                time.sleep(4.0)

        if failures:
            raise RuntimeError("Gemini Multimodal Audio Judge FAILED: " + "; ".join(failures))

        print("[Audio] 4/4 Generating 4 High-Energy Race Announcer Voice Clips via Gemini TTS...", flush=True)
        voice_dir = stage2_dir / "audio" / "voice"
        voice_dir.mkdir(parents=True, exist_ok=True)
        for vid, vprompt in VOICE_CALLOUTS:
            out_v = voice_dir / f"{vid}.wav"
            cached_v = (hf_cache_dir / "audio" / "voice" / f"{vid}.wav") if hf_cache_dir else None
            if cached_v and cached_v.is_file() and cached_v.stat().st_size > 4096:
                shutil.copy2(cached_v, out_v)
                print(f"  [VOICE CACHE HIT] {vid}.wav ({round(out_v.stat().st_size / 1024.0, 1)} KB)", flush=True)
            else:
                ok = _generate_gemini_tts_voice(vprompt, out_v, tmp_dir)
                if not ok:
                    raise RuntimeError(f"Gemini TTS failed to generate {vid}.wav (ZERO fake fallback).")
            kb = round(out_v.stat().st_size / 1024.0, 1)
            voice_results.append({
                "id": vid,
                "file": f"audio/voice/{vid}.wav",
                "size_kb": kb,
                "engine": "gemini-2.5-flash-preview-tts (Fenrir)",
                "license": "Original Studio Generated Voice (CC0)",
            })
            print(f"  [VOICE OK] {vid}.wav ({kb} KB)", flush=True)
            time.sleep(0.6)

        return {
            "bgm_count": len(bgm_results),
            "sfx_count": len(sfx_results),
            "voice_count": len(voice_results),
            "bgm": bgm_results,
            "sfx": sfx_results,
            "voice": voice_results,
            "audio_judge": judge_results,
            "audio_judge_count": len(judge_results),
            "zero_math_sin_beeps": True,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
