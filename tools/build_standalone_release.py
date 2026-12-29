"""Gera a pasta standalone 'Jarvis GitHub Link' 100% limpa, sanitizada e pronta para repo público."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import sys

JARVIS_ROOT = Path(__file__).resolve().parents[1]
if str(JARVIS_ROOT) not in sys.path:
    sys.path.insert(0, str(JARVIS_ROOT))
DEFAULT_TARGET = Path(r"C:\Users\SEU_USUARIO\Downloads\Jarvis GitHub Link")

_SKIP_DIRS = frozenset({
    ".git", ".venv", "__pycache__", ".pytest_cache", "logs", "cerebro", "amostras-voz",
    ".esfera-perfil", "screenshots", "jarvis_artifacts", "github_repos", "build", "dist", "biblioteca",
})
_SKIP_FILES = frozenset({
    ".env", "configuracoes.json", "config.escritorio.json", "diagnostico-jarvis.txt",
    "jarvis_memory.db", "jarvis_memory.db-shm", "jarvis_memory.db-wal", "jarvis_library.db",
})
_SKIP_EXTS = frozenset({".db", ".sqlite", ".log", ".onnx", ".pyc", ".pyo", ".tmp", ".mp3"})

_SECRET_RE = re.compile(
    r"AIza[0-9A-Za-z\-_]{35}|\bsk-(?:ant-|or-)?[A-Za-z0-9_\-]{20,}|\bgh[pousr]_[A-Za-z0-9]{30,}|"
    r"\bgithub_pat_\w{30,}|\bhf_[A-Za-z0-9]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----",
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@(?:gmail|googlemail|hotmail|outlook|live|yahoo|icloud|uol|bol)\.com(?:\.br)?", re.I)

_STANDALONE_README = """# J.A.R.V.I.S. — Assistente de Voz Local & Agente de IA (Edição Standalone)

