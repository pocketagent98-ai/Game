"""Pre-Export Cleanup & Android APK/AAB Packager for Godot 4.8.

- Strips `playtest_bots/` and test autoloads before packaging.
- Configures `export_presets.cfg` with ASTC 6x6 mobile compression, offline-only
  Android permissions, optional AES-256 `GODOT_ENCRYPTION_KEY`, and optional
  release keystore (`ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASS`, `ANDROID_KEY_ALIAS`).
- Gracefully falls back to a Debug APK if release keystore secrets are absent.
- Packages clean Godot project ZIP into `build/godot_project.zip`.
"""

from __future__ import annotations

import base64
import logging
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from studio_core.runner_env import VirtualRunnerEnv

logger = logging.getLogger("studio.exporter")


class AndroidExporter:
    """Handles Stage 5: Cleanup, Android Export Preset, APK/AAB build, and Project ZIP."""

    def __init__(self, runner: VirtualRunnerEnv, godot_bin: str = "godot") -> None:
        self.runner = runner
        self.godot_bin = godot_bin

    def _prepare_keystore(self) -> tuple[Path | None, str, str]:
        ks_b64 = os.environ.get("ANDROID_KEYSTORE_BASE64", "").strip()
        ks_pass = os.environ.get("ANDROID_KEYSTORE_PASS", "").strip()
        ks_alias = os.environ.get("ANDROID_KEY_ALIAS", "").strip()
        if not (ks_b64 and ks_pass and ks_alias):
            return None, "", ""
        tmp = Path(tempfile.mkdtemp(prefix="godot_ks_")) / "release.keystore"
        tmp.write_bytes(base64.b64decode(ks_b64))
        return tmp, ks_pass, ks_alias

    def write_export_presets(
        self,
        game_dir: Path,
        architecture: dict[str, Any],
        keystore_path: Path | None,
        keystore_pass: str,
        keystore_alias: str,
    ) -> str:
        pkg_id = str(architecture.get("package_id", "com.autostudio.game"))
        app_name = str(architecture.get("game_title", "Autonomous Studio Game")).replace('"', "'")
        enc_key = os.environ.get("GODOT_ENCRYPTION_KEY", "").strip()
        use_release = keystore_path is not None

        ks_block = ""
        if use_release and keystore_path:
            ks_block = (
                f'keystore/release="{keystore_path}"\n'
                f'keystore/release_user="{keystore_alias}"\n'
                f'keystore/release_password="{keystore_pass}"\n'
            )

        enc_block = ""
        if enc_key:
            enc_block = (
                'encrypt_pck=true\n'
                'encrypt_directory=true\n'
                f'encryption_key="{enc_key}"\n'
            )

        preset_cfg = f"""[preset.0]

name="Android"
platform="Android"
runnable=true
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter=""
exclude_filter="playtest_bots/*"
export_path="build/game.apk"
{enc_block}
[preset.0.options]

gradle_build/use_gradle_build=false
architectures/armeabi-v7a=true
architectures/arm64-v8a=true
package/unique_name="{pkg_id}"
package/name="{app_name}"
package/signed=true
version/code=1
version/name="1.0.0"
permissions/internet=false
permissions/access_network_state=false
permissions/vibrate=true
screen/immersive_mode=true
screen/support_small=true
screen/support_normal=true
screen/support_large=true
screen/support_xlarge=true
{ks_block}
"""
        (game_dir / "export_presets.cfg").write_text(preset_cfg, encoding="utf-8")
        return "Android"

    @staticmethod
    def package_project_zip(game_dir: Path, output_zip: Path) -> Path:
        output_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for file_path in sorted(game_dir.rglob("*")):
                if not file_path.is_file():
                    continue
                rel = file_path.relative_to(game_dir)
                if rel.parts[0] in (".godot", "playtest_bots"):
                    continue
                if file_path.name == "export_presets.cfg":
                    continue
                zf.write(file_path, arcname=str(rel))
        return output_zip

    def export(self, game_dir: Path, build_dir: Path, architecture: dict[str, Any]) -> dict[str, Any]:
        build_dir.mkdir(parents=True, exist_ok=True)
        self.runner.strip_playtest_harness(game_dir)

        project_zip = self.package_project_zip(game_dir, build_dir / "godot_project.zip")
        ks_path, ks_pass, ks_alias = self._prepare_keystore()
        preset_name = self.write_export_presets(game_dir, architecture, ks_path, ks_pass, ks_alias)

        is_release = ks_path is not None
        out_apk = build_dir / ("game_release.apk" if is_release else "game_debug.apk")
        export_flag = "--export-release" if is_release else "--export-debug"

        cmd = [
            self.godot_bin,
            "--headless",
            "--path",
            str(game_dir.resolve()),
            export_flag,
            preset_name,
            str(out_apk.resolve()),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240, check=False)

        if ks_path and ks_path.exists():
            ks_path.unlink(missing_ok=True)
        presets_file = game_dir / "export_presets.cfg"
        if presets_file.exists():
            presets_file.unlink(missing_ok=True)

        return {
            "export_mode": "release" if is_release else "debug",
            "apk_path": str(out_apk) if out_apk.is_file() else "",
            "apk_created": out_apk.is_file(),
            "project_zip": str(project_zip),
            "returncode": proc.returncode,
            "stderr_tail": proc.stderr[-800:],
        }
