"""Diagnóstico persistente do Jarvis (v1.3.0).

Motivo: no Windows o Jarvis roda via ``pythonw`` (sem console), então
erros de microfone/abertura simplesmente sumiam — o Ken só via "não foi
ainda", sem nenhuma pista do que falhou. Este módulo grava um log em
texto simples (``logs/diagnostico-jarvis.txt``, ao lado do programa) com
a enumeração de microfones, cada tentativa de abertura, janelas de
silêncio absoluto e exceções não tratadas, para o usuário (ou o suporte)
conseguir ver o que aconteceu de verdade.

Tudo aqui é "nunca levanta exceção": diagnóstico não pode derrubar o
assistente. A pasta pode ser trocada pela variável de ambiente
``JARVIS_LOG_DIR`` (usada pelos testes).
"""

from __future__ import annotations

import logging
import os
import platform
import subprocess
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

logger = logging.getLogger(__name__)

LOG_FILE_NAME = "diagnostico-jarvis.txt"
# v1.4.0: rotação por tamanho (antes o arquivo crescia sem limite — 2 MB+).
MAX_LOG_BYTES = 1_000_000
LOG_BACKUPS = 3
_lock = threading.Lock()
_setup_done = False
_excepthook_installed = False
_original_excepthook: Callable[..., None] | None = None

# -- erros de captura do microfone (v1.3.3, Frente A) -----------------------
# Registro agregado de TODA exceção que a captura levanta: tipo + mensagem
# + quantas vezes + primeiro/último horário. O loop de captura engolia
# esses erros (ou só os jogava no logger, que some no pythonw) — o Ken
# só via "Reconectando" sem parar, sem nenhuma pista do motivo.
_capture_errors: dict[str, dict[str, object]] = {}
_capture_errors_lock = threading.Lock()
MAX_CAPTURE_ERROR_ENTRIES = 50


def record_capture_error(exc: BaseException) -> dict[str, object]:
    """Registra uma exceção de captura e devolve a entrada agregada.

    Nunca levanta exceção. A linha no arquivo de log só é escrita na
    1ª ocorrência e a cada 25ª (um overflow em rajada não pode encher
    o disco); o registro agregado — tipo, mensagem, contagem, último
    horário — está sempre completo e aparece em ``mic_status_line`` e
    em ``diagnostic_text``.
    """
    try:
        exc_type = type(exc).__name__
        message = (str(exc) or exc_type)[:160].strip() or exc_type
        now = datetime.now()
        stamp = now.strftime("%Y-%m-%d %H:%M:%S")
        key = f"{exc_type}: {message}"
        with _capture_errors_lock:
            entry = _capture_errors.get(key)
            if entry is None:
                if len(_capture_errors) >= MAX_CAPTURE_ERROR_ENTRIES:
                    _capture_errors.pop(next(iter(_capture_errors)))
                entry = {"type": exc_type, "message": message, "count": 0,
                         "first": stamp, "last": stamp, "_sort": now}
                _capture_errors[key] = entry
            entry["count"] = int(entry["count"]) + 1
            entry["last"] = stamp
            entry["_sort"] = now
            count = int(entry["count"])
        if count == 1 or count % 25 == 0:
            diag_log(f"Erro de captura do microfone [{exc_type}]: {message} (vez {count})")
        return {k: v for k, v in entry.items() if not str(k).startswith("_")}
    except Exception:
        return {}


def capture_error_entries() -> list[dict[str, object]]:
    """Entradas agregadas de erros de captura (mais recente por último)."""
    try:
        with _capture_errors_lock:
            entries = [dict(e) for e in _capture_errors.values()]
        entries.sort(key=lambda e: e.get("_sort") or datetime.min)
        return [{k: v for k, v in e.items() if not str(k).startswith("_")}
                for e in entries]
    except Exception:
        return []


def reset_capture_errors() -> None:
    """Limpa o registro de erros de captura (testes / nova sessão)."""
    try:
        with _capture_errors_lock:
            _capture_errors.clear()
    except Exception:
        pass


