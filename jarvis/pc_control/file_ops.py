"""Operações de arquivos e pastas no Windows com trava de segredos e risco proporcional."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
import re
import shutil
import subprocess
import zipfile

from jarvis.services.pc_tools import ToolResult, is_secret_path
from jarvis.text_utils import normalize

_HOME = Path.home()
_JARVIS_ROOT = Path(__file__).resolve().parents[2]
_ESCRITORIO = _JARVIS_ROOT.parent

_ALIASES: dict[str, Path] = {
    "downloads": _HOME / "Downloads",
    "documentos": _HOME / "Documents",
    "documents": _HOME / "Documents",
    "desktop": _HOME / "Desktop",
    "area de trabalho": _HOME / "Desktop",
    "imagens": _HOME / "Pictures",
    "videos": _HOME / "Videos",
    "musicas": _HOME / "Music",
    "escritorio virtual": _ESCRITORIO,
    "jarvis": _JARVIS_ROOT,
    "biblioteca": _JARVIS_ROOT / "biblioteca",
    "arquivos": _JARVIS_ROOT / "cerebro" / "arquivos",
}

_SYSTEM_PROTECTED_RE = re.compile(
    r"^(?:[a-z]:\\?|[a-z]:\\(?:windows|program files(?: \(x86\))?|programdata|users)\\?)$|"
    r"\\windows\\system32\b|\\start menu\\programs\\startup\b|trava_cerebro|command_policy|security_guard",
    re.I,
)


def resolve_user_path(raw: str) -> Path:
    """Resolve apelidos populares ('downloads/projetos', 'area de trabalho') ou caminhos absolutos."""
    text = (raw or "").strip().strip("\"'")
    if not text:
        return _HOME
    norm = normalize(text)
    if norm in _ALIASES:
        return _ALIASES[norm]
    for alias, base in sorted(_ALIASES.items(), key=lambda kv: -len(kv[0])):
        for sep in ("/", "\\"):
            prefix = alias + sep
            if norm.startswith(prefix):
                resto = text[len(alias) + 1 :].lstrip("/\\")
                return (base / resto).resolve()
    return Path(text).expanduser().resolve()


def _guard_path(path: Path) -> ToolResult | None:
    s = str(path)
    if is_secret_path(path):
        return ToolResult.deny("arquivo ou pasta protegida de segredos/credenciais.")
    if _SYSTEM_PROTECTED_RE.search(s):
        return ToolResult.deny("pasta protegida do sistema Windows ou da trava de segurança.")
    return None


def create_folder(path_str: str) -> ToolResult:
    """Cria uma pasta nova (ação segura e rotineira — executa direto)."""
    if not (path_str or "").strip():
        return ToolResult("Faltou dizer o nome ou caminho da pasta.", ok=False)
    target = resolve_user_path(path_str)
    blocked = _guard_path(target)
    if blocked:
        return blocked
    if target.exists():
        return ToolResult(f"A pasta {target.name} já existe em {target.parent.name}.")
    target.mkdir(parents=True, exist_ok=True)
    return ToolResult(f"Pasta {target.name} criada em {target.parent.name}.")


def copy_entry(src: str, dst: str, *, confirmed: bool = False) -> ToolResult:
    """Copia arquivo ou pasta; sobrescrever destino existente pede confirmação."""
    p_src, p_dst = resolve_user_path(src), resolve_user_path(dst)
    for p in (p_src, p_dst):
        blocked = _guard_path(p)
        if blocked:
            return blocked
    if not p_src.exists():
        return ToolResult(f"Não encontrei '{p_src.name}' para copiar.", ok=False)
    final_dst = p_dst / p_src.name if p_dst.is_dir() else p_dst
    if final_dst.exists() and not confirmed:
        return ToolResult.confirm(f"O destino {final_dst.name} já existe. Vou sobrescrever com a cópia. Confirma?")
    final_dst.parent.mkdir(parents=True, exist_ok=True)
    if p_src.is_dir():
        shutil.copytree(p_src, final_dst, dirs_exist_ok=True)
    else:
        shutil.copy2(p_src, final_dst)
    return ToolResult(f"Copiei {p_src.name} para {final_dst.parent.name}.")


def move_or_rename(src: str, dst: str, *, confirmed: bool = False) -> ToolResult:
    """Move ou renomeia arquivo/pasta (risco médio — pede confirmação)."""
    p_src, p_dst = resolve_user_path(src), resolve_user_path(dst)
    for p in (p_src, p_dst):
        blocked = _guard_path(p)
        if blocked:
            return blocked
    if not p_src.exists():
        return ToolResult(f"Não encontrei '{p_src.name}' para mover ou renomear.", ok=False)
    if not confirmed:
        return ToolResult.confirm(f"Vou mover ou renomear {p_src.name} para {p_dst}. Confirma?")
    p_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(p_src), str(p_dst))
    return ToolResult(f"Movi {p_src.name} para {p_dst.name}.")


def _send_to_recycle_bin(path: Path) -> bool:
    class _SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", wintypes.LPVOID), ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    op = _SHFILEOPSTRUCTW(0, 3, f"{path}\0\0", None, 0x0040 | 0x0010 | 0x0004, False, None, None)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0


def delete_entry(path_str: str, *, confirmed: bool = False, use_trash: bool = True) -> ToolResult:
    """Apaga arquivo ou pasta enviando para a Lixeira (risco alto — sempre pede confirmação)."""
    target = resolve_user_path(path_str)
    blocked = _guard_path(target)
    if blocked:
        return blocked
    if not target.exists():
        return ToolResult(f"Não encontrei '{target.name}' para apagar.", ok=False)
    if not confirmed:
        return ToolResult.confirm(f"Atenção, ação de risco alto: vou enviar {target.name} para a Lixeira. Confirma?")
    if use_trash and _send_to_recycle_bin(target):
        return ToolResult(f"Enviei {target.name} para a Lixeira.")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return ToolResult(f"Removi {target.name}.")


def extract_zip(zip_path: str, dest_dir: str = "", *, confirmed: bool = False) -> ToolResult:
    """Descompacta ZIP com proteção contra Zip Slip (path traversal)."""
    p_zip = resolve_user_path(zip_path)
    blocked = _guard_path(p_zip)
    if blocked:
        return blocked
    if not p_zip.is_file():
        return ToolResult(f"Arquivo ZIP não encontrado: {p_zip.name}.", ok=False)
    p_dst = resolve_user_path(dest_dir) if (dest_dir or "").strip() else p_zip.with_suffix("")
    blocked_dst = _guard_path(p_dst)
    if blocked_dst:
        return blocked_dst
    if p_dst.exists() and any(p_dst.iterdir()) and not confirmed:
        return ToolResult.confirm(f"A pasta {p_dst.name} já tem arquivos. Posso extrair o ZIP por cima? Confirma?")
    p_dst.mkdir(parents=True, exist_ok=True)
    dst_root = p_dst.resolve()
    with zipfile.ZipFile(p_zip, "r") as zf:
        for member in zf.namelist():
            out = (dst_root / member).resolve()
            if dst_root != out and dst_root not in out.parents:
                return ToolResult.deny("arquivo ZIP contém caminho fora da pasta destino (Zip Slip).")
        zf.extractall(dst_root)
    return ToolResult(f"Extraí {p_zip.name} na pasta {p_dst.name}.")


def open_in_explorer(path_str: str, *, select: bool = False) -> ToolResult:
    """Abre pasta ou destaca arquivo no Windows Explorer."""
    target = resolve_user_path(path_str)
    if is_secret_path(target):
        return ToolResult.deny("arquivo protegido de credenciais.")
    if not target.exists():
        return ToolResult(f"Não encontrei o caminho {path_str}.", ok=False)
    args = ["explorer.exe", f"/select,{target}"] if (select and target.is_file()) else ["explorer.exe", str(target)]
    subprocess.Popen(args, shell=False)
    return ToolResult(f"Abri {target.name} no Explorador de Arquivos.")
