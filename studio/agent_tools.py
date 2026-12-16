"""SK Game Studio v7.0 — Autonomous Agent Tool Belt & Godot MCP Bridge (`studio/agent_tools.py`).

Provides sandboxed, genre-agnostic filesystem, 3D GLB geometry inspection, Godot MCP
(`hi-godot/godot-ai` + headless scene/project inspector), Godot 4.8 import/smoke execution,
and 4-screenshot Xvfb visual audit tools for autonomous specialist agents.

All file operations are strictly confined to `proj_dir` (`godot_project/`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import signal
import struct
import subprocess
import tempfile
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
    "Invalid access to property",
    "Cannot find member",
)

REQUIRED_AUDIT_SCREENSHOTS = (
    "01_home_showroom.png",
    "02_garage_upgrade.png",
    "03_race_gameplay.png",
    "04_finish_celebration.png",
)

GODOT_AI_MCP_CACHE = Path.home() / ".cache" / "sk_studio_v6" / "mcp" / "godot-ai"


def _png_dimensions(path: Path) -> tuple[int, int]:
    if not path.is_file():
        return (0, 0)
    raw = path.read_bytes()
    if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        return (0, 0)
    w, h = struct.unpack(">II", raw[16:24])
    return (int(w), int(h))


def _parse_glb_metadata(glb_path: Path) -> dict[str, Any]:
    """Read GLB binary header + JSON chunk to extract exact AABB bounds, nodes, meshes, and materials."""
    raw = glb_path.read_bytes()
    size_kb = round(len(raw) / 1024.0, 2)
    if len(raw) < 20 or raw[:4] != b"glTF":
        return {"error": f"Not a valid GLB file: {glb_path.name}", "size_kb": size_kb}

    chunk_len, chunk_type = struct.unpack("<II", raw[12:20])
    if chunk_type != 0x4E4F534A:  # 'JSON'
        return {"error": f"Missing JSON chunk in GLB: {glb_path.name}", "size_kb": size_kb}

    gltf = json.loads(raw[20 : 20 + chunk_len].decode("utf-8", errors="replace"))
    accessors = gltf.get("accessors") or []
    meshes = gltf.get("meshes") or []
    nodes = gltf.get("nodes") or []
    materials = gltf.get("materials") or []

    min_v = [float("inf"), float("inf"), float("inf")]
    max_v = [float("-inf"), float("-inf"), float("-inf")]
    found_bounds = False

    for mesh in meshes:
        for prim in mesh.get("primitives") or []:
            pos_idx = (prim.get("attributes") or {}).get("POSITION")
            if pos_idx is not None and 0 <= pos_idx < len(accessors):
                acc = accessors[pos_idx]
                a_min = acc.get("min")
                a_max = acc.get("max")
                if isinstance(a_min, list) and len(a_min) == 3 and isinstance(a_max, list) and len(a_max) == 3:
                    found_bounds = True
                    for i in range(3):
                        min_v[i] = min(min_v[i], float(a_min[i]))
                        max_v[i] = max(max_v[i], float(a_max[i]))

    if found_bounds:
        size = [round(max_v[i] - min_v[i], 4) for i in range(3)]
        center = [round((max_v[i] + min_v[i]) * 0.5, 4) for i in range(3)]
        aabb = {
            "min": [round(v, 4) for v in min_v],
            "max": [round(v, 4) for v in max_v],
            "size_xyz": size,
            "width_x": size[0],
            "height_y": size[1],
            "length_z": size[2],
            "center": center,
        }
    else:
        aabb = {"note": "POSITION accessor min/max not present in GLB JSON"}

    node_names = [str(n.get("name") or f"node_{i}") for i, n in enumerate(nodes)][:40]
    return {
        "file": glb_path.name,
        "size_kb": size_kb,
        "mesh_count": len(meshes),
        "node_count": len(nodes),
        "material_count": len(materials),
        "node_names": node_names,
        "aabb": aabb,
    }


class AgentToolBelt:
    """Sandboxed Godot project Tool Belt + Godot MCP bridge exposed to autonomous v7.0 agents."""

    def __init__(self, proj_dir: Path, screenshots_dir: Path | None = None) -> None:
        self.proj_dir = proj_dir.resolve()
        self.proj_dir.mkdir(parents=True, exist_ok=True)
        self.screenshots_dir = (screenshots_dir or (self.proj_dir.parent / "screenshots")).resolve()
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, rel_path: str) -> Path:
        clean = (rel_path or ".").strip().lstrip("/")
        if clean.startswith("res://"):
            clean = clean[len("res://") :]
        target = (self.proj_dir / clean).resolve()
        if target != self.proj_dir and self.proj_dir not in target.parents:
            raise PermissionError(f"Path escapes sandboxed project root: {rel_path}")
        return target

    # ── 1. Filesystem Tools ──────────────────────────────────────────────────

    def list_files(self, rel_dir: str = ".", max_entries: int = 200) -> dict[str, Any]:
        base = self._safe_path(rel_dir)
        if not base.is_dir():
            return {"ok": False, "error": f"Directory not found: {rel_dir}"}
        entries: list[str] = []
        for p in sorted(base.rglob("*")):
            rel = p.relative_to(self.proj_dir).as_posix()
            if rel.startswith(".godot/") or rel == ".godot":
                continue
            if p.is_file():
                entries.append(rel)
            if len(entries) >= max_entries:
                break
        return {"ok": True, "dir": rel_dir, "count": len(entries), "files": entries}

    def read_file(self, rel_path: str, start_line: int = 1, max_lines: int = 250) -> dict[str, Any]:
        target = self._safe_path(rel_path)
        if not target.is_file():
            return {"ok": False, "error": f"File not found: {rel_path}"}
        if target.suffix.lower() in {".glb", ".png", ".jpg", ".jpeg", ".hdr", ".wav", ".ogg", ".mp3", ".mp4"}:
            return {
                "ok": False,
                "error": f"Binary file '{rel_path}' cannot be read as text; use inspect_glb_bounds for .glb files.",
            }
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        s = max(1, int(start_line))
        e = min(len(lines), s + max(1, int(max_lines)) - 1)
        numbered = [f"{i}: {lines[i - 1]}" for i in range(s, e + 1)]
        return {
            "ok": True,
            "path": rel_path,
            "total_lines": len(lines),
            "shown_range": f"{s}-{e}",
            "content": "\n".join(numbered),
        }

    def write_file(self, rel_path: str, content: str) -> dict[str, Any]:
        target = self._safe_path(rel_path)
        if target.suffix.lower() == ".gd":
            code_only = "\n".join(ln for ln in content.splitlines() if not ln.lstrip().startswith("#"))
            if "BoxMesh" in code_only:
                return {
                    "ok": False,
                    "error": "REJECTED: BoxMesh is forbidden in GDScript. Load real .glb models from res://assets/models/.",
                }
            if "queue_free(" in code_only:
                return {
                    "ok": False,
                    "error": "REJECTED: queue_free() is forbidden in runtime gameplay scripts (mobile GC lock). Hide/deactivate pooled nodes (visible = false; set_process(false)) instead.",
                }
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {
            "ok": True,
            "path": target.relative_to(self.proj_dir).as_posix(),
            "bytes": len(content.encode("utf-8")),
            "lines": len(content.splitlines()),
        }

    def patch_file(self, rel_path: str, old_text: str, new_text: str) -> dict[str, Any]:
        target = self._safe_path(rel_path)
        if not target.is_file():
            return {"ok": False, "error": f"File not found for patch: {rel_path}"}
        if target.suffix.lower() == ".gd":
            if "BoxMesh" in new_text:
                return {"ok": False, "error": "REJECTED: BoxMesh is forbidden in GDScript."}
            if "queue_free(" in new_text:
                return {"ok": False, "error": "REJECTED: queue_free() is forbidden (mobile GC lock). Use object pooling instead."}
        current = target.read_text(encoding="utf-8")
        if old_text not in current:
            return {
                "ok": False,
                "error": f"old_text not found in {rel_path}; call read_file first to get exact lines.",
            }
        updated = current.replace(old_text, new_text, 1)
        target.write_text(updated, encoding="utf-8")
        return {
            "ok": True,
            "path": target.relative_to(self.proj_dir).as_posix(),
            "bytes": len(updated.encode("utf-8")),
            "lines": len(updated.splitlines()),
        }

    # ── 2. 3D GLB Bounds Inspector ───────────────────────────────────────────

    def inspect_glb_bounds(self, rel_path: str) -> dict[str, Any]:
        target = self._safe_path(rel_path)
        if not target.is_file():
            return {"ok": False, "error": f"GLB file not found: {rel_path}"}
        meta = _parse_glb_metadata(target)
        return {"ok": "error" not in meta, "path": rel_path, **meta}

    # ── 3. Godot MCP (`hi-godot/godot-ai`) + Project Inspector Bridge ────────

    def godot_mcp_inspect(self, action: str = "project_info", rel_path: str = "") -> dict[str, Any]:
        """Inspect Godot project structure, autoloads, scenes, and hi-godot/godot-ai MCP availability."""
        mcp_cloned = GODOT_AI_MCP_CACHE.is_dir()
        mcp_files = sorted(p.name for p in GODOT_AI_MCP_CACHE.iterdir())[:12] if mcp_cloned else []

        if action == "project_info":
            pg = self.proj_dir / "project.godot"
            pg_txt = pg.read_text(encoding="utf-8", errors="replace") if pg.is_file() else ""
            autoloads = re.findall(r'^([A-Za-z0-9_]+)="\*?(res://[^"]+)"', pg_txt, flags=re.MULTILINE)
            main_scene_m = re.search(r'run/main_scene="([^"]+)"', pg_txt)
            gd_files = [p.relative_to(self.proj_dir).as_posix() for p in sorted(self.proj_dir.rglob("*.gd"))]
            tscn_files = [p.relative_to(self.proj_dir).as_posix() for p in sorted(self.proj_dir.rglob("*.tscn"))]
            return {
                "ok": True,
                "mcp_repo": "hi-godot/godot-ai",
                "mcp_cached": mcp_cloned,
                "mcp_entries": mcp_files,
                "project_godot_exists": pg.is_file(),
                "main_scene": main_scene_m.group(1) if main_scene_m else "",
                "gl_compatibility": 'rendering_method.mobile="gl_compatibility"' in pg_txt,
                "autoloads": dict(autoloads),
                "gd_scripts_count": len(gd_files),
                "gd_scripts": gd_files[:60],
                "tscn_scenes": tscn_files[:30],
            }

        if action == "scene_tree":
            target = self._safe_path(rel_path)
            if not target.is_file():
                return {"ok": False, "error": f"Scene file not found: {rel_path}"}
            txt = target.read_text(encoding="utf-8", errors="replace")
            nodes = re.findall(r'^\[node\s+([^\]]+)\]', txt, flags=re.MULTILINE)
            ext_res = re.findall(r'^\[ext_resource\s+([^\]]+)\]', txt, flags=re.MULTILINE)
            return {
                "ok": True,
                "path": rel_path,
                "ext_resources_count": len(ext_res),
                "nodes": nodes[:80],
            }

        return {"ok": False, "error": f"Unknown godot_mcp_inspect action: {action}"}

    # ── 4. Real Godot 4.8 Import, Smoke & 4-Screenshot Visual Audit ──────────

    def run_godot_import(self, timeout_s: int = 240) -> dict[str, Any]:
        godot_bin = shutil.which("godot")
        if not godot_bin:
            return {"ok": False, "error": "godot binary not found in PATH", "errors": ["godot missing"]}
        if not (self.proj_dir / "project.godot").is_file():
            return {"ok": False, "error": "project.godot does not exist yet", "errors": ["project.godot missing"]}

        env = os.environ.copy()
        env["LIBGL_ALWAYS_SOFTWARE"] = "1"
        proc = subprocess.run(
            [godot_bin, "--headless", "--path", str(self.proj_dir), "--import", "--quit"],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
            env=env,
        )
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        errors = [
            ln.strip()[:220]
            for ln in combined.splitlines()
            if any(pat in ln for pat in GODOT_ERROR_PATTERNS)
        ]
        return {
            "ok": proc.returncode == 0 and len(errors) == 0,
            "returncode": proc.returncode,
            "errors": errors[:20],
            "log_tail": "\n".join(combined.splitlines()[-25:]),
        }

    def run_godot_smoke(self, frames: int = 120, timeout_s: int = 120) -> dict[str, Any]:
        godot_bin = shutil.which("godot")
        if not godot_bin:
            return {"ok": False, "error": "godot binary not found in PATH", "errors": ["godot missing"]}
        if not (self.proj_dir / "project.godot").is_file():
            return {"ok": False, "error": "project.godot does not exist yet", "errors": ["project.godot missing"]}

        xvfb = shutil.which("xvfb-run")
        env = os.environ.copy()
        env["SK_SMOKE_TEST"] = "1"
        env["SK_AUTOPLAY"] = "1"
        env["SK_SCREENSHOT_AUDIT"] = "0"
        env["SK_WALKTHROUGH"] = "0"
        env["SK_LOCALE"] = "en"
        env["LIBGL_ALWAYS_SOFTWARE"] = "1"

        cmd = [
            godot_bin,
            "--path",
            str(self.proj_dir),
            "--rendering-driver",
            "opengl3",
            "--quit-after",
            str(max(30, int(frames))),
        ]
        if xvfb:
            cmd = [xvfb, "-a", "-s", "-screen 0 1280x720x24"] + cmd
        else:
            cmd = [godot_bin, "--headless", "--path", str(self.proj_dir), "--quit-after", str(max(30, int(frames)))]

        rc, combined = self._run_with_killpg(cmd, env, timeout_s)

        errors: list[str] = []
        telemetry: dict[str, Any] = {}
        for ln in combined.splitlines():
            if any(pat in ln for pat in GODOT_ERROR_PATTERNS):
                errors.append(ln.strip()[:220])
            if "SK_TELEMETRY_JSON:" in ln:
                try:
                    telemetry = json.loads(ln.split("SK_TELEMETRY_JSON:", 1)[1].strip())
                except Exception:
                    pass

        return {
            "ok": rc == 0 and len(errors) == 0,
            "returncode": rc,
            "errors": errors[:20],
            "telemetry": telemetry,
            "log_tail": "\n".join(combined.splitlines()[-25:]),
        }

    @staticmethod
    def _run_with_killpg(cmd: list[str], env: dict[str, str], timeout_s: int) -> tuple[int, str]:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            start_new_session=True,
        )
        try:
            out, err = proc.communicate(timeout=timeout_s)
            return proc.returncode, (out or "") + "\n" + (err or "")
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                proc.kill()
            try:
                out, err = proc.communicate(timeout=5)
            except Exception:
                out, err = "", ""
            return -1, (out or "") + "\n" + (err or "") + f"\nTIMEOUT after {timeout_s}s"

    def capture_visual_audit(self, timeout_s: int = 75) -> dict[str, Any]:
        godot_bin = shutil.which("godot")
        if not godot_bin:
            return {"ok": False, "all_valid": False, "errors": ["godot binary missing"], "files": {}}

        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        for fn in REQUIRED_AUDIT_SCREENSHOTS:
            fp = self.screenshots_dir / fn
            if fp.exists():
                fp.unlink(missing_ok=True)

        xvfb = shutil.which("xvfb-run")
        env = os.environ.copy()
        env["SK_SCREENSHOT_AUDIT"] = "1"
        env["SK_AUTOPLAY"] = "1"
        env["SK_SMOKE_TEST"] = "0"
        env["SK_WALKTHROUGH"] = "0"
        env["SK_SCREENSHOT_DIR"] = str(self.screenshots_dir)
        env["LIBGL_ALWAYS_SOFTWARE"] = "1"

        cmd = [godot_bin, "--path", str(self.proj_dir), "--rendering-driver", "opengl3", "--resolution", "1280x720"]
        if xvfb:
            cmd = [xvfb, "-a", "-s", "-screen 0 1280x720x24"] + cmd
        else:
            cmd = [godot_bin, "--headless", "--path", str(self.proj_dir), "--quit-after", "180"]

        rc, combined = self._run_with_killpg(cmd, env, timeout_s)

        errors: list[str] = []
        telemetry: dict[str, Any] = {}
        for ln in combined.splitlines():
            if any(pat in ln for pat in GODOT_ERROR_PATTERNS):
                errors.append(ln.strip()[:220])
            if "SK_TELEMETRY_JSON:" in ln:
                try:
                    telemetry = json.loads(ln.split("SK_TELEMETRY_JSON:", 1)[1].strip())
                except Exception:
                    pass

        files_info: dict[str, Any] = {}
        hashes: set[str] = set()
        all_valid = True
        for fn in REQUIRED_AUDIT_SCREENSHOTS:
            fp = self.screenshots_dir / fn
            w, h = _png_dimensions(fp)
            kb = round(fp.stat().st_size / 1024.0, 1) if fp.is_file() else 0.0
            sha = hashlib.sha256(fp.read_bytes()).hexdigest()[:16] if fp.is_file() else ""
            if sha:
                hashes.add(sha)
            valid = fp.is_file() and w == 1280 and h == 720 and kb >= 8.0
            if not valid:
                all_valid = False
            files_info[fn] = {"exists": fp.is_file(), "width": w, "height": h, "size_kb": kb, "sha16": sha, "valid": valid}

        all_distinct = len(hashes) == len(REQUIRED_AUDIT_SCREENSHOTS)
        if all_valid and not all_distinct:
            errors.append(
                f"DUPLICATE_SCREENSHOTS: Only {len(hashes)}/4 audit screenshots are visually distinct "
                "(identical PNG bytes across states). Ensure AuditRunner switches states/cameras/UI and awaits >= 12 process_frame ticks before each save_png()."
            )

        return {
            "ok": rc == 0 and len(errors) == 0 and all_valid and all_distinct,
            "all_valid": all_valid,
            "all_distinct": all_distinct,
            "distinct_count": len(hashes),
            "returncode": rc,
            "files": files_info,
            "errors": errors[:20],
            "telemetry": telemetry,
            "log_tail": "\n".join(combined.splitlines()[-25:]),
        }

    # ── Tool Dispatcher & Schema for OpenAI/NIM/Gemini Tool Calling ──────────

    def get_openai_tool_schemas(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "list_files",
                    "description": "List files inside the sandboxed godot_project/ directory.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "rel_dir": {"type": "string", "description": "Relative directory path (default '.')"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": "Read lines from a text/JSON/GDScript/TSCN file inside godot_project/.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "rel_path": {"type": "string"},
                            "start_line": {"type": "integer", "default": 1},
                            "max_lines": {"type": "integer", "default": 250},
                        },
                        "required": ["rel_path"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "write_file",
                    "description": "Create or overwrite a file inside godot_project/ (BoxMesh is strictly forbidden).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "rel_path": {"type": "string"},
                            "content": {"type": "string"},
                        },
                        "required": ["rel_path", "content"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "write_files_batch",
                    "description": "Create or overwrite multiple files in godot_project/ in ONE turn to save API calls (BoxMesh & gameplay queue_free forbidden).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "files": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "rel_path": {"type": "string"},
                                        "content": {"type": "string"},
                                    },
                                    "required": ["rel_path", "content"],
                                },
                            },
                        },
                        "required": ["files"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "patch_file",
                    "description": "Replace an exact substring inside an existing file in godot_project/.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "rel_path": {"type": "string"},
                            "old_text": {"type": "string"},
                            "new_text": {"type": "string"},
                        },
                        "required": ["rel_path", "old_text", "new_text"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "inspect_glb_bounds",
                    "description": "Inspect a .glb 3D model's exact AABB bounds (width_x, height_y, length_z), center, and node names.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "rel_path": {"type": "string"},
                        },
                        "required": ["rel_path"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "godot_mcp_inspect",
                    "description": "Inspect Godot project structure, autoloads, scripts, or .tscn scene tree via Godot MCP bridge.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "action": {"type": "string", "enum": ["project_info", "scene_tree"]},
                            "rel_path": {"type": "string", "default": ""},
                        },
                        "required": ["action"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_godot_import",
                    "description": "Run `godot --headless --import --quit` to verify resources and parse scripts.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_godot_smoke",
                    "description": "Run Godot under Xvfb in smoke-test mode for N frames and return errors + telemetry.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "frames": {"type": "integer", "default": 120},
                        },
                    },
                },
            },
        ]

    def execute_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "list_files":
                return self.list_files(str(arguments.get("rel_dir", ".")))
            if name == "read_file":
                return self.read_file(
                    str(arguments["rel_path"]),
                    int(arguments.get("start_line", 1)),
                    int(arguments.get("max_lines", 250)),
                )
            if name == "write_file":
                return self.write_file(str(arguments["rel_path"]), str(arguments["content"]))
            if name == "write_files_batch":
                entries = arguments.get("files") or []
                results = []
                written = []
                all_ok = True
                for item in entries:
                    if not isinstance(item, dict):
                        continue
                    r = self.write_file(str(item.get("rel_path", "")), str(item.get("content", "")))
                    results.append(r)
                    if r.get("ok"):
                        written.append(str(r.get("path", "")))
                    else:
                        all_ok = False
                return {"ok": all_ok, "written": written, "count": len(written), "results": results}
            if name == "patch_file":
                return self.patch_file(
                    str(arguments["rel_path"]),
                    str(arguments["old_text"]),
                    str(arguments["new_text"]),
                )
            if name == "inspect_glb_bounds":
                return self.inspect_glb_bounds(str(arguments["rel_path"]))
            if name == "godot_mcp_inspect":
                return self.godot_mcp_inspect(
                    str(arguments.get("action", "project_info")),
                    str(arguments.get("rel_path", "")),
                )
            if name == "run_godot_import":
                return self.run_godot_import()
            if name == "run_godot_smoke":
                return self.run_godot_smoke(int(arguments.get("frames", 120)))
            # Graceful alias for minor LLM tool-name slips (e.g. WriteFilesBatchFiles)
            if "write" in name.lower():
                if isinstance(arguments.get("files"), list):
                    return self.execute_tool("write_files_batch", arguments)
                if "rel_path" in arguments and "content" in arguments:
                    return self.write_file(str(arguments["rel_path"]), str(arguments["content"]))
            return {"ok": False, "error": f"Unknown tool: {name}"}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    @staticmethod
    def self_test() -> dict[str, Any]:
        """Run isolated sandbox self-test of all Tool Belt primitives & Godot MCP bridge."""
        tmp = Path(tempfile.mkdtemp(prefix="sk_v7_toolbelt_test_"))
        try:
            belt = AgentToolBelt(tmp / "godot_project", tmp / "screenshots")
            w = belt.write_file("data/probe.json", json.dumps({"ok": True, "v": 7}))
            r = belt.read_file("data/probe.json")
            p = belt.patch_file("data/probe.json", '"v": 7', '"v": 70')
            lf = belt.list_files(".")
            mcp = belt.godot_mcp_inspect("project_info")

            # Verify sandbox path traversal protection
            traversal_blocked = False
            try:
                belt.read_file("../escape.txt")
            except PermissionError:
                traversal_blocked = True

            ok = (
                w.get("ok") is True
                and r.get("ok") is True
                and p.get("ok") is True
                and "data/probe.json" in lf.get("files", [])
                and mcp.get("ok") is True
                and traversal_blocked
            )
            return {
                "component": "agent_tools_and_godot_mcp",
                "status": "PASS" if ok else "FAIL",
                "write_read_patch_ok": w.get("ok") and r.get("ok") and p.get("ok"),
                "sandbox_traversal_blocked": traversal_blocked,
                "godot_mcp_cached": mcp.get("mcp_cached", False),
                "godot_mcp_entries": mcp.get("mcp_entries", []),
            }
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
