"""Fresh Code Shield: Godot 4.8 Live XML Docs RAG + Hard Compiler Gate.

1. Extracts official XML API docs directly from the Godot 4.8 binary (`--doctool`).
2. Parses classes/methods/properties into compact Markdown chunks.
3. Embeds & caches chunks via `gemini-embedding-2` in SQLite.
4. Retrieves top 3-5 relevant Godot 4.8 snippets (<2K tokens) before every codegen call.
5. Enforces Godot 4.8 coding rules and hard compiler validation (`--check-only`).
"""

from __future__ import annotations

import json
import logging
import sqlite3
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import numpy as np

from studio_core.router import ModelRouter

logger = logging.getLogger("studio.docs_rag")

GODOT_4_8_SYSTEM_RULES = """STRICT GODOT 4.8 CODING RULES:
1. ALWAYS use '#' for all comments. NEVER use bare string literals as comments (Godot 4.8 parser errors on bare strings).
2. Use strict Godot 4.x / 4.8 syntax only (e.g. `@export`, `@onready`, `super()`, `CharacterBody3D`, `move_and_slide()`, `Callable`, `Tween`). Never use Godot 3 APIs (`KinematicBody`, `Spatial`, `yield`, `OS.window_size`).
3. RigidBody3D continuous collision detection is a boolean property `continuous_cd = true` (NEVER use `CCD_MODE_CAST_RAY` — that constant does not exist on RigidBody3D).
4. NEVER reference external font files like `res://assets/fonts/default_font.tres` unless you explicitly created them; use Godot's built-in default font with `theme_override_font_sizes/font_size`.
5. Prefer native Godot 4.8 capabilities where relevant:
   - `Trail3D` for nitro, tracers, and motion ribbons.
   - Screen-Space Contact Shadows in `WorldEnvironment`.
   - Auto Font Sizing on `Label` / `RichTextLabel`.
   - Theme Sound Items for UI click/hover audio.
   - `cast_motion_into` zero-allocation physics queries.
   - `RigidBody3D.get_velocity_at_position()` for drift/impact telemetry.
   - Compatibility Renderer `Decal` nodes for tire skids and impacts.
   - `ASTC 6x6` mobile texture compression settings.
6. Keep scripts self-contained, type-annotated, null-safe, and free of placeholder `pass` stubs.
"""

PRIORITY_CLASSES = {
    "Node", "Node2D", "Node3D", "Control", "CanvasLayer", "CharacterBody3D",
    "RigidBody3D", "Area3D", "Camera3D", "SpringArm3D", "Path3D", "PathFollow3D",
    "NavigationAgent3D", "NavigationRegion3D", "WorldEnvironment", "Environment",
    "Trail3D", "Decal", "GPUParticles3D", "GPUParticles2D", "MeshInstance3D",
    "CSGPolygon3D", "Label", "RichTextLabel", "Button", "ProgressBar", "Theme",
    "ResourceLoader", "FileAccess", "DirAccess", "DisplayServer", "Input",
    "AudioStreamPlayer", "Tween", "PhysicsDirectSpaceState3D",
}


