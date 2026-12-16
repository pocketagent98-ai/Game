"""SK Game Studio v7.0 — Agent Tool Belt (`studio/agent_tools.py`).

Provides sandboxed file I/O, GLB geometry inspection, Godot 4.8 headless import & Xvfb
runtime smoke execution, and visual screenshot capture for `dsh` / CCGS agents.
Zero hardcoded game GDScript/scene code lives in this module.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import struct
import subprocess
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("studio.agent_tools")

GODOT_ERROR_PATTERNS = (
    "SCRIPT ERROR",
    "PARSE ERROR",
    "Parser Error",
    "Compile Error",
    "Failed to load script",
    "Invalid get index",
    "Invalid call.",
    "Nonexistent function",
    "Could not resolve class",
    "Identifier not found",
)


def _safe_resolve(root: Path, rel_path: str) -> Path:
    """Resolve `rel_path` strictly inside `root` (prevents path traversal)."""
    cleaned = str(rel_path or "").strip().lstrip("/")
    if not cleaned:
        cleaned = "."
    target = (root / cleaned).resolve()
    root_res = root.resolve()
    if target != root_res and root_res not in target.parents:
        raise ValueError(f"Path escapes sandbox root: {rel_path}")
    return target


def inspect_glb_bounds(glb_path: Path) -> dict[str, Any]:
    """Inspect binary glTF 2.0 (.glb) bounding box, dimensions, triangle count, and node names."""
    if not glb_path.is_file():
        return {"exists": False, "error": f"GLB not found: {glb_path}"}

    raw = glb_path.read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        return {"exists": True, "valid_glb": False, "bytes": len(raw)}

    version, total_len = struct.unpack_from("<II", raw, 4)
    chunk_len, chunk_type = struct.unpack_from("<II", raw, 12)
    if chunk_type != 0x4E4F534A or 20 + chunk_len > len(raw):
        return {"exists": True, "valid_glb": False, "bytes": len(raw)}

    gltf = json.loads(raw[20 : 20 + chunk_len].decode("utf-8", errors="ignore"))
    accessors = gltf.get("accessors") or []
    meshes = gltf.get("meshes") or []
    nodes = gltf.get("nodes") or []

    triangles = 0
    vertices = 0
    min_pt = [float("inf"), float("inf"), float("inf")]
    max_pt = [float("-inf"), float("-inf"), float("-inf")]

    for mesh in meshes:
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes") or {}
            pos_idx = attrs.get("POSITION")
            if isinstance(pos_idx, int) and 0 <= pos_idx < len(accessors):
                acc = accessors[pos_idx]
                vcount = int(acc.get("count", 0))
                vertices += vcount
                bmin = acc.get("min")
                bmax = acc.get("max")
                if isinstance(bmin, list) and len(bmin) >= 3:
                    for i in range(3):
                        min_pt[i] = min(min_pt[i], float(bmin[i]))
                if isinstance(bmax, list) and len(bmax) >= 3:
                    for i in range(3):
                        max_pt[i] = max(max_pt[i], float(bmax[i]))
                idx_acc = prim.get("indices")
                if isinstance(idx_acc, int) and 0 <= idx_acc < len(accessors):
                    triangles += int(accessors[idx_acc].get("count", 0)) // 3
                else:
                    triangles += vcount // 3

    has_bounds = all(abs(x) != float("inf") for x in min_pt + max_pt)
    if has_bounds:
        dims = [round(max_pt[i] - min_pt[i], 4) for i in range(3)]
        bmin_out = [round(x, 4) for x in min_pt]
        bmax_out = [round(x, 4) for x in max_pt]
    else:
        dims = [0.0, 0.0, 0.0]
        bmin_out = [0.0, 0.0, 0.0]
        bmax_out = [0.0, 0.0, 0.0]

    node_names = [str(n.get("name", "")) for n in nodes if isinstance(n, dict) and n.get("name")][:25]
    return {
        "exists": True,
        "valid_glb": True,
        "gltf_version": version,
        "bytes": len(raw),
        "kb": round(len(raw) / 1024.0, 2),
        "vertices": vertices,
        "triangles": triangles,
        "bbox_min": bmin_out,
        "bbox_max": bmax_out,
        "size_xyz": dims,
        "node_names": node_names,
    }


class AgentToolBelt:
    """Tool executor bound to a Godot project directory + linked Stage 2 asset library."""

    def __init__(self, proj_dir: Path, stage2_root: Path | None = None) -> None:
        self.proj_dir = proj_dir.resolve()
        self.proj_dir.mkdir(parents=True, exist_ok=True)
        self.stage2_root = stage2_root.resolve() if stage2_root and stage2_root.is_dir() else None
        self.last_runtime_log: str = ""
        self.last_errors: list[str] = []

    def list_files(self, rel_path: str = ".") -> dict[str, Any]:
        target = _safe_resolve(self.proj_dir, rel_path)
        if not target.exists():
            return {"ok": False, "error": f"Path does not exist: {rel_path}"}
        if target.is_file():
            return {"ok": True, "entries": [str(target.relative_to(self.proj_dir))]}
        entries: list[str] = []
        for p in sorted(target.rglob("*")):
            if p.is_file():
                rel = str(p.relative_to(self.proj_dir))
                if ".godot/" in rel or rel.startswith(".godot"):
                    continue
                entries.append(rel)
                if len(entries) >= 200:
                    break
        return {"ok": True, "path": rel_path, "count": len(entries), "files": entries}

    def read_file(self, rel_path: str, max_chars: int = 24000) -> dict[str, Any]:
        target = _safe_resolve(self.proj_dir, rel_path)
        if not target.is_file():
            return {"ok": False, "error": f"File not found: {rel_path}"}
        text = target.read_text(encoding="utf-8", errors="replace")
        truncated = len(text) > max_chars
        return {
            "ok": True,
            "path": rel_path,
            "bytes": target.stat().st_size,
            "truncated": truncated,
            "content": text[:max_chars],
        }

    def write_file(self, rel_path: str, content: str) -> dict[str, Any]:
        target = _safe_resolve(self.proj_dir, rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")
        return {
            "ok": True,
            "path": rel_path,
            "bytes_written": target.stat().st_size,
            "lines": str(content).count("\n") + 1,
        }

    def write_files_batch(self, files: list[dict[str, Any]]) -> dict[str, Any]:
        """Write multiple files in one call (`[{"path": ..., "content": ...}, ...]`)."""
        if not isinstance(files, list):
            return {"ok": False, "error": "files must be a list of {path, content} objects"}
        written: list[dict[str, Any]] = []
        errors: list[str] = []
        for item in files:
            if not isinstance(item, dict):
                errors.append("Invalid batch item (not an object)")
                continue
            p = item.get("path") or item.get("file_path") or item.get("rel_path")
            c = item.get("content")
            if not p or c is None:
                errors.append(f"Missing path or content in batch item: {list(item.keys())}")
                continue
            try:
                res = self.write_file(str(p), str(c))
                written.append(res)
            except Exception as exc:
                errors.append(f"{p}: {exc}")
        return {
            "ok": len(errors) == 0 and len(written) > 0,
            "written_count": len(written),
            "written": written,
            "errors": errors,
        }

    def patch_file(self, rel_path: str, old_text: str, new_text: str) -> dict[str, Any]:
        target = _safe_resolve(self.proj_dir, rel_path)
        if not target.is_file():
            return {"ok": False, "error": f"File not found: {rel_path}"}
        current = target.read_text(encoding="utf-8", errors="replace")
        if old_text not in current:
            return {"ok": False, "error": f"old_text snippet not found in {rel_path}"}
        updated = current.replace(old_text, new_text, 1)
        target.write_text(updated, encoding="utf-8")
        return {"ok": True, "path": rel_path, "bytes": target.stat().st_size}

    def inspect_glb(self, rel_path: str) -> dict[str, Any]:
        """Inspect GLB in `godot_project/` or fallback to `stage2_root/`."""
        target = _safe_resolve(self.proj_dir, rel_path)
        if target.is_file():
            info = inspect_glb_bounds(target)
            info["ok"] = bool(info.get("valid_glb"))
            info["resolved_from"] = f"project:{rel_path}"
            return info
        if self.stage2_root:
            alt = _safe_resolve(self.stage2_root, rel_path)
            if alt.is_file():
                info = inspect_glb_bounds(alt)
                info["ok"] = bool(info.get("valid_glb"))
                info["resolved_from"] = f"stage2:{rel_path}"
                return info
        return {"ok": False, "error": f"GLB not found in project or stage2: {rel_path}"}

    def run_godot_import(self, timeout_s: int = 90) -> dict[str, Any]:
        godot_bin = shutil.which("godot")
        if not godot_bin:
            return {"ok": False, "error": "godot binary not found in PATH", "errors": ["godot missing"]}
        cmd = [godot_bin, "--headless", "--path", str(self.proj_dir), "--import", "--quit"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, check=False)
        combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        self.last_runtime_log = combined[-6000:]
        errs = [
            ln.strip()[:260]
            for ln in combined.splitlines()
            if any(pat in ln for pat in GODOT_ERROR_PATTERNS)
        ]
        self.last_errors = errs[:20]
        return {
            "ok": proc.returncode == 0 and len(errs) == 0,
            "returncode": proc.returncode,
            "errors": errs[:20],
            "log_tail": combined[-2500:],
        }

    def run_godot_smoke(
        self,
        *,
        frames: int = 120,
        width: int = 1280,
        height: int = 720,
        timeout_s: int = 60,
        env_extra: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        godot_bin = shutil.which("godot")
        if not godot_bin:
            return {"ok": False, "error": "godot binary not found in PATH", "errors": ["godot missing"]}

        xvfb = shutil.which("xvfb-run")
        env = os.environ.copy()
        env["SK_SMOKE_TEST"] = "1"
        env["SK_AUTOPLAY"] = "1"
        if env_extra:
            env.update(env_extra)

        base_cmd = [godot_bin, "--path", str(self.proj_dir), "--quit-after", str(max(10, int(frames)))]
        if xvfb:
            cmd = [xvfb, "-a", "-s", f"-screen 0 {width}x{height}x24"] + base_cmd
        else:
            cmd = [godot_bin, "--headless"] + base_cmd[1:]

        t0 = time.monotonic()
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, check=False, env=env)
            combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            rc = proc.returncode
        except subprocess.TimeoutExpired as exc:
            out_s = exc.stdout.decode("utf-8", errors="ignore") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err_s = exc.stderr.decode("utf-8", errors="ignore") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            combined = (out_s + "\n" + err_s + f"\nTIMEOUT after {timeout_s}s").strip()
            rc = -9

        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
        self.last_runtime_log = combined[-6000:]
        errs = [
            ln.strip()[:260]
            for ln in combined.splitlines()
            if any(pat in ln for pat in GODOT_ERROR_PATTERNS)
        ]
        self.last_errors = errs[:20]

        telemetry: dict[str, Any] = {}
        for ln in reversed(combined.splitlines()):
            if "SK_TELEMETRY_JSON:" in ln:
                raw_json = ln.split("SK_TELEMETRY_JSON:", 1)[1].strip()
                try:
                    parsed = json.loads(raw_json)
                    if isinstance(parsed, dict):
                        telemetry = parsed
                        break
                except Exception:
                    pass

        return {
            "ok": rc == 0 and len(errs) == 0,
            "returncode": rc,
            "elapsed_ms": elapsed_ms,
            "errors": errs[:20],
            "telemetry": telemetry,
            "log_tail": combined[-2500:],
        }

    def capture_visual_audit(self, out_shots_dir: Path, timeout_s: int = 90) -> dict[str, Any]:
        """Run Godot under Xvfb with `SK_SCREENSHOT_AUDIT=1` to capture 4 key 1280x720 screenshots."""
        out_shots_dir.mkdir(parents=True, exist_ok=True)
        godot_bin = shutil.which("godot")
        xvfb = shutil.which("xvfb-run")
        if not godot_bin:
            return {"ok": False, "error": "godot binary not found", "screenshots": []}

        env = os.environ.copy()
        env["SK_SCREENSHOT_AUDIT"] = "1"
        env["SK_AUTOPLAY"] = "1"
        env["SK_SHOT_OUT_DIR"] = str(out_shots_dir.resolve())

        base_cmd = [godot_bin, "--path", str(self.proj_dir), "--quit-after", "240"]
        if xvfb:
            cmd = [xvfb, "-a", "-s", "-screen 0 1280x720x24"] + base_cmd
        else:
            cmd = [godot_bin, "--headless"] + base_cmd[1:]

        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, check=False, env=env)
            combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        except subprocess.TimeoutExpired as exc:
            out_s = exc.stdout.decode("utf-8", errors="ignore") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err_s = exc.stderr.decode("utf-8", errors="ignore") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            combined = (out_s + "\n" + err_s + "\nTIMEOUT during visual audit").strip()

        shots = sorted(str(p.resolve()) for p in out_shots_dir.glob("*.png") if p.is_file() and p.stat().st_size > 512)
        errs = [
            ln.strip()[:260]
            for ln in combined.splitlines()
            if any(pat in ln for pat in GODOT_ERROR_PATTERNS)
        ]
        return {
            "ok": len(shots) >= 1 and len(errs) == 0,
            "screenshots_count": len(shots),
            "screenshots": shots,
            "errors": errs[:20],
            "log_tail": combined[-2000:],
        }

    def execute_tool(self, tool_name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        """Dispatch a tool call with alias normalization for minor LLM naming slips."""
        raw_name = str(tool_name or "").strip()
        # Normalize CamelCase / snake_case / batch slips cleanly
        norm = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw_name).lower().replace("-", "_")
        alias_map = {
            "write_files_batch_files": "write_files_batch",
            "write_file_batch": "write_files_batch",
            "batch_write_files": "write_files_batch",
            "write_files": "write_files_batch",
            "create_file": "write_file",
            "save_file": "write_file",
            "edit_file": "patch_file",
            "str_replace": "patch_file",
            "replace_in_file": "patch_file",
            "view_file": "read_file",
            "get_file": "read_file",
            "list_dir": "list_files",
            "ls": "list_files",
            "inspect_glb_bounds": "inspect_glb",
            "godot_import": "run_godot_import",
            "import_project": "run_godot_import",
            "godot_smoke": "run_godot_smoke",
            "run_godot": "run_godot_smoke",
            "visual_audit": "capture_visual_audit",
            "screenshot_audit": "capture_visual_audit",
        }
        canonical = alias_map.get(norm, norm)
        a = args if isinstance(args, dict) else {}

        try:
            if canonical == "list_files":
                return self.list_files(str(a.get("path") or a.get("rel_path") or "."))
            if canonical == "read_file":
                p = a.get("path") or a.get("rel_path") or a.get("file_path") or ""
                return self.read_file(str(p), int(a.get("max_chars") or 24000))
            if canonical == "write_file":
                p = a.get("path") or a.get("rel_path") or a.get("file_path") or ""
                c = a.get("content") if "content" in a else a.get("text", "")
                return self.write_file(str(p), str(c))
            if canonical == "write_files_batch":
                files_arg = a.get("files") or a.get("items") or a.get("batch") or []
                return self.write_files_batch(files_arg)
            if canonical == "patch_file":
                p = a.get("path") or a.get("rel_path") or a.get("file_path") or ""
                old_s = a.get("old_text") if "old_text" in a else a.get("old_str", "")
                new_s = a.get("new_text") if "new_text" in a else a.get("new_str", "")
                return self.patch_file(str(p), str(old_s), str(new_s))
            if canonical == "inspect_glb":
                p = a.get("path") or a.get("rel_path") or a.get("glb_path") or ""
                return self.inspect_glb(str(p))
            if canonical == "run_godot_import":
                return self.run_godot_import(int(a.get("timeout_s") or 90))
            if canonical == "run_godot_smoke":
                return self.run_godot_smoke(
                    frames=int(a.get("frames") or 120),
                    width=int(a.get("width") or 1280),
                    height=int(a.get("height") or 720),
                    timeout_s=int(a.get("timeout_s") or 60),
                )
            if canonical == "capture_visual_audit":
                shots_dir = Path(str(a.get("out_dir") or (self.proj_dir.parent / "screenshots")))
                return self.capture_visual_audit(shots_dir, timeout_s=int(a.get("timeout_s") or 90))
            return {"ok": False, "error": f"Unknown tool: {raw_name} (canonical={canonical})"}
        except Exception as exc:
            logger.warning("Tool '%s' raised: %s", raw_name, exc)
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