def mic_status_line() -> str:
    """Linha de saúde do microfone para a tela.

    "Microfone: OK" sem nenhum erro registrado; senão o último erro
    com tipo, resumo, contagem e horário: "Microfone: último erro:
    OSError: ... (12x, 03:44:12)".
    """
    try:
        entries = capture_error_entries()
        if not entries:
            return "Microfone: OK"
        last = entries[-1]
        when = str(last.get("last", ""))[-8:]
        return (
            f"Microfone: último erro: {last.get('type')}: {last.get('message')} "
            f"({int(last.get('count', 1))}x, {when})"
        )
    except Exception:
        return "Microfone: OK"


def log_path() -> Path:
    """Caminho do arquivo de diagnóstico.

    ``JARVIS_LOG_DIR`` (se definida) manda; senão ``logs/`` ao lado da
    raiz do programa (pai do pacote ``jarvis``).
    """
    override = os.getenv("JARVIS_LOG_DIR", "").strip()
    if override:
        return Path(override) / LOG_FILE_NAME
    root = Path(__file__).resolve().parent.parent
    return root / "logs" / LOG_FILE_NAME


def diag_log(message: object) -> None:
    """Acrescenta uma linha com data/hora ao log de diagnóstico.

    Nunca levanta exceção (disco cheio, pasta sem permissão etc. são
    ignorados silenciosamente — o assistente continua).
    """
    try:
        path = log_path()
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        text = _redact(str(message))
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            _rotate_if_needed(path)
            with path.open("a", encoding="utf-8", errors="replace") as fh:
                fh.write(f"[{stamp}] {text}\n")
    except Exception:
        pass


def _redact(text: str) -> str:
    """Nada de senha/chave/token no log (v1.4.0)."""
    try:
        from jarvis.security.security_guard import SecurityGuard

        return SecurityGuard.redact_secrets(text)
    except Exception:
        return text


def _rotate_if_needed(path: Path) -> None:
    """diagnostico-jarvis.txt -> .1 -> .2 -> .3 quando passa de MAX_LOG_BYTES."""
    try:
        if not path.exists() or path.stat().st_size < MAX_LOG_BYTES:
            return
        for i in range(LOG_BACKUPS, 0, -1):
            older = path.with_name(f"{path.name}.{i}")
            newer = path.with_name(f"{path.name}.{i - 1}") if i > 1 else path
            if older.exists() and i == LOG_BACKUPS:
                older.unlink()
            if newer.exists():
                newer.replace(older)
    except OSError:
        pass


