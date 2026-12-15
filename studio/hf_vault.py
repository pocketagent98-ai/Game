"""SK Game Studio v6.0 — Hugging Face Vault Checkpoint Manager (`studio/hf_vault.py`).

Saves and restores per-stage checkpoints under:
  `Kumarverma11/apex-drift-studio-vault/projects/<game_id>/<stage>/`

Rules:
- Reads `HF_TOKEN` strictly from environment variables (never logs, prints, or commits tokens).
- Never deletes or overwrites `/final/` unless explicitly invoked by Stage 5 release publisher.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Any

logger = logging.getLogger("studio.hf_vault")

DEFAULT_HF_REPO = "Kumarverma11/apex-drift-studio-vault"


class HFVaultV6:
    """Thin, safe checkpoint uploader/downloader for Hugging Face Dataset/Model Vault."""

    def __init__(self, repo_id: str = DEFAULT_HF_REPO, repo_type: str = "dataset") -> None:
        self.repo_id = os.environ.get("HF_VAULT_REPO", repo_id).strip() or DEFAULT_HF_REPO
        self.repo_type = repo_type
        self.token = os.environ.get("HF_TOKEN", "").strip()

    @property
    def configured(self) -> bool:
        return bool(self.token)

    def _get_api(self) -> Any:
        from huggingface_hub import HfApi  # type: ignore

        return HfApi(token=self.token)

    def upload_file(self, local_path: Path, remote_path: str, commit_message: str) -> dict[str, Any]:
        """Upload a single file to the HF Vault without exposing tokens."""
        if not local_path.is_file():
            raise FileNotFoundError(f"Local file missing for HF upload: {local_path}")
        if not self.configured:
            return {"uploaded": False, "reason": "HF_TOKEN not set", "remote_path": remote_path}

        last_err: Exception | None = None
        for rtype in (self.repo_type, "model"):
            try:
                api = self._get_api()
                api.upload_file(
                    path_or_fileobj=str(local_path),
                    path_in_repo=remote_path,
                    repo_id=self.repo_id,
                    repo_type=rtype,
                    commit_message=commit_message,
                )
                return {
                    "uploaded": True,
                    "repo_id": self.repo_id,
                    "repo_type": rtype,
                    "remote_path": remote_path,
                    "bytes": local_path.stat().st_size,
                }
            except Exception as exc:
                last_err = exc
        logger.warning("HF upload failed for %s: %s", remote_path, str(last_err)[:200])
        return {"uploaded": False, "error": str(last_err)[:200], "remote_path": remote_path}

    def upload_folder(
        self,
        local_dir: Path,
        remote_prefix: str,
        commit_message: str,
        *,
        delete_patterns: list[str] | str | None = None,
        ignore_patterns: list[str] | str | None = None,
    ) -> dict[str, Any]:
        """Upload an entire stage folder to `projects/<game_id>/<stage>/` (optionally replacing stale files)."""
        if not local_dir.is_dir():
            raise FileNotFoundError(f"Local folder missing for HF upload: {local_dir}")
        if not self.configured:
            return {"uploaded": False, "reason": "HF_TOKEN not set", "remote_prefix": remote_prefix}

        last_err: Exception | None = None
        for rtype in (self.repo_type, "model"):
            try:
                api = self._get_api()
                kwargs: dict[str, Any] = {
                    "folder_path": str(local_dir),
                    "path_in_repo": remote_prefix,
                    "repo_id": self.repo_id,
                    "repo_type": rtype,
                    "commit_message": commit_message,
                }
                if delete_patterns is not None:
                    kwargs["delete_patterns"] = delete_patterns
                if ignore_patterns is not None:
                    kwargs["ignore_patterns"] = ignore_patterns
                api.upload_folder(**kwargs)
                file_count = sum(1 for p in local_dir.rglob("*") if p.is_file() and ".godot" not in p.parts)
                return {
                    "uploaded": True,
                    "repo_id": self.repo_id,
                    "repo_type": rtype,
                    "remote_prefix": remote_prefix,
                    "files": file_count,
                }
            except Exception as exc:
                last_err = exc
        logger.warning("HF folder upload failed for %s: %s", remote_prefix, str(last_err)[:200])
        return {"uploaded": False, "error": str(last_err)[:200], "remote_prefix": remote_prefix}

    def download_file(self, remote_path: str, local_dest: Path) -> bool:
        """Download a single checkpoint file from HF Vault."""
        if not self.configured:
            return False
        from huggingface_hub import hf_hub_download  # type: ignore

        local_dest.parent.mkdir(parents=True, exist_ok=True)
        for rtype in (self.repo_type, "model"):
            try:
                cached = hf_hub_download(
                    repo_id=self.repo_id,
                    filename=remote_path,
                    repo_type=rtype,
                    token=self.token,
                )
                local_dest.write_bytes(Path(cached).read_bytes())
                return True
            except Exception:
                continue
        return False

    def download_folder(self, remote_prefix: str, local_dir: Path) -> int:
        """Download an entire folder prefix from HF Vault into `local_dir`. Returns file count."""
        if not self.configured:
            return 0
        from huggingface_hub import snapshot_download  # type: ignore

        prefix = remote_prefix.strip("/")
        local_dir.mkdir(parents=True, exist_ok=True)
        for rtype in (self.repo_type, "model"):
            try:
                snap_root = Path(
                    snapshot_download(
                        repo_id=self.repo_id,
                        repo_type=rtype,
                        token=self.token,
                        allow_patterns=f"{prefix}/**",
                    )
                )
                src_sub = snap_root / prefix
                if not src_sub.is_dir():
                    continue
                count = 0
                for fp in src_sub.rglob("*"):
                    if fp.is_file():
                        rel = fp.relative_to(src_sub)
                        dest = local_dir / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(fp, dest)
                        count += 1
                return count
            except Exception as exc:
                logger.warning("HF folder download failed for %s (%s): %s", prefix, rtype, str(exc)[:200])
                continue
        return 0
