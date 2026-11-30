"""Private Hugging Face Vault Sync (`studio_core/hf_sync.py`).

Saves clean-room A-to-Z research postmortem files, generated 3D asset reports,
3-minute gameplay walkthrough videos (`qa_preview.mp4`), CraftCheck visual
verification reports, and OUR OWN built Android APK (`game_debug.apk`) to a
private Hugging Face Dataset repository using `HF_TOKEN`.

STRICT LEGAL COMPLIANCE:
- NEVER uploads third-party/competitor APKs or decompiled third-party files.
- Only uploads original clean-room intelligence and our own generated studio outputs.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("studio.hf_sync")


class HFSyncManager:
    """Syncs clean-room research & studio deliverables to a private Hugging Face Dataset repo."""

    def __init__(self, default_repo_slug: str = "apex-drift-studio-vault") -> None:
        self.hf_token = os.environ.get("HF_TOKEN", "").strip()
        self.configured_repo = os.environ.get("HF_DATASET_REPO", "").strip()
        self.default_repo_slug = default_repo_slug
        self._resolved_repo: str | None = None

    def _ensure_repo(self) -> tuple[Any, str] | tuple[None, str]:
        if not self.hf_token:
            logger.info("[HFSync] HF_TOKEN not configured; skipping Hugging Face cloud backup.")
            return None, ""
        try:
            from huggingface_hub import HfApi

            api = HfApi(token=self.hf_token)
            if self._resolved_repo:
                return api, self._resolved_repo

            repo_id = self.configured_repo
            if not repo_id:
                me = api.whoami()
                username = me.get("name") or me.get("fullname") or ""
                if not username:
                    logger.warning("[HFSync] Could not resolve HF username; skipping backup.")
                    return None, ""
                repo_id = f"{username}/{self.default_repo_slug}"

            api.create_repo(
                repo_id=repo_id,
                repo_type="dataset",
                private=True,
                exist_ok=True,
            )
            self._resolved_repo = repo_id
            logger.info("[HFSync] Connected to private HF vault: https://huggingface.co/datasets/%s", repo_id)
            return api, repo_id
        except Exception as exc:
            logger.warning("[HFSync] Could not initialize HF vault (%s); continuing locally.", exc)
            return None, ""

    def upload_files(self, file_map: dict[str, Path], commit_message: str) -> dict[str, Any]:
        """Upload a mapping of {repo_relative_path: local_file_path} to the private HF vault."""
        api, repo_id = self._ensure_repo()
        if api is None or not repo_id:
            return {"synced": False, "repo_id": "", "uploaded_files": []}

        uploaded: list[str] = []
        for path_in_repo, local_path in file_map.items():
            if not local_path.is_file():
                continue
            try:
                api.upload_file(
                    path_or_fileobj=str(local_path),
                    path_in_repo=path_in_repo,
                    repo_id=repo_id,
                    repo_type="dataset",
                    commit_message=commit_message,
                )
                uploaded.append(path_in_repo)
            except Exception as exc:
                logger.warning("[HFSync] Failed uploading %s: %s", path_in_repo, exc)

        logger.info(
            "[HFSync] Synced %d files to private HF vault (%s): %s",
            len(uploaded),
            repo_id,
            uploaded,
        )
        return {
            "synced": bool(uploaded),
            "repo_id": repo_id,
            "repo_url": f"https://huggingface.co/datasets/{repo_id}",
            "uploaded_files": uploaded,
        }

    def sync_postmortem(self, repo_root: Path) -> dict[str, Any]:
        """Upload Stage 0 clean-room A-to-Z research & postmortem files to HF vault."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        files = {
            f"postmortem/{stamp}/rea_postmortem.json": repo_root / "replica" / "rea_postmortem.json",
            f"postmortem/{stamp}/a_to_z_postmortem.md": repo_root / "replica" / "a_to_z_postmortem.md",
            f"postmortem/{stamp}/recon.json": repo_root / "replica" / "recon.json",
            f"postmortem/{stamp}/feedback.md": repo_root / "replica" / "feedback.md",
            f"postmortem/{stamp}/fixes.md": repo_root / "replica" / "fixes.md",
            f"postmortem/{stamp}/research.md": repo_root / "input" / "research.md",
            "latest/a_to_z_postmortem.md": repo_root / "replica" / "a_to_z_postmortem.md",
            "latest/rea_postmortem.json": repo_root / "replica" / "rea_postmortem.json",
        }
        return self.upload_files(files, commit_message="Sync Stage 0 clean-room A-to-Z postmortem")

    def sync_final_deliverables(self, repo_root: Path) -> dict[str, Any]:
        """Upload final showcase video, CraftCheck report, listing, and OUR OWN built APK to HF vault."""
        files = {
            "latest/qa_preview.mp4": repo_root / "qa_outputs" / "qa_preview.mp4",
            "latest/craft_check_report.json": repo_root / "qa_outputs" / "craft_check_report.json",
            "latest/telemetry.json": repo_root / "qa_outputs" / "telemetry.json",
            "latest/play_store_listing.json": repo_root / "build" / "play_store_listing.json",
            "latest/assets_report.json": repo_root / "workspace" / "design" / "assets_report.json",
            "latest/apex_drift_debug.apk": repo_root / "build" / "game_debug.apk",
        }
        return self.upload_files(files, commit_message="Sync final Apex Drift deliverables (video + APK + QA)")