class GodotDocsRAG:
    """Extracts, embeds, and queries live Godot 4.8 API docs."""

    def __init__(
        self,
        router: ModelRouter,
        godot_bin: str = "godot",
        docs_xml_dir: str | Path = "docs_xml",
        db_path: str | Path = ".rag_cache/godot_4_8_docs.sqlite",
    ) -> None:
        self.router = router
        self.godot_bin = godot_bin
        self.docs_xml_dir = Path(docs_xml_dir)
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS doc_chunks (
                    class_name TEXT PRIMARY KEY,
                    content TEXT NOT NULL,
                    embedding TEXT
                )
                """
            )
            conn.commit()

    def extract_xml_docs(self) -> int:
        """Run `godot --doctool ./docs_xml --no-docbase` to dump live 4.8 XML API docs."""
        self.docs_xml_dir.mkdir(parents=True, exist_ok=True)
        cmd = [self.godot_bin, "--headless", "--doctool", str(self.docs_xml_dir), "--no-docbase"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90, check=False)
            if proc.returncode != 0:
                logger.warning("[DocsRAG] --doctool returned %d: %s", proc.returncode, proc.stderr[:300])
        except Exception as exc:
            logger.warning("[DocsRAG] Unable to invoke godot --doctool: %s", exc)
        return len(list(self.docs_xml_dir.rglob("*.xml")))

    @staticmethod
    def _parse_class_xml(xml_file: Path) -> tuple[str, str] | None:
        try:
            tree = ET.parse(xml_file)
            root = tree.getroot()
        except Exception:
            return None
        name = root.attrib.get("name", xml_file.stem)
        inherits = root.attrib.get("inherits", "")
        brief = (root.findtext("brief_description") or "").strip()

        methods: list[str] = []
        for m in root.findall("./methods/method")[:18]:
            m_name = m.attrib.get("name", "")
            ret = m.find("return")
            ret_type = ret.attrib.get("type", "void") if ret is not None else "void"
            params = [
                f"{p.attrib.get('name', 'arg')}: {p.attrib.get('type', 'Variant')}"
                for p in m.findall("param")
            ]
            methods.append(f"- `{m_name}({', '.join(params)}) -> {ret_type}`")

        props: list[str] = []
        for p in root.findall("./members/member")[:15]:
            props.append(f"- `{p.attrib.get('name', '')}: {p.attrib.get('type', 'Variant')}`")

        md = [f"### Godot 4.8 Class: `{name}` (inherits `{inherits}`)"]
        if brief:
            md.append(brief[:260])
        if props:
            md.append("Properties:\n" + "\n".join(props))
        if methods:
            md.append("Methods:\n" + "\n".join(methods))
        return name, "\n".join(md)

    def build_index(self, include_all_classes: bool = False) -> int:
        """Parse extracted XML docs, embed priority classes, and cache in SQLite."""
        xml_files = sorted(self.docs_xml_dir.rglob("*.xml"))
        if not xml_files:
            self.extract_xml_docs()
            xml_files = sorted(self.docs_xml_dir.rglob("*.xml"))

        chunks: list[tuple[str, str]] = []
        for xf in xml_files:
            parsed = self._parse_class_xml(xf)
            if not parsed:
                continue
            cls_name, md = parsed
            if include_all_classes or cls_name in PRIORITY_CLASSES:
                chunks.append((cls_name, md[:1800]))

        if not chunks:
            return 0

        with sqlite3.connect(self.db_path) as conn:
            existing = {row[0] for row in conn.execute("SELECT class_name FROM doc_chunks WHERE embedding IS NOT NULL")}
            pending = [(c, m) for c, m in chunks if c not in existing]
            batch_size = 8
            for i in range(0, len(pending), batch_size):
                batch = pending[i : i + batch_size]
                texts = [m for _, m in batch]
                vectors: list[list[float] | None]
                try:
                    vectors = self.router.embed_texts(texts)
                except Exception as exc:
                    logger.warning("[DocsRAG] Embedding batch failed (%s); caching text-only.", exc)
                    vectors = [None] * len(batch)
                for (cls_name, md), vec in zip(batch, vectors):
                    conn.execute(
                        "INSERT OR REPLACE INTO doc_chunks (class_name, content, embedding) VALUES (?, ?, ?)",
                        (cls_name, md, json.dumps(vec) if vec else None),
                    )
            conn.commit()
        return len(chunks)

    def query_context(self, query: str, top_k: int = 4, max_chars: int = 6500) -> str:
        """Retrieve top 3-5 relevant Godot 4.8 class snippets (<2K tokens)."""
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute("SELECT class_name, content, embedding FROM doc_chunks").fetchall()
        if not rows:
            return GODOT_4_8_SYSTEM_RULES

        ranked: list[tuple[float, str]] = []
        query_vec: np.ndarray | None = None
        try:
            q_embs = self.router.embed_texts([query])
            if q_embs:
                query_vec = np.asarray(q_embs[0], dtype=np.float32)
        except Exception:
            query_vec = None

        q_tokens = set(query.lower().split())
        for cls_name, content, emb_json in rows:
            score = 0.0
            if query_vec is not None and emb_json:
                vec = np.asarray(json.loads(emb_json), dtype=np.float32)
                denom = float(np.linalg.norm(query_vec) * np.linalg.norm(vec))
                if denom > 0:
                    score = float(np.dot(query_vec, vec) / denom)
            if cls_name.lower() in query.lower():
                score += 0.55
            overlap = len(q_tokens.intersection(content.lower().split()))
            score += min(0.25, overlap * 0.02)
            ranked.append((score, content))

        ranked.sort(key=lambda item: item[0], reverse=True)
        selected: list[str] = [GODOT_4_8_SYSTEM_RULES]
        total_len = len(GODOT_4_8_SYSTEM_RULES)
        for _, snippet in ranked[:top_k]:
            if total_len + len(snippet) > max_chars:
                break
            selected.append(snippet)
            total_len += len(snippet)
        return "\n\n".join(selected)

    def check_script_compile(self, project_dir: str | Path, script_rel_path: str | None = None) -> tuple[bool, str]:
        """Hard Compiler Gate: run Godot 4.8 `--headless --check-only` on the project/script."""
        proj = Path(project_dir)
        cmd = [self.godot_bin, "--headless", "--path", str(proj), "--check-only"]
        if script_rel_path:
            cmd.extend(["--script", script_rel_path])
        else:
            cmd.extend(["--quit-after", "5"])

        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
            combined = (proc.stdout + "\n" + proc.stderr).strip()
            has_error = proc.returncode != 0 or "SCRIPT ERROR" in combined or "Parse Error" in combined
            return (not has_error), combined[-2500:]
        except FileNotFoundError:
            return False, f"Godot binary '{self.godot_bin}' not found on PATH."
        except subprocess.TimeoutExpired:
            return False, "Godot --check-only timed out after 60s."