class _DiagHandler(logging.Handler):
    """Manda os registros do logger 'jarvis' pelo mesmo escritor do diag_log
    (um arquivo, um escritor, com rotação) — antes um FileHandler mantinha o
    arquivo aberto em paralelo e impedia a rotação."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            diag_log(f"{record.levelname} {record.name}: {record.getMessage()}"
                     + (f"\n{self.formatException(record.exc_info)}" if record.exc_info else ""))
        except Exception:
            pass

    def formatException(self, exc_info) -> str:  # type: ignore[no-untyped-def]
        return "".join(traceback.format_exception(*exc_info)).rstrip()


def install_excepthook(on_error: Callable[[BaseException], None] | None = None) -> None:
    """Instala um ``sys.excepthook`` que registra o erro no diagnóstico.

    Encadeia o hook anterior (o traceback continua aparecendo onde
    aparecia) e, se ``on_error`` for dado, chama-o com a exceção (ex.:
    para a interface mostrar um aviso em linguagem simples). Idempotente
    quanto ao encadeamento: chamar de novo só troca o callback.
    """
    global _excepthook_installed, _original_excepthook
    if not _excepthook_installed:
        _original_excepthook = sys.excepthook
        _excepthook_installed = True
    original = _original_excepthook

    def _hook(exc_type, exc, tb) -> None:  # type: ignore[no-untyped-def]
        try:
            detail = "".join(traceback.format_exception(exc_type, exc, tb))
            diag_log(f"ERRO NÃO TRATADO:\n{detail.rstrip()}")
        except Exception:
            pass
        if on_error is not None and exc is not None:
            try:
                on_error(exc)
            except Exception:
                pass
        if original is not None:
            try:
                original(exc_type, exc, tb)
            except Exception:
                pass

    sys.excepthook = _hook


def setup_diagnostics(on_error: Callable[[BaseException], None] | None = None) -> Path:
    """Prepara o diagnóstico: arquivo de log + handler + excepthook.

    Idempotente: chamadas seguintes não duplicam handler nem hook (só
    atualizam o callback de erro, se um novo for passado). Retorna o
    caminho do arquivo de log.
    """
    global _setup_done
    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
    except Exception:
        pass
    if not _setup_done:
        try:
            handler = _DiagHandler()
            handler.setLevel(logging.INFO)
            jarvis_logger = logging.getLogger("jarvis")
            jarvis_logger.addHandler(handler)
            if jarvis_logger.level == logging.NOTSET or jarvis_logger.level > logging.INFO:
                jarvis_logger.setLevel(logging.INFO)
        except Exception:
            pass
        _setup_done = True
        diag_log(f"Diagnóstico iniciado (versão {_version()}, {platform.platform()}).")
    install_excepthook(on_error)
    return path


def _version() -> str:
    try:
        from jarvis import __version__

        return str(__version__)
    except Exception:
        return "desconhecida"


def _device_line(dev: object) -> str:
    index = getattr(dev, "index", "?")
    name = getattr(dev, "name", "?")
    host_api = getattr(dev, "host_api", "") or "?"
    is_default = bool(getattr(dev, "is_default", False))
    rate = getattr(dev, "sample_rate", "?")
    channels = getattr(dev, "channels", "?")
    return (
        f"  índice={index} nome={name!r} host_api={host_api!r} "
        f"padrão_windows={'sim' if is_default else 'não'} "
        f"taxa_nativa={rate} canais={channels}"
    )


def log_device_enumeration(
    raw_devices: Iterable[object] | None,
    deduped: Iterable[object] | None = None,
    selection_source: str = "",
    chosen: object | None = None,
) -> None:
    """Registra a enumeração completa de microfones e a escolha feita.

    ``raw_devices`` é a lista bruta do PyAudio (uma entrada por host
    API — o mesmo microfone físico aparece várias vezes); ``deduped`` é
    a lista já colapsada que a tela mostra; ``chosen`` pode ser um
    ``AudioDeviceInfo``, um índice ou ``None``; ``selection_source``
    explica o porquê (ex.: "salvo", "padrao_windows", "heuristica",
    "usuario", "alternativa_host_api").
    """
    try:
        raw = list(raw_devices or [])
        lines = [f"Enumeração de microfones: {len(raw)} entrada(s) bruta(s) (por host API):"]
        lines.extend(_device_line(d) for d in raw)
        if deduped is not None:
            ded = list(deduped)
            lines.append(f"Após deduplicar por aparelho físico: {len(ded)} microfone(s):")
            lines.extend(_device_line(d) for d in ded)
        if chosen is None:
            lines.append("Microfone escolhido: nenhum")
        elif isinstance(chosen, int):
            lines.append(f"Microfone escolhido: índice={chosen}")
        else:
            lines.append(f"Microfone escolhido:{_device_line(chosen)[1:]}")
        if selection_source:
            lines.append(f"Motivo da escolha: {selection_source}")
        diag_log("\n".join(lines))
    except Exception:
        pass


def diagnostic_text(max_lines: int = 200) -> str:
    """Texto de diagnóstico para mostrar/copiar: versão, sistema e o log.

    Inclui as últimas ``max_lines`` linhas do arquivo (o resto é
    histórico antigo). Nunca levanta exceção.
    """
    header = [
        f"Jarvis versão {_version()}",
        f"Sistema: {platform.platform()}",
        f"Python: {platform.python_version()} ({sys.executable})",
        f"Arquivo de log: {log_path()}",
        "-" * 60,
    ]
    try:
        entries = capture_error_entries()
        header.append("Erros de captura do microfone:")
        if entries:
            for entry in entries:
                header.append(
                    f"  • {entry.get('type')}: {entry.get('message')} — "
                    f"{int(entry.get('count', 1))}x, último às {entry.get('last')}"
                )
        else:
            header.append("  (nenhum erro de captura registrado)")
        header.append("-" * 60)
    except Exception:
        pass
    try:
        path = log_path()
        if path.exists():
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            tail = lines[-max(1, int(max_lines)):]
            header.extend(tail if tail else ["(log vazio)"])
        else:
            header.append("(log ainda não criado)")
    except Exception as exc:
        header.append(f"(não consegui ler o log: {exc})")
    return "\n".join(header)


def open_logs_folder() -> bool:
    """Abre a pasta de logs no explorador de arquivos. Retorna sucesso."""
    try:
        folder = log_path().parent
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(str(folder))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
        return True
    except Exception:
        return False
