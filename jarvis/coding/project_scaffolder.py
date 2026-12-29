"""Criação segura de pastas de projeto, TAREFA-JARVIS.md, clipboard e gerador local Ollama."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import urllib.request
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.paths import central_ken_dir, escritorio_root
from jarvis.services.ollama_optimizer import DEFAULT_NUM_CTX, ollama_stream_chat, strip_thinking
from jarvis.services.ollama_routing import CODE_MODEL, FAST_MODEL, list_installed_models
from jarvis.text_utils import normalize
from jarvis.workspace.profiles_store import resolve_project_dir

logger = logging.getLogger(__name__)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
_STOP_WORDS = frozenset({
    "cria", "criar", "crie", "faz", "fazer", "faca", "monta", "montar", "desenvolve", "desenvolver",
    "codar", "programar", "um", "uma", "o", "a", "os", "as", "de", "do", "da", "dos", "das",
    "para", "pra", "pro", "com", "em", "no", "na", "sobre", "moderno", "bonito", "completo",
})
_HTML_BLOCK_RE = re.compile(r"```(?:html)?\s*(<!doctype html[\s\S]*?</html>|<html[\s\S]*?</html>)\s*```", re.I)


def slugify_project_name(text: str, *, is_website: bool = False) -> str:
    """Gera nome de pasta seguro e legível a partir do nome ou descrição da tarefa."""
    words = [w for w in normalize(text).split() if w and w not in _STOP_WORDS and w.isalnum()]
    picked = words[:4]
    if not picked:
        picked = ["site" if is_website else "projeto", datetime.now().strftime("%Y%m%d-%H%M")]
    elif is_website and picked[0] != "site":
        picked = ["site", *picked[:3]]
    slug = "-".join(picked)[:42].strip("-")
    return re.sub(r"[^a-z0-9_-]", "", slug) or f"projeto-{datetime.now():%H%M%S}"


def prepare_project_workspace(
    task: str,
    *,
    project_hint: str = "",
    is_website: bool = False,
    root: Path | None = None,
) -> tuple[Path, bool]:
    """Reutiliza projeto existente se citado ou cria Central-Ken/projetos/<slug>.

    Retorna (project_dir, created_new).
    """
    esc = root or escritorio_root()
    if project_hint:
        existing = resolve_project_dir(project_hint, root=esc)
        if existing is not None and existing.is_dir():
            return existing, False

    ck_base = (esc / "Central-Ken") if root is not None else central_ken_dir()
    projects_root = ck_base / "projetos"
    projects_root.mkdir(parents=True, exist_ok=True)
    slug = slugify_project_name(project_hint or task, is_website=is_website)
    target = projects_root / slug
    created = not target.exists()
    target.mkdir(parents=True, exist_ok=True)
    return target, created


def write_task_brief(project_dir: Path, task: str, agent_label: str) -> Path:
    """Grava o prompt limpo em TAREFA-JARVIS.md (evita injeção de shell e preserva UTF-8)."""
    brief = project_dir / "TAREFA-JARVIS.md"
    content = (
        f"# Tarefa solicitada via J.A.R.V.I.S.\n\n"
        f"- **Agente:** {agent_label}\n"
        f"- **Criado em:** {datetime.now():%Y-%m-%d %H:%M}\n"
        f"- **Pasta:** {project_dir.name}\n\n"
        f"## Instrução\n\n"
        f"{task.strip()}\n"
    )
    brief.write_text(content, encoding="utf-8")
    return brief


def copy_to_clipboard(text: str, *, runner: Callable[..., Any] = subprocess.run) -> bool:
    """Copia o prompt para a área de transferência do Windows de forma segura (via stdin)."""
    try:
        runner(
            ["powershell.exe", "-NoProfile", "-Command", "$input | Set-Clipboard"],
            input=text,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=5,
            creationflags=_NO_WINDOW,
        )
        return True
    except Exception as exc:
        logger.debug("Clipboard falhou: %s", exc)
        return False


def _fallback_html(task: str, project_name: str) -> str:
    safe_title = re.sub(r"[<>\"'&]", "", project_name.replace("-", " ").title())
    safe_task = re.sub(r"[<>\"'&]", "", task)
    return (
        "<!doctype html>\n<html lang=\"pt-BR\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n<title>{safe_title}</title>\n"
        "<style>body{margin:0;font-family:system-ui,sans-serif;background:#0d1117;color:#eef2f7;display:grid;place-items:center;min-height:100vh}"
        "main{max-width:720px;padding:40px;border-radius:20px;background:#161b22;border:1px solid #30363d;box-shadow:0 20px 50px rgba(0,0,0,.45)}"
        "h1{margin-top:0;color:#58a6ff}p{line-height:1.6;color:#c9d1d9}</style>\n</head>\n<body>\n"
        f"<main><h1>{safe_title}</h1><p>Projeto criado pelo J.A.R.V.I.S.: {safe_task}</p></main>\n</body>\n</html>\n"
    )


def generate_local_website_with_ollama(
    task: str,
    project_dir: Path,
    *,
    ollama_url: str = "",
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> tuple[Path, str]:
    """Gera uma página web completa localmente usando qwen2.5-coder:7b (RTX 4060) e salva index.html."""
    base = (ollama_url or os.getenv("OLLAMA_URL") or _DEFAULT_OLLAMA_URL).strip()
    installed = list_installed_models(base, opener=opener, timeout=1.5)
    model = CODE_MODEL if CODE_MODEL in installed else (FAST_MODEL if FAST_MODEL in installed else (installed[0] if installed else ""))
    html_text = ""
    used = "template_local"

    if model:
        sys_p = (
            "Você é um engenheiro front-end sênior. Gere UM arquivo HTML5 completo, moderno, responsivo e "
            "pronto para produção em Português do Brasil, com CSS moderno em <style> e interatividade em <script>. "
            "Devolva o HTML completo dentro de um bloco ```html ... ``` sem explicações extras."
        )
        try:
            msg = ollama_stream_chat(
                base, model, [{"role": "system", "content": sys_p}, {"role": "user", "content": task}],
                timeout=45.0, num_ctx=DEFAULT_NUM_CTX, num_predict=1800, temperature=0.3, opener=opener,
            )
            raw = strip_thinking(str(msg.get("content") or ""))
            m = _HTML_BLOCK_RE.search(raw)
            if m:
                html_text = m.group(1).strip()
                used = model
            elif "<html" in raw.lower() and "</html>" in raw.lower():
                start = raw.lower().find("<!doctype")
                if start < 0:
                    start = raw.lower().find("<html")
                html_text = raw[start: raw.lower().rfind("</html>") + 7].strip()
                used = model
        except Exception as exc:
            logger.debug("Geração local Ollama falhou: %s", exc)

    if not html_text:
        html_text = _fallback_html(task, project_dir.name)
    out_file = project_dir / "index.html"
    out_file.write_text(html_text, encoding="utf-8")
    return out_file, used