> **Criado por Ken Kobayashi** · GitHub: [https://github.com/six01010101010101](https://github.com/six01010101010101)

Assistente de voz em **Português do Brasil** com arquitetura modular, voz neural humanizada, controle seguro da máquina Windows (Allowlist + confirmação proporcional), biblioteca de conhecimento SQLite FTS5, planejamento de viagens, orquestrador de agentes de código e **conector plug-and-play opcional para o seu próprio Escritório Virtual**.

## Recursos incluídos
- **PT-BR travado** (só troca de idioma quando você mandar) + higienização fonética de siglas e termos técnicos.
- **Respostas em 2 velocidades**: `< 1 s` para perguntas rápidas/óbvias (Ollama local) e `"Só um instante."` + `<= 5 s` para perguntas complexas.
- **Conversa contínua de amigo fiel**: fecha após 10 s de silêncio ou `"Jarvis Stop"`, e volta com `"Jarvis Open"`.
- **Sinalização falada** ao abrir/fechar apps, janelas e sites + **confirmação obrigatória** em alterações de hardware/Windows/arquivos perigosos.
- **Biblioteca local (`jarvis_memory.db`)**: lê livros em `.pdf`, `.epub`, `.txt` e `.md` e indexa em SQLite FTS5 + aprendizados estruturados.
- **Multi-cérebro pronto para sua conta**: Ollama local (`llama3.2:3b`), Google Gemini e Claude Code.
- **Conector opcional de Escritório Virtual**: integre sua própria Agência, n8n, Hub de IA, Pixel Agents, AdsPower/Dolphin Anty e Supabase sem depender da máquina do autor.

## Instalação Rápida (Windows — Conta ADM)
1. Baixe ou clone este repositório.
2. Clique com o botão direito em **`INSTALAR_JARVIS_ADM.bat`** → **Executar como Administrador** (ou rode `powershell -ExecutionPolicy Bypass -File .\\INSTALAR_JARVIS_ADM.ps1`).
3. O instalador configura automaticamente:
   - Python `.venv` e todas as dependências;
   - **Ollama local** + download do modelo rápido `llama3.2:3b`;
   - **Gemini API** (pede sua chave pessoal e grava apenas no seu `.env` local);
   - **Claude Code CLI** (faça login na sua conta com `claude login`).
4. Inicie com **`INICIAR_JARVIS.bat`**.

## Integrar ao seu próprio Escritório Virtual (Opcional)
1. Renomeie `config.escritorio.example.json` para `config.escritorio.json`.
2. Troque `"ativo": false` para `"ativo": true` e informe as URLs locais dos seus serviços (Agência, n8n, Hub de IA, Pixel Agents, AdsPower/Dolphin Anty).

## Créditos & Licença
- Autor e Idealizador: **Ken Kobayashi** — [https://github.com/six01010101010101](https://github.com/six01010101010101)
- Consulte `CREDITOS.md` para detalhes completos.
"""

_CREDITOS_MD = """# Créditos — J.A.R.V.I.S.

- **Criador & Desenvolvedor Principal**: **Ken Kobayashi**
- **GitHub Oficial**: [https://github.com/six01010101010101](https://github.com/six01010101010101)
- **Repositório Principal**: [https://github.com/six01010101010101/jarvis-stark-mark-vii](https://github.com/six01010101010101/jarvis-stark-mark-vii)

Ao reutilizar, estudar ou adaptar este projeto, mantenha os créditos ao autor original acima.
"""

_ADM_BAT = """@echo off
title J.A.R.V.I.S. - Instalador Oficial ADM
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0INSTALAR_JARVIS_ADM.ps1"
pause
"""


def _sanitize_text(path: Path, text: str) -> str:
    if path.name == "config.js" and path.parent.name == "painel-admin":
        return "// Configure aqui a URL e a chave anon pública do SEU projeto Supabase.\nwindow.SUPABASE_URL = '';\nwindow.SUPABASE_ANON_KEY = '';\n"
    if path.name == "user_profile.py":
        text = re.sub(r'(name:\s*str\s*=\s*)"[^"]*"', r'\1"Seu Nome"', text)
        text = re.sub(r'(youtube_email:\s*str\s*=\s*)"[^"]*"', r'\1"seu-email@exemplo.com"', text)
        text = re.sub(r'(google_email:\s*str\s*=\s*)"[^"]*"', r'\1"seu-email@exemplo.com"', text)
        text = re.sub(r'(whatsapp_number:\s*str\s*=\s*)"[^"]*"', r'\1"5511900000000"', text)
        text = re.sub(r'(instagram_handle:\s*str\s*=\s*)"[^"]*"', r'\1"seu_instagram"', text)
    user = Path.home().name
    if user and len(user) >= 3:
        text = re.sub(rf"([A-Za-z]:[\\/]+Users[\\/]+){re.escape(user)}(?![\w.-])", r"\1SEU_USUARIO", text, flags=re.I)
        text = re.sub(rf"\b{re.escape(user)}\b", "seu_usuario", text, flags=re.I)
    text = _EMAIL_RE.sub("seu-email@exemplo.com", text)
    return text


def build_standalone(target_dir: Path = DEFAULT_TARGET) -> dict[str, object]:
    """Cria/atualiza a pasta limpa 'Jarvis GitHub Link' verificando zero vazamento de segredos."""
    if target_dir.exists():
        for child in list(target_dir.iterdir()):
            if child.name == ".git":
                continue
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    else:
        target_dir.mkdir(parents=True, exist_ok=True)

    copied = 0
    leaks: list[str] = []

    for root_str, dirnames, filenames in os.walk(JARVIS_ROOT):
        rel_root = Path(root_str).relative_to(JARVIS_ROOT)
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not d.startswith(".venv")]
        for fname in filenames:
            if fname in _SKIP_FILES:
                continue
            src = Path(root_str) / fname
            if src.suffix.lower() in _SKIP_EXTS:
                continue
            if rel_root.parts and rel_root.parts[0] == "jarvis_sounds" and "tts_cache" in rel_root.parts:
                continue
            dst = target_dir / rel_root / fname
            dst.parent.mkdir(parents=True, exist_ok=True)
            raw = src.read_bytes()
            if b"\0" not in raw[:4096]:
                try:
                    txt = _sanitize_text(src, raw.decode("utf-8"))
                    is_test_file = bool(rel_root.parts and rel_root.parts[0] == "tests")
                    if not is_test_file and _SECRET_RE.search(txt):
                        leaks.append(str(rel_root / fname))
                        continue
                    dst.write_text(txt, encoding="utf-8")
                    copied += 1
                    continue
                except UnicodeDecodeError:
                    pass
            shutil.copy2(src, dst)
            copied += 1

    # Arquivos exclusivos da edição standalone pronta para qualquer usuário baixar no GitHub
    (target_dir / "README.md").write_text(_STANDALONE_README, encoding="utf-8")
    (target_dir / "CREDITOS.md").write_text(_CREDITOS_MD, encoding="utf-8")
    shutil.copy2(JARVIS_ROOT / "tools" / "INSTALAR_JARVIS_ADM.ps1", target_dir / "INSTALAR_JARVIS_ADM.ps1")
    (target_dir / "INSTALAR_JARVIS_ADM.bat").write_text(_ADM_BAT, encoding="utf-8")
    (target_dir / "biblioteca").mkdir(exist_ok=True)
    if (JARVIS_ROOT / "biblioteca" / "LEIA-ME.txt").is_file():
        shutil.copy2(JARVIS_ROOT / "biblioteca" / "LEIA-ME.txt", target_dir / "biblioteca" / "LEIA-ME.txt")

    from jarvis.ecosystem.escritorio_conector import save_office_example
    save_office_example(target_dir / "config.escritorio.example.json")

    return {"ok": not leaks, "destino": str(target_dir), "arquivos_copiados": copied, "bloqueados_por_segredo": leaks}


if __name__ == "__main__":
    print(json.dumps(build_standalone(), ensure_ascii=False, indent=2))
