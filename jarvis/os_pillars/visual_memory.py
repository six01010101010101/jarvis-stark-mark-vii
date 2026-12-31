"""Pilar 1: Memória Visual/Multimodal e Avatar Interativo conectado ao SQL."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import urllib.request
from pathlib import Path
from typing import Any

from jarvis.os_pillars.pillar_schema import connect_os_db, ensure_pillar_schema
from jarvis.security.prompt_shield import inspect_external_text
from jarvis.services.ollama_routing import list_installed_models, ollama_base_url

logger = logging.getLogger(__name__)

MAX_MEDIA_BYTES = 12 * 1024 * 1024
_VISION_HINTS = ("vision", "llava", "vl", "moondream", "minicpm-v", "bakllava")


def detect_media_signature(data: bytes) -> tuple[str, str] | None:
    """Valida magic bytes reais de imagem/vídeo (barra upload falsificado)."""
    if len(data) < 12 or len(data) > MAX_MEDIA_BYTES:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ("image", "PNG")
    if data.startswith(b"\xff\xd8\xff"):
        return ("image", "JPEG")
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ("image", "GIF")
    if data.startswith(b"BM"):
        return ("image", "BMP")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("image", "WEBP")
    if data[4:8] == b"ftyp":
        return ("video", "MP4")
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return ("video", "WEBM")
    if data[:4] == b"RIFF" and data[8:12] == b"AVI ":
        return ("video", "AVI")
    return None


def _inspect_image_metrics(data: bytes) -> tuple[int, int, str]:
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as img:
            w, h = img.size
            rgb = img.convert("RGB").resize((24, 24))
            pixels = list(rgb.get_flattened_data() if hasattr(rgb, "get_flattened_data") else rgb.getdata())
            r = sum(p[0] for p in pixels) // max(len(pixels), 1)
            g = sum(p[1] for p in pixels) // max(len(pixels), 1)
            b = sum(p[2] for p in pixels) // max(len(pixels), 1)
            luma = (0.299 * r + 0.587 * g + 0.114 * b)
            tone = "clara" if luma > 165 else ("escura" if luma < 75 else "equilibrada")
            return int(w), int(h), f"#{r:02x}{g:02x}{b:02x} ({tone})"
    except Exception:
        return 0, 0, ""


def _pick_local_vision_model(ollama_url: str = "http://127.0.0.1:11434") -> str | None:
    try:
        for name in list_installed_models(ollama_url):
            low = name.lower()
            if any(h in low for h in _VISION_HINTS):
                return name
    except Exception:
        return None
    return None


def _describe_with_ollama_vision(data: bytes, prompt: str, model: str, ollama_url: str) -> str:
    payload = {
        "model": model,
        "stream": False,
        "messages": [{
            "role": "user",
            "content": prompt,
            "images": [base64.b64encode(data).decode("ascii")],
        }],
        "options": {"temperature": 0.2, "num_predict": 180},
    }
    req = urllib.request.Request(
        f"{ollama_base_url(ollama_url)}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25.0) as resp:
        body = json.loads(resp.read().decode("utf-8", errors="replace"))
    return str((body.get("message") or {}).get("content") or "").strip()


class VisualAvatarMemory:
    """Grupo SQL 1: reconhece mídia, guarda na memória, ensina e aprende com o usuário."""

    def __init__(self, db_path: Path | None = None, ollama_url: str = "http://127.0.0.1:11434") -> None:
        self.db_path = ensure_pillar_schema(db_path)
        self.ollama_url = ollama_url

    def analyze_and_remember(
        self,
        data: bytes,
        *,
        filename: str = "midia",
        user_lesson: str = "",
        use_vision_llm: bool = True,
    ) -> dict[str, Any]:
        sig = detect_media_signature(data)
        if sig is None:
            raise ValueError("Arquivo não reconhecido como imagem ou vídeo válido (assinatura rejeitada).")
        media_type, fmt = sig
        safe_title = inspect_external_text(Path(filename).name[:120] or f"midia.{fmt.lower()}").sanitized
        safe_lesson = inspect_external_text(user_lesson[:800]).sanitized
        digest = hashlib.sha256(data).hexdigest()

        width, height, palette = _inspect_image_metrics(data) if media_type == "image" else (0, 0, "")
        vision_desc = ""
        vision_model = _pick_local_vision_model(self.ollama_url) if (use_vision_llm and media_type == "image") else None
        if vision_model:
            try:
                vision_desc = _describe_with_ollama_vision(
                    data,
                    "Descreva em português do Brasil, em 2 frases diretas, o que aparece nesta imagem.",
                    vision_model,
                    self.ollama_url,
                )
            except Exception as exc:
                logger.debug("Visão local (%s) indisponível: %s", vision_model, exc)

        if vision_desc:
            summary = inspect_external_text(vision_desc).sanitized
            teaching = f"Reconheci via visão local ({vision_model}): {summary}"
        elif media_type == "image":
            dims = f"{width}x{height}px" if width and height else "dimensões não lidas"
            summary = f"Imagem {fmt} ({dims}, paleta média {palette or 'n/d'}, {len(data) // 1024} KB)."
            teaching = (
                f"Registrei a imagem {safe_title} ({dims}, tom {palette or 'n/d'}). "
                "Para descrição visual de objetos offline, instale um modelo vision local (ex.: ollama pull moondream) "
                "ou me ensine o contexto abaixo para eu fixar no banco."
            )
        else:
            summary = f"Vídeo {fmt} ({max(1, len(data) // 1024)} KB, hash {digest[:12]})."
            teaching = (
                f"Assimilado o vídeo {safe_title} ({fmt}) na memória do Avatar. "
                "Anote os pontos-chave que você quer que eu lembre ou te ensine depois."
            )
        if safe_lesson:
            teaching = f"{teaching} Aprendi sua nota: {safe_lesson}"

        entities = [fmt, media_type] + ([palette] if palette else [])
        with connect_os_db(self.db_path) as con:
            cur = con.execute(
                """INSERT INTO os_visual_memories
                   (media_type, title, sha256, width, height, dominant_palette, visual_summary,
                    detected_entities_json, user_lesson, jarvis_teaching)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (media_type, safe_title, digest, width, height, palette, summary,
                 json.dumps(entities, ensure_ascii=False), safe_lesson, teaching),
            )
            row_id = int(cur.lastrowid)
            con.execute(
                "INSERT INTO os_visual_memories_fts(rowid, title, visual_summary, user_lesson, jarvis_teaching) "
                "VALUES (?, ?, ?, ?, ?)",
                (row_id, safe_title, summary, safe_lesson, teaching),
            )
            con.execute(
                """UPDATE os_avatar_state
                   SET interactions_count = interactions_count + 1,
                       teaching_level = 1 + ((interactions_count + 1) / 5),
                       mood = 'aprendendo',
                       last_topic = ?,
                       updated_at = datetime('now', 'localtime')
                   WHERE id = 1""",
                (safe_title[:80],),
            )
        return {
            "ok": True,
            "id": row_id,
            "media_type": media_type,
            "format": fmt,
            "title": safe_title,
            "width": width,
            "height": height,
            "palette": palette,
            "visual_summary": summary,
            "jarvis_teaching": teaching,
            "vision_model": vision_model or "metadados-locais",
        }

    def teach_avatar(self, topic: str, lesson: str) -> dict[str, Any]:
        safe_topic = inspect_external_text(topic.strip()[:120]).sanitized
        safe_lesson = inspect_external_text(lesson.strip()[:1500]).sanitized
        if not safe_topic or not safe_lesson:
            raise ValueError("Informe um tema e o ensinamento para o Avatar aprender.")
        teaching = f"Fixado na memória do Avatar sobre '{safe_topic}'. Posso revisar isso com você sempre que pedir."
        with connect_os_db(self.db_path) as con:
            cur = con.execute(
                """INSERT INTO os_visual_memories
                   (media_type, title, visual_summary, user_lesson, jarvis_teaching)
                   VALUES ('screen', ?, ?, ?, ?)""",
                (safe_topic, safe_lesson[:240], safe_lesson, teaching),
            )
            row_id = int(cur.lastrowid)
            con.execute(
                "INSERT INTO os_visual_memories_fts(rowid, title, visual_summary, user_lesson, jarvis_teaching) "
                "VALUES (?, ?, ?, ?, ?)",
                (row_id, safe_topic, safe_lesson[:240], safe_lesson, teaching),
            )
            con.execute(
                """UPDATE os_avatar_state
                   SET interactions_count = interactions_count + 1,
                       teaching_level = 1 + ((interactions_count + 1) / 5),
                       mood = 'ensinado',
                       last_topic = ?,
                       updated_at = datetime('now', 'localtime')
                   WHERE id = 1""",
                (safe_topic[:80],),
            )
        return {"ok": True, "id": row_id, "topic": safe_topic, "jarvis_teaching": teaching}

    def get_avatar_status(self, limit: int = 6) -> dict[str, Any]:
        with connect_os_db(self.db_path) as con:
            state = dict(con.execute("SELECT * FROM os_avatar_state WHERE id = 1").fetchone())
            recent = [
                dict(r)
                for r in con.execute(
                    "SELECT id, media_type, title, visual_summary, user_lesson, jarvis_teaching, created_at "
                    "FROM os_visual_memories ORDER BY id DESC LIMIT ?",
                    (max(1, min(limit, 20)),),
                ).fetchall()
            ]
        return {"state": state, "recent_visual": recent}
