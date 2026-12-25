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
    "Can't run project",
    "no main scene defined",
    "Couldn't load project",
    "Project file version",
    "Parse Error",
    "Could not parse global class",
    "Failed loading resource",
    "Failed to instantiate",
    "Cannot load source code",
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

    @staticmethod
    def _validate_godot_file_content(
        target: Path,
        content: str,
        *,
        is_patch_snippet: bool = False,
        proj_dir: Path | None = None,
    ) -> str | None:
        """Generic Godot 4.8 GDScript 2.0, scene, and config INI guardrails (zero genre hardcoding)."""
        if target.name == "project.godot":
            lines = content.splitlines()
            section = ""
            top_has_cfg_ver = False
            has_run_main_scene = False
            has_gl_desktop = False
            has_gl_mobile = False
            autoload_keys: set[str] = set()
            for raw in lines:
                s = raw.strip()
                if not s or s.startswith(";"):
                    continue
                if s.startswith("[") and s.endswith("]"):
                    section = s[1:-1].strip()
                    if section in ("project", "export_presets", "rendering/renderer", "rendering/renderer/mobile", "window/size", "window/stretch"):
                        return (
                            f"REJECTED: Invalid Godot 4.8 section `[{section}]` in project.godot. "
                            "Use top-level `config_version=5`, `[application]` (`run/main_scene=...`), "
                            "`[display]` (`window/size/viewport_width=1280`, `window/size/viewport_height=720`, "
                            "`window/stretch/mode=\"canvas_items\"`, `window/stretch/aspect=\"expand\"`), "
                            "`[rendering]` (`renderer/rendering_method=\"gl_compatibility\"`, `renderer/rendering_method.mobile=\"gl_compatibility\"`), "
                            "and `[autoload]` (put ALL autoloads including `AuditRunner` here — NEVER under `[export_presets]`)."
                        )
                    continue
                if "=" in s:
                    k, v = s.split("=", 1)
                    key = k.strip()
                    if section == "" and key == "config_version" and v.strip() == "5":
                        top_has_cfg_ver = True
                    elif section == "application" and key == "main_scene":
                        return "REJECTED: Use `run/main_scene=\"res://...\"` (not `main_scene=`) under `[application]` in project.godot."
                    elif section == "application" and key == "run/main_scene" and "res://" in v:
                        has_run_main_scene = True
                    elif section == "rendering" and key == "renderer/rendering_method" and "gl_compatibility" in v:
                        has_gl_desktop = True
                    elif section == "rendering" and key == "renderer/rendering_method.mobile" and "gl_compatibility" in v:
                        has_gl_mobile = True
                    elif section == "autoload":
                        if key in autoload_keys:
                            return f"REJECTED: Duplicate autoload key `{key}` in project.godot [autoload] section."
                        autoload_keys.add(key)
                    elif v.strip().startswith('"*res://'):
                        return f"REJECTED: Autoload `{key}` was placed inside `[{section}]` instead of `[autoload]` in project.godot!"
            if not top_has_cfg_ver:
                return "REJECTED: project.godot MUST start with top-level `config_version=5` before any `[section]` header."
            if not has_run_main_scene:
                return "REJECTED: project.godot `[application]` MUST define `run/main_scene=\"res://...\"`."
            if not (has_gl_desktop and has_gl_mobile):
                return (
                    "REJECTED: project.godot `[rendering]` MUST contain exact lines (no spaces around =): "
                    "`renderer/rendering_method=\"gl_compatibility\"` and `renderer/rendering_method.mobile=\"gl_compatibility\"`."
                )
            if 'rendering_method.mobile="gl_compatibility"' not in content:
                return 'REJECTED: Remove spaces around `=` in project.godot: write exact line `renderer/rendering_method.mobile="gl_compatibility"`.'
            return None

        if target.name == "export_presets.cfg":
            if "[export_presets]" in content or "[export_preset/" in content:
                return (
                    "REJECTED: Invalid Godot 4.8 export_presets.cfg format. Use `[preset.0]` (`name=\"Android\"`, `platform=\"Android\"`) "
                    "and `[preset.0.options]` (`architectures/arm64-v8a=true`, `architectures/armeabi-v7a=false`)."
                )
            if "[preset.0]" not in content or 'platform="Android"' not in content:
                return "REJECTED: export_presets.cfg MUST include `[preset.0]` with `name=\"Android\"` and `platform=\"Android\"`."
            if "architectures/arm64-v8a=true" not in content:
                return "REJECTED: export_presets.cfg `[preset.0.options]` MUST set `architectures/arm64-v8a=true` and `architectures/armeabi-v7a=false`."
            return None

        ext = target.suffix.lower()
        if ext == ".tscn":
            if re.search(r"\bBoxMesh\b", content):
                return "REJECTED: BoxMesh is forbidden in .tscn scenes. Instance real .glb models from res://assets/models/."
            if re.search(r'ExtResource\(\s*"res://', content):
                return 'REJECTED: Pass a short resource ID to ExtResource(...) that matches an ext_resource header entry, never a res:// path string.'
            node_types = (
                "Node", "Node2D", "Node3D", "Camera3D", "DirectionalLight3D",
                "OmniLight3D", "SpotLight3D", "WorldEnvironment", "CanvasLayer",
                "Control", "Panel", "Label", "Button", "AudioStreamPlayer",
                "AudioStreamPlayer3D", "MeshInstance3D", "MultiMeshInstance3D",
            )
            sub_node_rx = re.compile(r'^\s*\[sub_resource\s+[^\]]*type="(' + "|".join(node_types) + r')"', re.MULTILINE)
            m_sn = sub_node_rx.search(content)
            if m_sn:
                return f"REJECTED: `{m_sn.group(1)}` is a Scene Node, NOT a Resource — declare it as a scene node entry, never a sub_resource entry!"
            if re.search(r'type\s*=\s*"ProceduralSky"', content):
                return 'REJECTED: ProceduralSky is Godot 3 syntax. In Godot 4.8 use a Sky resource with sky_material referencing ProceduralSkyMaterial, and assign sky = SubResource(...) on Environment.'
            if re.search(r"^\s*background_sky\s*=", content, flags=re.MULTILINE):
                return "REJECTED: background_sky is Godot 3 syntax. In Godot 4.8 use sky = SubResource(...) on Environment."
            if re.search(r"^\s*groups\s*=", content, flags=re.MULTILINE):
                return 'REJECTED: In Godot 4.8 .tscn files, put groups=["..."] on the node header line, never as a body property line.'
            if re.search(r"^\s*shadow_atlas_size\s*=", content, flags=re.MULTILINE):
                return "REJECTED: `shadow_atlas_size` is NOT a valid node property on DirectionalLight3D/nodes in Godot 4.8! Remove it (configure positional_shadow_atlas_size on Viewport in code if needed)."
            script_ids = {
                m.group(1)
                for m in re.finditer(r'^\[ext_resource\s+[^\]]*type="Script"[^\]]*id="([^"]+)"', content, flags=re.MULTILINE)
            }
            for m_prop in re.finditer(r'^([A-Za-z0-9_]+)\s*=\s*ExtResource\("([^"]+)"\)', content, flags=re.MULTILINE):
                prop_name, rid = m_prop.group(1), m_prop.group(2)
                if rid in script_ids and prop_name != "script":
                    return f'REJECTED: Script resource `{rid}` was assigned to `{prop_name} = ExtResource("{rid}")` — attach scripts strictly via `script = ExtResource("{rid}")`!'
            for m_ext in re.finditer(r'^\[ext_resource\s+[^\]]*path="(res://[^"]+)"[^\]]*\]', content, flags=re.MULTILINE):
                header_ln = m_ext.group(0)
                rpath = m_ext.group(1)
                if rpath.lower().endswith((".glb", ".gltf")) and re.search(r'type\s*=\s*"(?:Mesh|ArrayMesh)"', header_ln):
                    return (
                        f"REJECTED: `{rpath}` is an imported 3D scene (.glb/.gltf), NOT a Mesh resource! "
                        "In Godot 4.8, declare it as `type=\"PackedScene\"` and instance it on a Node3D (or use load(...).instantiate() + add_child() in GDScript)."
                    )
                rel_r = rpath[len("res://"):]
                if proj_dir is not None and (rel_r.startswith("assets/") or rel_r.endswith(".tres")) and not (proj_dir / rel_r).is_file():
                    return f"REJECTED: External resource references non-existent file `{rpath}`. Verify exact path from the grouped asset tree before writing the scene."
            declared_ext_ids = {
                m.group(1) for m in re.finditer(r'^\[ext_resource\s+[^\]]*id="([^"]+)"', content, flags=re.MULTILINE)
            }
            declared_sub_ids = {
                m.group(1) for m in re.finditer(r'^\[sub_resource\s+[^\]]*id="([^"]+)"', content, flags=re.MULTILINE)
            }
            for ref_id in re.findall(r'ExtResource\("([^"]+)"\)', content):
                if ref_id not in declared_ext_ids:
                    return f'REJECTED: Undeclared ExtResource("{ref_id}") in .tscn — declare its external resource header with id="{ref_id}" first!'
            for ref_id in re.findall(r'SubResource\("([^"]+)"\)', content):
                if ref_id not in declared_sub_ids:
                    return f'REJECTED: Undeclared SubResource("{ref_id}") in .tscn — declare its sub_resource header with id="{ref_id}" first!'
            if re.search(r"^\s*instance\s*=\s*ExtResource\(", content, flags=re.MULTILINE):
                return 'REJECTED: In Godot 4.8 .tscn files, instance=ExtResource("id") MUST be placed on the node header line (WITHOUT type="..."), NEVER as a body property line (Godot ignores it and spawns an empty invisible Node3D!).'
            for m_node in re.finditer(r'^\[node\s+[^\]]+\]', content, flags=re.MULTILINE):
                nh = m_node.group(0)
                if re.search(r'\s=\s|="\s|\s="', nh):
                    return f'REJECTED: Spaces around `=` inside node header `{nh}` crash Godot 4.8 _parse_node_tag! Write `attr="val"` / `instance=ExtResource("id")` with NO spaces around `=`.'
                if re.search(r'\btype="', nh) and re.search(r'\binstance=', nh):
                    return f'REJECTED: Node header `{nh}` specifies BOTH `type=` and `instance=`. In Godot 4.8, instanced scenes must omit `type=`!'
                if re.search(r'\bscript=', nh):
                    return f'REJECTED: Move `script=ExtResource(...)` OUT of node header `{nh}` and onto its own property line in the node body!'
            sub_types = {
                m.group(2): m.group(1)
                for m in re.finditer(r'^\[sub_resource\s+[^\]]*type="([^"]+)"[^\]]*id="([^"]+)"', content, flags=re.MULTILINE)
            }
            for m_env in re.finditer(r'\[sub_resource\s+[^\]]*type="Environment"[^\]]*\]([\s\S]*?)(?:\n\[|\Z)', content):
                env_body = m_env.group(1)
                if re.search(r"^\s*sky_material\s*=", env_body, flags=re.MULTILINE):
                    return 'REJECTED: Environment has NO sky_material property in Godot 4.8 — wrap ProceduralSkyMaterial inside a separate Sky sub_resource (with sky_material = SubResource(...)), then assign sky = SubResource("<sky_id>") and background_mode = 2 on Environment!'
                m_sky = re.search(r'^\s*sky\s*=\s*SubResource\("([^"]+)"\)', env_body, flags=re.MULTILINE)
                if m_sky:
                    sid = m_sky.group(1)
                    if sub_types.get(sid) and sub_types.get(sid) != "Sky":
                        return f'REJECTED: Environment sky = SubResource("{sid}") points to `{sub_types.get(sid)}`, NOT `Sky`! Wrap ProceduralSkyMaterial inside a `type="Sky"` sub_resource first!'
                    if not re.search(r"^\s*background_mode\s*=\s*2\b", env_body, flags=re.MULTILINE):
                        return 'REJECTED: Environment defines sky = SubResource(...) without `background_mode = 2` (BG_SKY) — Godot will ignore the sky and render flat #4D4D4D gray! Add `background_mode = 2` inside the Environment sub_resource.'
            return None
        if ext == ".tres":
            if re.search(r'type\s*=\s*"ProceduralSky"|^\s*background_sky\s*=', content, flags=re.MULTILINE):
                return "REJECTED: ProceduralSky/background_sky is Godot 3 syntax. Use Sky + sky_material + sky = SubResource(...)."
            declared_ext_ids = {
                m.group(1) for m in re.finditer(r'^\[ext_resource\s+[^\]]*id="([^"]+)"', content, flags=re.MULTILINE)
            }
            declared_sub_ids = {
                m.group(1) for m in re.finditer(r'^\[sub_resource\s+[^\]]*id="([^"]+)"', content, flags=re.MULTILINE)
            }
            for ref_id in re.findall(r'ExtResource\("([^"]+)"\)', content):
                if ref_id not in declared_ext_ids:
                    return f'REJECTED: Undeclared ExtResource("{ref_id}") in .tres!'
            for ref_id in re.findall(r'SubResource\("([^"]+)"\)', content):
                if ref_id not in declared_sub_ids:
                    return f'REJECTED: Undeclared SubResource("{ref_id}") in .tres!'
            if "[resource]" not in content and not declared_sub_ids:
                return "REJECTED: Incomplete .tres file — missing resource section."
            return None
        if ext != ".gd":
            return None

        code_lines = [
            ln for ln in content.splitlines()
            if not ln.lstrip().startswith("#")
        ]
        code_only = "\n".join(code_lines)
        code_no_strings = re.sub(r'"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', '""', code_only)
        # Strip inline # comments before checking keywords
        code_kw = "\n".join(ln.split("#", 1)[0] for ln in code_no_strings.splitlines())

        if proj_dir is not None:
            pg_fp = proj_dir / "project.godot"
            if pg_fp.is_file():
                pg_txt = pg_fp.read_text(encoding="utf-8", errors="replace")
                autoload_names = set(re.findall(r'^([A-Za-z0-9_]+)="\*?res://[^"]+"', pg_txt, flags=re.MULTILINE))
                m_cn = re.search(r"^class_name\s+([A-Za-z_][A-Za-z0-9_]*)", code_only, flags=re.MULTILINE)
                if m_cn and m_cn.group(1) in autoload_names:
                    return f'REJECTED: `class_name {m_cn.group(1)}` hides the autoload singleton `{m_cn.group(1)}` declared in project.godot! Remove `class_name` from autoload scripts.'

        if "BoxMesh" in code_only:
            return "REJECTED: BoxMesh is forbidden in GDScript. Load real .glb models from res://assets/models/."
        if "queue_free(" in code_only:
            return "REJECTED: queue_free() is forbidden in runtime gameplay scripts (mobile GC lock). Hide/deactivate pooled nodes (visible = false; set_process(false)) instead."
        if re.search(r"\b(?:True|False|None)\b", code_kw):
            return "REJECTED: Python literals True/False/None are invalid in GDScript 2.0 — use lowercase true, false, null."
        if re.search(r"\b(?:vp|viewport|get_viewport\(\))\s*\.\s*(?:get_environment\s*\(|environment\b)", code_kw):
            return "REJECTED: Viewport/Window has NO get_environment() or .environment property in Godot 4.8. Locate the WorldEnvironment node via find_child(\"WorldEnvironment\", true, false) and update its .environment property."
        if re.search(r"\.shadow_atlas_size\s*=", code_kw):
            return "REJECTED: Viewport/Window has NO `shadow_atlas_size` property in Godot 4.8 — use `positional_shadow_atlas_size` instead!"
        if re.search(r"\.fog_color\s*=", code_kw):
            return "REJECTED: Environment has NO `fog_color` property in Godot 4.8 — use `fog_light_color` instead!"
        if re.search(r"\bdir[a-z0-9_]*\s*\.\s*close\s*\(", code_kw, flags=re.IGNORECASE):
            return "REJECTED: DirAccess has NO `.close()` method in Godot 4.8 (it closes automatically when out of scope)! Remove `.close()`."
        if re.search(r"\.fog_depth\s*=", code_kw):
            return "REJECTED: Environment has NO `fog_depth` property in Godot 4.8 — use `fog_density` (and `fog_depth_begin`/`fog_depth_end` if needed)!"
        if re.search(r"\b[a-z0-9_]*(?:lbl|label|title|btn|button)[a-z0-9_]*\s*\.\s*font\s*=(?!=)", code_kw, flags=re.IGNORECASE):
            return 'REJECTED: Label/Button/Control has NO `.font` property in Godot 4.8 — use `add_theme_font_override("font", font_obj)` (or `LabelSettings.font`)!'
        if re.search(r"\b[a-z0-9_]*font[a-z0-9_]*\s*\.\s*size\s*=(?!=)", code_kw, flags=re.IGNORECASE):
            return 'REJECTED: FontFile has NO `.size` property in Godot 4.8 — use `add_theme_font_size_override("font_size", px)` on the Control!'
        if re.search(r"get_texture\s*\(\s*\)\s*\.\s*get_data\s*\(", code_kw):
            return "REJECTED: ViewportTexture.get_data() is Godot 3 syntax. In Godot 4.8 use get_texture().get_image()."
        if re.search(r"\bfunc\s+tr\s*\(", code_only):
            return "REJECTED: Overriding native Object.tr() breaks GDScript 2.0 parsing in Godot 4.8. Rename the method to translate_key() or t()."
        if "RenderingServer.viewport_set_shadow_atlas_size(" in code_only:
            return "REJECTED: RenderingServer.viewport_set_shadow_atlas_size() is invalid static usage in Godot 4.8. Use get_viewport().positional_shadow_atlas_size instead."
        if "RenderingServer.environment_use_sky_fog" in code_only:
            return "REJECTED: RenderingServer.environment_use_sky_fog does not exist in Godot 4.8. Configure sky/fog on WorldEnvironment.environment."
        if re.search(r"\b(?:bgm|sfx|audio|music|voice|sound)[a-z0-9_]*player[a-z0-9_]*\s*\.\s*loop\s*=(?!=)", code_kw, flags=re.IGNORECASE):
            return "REJECTED: AudioStreamPlayer has NO `.loop` property in Godot 4.8! Set `stream.loop = true` on `AudioStreamOggVorbis` (or `loop_mode` on `AudioStreamWAV`) before playing."
        if re.search(r"\.\s*uv1_scale\s*=\s*Vector2\s*\(", code_kw):
            return "REJECTED: BaseMaterial3D/StandardMaterial3D `.uv1_scale` requires `Vector3(x, y, 1.0)` in Godot 4.8, NOT `Vector2(...)`!"
        if re.search(r"\b(?:ssao_enabled|ssr_enabled|sdfgi_enabled)\s*=\s*true\b", code_only):
            return "REJECTED: Heavy post-FX (SSAO/SSR/SDFGI) are forbidden under gl_compatibility mobile 60 FPS lock. Set them to false."
        if re.search(r"(?<![.\w])set_input_as_handled\s*\(", code_only):
            return "REJECTED: Call get_viewport().set_input_as_handled(), not bare set_input_as_handled()."

        if not is_patch_snippet:
            seen_body_decl = False
            for ln in code_lines:
                stripped = ln.strip()
                if not stripped:
                    continue
                if re.match(r"^(?:var|const|signal|enum|class|static\s+func|func)\b", stripped):
                    seen_body_decl = True
                if re.match(r"^class_name\b", stripped):
                    if ln != ln.lstrip() or seen_body_decl:
                        return "REJECTED: class_name MUST appear unindented at the very top of the .gd file (never inside a class body or after var/const/func)."
                elif re.search(r"\bclass_name\s+[A-Za-z_]", stripped) and not stripped.startswith(('"', "'")):
                    if re.match(r"^\s+class_name\b", ln):
                        return "REJECTED: class_name MUST appear unindented at the very top of the .gd file (never inside an inner class)."
        return None

    @staticmethod
    def _extract_godot_errors_with_context(combined: str, limit: int = 24) -> list[str]:
        """Extract Godot errors while keeping the immediately following `at: res://...:LINE` line."""
        lines = combined.splitlines()
        out: list[str] = []
        i = 0
        while i < len(lines) and len(out) < limit:
            ln = lines[i]
            if any(pat in ln for pat in GODOT_ERROR_PATTERNS):
                msg = ln.strip()[:220]
                if i + 1 < len(lines) and lines[i + 1].lstrip().startswith("at:"):
                    msg = f"{msg} [{lines[i + 1].strip()[:140]}]"
                    i += 1
                if msg not in out:
                    out.append(msg)
            i += 1
        return out

    def _quick_gd_check(self, rel_posix: str, timeout_s: int = 12) -> dict[str, Any]:
        """Run fast `godot --headless --check-only -s res://<file>` for instant file:line syntax feedback."""
        godot_bin = shutil.which("godot")
        if not godot_bin or not (self.proj_dir / "project.godot").is_file():
            return {}
        try:
            rc, combined = self._run_with_killpg(
                [godot_bin, "--headless", "--path", str(self.proj_dir), "--check-only", "-s", f"res://{rel_posix}"],
                os.environ.copy(),
                timeout_s,
            )
            errs = self._extract_godot_errors_with_context(combined, limit=6)
            return {
                "godot_syntax_ok": rc == 0 and len(errs) == 0,
                "godot_syntax_errors": errs,
            }
        except Exception:
            return {}

    def write_file(self, rel_path: str, content: str) -> dict[str, Any]:
        target = self._safe_path(rel_path)
        validation_err = self._validate_godot_file_content(target, content, is_patch_snippet=False, proj_dir=self.proj_dir)
        if validation_err:
            return {"ok": False, "error": validation_err}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        rel_posix = target.relative_to(self.proj_dir).as_posix()
        resp: dict[str, Any] = {
            "ok": True,
            "path": rel_posix,
            "bytes": len(content.encode("utf-8")),
            "lines": len(content.splitlines()),
        }
        if target.suffix.lower() == ".gd":
            resp.update(self._quick_gd_check(rel_posix))
        return resp

    def patch_file(self, rel_path: str, old_text: str, new_text: str) -> dict[str, Any]:
        target = self._safe_path(rel_path)
        if not target.is_file():
            return {"ok": False, "error": f"File not found for patch: {rel_path}"}
        current = target.read_text(encoding="utf-8")
        if old_text in current:
            updated = current.replace(old_text, new_text, 1)
        else:
            # Unique whitespace-normalized line-block fallback (handles tabs vs spaces drift safely)
            cur_lines = current.splitlines(keepends=True)
            old_lines = [ln.strip() for ln in old_text.splitlines()]
            while old_lines and old_lines[0] == "":
                old_lines.pop(0)
            while old_lines and old_lines[-1] == "":
                old_lines.pop()
            matches: list[int] = []
            if old_lines:
                k = len(old_lines)
                for idx in range(len(cur_lines) - k + 1):
                    if [cur_lines[idx + j].strip() for j in range(k)] == old_lines:
                        matches.append(idx)
            if len(matches) == 1:
                m_idx = matches[0]
                replacement = new_text if (new_text.endswith("\n") or not cur_lines[m_idx + len(old_lines) - 1].endswith("\n")) else (new_text + "\n")
                updated = "".join(cur_lines[:m_idx]) + replacement + "".join(cur_lines[m_idx + len(old_lines):])
            else:
                return {
                    "ok": False,
                    "error": (
                        f"old_text not found in {rel_path}; STOP guessing — call read_file on the exact lines "
                        "or use write_file with the complete corrected file."
                    ),
                }
        validation_err = self._validate_godot_file_content(target, updated, is_patch_snippet=False, proj_dir=self.proj_dir)
        if validation_err:
            return {"ok": False, "error": validation_err}
        rel_posix = target.relative_to(self.proj_dir).as_posix()
        is_gd = target.suffix.lower() == ".gd"
        before_ok = False
        if is_gd:
            before_chk = self._quick_gd_check(rel_posix)
            before_ok = bool(before_chk.get("godot_syntax_ok", False))
        target.write_text(updated, encoding="utf-8")
        resp: dict[str, Any] = {
            "ok": True,
            "path": rel_posix,
            "bytes": len(updated.encode("utf-8")),
            "lines": len(updated.splitlines()),
        }
        if is_gd:
            after_chk = self._quick_gd_check(rel_posix)
            if before_ok and after_chk and not after_chk.get("godot_syntax_ok", True):
                target.write_text(current, encoding="utf-8")
                return {
                    "ok": False,
                    "reverted": True,
                    "path": rel_posix,
                    "error": (
                        "REVERTED: Your patch introduced GDScript parse error(s) into a previously clean file. "
                        "Original file restored; fix the syntax and retry!"
                    ),
                    "godot_syntax_ok": False,
                    "godot_syntax_errors": after_chk.get("godot_syntax_errors", []),
                }
            resp.update(after_chk)
        return resp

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
        cmd = [godot_bin, "--headless", "--path", str(self.proj_dir), "--import", "--quit"]
        rc, combined = self._run_with_killpg(cmd, env, timeout_s)
        errors = self._extract_godot_errors_with_context(combined, limit=20)
        # Flag any autoload file declared in project.godot that does not exist on disk
        pg_txt = (self.proj_dir / "project.godot").read_text(encoding="utf-8", errors="replace")
        for aname, apath in re.findall(r'^([A-Za-z0-9_]+)="\*?(res://[^"]+)"', pg_txt, flags=re.MULTILINE):
            rel_a = apath[len("res://") :]
            if not (self.proj_dir / rel_a).is_file():
                errors.append(f"MISSING_AUTOLOAD_FILE: `{aname}` points to `{apath}` which does not exist — create it now!")
        if rc == -1:
            errors.append(f"Godot --import timed out after {timeout_s}s")
        return {
            "ok": rc == 0 and len(errors) == 0,
            "returncode": rc,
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

        errors = self._extract_godot_errors_with_context(combined, limit=20)
        telemetry: dict[str, Any] = {}
        for ln in combined.splitlines():
            if "SK_TELEMETRY_JSON:" in ln:
                try:
                    telemetry = json.loads(ln.split("SK_TELEMETRY_JSON:", 1)[1].strip())
                except Exception:
                    pass

        scene_warnings = self._inspect_scene_wiring()
        track_tel = telemetry.get("track") if isinstance(telemetry.get("track"), dict) else {}
        if telemetry and int(track_tel.get("estimated_draw_calls", 0) or 0) <= 0:
            scene_warnings.append(
                "TELEMETRY_ZERO_DRAW_CALLS: SK_TELEMETRY_JSON reported track.estimated_draw_calls=0 "
                "(Mobile Agent Tester requires 1..99 via RenderingServer.get_rendering_info)."
            )

        return {
            "ok": rc == 0 and len(errors) == 0,
            "returncode": rc,
            "errors": errors[:20],
            "scene_warnings": scene_warnings,
            "telemetry": telemetry,
            "log_tail": "\n".join(combined.splitlines()[-25:]),
        }

    @staticmethod
    def _analyze_png_visual(path: Path) -> dict[str, Any]:
        """Compute mean/stddev luminance on a PNG to detect solid flat/blank screens without calling Vision API."""
        if not path.is_file():
            return {"mean_luma": 0.0, "stddev_luma": 0.0, "is_flat": True}
        try:
            from PIL import Image, ImageStat

            with Image.open(path) as img:
                gray = img.convert("L").resize((160, 90))
                st = ImageStat.Stat(gray)
                mean_l = round(float(st.mean[0]), 2)
                std_l = round(float(st.stddev[0]), 2)
                return {"mean_luma": mean_l, "stddev_luma": std_l, "is_flat": std_l < 4.5}
        except Exception:
            kb = path.stat().st_size / 1024.0
            return {"mean_luma": 0.0, "stddev_luma": 0.0, "is_flat": kb < 8.0}

    def _inspect_scene_wiring(self) -> list[str]:
        """Genre-agnostic static check of run/main_scene, lighting nodes, duplicate scripts, and fragile AuditRunner lookups."""
        warnings: list[str] = []
        pg_path = self.proj_dir / "project.godot"
        if not pg_path.is_file():
            return ["MISSING_PROJECT_GODOT: project.godot does not exist."]
        pg_txt = pg_path.read_text(encoding="utf-8", errors="replace")
        m_ms = re.search(r'^run/main_scene="res://([^"]+)"', pg_txt, flags=re.MULTILINE)
        if not m_ms:
            warnings.append('MISSING_MAIN_SCENE: project.godot lacks run/main_scene="res://...".')
            return warnings
        main_rel = m_ms.group(1)
        main_fp = self.proj_dir / main_rel
        if not main_fp.is_file():
            warnings.append(f"MISSING_MAIN_SCENE_FILE: run/main_scene `{main_rel}` does not exist on disk.")
            return warnings

        main_txt = main_fp.read_text(encoding="utf-8", errors="replace")
        main_size = main_fp.stat().st_size

        # Detect stub main scene when a richer scenes/main.tscn exists
        scenes_dir = self.proj_dir / "scenes"
        if main_size < 1000 and scenes_dir.is_dir():
            alt_scenes = [
                f for f in scenes_dir.glob("*.tscn")
                if f != main_fp and f.stat().st_size > max(1500, main_size * 2)
            ]
            if alt_scenes:
                warnings.append(
                    f"STUB_MAIN_SCENE: project.godot points to small `{main_rel}` ({main_size}B) while `{alt_scenes[0].relative_to(self.proj_dir).as_posix()}` ({alt_scenes[0].stat().st_size}B) exists — consolidate into ONE authoritative scenes/main.tscn!"
                )

        # Duplicate script attachment + wrong script property + Godot 3 leftovers in main scene
        ext_map = {
            m.group(2): m.group(1)
            for m in re.finditer(r'^\[ext_resource\s+[^\]]*path="(res://[^"]+)"[^\]]*id="([^"]+)"', main_txt, flags=re.MULTILINE)
        }
        script_ids = {
            m.group(1)
            for m in re.finditer(r'^\[ext_resource\s+[^\]]*type="Script"[^\]]*id="([^"]+)"', main_txt, flags=re.MULTILINE)
        }
        for m_prop in re.finditer(r'^([A-Za-z0-9_]+)\s*=\s*ExtResource\("([^"]+)"\)', main_txt, flags=re.MULTILINE):
            prop_name, rid = m_prop.group(1), m_prop.group(2)
            if rid in script_ids and prop_name != "script":
                warnings.append(
                    f'UNATTACHED_SCRIPT_EXT_RESOURCE: `{main_rel}` assigns script `{rid}` to `{prop_name} = ExtResource("{rid}")` instead of `script = ExtResource("{rid}")` — script will NEVER execute!'
                )
        if re.search(r'type\s*=\s*"ProceduralSky"|^\s*background_sky\s*=', main_txt, flags=re.MULTILINE):
            warnings.append(f"GODOT3_SKY_RESOURCE: `{main_rel}` uses Godot 3 ProceduralSky/background_sky — use Sky + sky_material + sky = SubResource(...).")
        if re.search(r"^\s*groups\s*=", main_txt, flags=re.MULTILINE):
            warnings.append(f'BODY_GROUPS_PROPERTY: `{main_rel}` puts groups= in the node body instead of the node header line.')
        if re.search(r"^\s*instance\s*=\s*ExtResource\(", main_txt, flags=re.MULTILINE):
            warnings.append(f'BODY_INSTANCE_PROPERTY: `{main_rel}` puts instance=ExtResource() in the node body instead of the node header line (creates an empty invisible Node3D!). Move instance=ExtResource("...") into the node header without type="...".')
        sub_types_main = {
            m.group(2): m.group(1)
            for m in re.finditer(r'^\[sub_resource\s+[^\]]*type="([^"]+)"[^\]]*id="([^"]+)"', main_txt, flags=re.MULTILINE)
        }
        for m_env in re.finditer(r'\[sub_resource\s+[^\]]*type="Environment"[^\]]*\]([\s\S]*?)(?:\n\[|\Z)', main_txt):
            eb = m_env.group(1)
            if re.search(r"^\s*sky_material\s*=", eb, flags=re.MULTILINE):
                warnings.append(f"INVALID_ENVIRONMENT_SKY: `{main_rel}` sets sky_material directly on Environment instead of wrapping ProceduralSkyMaterial inside a Sky sub_resource!")
            m_sky = re.search(r'^\s*sky\s*=\s*SubResource\("([^"]+)"\)', eb, flags=re.MULTILINE)
            if m_sky and sub_types_main.get(m_sky.group(1)) not in (None, "Sky"):
                warnings.append(f'INVALID_ENVIRONMENT_SKY: `{main_rel}` assigns `{sub_types_main.get(m_sky.group(1))}` to Environment.sky instead of `Sky`!')
            if m_sky and not re.search(r"^\s*background_mode\s*=\s*2\b", eb, flags=re.MULTILINE):
                warnings.append(f"INVALID_ENVIRONMENT_SKY: `{main_rel}` Environment lacks `background_mode = 2` (BG_SKY) — renders flat #4D4D4D gray!")
        attached_ids = re.findall(r'^script\s*=\s*ExtResource\("([^"]+)"\)', main_txt, flags=re.MULTILINE)
        if len(attached_ids) != len(set(attached_ids)):
            warnings.append(f"DUPLICATE_SCRIPT_ATTACHMENT: `{main_rel}` attaches the same script to multiple nodes — attach MainController ONCE.")

        # Check all ext_resource paths exist on disk + .glb/.gltf NOT typed as Mesh
        for m_ext in re.finditer(r'^\[ext_resource\s+[^\]]*path="(res://[^"]+)"[^\]]*\]', main_txt, flags=re.MULTILINE):
            hdr = m_ext.group(0)
            rpath = m_ext.group(1)
            if rpath.lower().endswith((".glb", ".gltf")) and re.search(r'type\s*=\s*"(?:Mesh|ArrayMesh)"', hdr):
                warnings.append(
                    f'GLB_USED_AS_MESH: `{main_rel}` declares `{rpath}` as Mesh/ArrayMesh — Godot 4.8 imports .glb/.gltf as PackedScene! Use type="PackedScene" + instance on Node3D, or load().instantiate() + add_child() in GDScript.'
                )
            rrel = rpath[len("res://"):]
            if not (self.proj_dir / rrel).is_file():
                warnings.append(f"BROKEN_EXT_RESOURCE: `{main_rel}` references missing `res://{rrel}`.")

        # Detect Camera3D placed at negative Z with identity-like basis (Godot Camera3D looks along -Z, away from origin!)
        m_cam_blk = re.search(r'\[node\s+[^\]]*type="Camera3D"[^\]]*\]([\s\S]*?)(?:\n\[node|\Z)', main_txt)
        if m_cam_blk:
            cam_body = m_cam_blk.group(1)
            m_tr = re.search(r'transform\s*=\s*Transform3D\(([^)]+)\)', cam_body)
            if m_tr:
                nums = [float(x.strip()) for x in m_tr.group(1).split(",") if x.strip()]
                if len(nums) == 12 and nums[8] >= 0.8 and nums[11] < -1.0:
                    warnings.append(
                        f"CAMERA_FACING_AWAY_FROM_ORIGIN: `{main_rel}` places Camera3D at negative z={nums[11]:.2f} facing -Z (away from origin 0,0,0!). Move to positive +Z (e.g. z=6.5) or call camera.look_at(hero_pos, Vector3.UP)!"
                    )

        # Check WorldEnvironment + DirectionalLight3D + Camera3D across main_scene + linked scripts
        combined_main = main_txt
        for eid in set(attached_ids):
            rpath = ext_map.get(eid, "")
            if rpath.startswith("res://"):
                sfp = self.proj_dir / rpath[len("res://"):]
                if sfp.is_file():
                    combined_main += "\n" + sfp.read_text(encoding="utf-8", errors="replace")
        for req_node in ("WorldEnvironment", "DirectionalLight3D", "Camera3D"):
            if req_node not in combined_main:
                warnings.append(
                    f"MISSING_SCENE_LIGHTING_OR_CAMERA: Neither `{main_rel}` nor its attached script creates `{req_node}` — 3D scene will render black/flat!"
                )

        # Detect fragile hardcoded /root/MainController, find_child root trap, camera -Z in code, collapsed UI, & missing CI audit hooks
        scripts_dir = self.proj_dir / "scripts"
        if scripts_dir.is_dir():
            all_gd_txt = ""
            for gdf in scripts_dir.rglob("*.gd"):
                grel = gdf.relative_to(self.proj_dir).as_posix()
                gtxt = gdf.read_text(encoding="utf-8", errors="replace")
                all_gd_txt += "\n" + gtxt
                if '"/root/MainController"' in gtxt or "'/root/MainController'" in gtxt:
                    warnings.append(
                        f"FRAGILE_NODE_LOOKUP: `{grel}` uses hardcoded `/root/MainController` (returns null if child of Main scene). Check current_scene itself FIRST, then find_child() or case-insensitive group lookup."
                    )
                if "SK_SCREENSHOT_AUDIT" in gtxt and 'find_child("MainController"' in gtxt:
                    checks_root = any(
                        tok in gtxt
                        for tok in (
                            'current_scene.name == "MainController"',
                            'scene.name == "MainController"',
                            'current_scene.has_method("set_screen_state")',
                            'scene.has_method("set_screen_state")',
                            'current_scene.has_method("switch_to_state")',
                            'scene.has_method("switch_to_state")',
                        )
                    )
                    if not checks_root:
                        warnings.append(
                            f"FIND_CHILD_ROOT_TRAP: `{grel}` calls current_scene.find_child(\"MainController\") without checking current_scene itself first! Node.find_child() does NOT return self, so if MainController IS the root node it returns null!"
                        )
                if re.search(r"camera_?3?d?\.transform\s*=\s*Transform3D\(\s*Basis\(\)\s*,\s*Vector3\([^,]+,[^,]+,\s*-[1-9]", gtxt) and "look_at(" not in gtxt:
                    warnings.append(
                        f"CAMERA_FACING_AWAY_FROM_ORIGIN: `{grel}` sets Camera3D Transform3D(Basis(), Vector3(..., -z)) with no look_at() — facing AWAY from origin (0,0,0)! Use positive +Z or call look_at(hero_pos, Vector3.UP)."
                    )
                # Detect collapsed Control offset patterns (BOTTOM_WIDE with negative offset_bottom and no offset_top)
                lines_gd = gtxt.splitlines()
                warned_bw = False
                warned_tr = False
                for idx_ln, ln_txt in enumerate(lines_gd):
                    if (not warned_bw) and "set_anchors_preset(Control.PRESET_BOTTOM_WIDE)" in ln_txt:
                        blk = "\n".join(lines_gd[idx_ln : idx_ln + 8])
                        if re.search(r"offset_bottom\s*=\s*-", blk) and "offset_top" not in blk:
                            warnings.append(
                                f"COLLAPSED_UI_CONTROL: `{grel}:{idx_ln + 1}` uses PRESET_BOTTOM_WIDE with negative offset_bottom but no negative offset_top — control collapses to 0px height off-screen! Set offset_top = -180 or use set_anchors_and_offsets_preset()."
                            )
                            warned_bw = True
                    if (not warned_tr) and "set_anchors_preset(Control.PRESET_TOP_RIGHT)" in ln_txt:
                        blk = "\n".join(lines_gd[idx_ln : idx_ln + 8])
                        if re.search(r"offset_right\s*=\s*-", blk) and "offset_left" not in blk and "grow_horizontal" not in blk:
                            warnings.append(
                                f"COLLAPSED_UI_CONTROL: `{grel}:{idx_ln + 1}` uses PRESET_TOP_RIGHT with offset_right=- without offset_left or grow_horizontal — label may clip/collapse! Use set_anchors_and_offsets_preset() or set negative offset_left."
                            )
                            warned_tr = True
            if re.search(r"anchors_preset\s*=\s*15\b[\s\S]{0,160}offset_(?:left|top)\s*=\s*-", main_txt):
                warnings.append(
                    f"FULL_RECT_NEGATIVE_OFFSET: `{main_rel}` puts negative offset_left/offset_top on a FULL_RECT (anchors_preset = 15) Control — keep all 4 offsets 0.0 on FULL_RECT!"
                )
            if re.search(r"^\s*shadow_atlas_size\s*=", main_txt, flags=re.MULTILINE):
                warnings.append(f"INVALID_NODE_PROPERTY: `{main_rel}` sets `shadow_atlas_size` on a node (invalid in Godot 4.8 — remove it!).")
            if (self.proj_dir / "scripts/autoloads/audit_runner.gd").is_file():
                m_auto = re.search(r"\[autoload\]([\s\S]*?)(?:\n\[|\Z)", pg_txt)
                if not (m_auto and "audit_runner.gd" in m_auto.group(1)):
                    warnings.append(
                        'AUDIT_RUNNER_NOT_IN_AUTOLOAD: `scripts/autoloads/audit_runner.gd` exists but is NOT registered inside `[autoload]` of `project.godot`! Add `AuditRunner="*res://scripts/autoloads/audit_runner.gd"` strictly under `[autoload]` (NEVER `[export_presets]`).'
                    )
                ar_txt = (self.proj_dir / "scripts/autoloads/audit_runner.gd").read_text(encoding="utf-8", errors="replace")
                mc_fp = self.proj_dir / "scripts/main_controller.gd"
                if mc_fp.is_file() and "set_screen_state" in ar_txt:
                    mc_txt = mc_fp.read_text(encoding="utf-8", errors="replace")
                    if "func set_screen_state" not in mc_txt:
                        warnings.append(
                            'STATE_METHOD_MISMATCH: `scripts/autoloads/audit_runner.gd` calls `set_screen_state(...)` but `scripts/main_controller.gd` does NOT define `func set_screen_state(state_name)`! Add it to switch BOTH 3D camera framing and UI overlay for "home", "upgrade", "gameplay", "victory".'
                        )
            # Check main scene + attached scripts actually load at least one .glb/.gltf 3D model
            if not re.search(r"\.(?:glb|gltf)\b", combined_main, flags=re.IGNORECASE):
                warnings.append(
                    f"NO_3D_MODELS_IN_MAIN_SCENE: `{main_rel}` and its attached scripts reference ZERO `.glb`/`.gltf` 3D models — viewport will only show empty sky! Instance a real hero `.glb` as `PackedScene` (in node header) plus PBR ground/environment."
                )
            # Check world/track/environment generator scripts are actually wired into main scene or controller
            world_dir = self.proj_dir / "scripts" / "world"
            if world_dir.is_dir():
                world_gens = [
                    p.stem for p in world_dir.glob("*.gd")
                    if any(k in p.stem.lower() for k in ("track", "world", "biome", "environment", "arena", "level"))
                ]
                if world_gens and not any(wg in combined_main for wg in world_gens):
                    warnings.append(
                        f"UNATTACHED_WORLD_GENERATOR: World script(s) {world_gens} exist under `scripts/world/` but are NOT loaded/instantiated by `{main_rel}` or `main_controller.gd`! Wire them into `_ready()` so textured ground, track/environment, and MultiMesh props render beneath the hero (at y=0.0)."
                    )
            if "PlaneMesh" not in combined_main and "SurfaceTool" not in combined_main and "world/" not in combined_main:
                warnings.append(
                    f"MISSING_GROUND_MESH: Neither `{main_rel}` nor its attached scripts create a textured ground plane (`PlaneMesh` / road / terrain) — hero 3D model will float in an empty brown sky void!"
                )
            missing_hooks = [
                hk for hk in ("SK_SCREENSHOT_AUDIT", "SK_SCREENSHOT_DIR", "SK_SMOKE_TEST", "SK_WALKTHROUGH", "01_home_showroom.png", "04_finish_celebration.png")
                if hk not in all_gd_txt
            ]
            if re.search(r'JSON\.stringify\(\s*[^,)]+,\s*"\\t"\s*\)', all_gd_txt) and "SK_TELEMETRY_JSON" in all_gd_txt:
                warnings.append(
                    'MULTILINE_TELEMETRY_JSON: Remove the `"\\t"` indent argument from `JSON.stringify(telemetry)` so `SK_TELEMETRY_JSON:{...}` prints on ONE single line!'
                )
            if missing_hooks:
                warnings.append(
                    f"MISSING_CI_AUDIT_HOOKS: No script handles {missing_hooks}! Restore/implement them in `scripts/autoloads/audit_runner.gd` using OS.get_environment(...) and save_png() to SK_SCREENSHOT_DIR."
                )

            # Generic UI/Localization/World wiring guards (all game genres)
            for gdf in scripts_dir.rglob("*.gd"):
                grel = gdf.relative_to(self.proj_dir).as_posix()
                gtxt = gdf.read_text(encoding="utf-8", errors="replace")
                if re.search(r"\b(?:panel|screen|root|container|overlay|modal|hud)[a-z0-9_]*\s*\.\s*modulate\s*=\s*(?:COLOR_BG_DARK|COLOR_DARK|Color\(\s*0?\.[0-2])", gtxt, flags=re.IGNORECASE):
                    warnings.append(
                        f"DARK_CONTAINER_MODULATE: `{grel}` sets dark `.modulate` on a UI container/panel — in Godot 4 this multiplies ALL child Label/Button text to near-invisible black! Keep `modulate = Color.WHITE` and use `StyleBoxFlat.bg_color` on a `Panel`/`PanelContainer` instead."
                    )
                if re.search(r"\.\s*anchors_preset\s*=\s*", gtxt):
                    warnings.append(
                        f"RUNTIME_ANCHORS_PRESET: `{grel}` assigns `.anchors_preset = ...` at runtime in GDScript — use `set_anchors_and_offsets_preset(...)` or explicit `VBoxContainer`/`HBoxContainer`/`MarginContainer` so controls do NOT collapse at (0,0)!"
                    )
                for m_uniq in re.finditer(r'get_node_or_null\(\s*"%([A-Za-z0-9_]+)"\s*\)', gtxt):
                    uname = m_uniq.group(1)
                    if not re.search(rf'name="{re.escape(uname)}"[\s\S]{{0,160}}unique_name_in_owner\s*=\s*true', main_txt):
                        warnings.append(
                            f'UNRESOLVED_UNIQUE_NODE_NAME: `{grel}` calls `get_node_or_null("%{uname}")` but `{main_rel}` has NO node named `{uname}` with `unique_name_in_owner = true` — node will always be null!'
                        )
                        break

            # Detect double build_all_screens() invocation without an idempotency guard
            sb_fp = self.proj_dir / "scripts/ui/screen_builder.gd"
            mc_fp2 = self.proj_dir / "scripts/main_controller.gd"
            if sb_fp.is_file() and mc_fp2.is_file():
                sb_txt = sb_fp.read_text(encoding="utf-8", errors="replace")
                mc_txt2 = mc_fp2.read_text(encoding="utf-8", errors="replace")
                if ('call_deferred("build_all_screens")' in sb_txt or re.search(r"^\s+build_all_screens\(\)", sb_txt, flags=re.MULTILINE)) and "build_all_screens()" in mc_txt2:
                    if not re.search(r"if\s+_?(?:screens_)?built\b|if\s+is_built\b|if\s+get_child_count\(\)\s*>\s*0", sb_txt):
                        warnings.append(
                            "DOUBLE_BUILD_SCREENS: Both `screen_builder.gd` and `main_controller.gd` call `build_all_screens()` with NO idempotency guard (`if _built: return`), spawning duplicate overlapping UI panels!"
                        )

            # Detect raw unmatched LocaleManager.t("KEY") keys across UI scripts
            lm_fp = self.proj_dir / "scripts/autoloads/locale_manager.gd"
            if lm_fp.is_file() and sb_fp.is_file():
                lm_txt = lm_fp.read_text(encoding="utf-8", errors="replace")
                sb_txt = sb_fp.read_text(encoding="utf-8", errors="replace")
                defined_keys = set(re.findall(r'"([A-Za-z0-9_]+)"\s*:', lm_txt))
                used_keys = sorted(set(re.findall(r'\bt\(\s*"([A-Za-z0-9_]+)"\s*\)', sb_txt)))
                missing_lkeys = [k for k in used_keys if k not in defined_keys]
                if missing_lkeys:
                    warnings.append(
                        f"UNMATCHED_LOCALE_KEYS: `screen_builder.gd` calls `t(...)` for keys missing in `locale_manager.gd`: {missing_lkeys[:12]} — raw key strings will render on screen! Define human-readable EN & HI entries for every key."
                    )

            # Warn if Stage 2 PBR textures exist but ZERO are referenced by any script or main scene
            tex_dir = self.proj_dir / "assets" / "textures"
            if tex_dir.is_dir() and any(p.is_file() and p.suffix.lower() in (".jpg", ".png", ".hdr") for p in tex_dir.rglob("*")):
                if "assets/textures/" not in (all_gd_txt + "\n" + main_txt):
                    warnings.append(
                        "UNUSED_STAGE2_TEXTURES: `assets/textures/` contains verified PBR maps/HDRIs/UI icons/VFX sheets, but ZERO scripts reference `res://assets/textures/`! Wire albedo/normal/roughness ground textures, sky/horizon, decals, and VFX textures."
                    )

            # Detect dark albedo_color double-darkening a real PBR albedo_texture + set_anchors_and_offsets_preset() called before add_child()
            for gdf in scripts_dir.rglob("*.gd"):
                grel = gdf.relative_to(self.proj_dir).as_posix()
                gtxt = gdf.read_text(encoding="utf-8", errors="replace")
                if "albedo_texture" in gtxt and re.search(r"albedo_color\s*=\s*Color\(\s*0?\.[0-4]\d*\s*,\s*0?\.[0-4]\d*\s*,\s*0?\.[0-4]", gtxt):
                    warnings.append(
                        f"DARK_TEXTURE_MULTIPLY: `{grel}` sets a dark `albedo_color` on a material alongside `albedo_texture`, double-darkening PBR ground/road to near-black! Keep `albedo_color = Color.WHITE` when `albedo_texture` is set."
                    )
                glines = gtxt.splitlines()
                for idx_ln, ln_txt in enumerate(glines):
                    m_pr = re.search(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\.\s*set_anchors(?:_and_offsets)?_preset\(", ln_txt)
                    if m_pr:
                        vname = m_pr.group(1)
                        before_blk = "\n".join(glines[max(0, idx_ln - 6) : idx_ln])
                        after_blk = "\n".join(glines[idx_ln + 1 : min(len(glines), idx_ln + 10)])
                        if (f"add_child({vname})" in after_blk) and (f"add_child({vname})" not in before_blk):
                            warnings.append(
                                f"PRESET_BEFORE_ADD_CHILD: `{grel}:{idx_ln + 1}` calls `{vname}.set_anchors_and_offsets_preset(...)` BEFORE `add_child({vname})`! In Godot 4, calling anchor presets on an unparented Control collapses it to top-left `(0, 0)`! Call `parent.add_child({vname})` FIRST, then set anchors/offsets."
                            )
                            break

                # Detect huge PlaneMesh with tiny uv1_scale causing stretched noise
                m_pm = re.search(r"\.size\s*=\s*Vector2\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*\)", gtxt)
                m_uv = re.search(r"\.uv1_scale\s*=\s*Vector3\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)", gtxt)
                if m_pm and m_uv and "PlaneMesh" in gtxt:
                    pw, ph = float(m_pm.group(1)), float(m_pm.group(2))
                    ux, uy = float(m_uv.group(1)), float(m_uv.group(2))
                    if (ph >= 200.0 and uy < ph / 30.0) or (pw >= 200.0 and ux < pw / 30.0):
                        warnings.append(
                            f"UV_STRETCH_ON_LARGE_PLANE: `{grel}` uses PlaneMesh({pw:.0f}x{ph:.0f}) with tiny uv1_scale=({ux:.1f},{uy:.1f}) — texture stretches into grainy noise! Scale uv1_scale proportionally (`Vector3(size.x / 10.0, size.y / 10.0, 1.0)`)."
                        )

            # Detect Control UI root (e.g., ScreenBuilder) placed directly under Node3D without CanvasLayer or full-rect anchors
            for m_ctrl in re.finditer(r'\[node\s+name="([^"]+)"\s+type="Control"\s+parent="\."\]([\s\S]*?)(?:\n\[|\Z)', main_txt):
                cname, cbody = m_ctrl.group(1), m_ctrl.group(2)
                if ("anchor_right = 1" not in cbody) or ("anchor_bottom = 1" not in cbody):
                    sb_has_self_rect = False
                    if "screenbuilder" in cname.lower() and sb_fp.is_file():
                        sbt = sb_fp.read_text(encoding="utf-8", errors="replace")
                        if re.search(r"^\s*(?:self\.)?set_anchors_and_offsets_preset\(Control\.PRESET_FULL_RECT\)", sbt, flags=re.MULTILINE):
                            sb_has_self_rect = True
                    if not sb_has_self_rect:
                        warnings.append(
                            f"ZERO_SIZE_UI_ROOT: `{main_rel}` declares Control `{cname}` directly under `parent=\".\"` (Node3D) without `anchor_right = 1.0` and `anchor_bottom = 1.0` (and outside `CanvasLayer`)! All child UI panels collapse into a 0x0 box at top-left `(0, 0)`! Reparent `{cname}` under `CanvasLayer` with `anchors_preset = 15`, `anchor_right = 1.0`, `anchor_bottom = 1.0`, `grow_horizontal = 2`, `grow_vertical = 2`."
                        )

            # Detect overly dark ProceduralSkyMaterial in main scene
            m_sky_mat = re.search(r'\[sub_resource\s+[^\]]*type="ProceduralSkyMaterial"[^\]]*\]([\s\S]*?)(?:\n\[|\Z)', main_txt)
            if m_sky_mat:
                sbody = m_sky_mat.group(1)
                m_top = re.search(r"sky_top_color\s*=\s*Color\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)", sbody)
                if m_top and max(float(m_top.group(1)), float(m_top.group(2)), float(m_top.group(3))) < 0.4:
                    warnings.append(
                        f"DARK_SKY_COLOR: `{main_rel}` ProceduralSkyMaterial sky_top_color is too dark ({m_top.group(1)},{m_top.group(2)},{m_top.group(3)}) — brighten to vibrant twilight/daylight (e.g. sky_top_color (0.22,0.42,0.78), sky_horizon_color (0.85,0.58,0.42)) and bump DirectionalLight3D energy to 1.4."
                    )

            # Detect generic GLB/world/UI traps discovered across autonomous runs
            for gdf in scripts_dir.rglob("*.gd"):
                grel = gdf.relative_to(self.proj_dir).as_posix()
                gtxt = gdf.read_text(encoding="utf-8", errors="replace")
                if re.search(r'get_node_or_null\(\s*"MeshInstance3D"\s*\)', gtxt):
                    warnings.append(
                        f'GLB_DIRECT_MESH_LOOKUP: `{grel}` calls `get_node_or_null("MeshInstance3D")` which returns null on almost every imported `.glb`! Use `node.find_children("*", "MeshInstance3D", true, false)` or directly `add_child(packed_scene.instantiate())` for full multi-material props.'
                    )
                if "scripts/world/" in grel and re.search(r"var\s+z\s*(?::\s*float)?\s*=\s*t\s*\*\s*(?:track_length|level_length|length|distance)", gtxt):
                    warnings.append(
                        f"PROPS_BEHIND_CAMERA_POS_Z: `{grel}` spawns world/track props along positive `+Z` (`z = t * length`), which is BEHIND a Godot `Camera3D` looking down `-Z`! Negate Z (`z = -8.0 - t * length`) so props, road, and finish arch appear IN FRONT of the camera."
                    )
                if "scripts/world/" in grel and re.search(r"prop_[a-z_]*rock\.glb", gtxt) and "ground" in gtxt.lower() and "PlaneMesh" not in gtxt:
                    warnings.append(
                        f"PROP_USED_AS_GROUND: `{grel}` stretches a rock/prop `.glb` as the ground plane! Build the ground/road using a real `PlaneMesh` (e.g. `size = Vector2(28, 1200)`) with `StandardMaterial3D` (`albedo_color = Color.WHITE`, real `albedo_texture`/`normal_texture`/`roughness_texture` from `res://assets/textures/`, and proportional `uv1_scale = Vector3(size.x / 10.0, size.y / 10.0, 1.0)`)."
                    )
                if "PRESET_RIGHT_WIDE" in gtxt:
                    glines = gtxt.splitlines()
                    for idx_ln, ln_txt in enumerate(glines):
                        if "PRESET_RIGHT_WIDE" in ln_txt:
                            blk = "\n".join(glines[idx_ln : idx_ln + 6])
                            if "offset_left" not in blk and "grow_horizontal" not in blk:
                                warnings.append(
                                    f"OFFSCREEN_RIGHT_PANEL: `{grel}:{idx_ln + 1}` uses `PRESET_RIGHT_WIDE` with `custom_minimum_size.x` but no negative `offset_left` or `GROW_DIRECTION_BEGIN` — the panel expands OFF-SCREEN past x=1280! Set `panel.grow_horizontal = Control.GROW_DIRECTION_BEGIN` AND `panel.offset_left = -460` (and `offset_right = -24`)."
                                )
                                break
            if sb_fp.is_file():
                sb_txt = sb_fp.read_text(encoding="utf-8", errors="replace")
                if "StyleBoxFlat" not in sb_txt or len(sb_txt.splitlines()) < 90:
                    warnings.append(
                        "MINIMAL_UI_STUB: `scripts/ui/screen_builder.gd` is bare/unstyled (missing `StyleBoxFlat` cards or < 90 lines). Build polished dark-glass translucent `StyleBoxFlat` panels & buttons (`Color(0.05,0.08,0.14,0.85)`, rounded corners, accent border, bright white text) for ALL 4 states: Home (title + Play/Garage/Settings), Upgrade (right-side 40% panel with stat bars & Upgrade button), Gameplay HUD (speed/score/nitro corners), and Victory (centered card + earned rewards + buttons + alpha-billboard particles)."
                    )
            if mc_fp2.is_file():
                mc_txt_chk = mc_fp2.read_text(encoding="utf-8", errors="replace")
                if re.search(r"\b(?:hide_track|hide_world|hide_environment)\s*\(|\b(?:track|world|ground|env)[a-z0-9_]*\s*\.\s*visible\s*=\s*false", mc_txt_chk, flags=re.IGNORECASE):
                    warnings.append(
                        "WORLD_HIDDEN_IN_MENUS: `scripts/main_controller.gd` hides the world/track/ground (`hide_track()` / `.visible = false`), causing the hero to float in an empty sky void on Home/Upgrade/Victory! Keep the lit PBR ground/road and flanking environment props VISIBLE (`visible = true`) across ALL 4 states (or show a real textured showroom platform on Home/Upgrade)."
                    )
        return warnings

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

        cmd = [godot_bin, "--path", str(self.proj_dir), "--rendering-driver", "opengl3", "--resolution", "1280x720", "--quit-after", "300"]
        if xvfb:
            cmd = [xvfb, "-a", "-s", "-screen 0 1280x720x24"] + cmd
        else:
            cmd = [godot_bin, "--headless", "--path", str(self.proj_dir), "--quit-after", "180"]

        rc, combined = self._run_with_killpg(cmd, env, timeout_s)

        errors = self._extract_godot_errors_with_context(combined, limit=20)
        # Expand cascading "Could not parse global class" lines into exact root-cause file:line syntax errors
        expanded: list[str] = []
        seen_check: set[str] = set()
        for err_ln in errors:
            m = re.search(r'Could not parse global class "[^"]+" from "res://([^"]+)"', err_ln)
            if m and m.group(1) not in seen_check:
                seen_check.add(m.group(1))
                chk = self._quick_gd_check(m.group(1), timeout_s=10)
                for root_err in chk.get("godot_syntax_errors") or []:
                    if root_err not in expanded:
                        expanded.append(root_err)
            if err_ln not in expanded:
                expanded.append(err_ln)
        errors = expanded[:20]

        telemetry: dict[str, Any] = {}
        for ln in combined.splitlines():
            if "SK_TELEMETRY_JSON:" in ln:
                try:
                    telemetry = json.loads(ln.split("SK_TELEMETRY_JSON:", 1)[1].strip())
                except Exception:
                    pass

        files_info: dict[str, Any] = {}
        hashes: set[str] = set()
        all_valid = True
        flat_count = 0
        missing_count = 0
        for fn in REQUIRED_AUDIT_SCREENSHOTS:
            fp = self.screenshots_dir / fn
            exists = fp.is_file()
            w, h = _png_dimensions(fp)
            kb = round(fp.stat().st_size / 1024.0, 1) if exists else 0.0
            sha = hashlib.sha256(fp.read_bytes()).hexdigest()[:16] if exists else ""
            vis = self._analyze_png_visual(fp) if exists else {"mean_luma": 0.0, "stddev_luma": 0.0, "is_flat": False}
            if not exists:
                missing_count += 1
            elif vis.get("is_flat"):
                flat_count += 1
            if sha:
                hashes.add(sha)
            valid = exists and w == 1280 and h == 720 and kb >= 8.0 and not bool(vis.get("is_flat"))
            if not valid:
                all_valid = False
            files_info[fn] = {
                "exists": exists,
                "width": w,
                "height": h,
                "size_kb": kb,
                "sha16": sha,
                "mean_luma": vis.get("mean_luma", 0.0),
                "stddev_luma": vis.get("stddev_luma", 0.0),
                "is_flat": bool(vis.get("is_flat")),
                "valid": valid,
            }

        scene_warnings = self._inspect_scene_wiring()
        # Perceptual similarity check (catches near-identical empty sky frames with different SHA256 bytes)
        pair_maes: list[float] = []
        existing_pngs = [self.screenshots_dir / fn for fn in REQUIRED_AUDIT_SCREENSHOTS if (self.screenshots_dir / fn).is_file()]
        if len(existing_pngs) == len(REQUIRED_AUDIT_SCREENSHOTS):
            try:
                from PIL import Image, ImageChops, ImageStat
                thumbs = [Image.open(fp).convert("L").resize((48, 27)) for fp in existing_pngs]
                for i in range(len(thumbs)):
                    for j in range(i + 1, len(thumbs)):
                        diff = ImageChops.difference(thumbs[i], thumbs[j])
                        pair_maes.append(round(float(ImageStat.Stat(diff).mean[0]), 2))
            except Exception:
                pass
        min_pair_mae = min(pair_maes) if pair_maes else -1.0
        near_identical = bool(pair_maes) and (min_pair_mae < 3.5)

        if "ObjectDB instances were leaked" in combined or "RID allocations of type" in combined:
            scene_warnings.append(
                "ORPHANED_NODES_LEAK: Godot exited with leaked ObjectDB/RID allocations — instantiated 3D models (e.g., from assemble_car() or .instantiate()) were likely NEVER attached to the SceneTree via add_child()!"
            )

        valid_lumas = [float(v.get("mean_luma", 0.0)) for v in files_info.values() if v.get("exists") and not v.get("is_flat")]
        if valid_lumas:
            avg_luma = sum(valid_lumas) / len(valid_lumas)
            min_luma = min(valid_lumas)
            max_luma = max(valid_lumas)
            if min_luma < 18.0 or avg_luma < 35.0:
                scene_warnings.append(
                    f"TOO_DARK_EXPOSURE: Rendered screenshots are severely underexposed (avg_luma={avg_luma:.1f}, min_luma={min_luma:.1f}, target=50–155)! Set `albedo_color = Color.WHITE` on materials using `albedo_texture`, brighten ProceduralSkyMaterial (`sky_top_color`, warm `sky_horizon_color`), set `ambient_light_energy = 0.85–1.15`, and `DirectionalLight3D.light_energy = 1.3–1.8`."
                )
            elif max_luma > 185.0:
                scene_warnings.append(
                    f"OVEREXPOSED_BRIGHT_FRAME: Rendered screenshots are washed out / glaring bright (max_luma={max_luma:.1f}, target=50–155)! Lower DirectionalLight3D energy, ambient_light_energy, or use a darker textured ground material with ACES tonemapping."
                )
        gp_ss = self.screenshots_dir / "03_race_gameplay.png"
        if gp_ss.is_file():
            try:
                from PIL import Image, ImageStat
                with Image.open(gp_ss) as img:
                    g = img.convert("L").resize((160, 90))
                    # Sample road/ground band in front of camera (avoiding bottom foreground bevel & top sky)
                    band = g.crop((24, 52, 136, 76))
                    band_luma = float(ImageStat.Stat(band).mean[0])
                if band_luma > 195.0:
                    scene_warnings.append(
                        f"OVEREXPOSED_GROUND_GLARE: Gameplay ground/road band is blown-out white (band_luma={band_luma:.1f} > 195)! Use a darker matte PBR ground texture from `res://assets/textures/` with `roughness = 0.92`, `metallic_specular = 0.1`, `DirectionalLight3D.light_energy = 1.0–1.15`, `ambient_light_energy = 0.55–0.7`, and place dense flanking environment props along `-Z`!"
                    )
            except Exception:
                pass

        all_distinct = (len(hashes) == len(REQUIRED_AUDIT_SCREENSHOTS)) and (not near_identical)
        if missing_count > 0:
            tail_hint = " | ".join(ln.strip() for ln in combined.splitlines()[-6:] if ln.strip())[:320]
            errors.append(
                f"MISSING_AUDIT_SCREENSHOTS: {missing_count}/4 PNGs were NOT saved to SK_SCREENSHOT_DIR! "
                "Verify: (1) `AuditRunner=\"*res://scripts/autoloads/audit_runner.gd\"` is inside `[autoload]` of `project.godot` (NOT `[export_presets]`), "
                "(2) `audit_runner.gd` reads `OS.get_environment(\"SK_SCREENSHOT_DIR\")` (NOT `user://screenshots`), "
                "(3) it finds `MainController` safely, steps through all 4 distinct states (>= 12 frames each), saves `01_home_showroom.png..04_finish_celebration.png`, prints single-line `SK_TELEMETRY_JSON`, and quits(0). "
                f"Log tail: {tail_hint}"
            )
        if flat_count > 0:
            errors.append(
                f"BLANK_FLAT_SCREENSHOTS: {flat_count}/4 PNGs are solid flat/blank frames (stddev_luma < 4.5 or < 8KB). Ensure WorldEnvironment + DirectionalLight3D + active Camera3D + real 3D models + visible UI render on all 4 states."
            )
        if all_valid and not all_distinct:
            if near_identical:
                errors.append(
                    f"NEAR_IDENTICAL_SCREENSHOTS: Audit PNGs look nearly identical (min perceptual MAE={min_pair_mae:.2f}/255 < 3.5). "
                    "Inspect ALL 3 files: (1) scripts/autoloads/audit_runner.gd (`Node.find_child(\"MainController\")` returns null when MainController IS the root node — check `scene.name == \"MainController\" or scene.has_method(\"set_screen_state\")` FIRST!), "
                    "(2) scripts/main_controller.gd (ensure `Camera3D` is at positive +Z with `look_at(hero_pos, Vector3.UP)` and each state changes camera + UI visibly!), "
                    "(3) scenes/main.tscn (load `.glb` as `type=\"PackedScene\"`, NEVER `type=\"Mesh\"`!)."
                )
            else:
                errors.append(
                    f"DUPLICATE_SCREENSHOTS: Only {len(hashes)}/4 audit screenshots are visually distinct "
                    "(identical PNG bytes across states). Ensure AuditRunner switches states/cameras/UI and awaits >= 12 process_frame ticks before each save_png()."
                )

        return {
            "ok": rc == 0 and len(errors) == 0 and all_valid and all_distinct,
            "all_valid": all_valid,
            "all_distinct": all_distinct,
            "distinct_count": len(hashes),
            "min_pair_mae": min_pair_mae,
            "missing_count": missing_count,
            "flat_count": flat_count,
            "returncode": rc,
            "files": files_info,
            "errors": errors[:20],
            "scene_warnings": scene_warnings,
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
            norm = re.sub(r"[^a-z0-9]", "", (name or "").lower())
            alias_map = {
                "listfiles": "list_files",
                "listdir": "list_files",
                "ls": "list_files",
                "glob": "list_files",
                "readfile": "read_file",
                "viewfile": "read_file",
                "openfile": "read_file",
                "getfile": "read_file",
                "writefile": "write_file",
                "createfile": "write_file",
                "savefile": "write_file",
                "overwritefile": "write_file",
                "writefilesbatch": "write_files_batch",
                "writefilesbatchfiles": "write_files_batch",
                "writebatch": "write_files_batch",
                "writefiles": "write_files_batch",
                "batchwrite": "write_files_batch",
                "multifilewrite": "write_files_batch",
                "patchfile": "patch_file",
                "editfile": "patch_file",
                "replaceinfile": "patch_file",
                "updatefile": "patch_file",
                "inspectglbbounds": "inspect_glb_bounds",
                "inspectglb": "inspect_glb_bounds",
                "glbbounds": "inspect_glb_bounds",
                "godotmcpinspect": "godot_mcp_inspect",
                "mcpinspect": "godot_mcp_inspect",
                "inspectproject": "godot_mcp_inspect",
                "rungodotimport": "run_godot_import",
                "godotimport": "run_godot_import",
                "rungodotsmoke": "run_godot_smoke",
                "godotsmoke": "run_godot_smoke",
            }
            canonical = alias_map.get(norm, name)
            if canonical == name and "write" in norm:
                if isinstance(arguments.get("files"), (list, dict)):
                    canonical = "write_files_batch"
                elif ("rel_path" in arguments or "path" in arguments) and "content" in arguments:
                    canonical = "write_file"

            if canonical == "list_files":
                rel_dir = str(arguments.get("rel_dir") or arguments.get("dir") or arguments.get("path") or ".")
                return self.list_files(rel_dir)
            if canonical == "read_file":
                rel_path = str(arguments.get("rel_path") or arguments.get("path") or arguments.get("file_path") or "")
                if not rel_path:
                    return {"ok": False, "error": "read_file requires rel_path."}
                return self.read_file(
                    rel_path,
                    int(arguments.get("start_line", 1)),
                    int(arguments.get("max_lines", 250)),
                )
            if canonical == "write_file":
                rel_path = str(arguments.get("rel_path") or arguments.get("path") or arguments.get("file_path") or "")
                content = arguments.get("content")
                if content is None:
                    content = arguments.get("text") if "text" in arguments else arguments.get("code")
                if not rel_path or content is None:
                    return {"ok": False, "error": "write_file requires non-empty rel_path and content."}
                return self.write_file(rel_path, str(content))
            if canonical == "write_files_batch":
                raw_files = arguments.get("files")
                entries: list[dict[str, Any]] = []
                if isinstance(raw_files, dict):
                    entries = [{"rel_path": k, "content": v} for k, v in raw_files.items()]
                elif isinstance(raw_files, list):
                    entries = [it for it in raw_files if isinstance(it, dict)]
                if not entries:
                    return {
                        "ok": False,
                        "written": [],
                        "count": 0,
                        "error": "ERROR: write_files_batch received an empty or missing 'files' list (likely truncated JSON arguments). Send 1-3 smaller files per call or use write_file.",
                    }
                results = []
                written = []
                all_ok = True
                for item in entries:
                    rp = str(item.get("rel_path") or item.get("path") or item.get("file_path") or "").strip()
                    ct = item.get("content")
                    if ct is None:
                        ct = item.get("text") if "text" in item else item.get("code")
                    if not rp or ct is None:
                        r = {"ok": False, "error": "Batch item missing rel_path or content."}
                        results.append(r)
                        all_ok = False
                        continue
                    r = self.write_file(rp, str(ct))
                    results.append(r)
                    if r.get("ok"):
                        written.append(str(r.get("path", "")))
                    else:
                        all_ok = False
                return {"ok": all_ok and len(written) > 0, "written": written, "count": len(written), "results": results}
            if canonical == "patch_file":
                rel_path = str(arguments.get("rel_path") or arguments.get("path") or arguments.get("file_path") or "")
                old_t = arguments.get("old_text") if "old_text" in arguments else arguments.get("old", arguments.get("search"))
                new_t = arguments.get("new_text") if "new_text" in arguments else arguments.get("new", arguments.get("replace"))
                if not rel_path or old_t is None or new_t is None:
                    return {"ok": False, "error": "patch_file requires rel_path, old_text, and new_text."}
                return self.patch_file(rel_path, str(old_t), str(new_t))
            if canonical == "inspect_glb_bounds":
                rel_path = str(arguments.get("rel_path") or arguments.get("path") or "")
                if not rel_path:
                    return {"ok": False, "error": "inspect_glb_bounds requires rel_path."}
                return self.inspect_glb_bounds(rel_path)
            if canonical == "godot_mcp_inspect":
                return self.godot_mcp_inspect(
                    str(arguments.get("action", "project_info")),
                    str(arguments.get("rel_path") or arguments.get("path") or ""),
                )
            if canonical == "run_godot_import":
                return self.run_godot_import()
            if canonical == "run_godot_smoke":
                return self.run_godot_smoke(int(arguments.get("frames", 120)))
            return {"ok": False, "error": f"Unknown tool: {name}"}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    @staticmethod
    def self_test() -> dict[str, Any]:
        """Run isolated sandbox self-test of all Tool Belt primitives, aliases, validators & Godot MCP bridge."""
        tmp = Path(tempfile.mkdtemp(prefix="sk_v7_toolbelt_test_"))
        try:
            belt = AgentToolBelt(tmp / "godot_project", tmp / "screenshots")
            w = belt.write_file("data/probe.json", json.dumps({"ok": True, "v": 7}))
            r = belt.read_file("data/probe.json")
            p = belt.patch_file("data/probe.json", '"v": 7', '"v": 70')
            lf = belt.list_files(".")
            mcp = belt.godot_mcp_inspect("project_info")

            # Verify safe alias routing (WriteFilesBatchFiles) & empty batch rejection
            alias_ok = belt.execute_tool(
                "WriteFilesBatchFiles",
                {"files": [{"rel_path": "data/alias_test.txt", "content": "ok"}]},
            ).get("ok") is True
            empty_batch_rejected = belt.execute_tool("write_files_batch", {}).get("ok") is False

            # Verify GDScript 2.0 & gl_compatibility guards
            gd_tr_blocked = belt.write_file("scripts/bad_tr.gd", "func tr(k):\n\treturn k\n").get("ok") is False
            gd_rs_blocked = belt.write_file(
                "scripts/bad_rs.gd",
                "func init_vp():\n\tRenderingServer.viewport_set_shadow_atlas_size(RID(), 1024)\n",
            ).get("ok") is False
            gd_cn_blocked = belt.write_file(
                "scripts/bad_cn.gd",
                "var x = 1\nclass_name BadLate\n",
            ).get("ok") is False
            tscn_box_blocked = belt.write_file("scenes/bad.tscn", 'type="BoxMesh"').get("ok") is False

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
                and alias_ok
                and empty_batch_rejected
                and gd_tr_blocked
                and gd_rs_blocked
                and gd_cn_blocked
                and tscn_box_blocked
                and traversal_blocked
            )
            return {
                "component": "agent_tools_and_godot_mcp",
                "status": "PASS" if ok else "FAIL",
                "write_read_patch_ok": w.get("ok") and r.get("ok") and p.get("ok"),
                "alias_write_files_batch_ok": alias_ok,
                "empty_batch_rejected": empty_batch_rejected,
                "gdscript_guards_ok": gd_tr_blocked and gd_rs_blocked and gd_cn_blocked and tscn_box_blocked,
                "sandbox_traversal_blocked": traversal_blocked,
                "godot_mcp_cached": mcp.get("mcp_cached", False),
                "godot_mcp_entries": mcp.get("mcp_entries", []),
            }
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
