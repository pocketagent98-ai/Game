"""Virtual Screen (Xvfb + Mesa) & Godot 4.8 Movie Maker Runner.

Runs Godot 4.8 with full GUI rendering on GitHub Actions free runners using:
- `xvfb-run -a -s "-screen 0 1280x720x24"`
- `LIBGL_ALWAYS_SOFTWARE=1` (OpenGL3 Compatibility driver; optional Lavapipe Vulkan switch)
- `--write-movie ./qa_outputs/raw_playtest.avi --fixed-fps 30 --quit-after 900`
- `ffmpeg` transcoding to compact `qa_outputs/qa_preview.mp4`
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

logger = logging.getLogger("studio.runner")

AUTOLOAD_MARKER = 'E2EFlowBot="*res://playtest_bots/e2e_flow_bot.gd"'


class VirtualRunnerEnv:
    """Executes Godot 4.8 E2E playtest sessions under Xvfb + Mesa + Movie Maker."""

    def __init__(
        self,
        repo_root: str | Path = ".",
        godot_bin: str = "godot",
        use_lavapipe_vulkan: bool = False,
    ) -> None:
        self.repo_root = Path(repo_root)
        self.godot_bin = godot_bin
        self.use_lavapipe_vulkan = use_lavapipe_vulkan

    def inject_playtest_harness(self, game_dir: Path) -> None:
        src = self.repo_root / "playtest_bots"
        dst = game_dir / "playtest_bots"
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)

        proj_file = game_dir / "project.godot"
        text = proj_file.read_text(encoding="utf-8")
        if AUTOLOAD_MARKER not in text:
            if "[autoload]" in text:
                text = text.replace("[autoload]\n", f"[autoload]\n{AUTOLOAD_MARKER}\n", 1)
            else:
                text += f"\n[autoload]\n{AUTOLOAD_MARKER}\n"
            proj_file.write_text(text, encoding="utf-8")

    def strip_playtest_harness(self, game_dir: Path) -> None:
        dst = game_dir / "playtest_bots"
        if dst.exists():
            shutil.rmtree(dst)
        proj_file = game_dir / "project.godot"
        if proj_file.is_file():
            lines = [
                ln for ln in proj_file.read_text(encoding="utf-8").splitlines()
                if "E2EFlowBot" not in ln and "playtest_bots/" not in ln
            ]
            proj_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        logger.info("[Runner] Stripped playtest_bots/ and test autoloads for clean export.")

    def run_e2e_playtest(
        self,
        game_dir: Path,
        qa_outputs_dir: Path,
        genre: str,
        fps: int = 30,
        max_frames: int = 900,
    ) -> dict[str, Any]:
        qa_outputs_dir.mkdir(parents=True, exist_ok=True)
        (qa_outputs_dir / "screens").mkdir(parents=True, exist_ok=True)
        raw_avi = qa_outputs_dir / "raw_playtest.avi"
        preview_mp4 = qa_outputs_dir / "qa_preview.mp4"

        self.inject_playtest_harness(game_dir)

        env = os.environ.copy()
        env["STUDIO_GENRE"] = genre
        env["LIBGL_ALWAYS_SOFTWARE"] = "1"
        env["GALLIUM_DRIVER"] = "llvmpipe"
        if self.use_lavapipe_vulkan:
            env["VK_ICD_FILENAMES"] = "/usr/share/vulkan/icd.d/lvp_icd.x86_64.json"

        godot_cmd = [
            "xvfb-run",
            "-a",
            "-s",
            "-screen 0 1280x720x24",
            self.godot_bin,
            "--path",
            str(game_dir.resolve()),
            "--rendering-driver",
            "vulkan" if self.use_lavapipe_vulkan else "opengl3",
            "--write-movie",
            str(raw_avi.resolve()),
            "--fixed-fps",
            str(fps),
            "--quit-after",
            str(max_frames),
        ]

        logger.info("[Runner] Launching Godot 4.8 Movie Maker playtest...")
        proc = subprocess.run(godot_cmd, env=env, capture_output=True, text=True, timeout=240, check=False)

        mp4_ok = False
        if raw_avi.is_file() and raw_avi.stat().st_size > 1024:
            ff_cmd = [
                "ffmpeg",
                "-y",
                "-i",
                str(raw_avi),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "28",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(preview_mp4),
            ]
            ff = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=120, check=False)
            mp4_ok = ff.returncode == 0 and preview_mp4.is_file()

        telemetry_path = qa_outputs_dir / "telemetry.json"
        telemetry: dict[str, Any] = {}
        if telemetry_path.is_file():
            try:
                telemetry = json.loads(telemetry_path.read_text(encoding="utf-8"))
            except Exception:
                telemetry = {}

        screens = sorted((qa_outputs_dir / "screens").glob("*.png"))
        return {
            "returncode": proc.returncode,
            "stdout_tail": proc.stdout[-1200:],
            "stderr_tail": proc.stderr[-1200:],
            "raw_avi_exists": raw_avi.is_file(),
            "preview_mp4": str(preview_mp4) if mp4_ok else "",
            "screens": [str(p) for p in screens],
            "telemetry": telemetry,
        }
