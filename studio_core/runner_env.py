"""Virtual Screen (Xvfb + Mesa) & Godot 4.8 Movie Maker Runner.

Runs Godot 4.8 with full GUI rendering on GitHub Actions free runners using:
- `xvfb-run -a -s "-screen 0 1280x720x24"`
- `LIBGL_ALWAYS_SOFTWARE=1` (OpenGL3 Compatibility driver; optional Lavapipe Vulkan switch)
- `--write-movie ./qa_outputs/raw_playtest.avi`
- `ffmpeg` transcoding to compact mobile-friendly `qa_outputs/qa_preview.mp4`
"""

from __future__ import annotations

import json
import logging
import os
import re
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

    def _sanitize_project_godot(self, game_dir: Path) -> None:
        """Ensure ETC2/ASTC is enabled and remove any broken autoload entries missing on disk."""
        proj_file = game_dir / "project.godot"
        if not proj_file.is_file():
            return
        lines = proj_file.read_text(encoding="utf-8").splitlines()
        cleaned: list[str] = []
        in_autoload = False
        has_etc2 = False
        for ln in lines:
            stripped = ln.strip()
            if stripped.startswith("["):
                in_autoload = (stripped == "[autoload]")
            if "import_etc2_astc=true" in stripped:
                has_etc2 = True
            if in_autoload and '="*res://' in stripped and "E2EFlowBot" not in stripped:
                m = re.search(r'"\*res://([^"]+)"', stripped)
                if m and not (game_dir / m.group(1)).is_file():
                    logger.warning("[Runner] Stripping missing autoload before launch: %s", stripped)
                    continue
            cleaned.append(ln)
        text = "\n".join(cleaned) + "\n"
        if not has_etc2:
            if "[rendering]" in text:
                text = text.replace(
                    "[rendering]\n",
                    "[rendering]\ntextures/vram_compression/import_etc2_astc=true\ntextures/vram_compression/astc_format=1\n",
                    1,
                )
            else:
                text += "\n[rendering]\ntextures/vram_compression/import_etc2_astc=true\ntextures/vram_compression/astc_format=1\n"
        if (game_dir / "assets" / "icon.png").is_file() and "config/icon=" not in text:
            if "[application]" in text:
                text = text.replace(
                    "[application]\n",
                    '[application]\nconfig/icon="res://assets/icon.png"\n',
                    1,
                )
        proj_file.write_text(text, encoding="utf-8")

    def inject_playtest_harness(self, game_dir: Path) -> None:
        """Copy `playtest_bots/` into the game workspace and register `E2EFlowBot` autoload."""
        self._sanitize_project_godot(game_dir)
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
        """Pre-export cleanup: remove `playtest_bots/` and test autoload from `project.godot`."""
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
        self._sanitize_project_godot(game_dir)
        logger.info("[Runner] Stripped playtest_bots/ and verified project.godot for clean export.")

    def run_e2e_playtest(
        self,
        game_dir: Path,
        qa_outputs_dir: Path,
        genre: str,
        fps: int = 30,
        max_frames: int = 900,
        long_preview: bool = False,
    ) -> dict[str, Any]:
        """Boot the game under Xvfb + Mesa, record Movie Maker AVI, and transcode to MP4."""
        qa_outputs_dir.mkdir(parents=True, exist_ok=True)
        (qa_outputs_dir / "screens").mkdir(parents=True, exist_ok=True)
        raw_avi = qa_outputs_dir / "raw_playtest.avi"
        preview_mp4 = qa_outputs_dir / "qa_preview.mp4"

        if raw_avi.exists():
            raw_avi.unlink(missing_ok=True)

        self.inject_playtest_harness(game_dir)

        env = os.environ.copy()
        env["STUDIO_GENRE"] = genre
        env["STUDIO_LONG_PREVIEW"] = "1" if long_preview else "0"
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

        timeout_sec = 600 if long_preview else 240
        logger.info(
            "[Runner] Launching Godot 4.8 Movie Maker playtest (fps=%d, max_frames=%d, long_preview=%s)...",
            fps,
            max_frames,
            long_preview,
        )
        proc = subprocess.run(godot_cmd, env=env, capture_output=True, text=True, timeout=timeout_sec, check=False)

        mp4_ok = False
        if raw_avi.is_file() and raw_avi.stat().st_size > 1024:
            ff_cmd = [
                "ffmpeg",
                "-y",
                "-i",
                str(raw_avi),
                "-vf",
                "scale=960:540",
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
            ff = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=240, check=False)
            mp4_ok = ff.returncode == 0 and preview_mp4.is_file()
            if mp4_ok:
                raw_avi.unlink(missing_ok=True)
                logger.info(
                    "[Runner] Encoded qa_preview.mp4 (%.2f MB)",
                    preview_mp4.stat().st_size / (1024 * 1024),
                )
        else:
            logger.warning(
                "[Runner] raw_playtest.avi not produced (rc=%d, stderr=%s)",
                proc.returncode,
                proc.stderr[-400:],
            )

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
            "preview_mp4_mb": round(preview_mp4.stat().st_size / (1024 * 1024), 2) if mp4_ok else 0.0,
            "screens": [str(p) for p in screens],
            "telemetry": telemetry,
        }
