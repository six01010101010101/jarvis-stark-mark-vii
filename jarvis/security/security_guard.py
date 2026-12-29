"""Módulo de cibersegurança e higienização defensiva do J.A.R.V.I.S."""

from __future__ import annotations

from pathlib import Path
import re

DANGEROUS_SHELL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"[;&|`$><]"),
    re.compile(r"\$\([^\)]*\)"),
    re.compile(r"\b(?:powershell|cmd|bash|sh|exec|system|popen)\b", re.IGNORECASE),
)

SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
    re.compile(r"\bsk-[a-zA-Z0-9_\-]{20,}"),                         # OpenAI, Anthropic, Hub
    re.compile(r"\b(?:sk|pk|rk|xi)_[a-zA-Z0-9_]{20,}"),              # ElevenLabs, Stripe
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|glpat-[\w\-]{16,})"),
    re.compile(r"\b(?:gsk_|xai-|hf_|nvapi-|sbp_|sb_secret_|EAA)[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{10,}|\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\b\d{8,10}:AA[\w\-]{30,}"),                         # bot do Telegram
    re.compile(r"\beyJ[\w\-]{8,}\.[\w\-]{8,}\.[\w\-]{8,}"),            # JWT (Supabase, logins)
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL),
    re.compile(r"(?<=://)[^\s/:@]+:[^\s/@]+(?=@)"),                  # usuário:senha dentro de um endereço
    re.compile(r"Bearer\s+[a-zA-Z0-9_\-\.]+", re.IGNORECASE),
    re.compile(r"(?:api[_-]?key|secret|passw(?:or)?d|senha|token)['\"]?\s*[:=]\s*['\"]?([^\s'\",;]{8,})['\"]?", re.IGNORECASE),
)


class SecurityGuard:
    """Guarda defensivo contra injeção de comandos, travessia de pastas e vazamento de chaves."""

    @staticmethod
    def sanitize_command_argument(arg: str) -> str:
        """Limpa argumentos de entrada removendo caracteres perigosos de interpolação shell."""
        if not arg:
            return ""
        cleaned = re.sub(r"[;&|`$><\"'()\n\r]", "", arg)
        return cleaned.strip()

    @staticmethod
    def is_safe_shell_input(text: str) -> bool:
        """Valida se uma instrução de texto não contém vetores óbvios de exploração de shell."""
        if not text:
            return True
        for pattern in DANGEROUS_SHELL_PATTERNS:
            if pattern.search(text):
                return False
        return True

    @staticmethod
    def is_safe_path(target_path: str | Path, base_dir: Path | None = None) -> bool:
        """Verifica se o caminho fornecido não possui path traversal (..) ou foge da raiz segura."""
        raw_str = str(target_path)
        if ".." in raw_str or "\x00" in raw_str:
            return False
        try:
            resolved = Path(target_path).resolve()
            if base_dir:
                return resolved.is_relative_to(base_dir.resolve())
            return True
        except Exception:
            return False

    @staticmethod
    def redact_secrets(text: str) -> str:
        """Oculta tokens de API, senhas e credenciais confidenciais de logs e do sintetizador de voz."""
        if not text:
            return ""
        sanitized = text
        for pattern in SECRET_PATTERNS:
            sanitized = pattern.sub("[REDACTED_CREDENTIAL]", sanitized)
        return sanitized

    @staticmethod
    def tem_chave(text: str) -> bool:
        """True se o texto tem uma chave de verdade (formatos conhecidos; ignora "senha: ..." solto, que é comum em código)."""
        return any(p.search(text or "") for p in SECRET_PATTERNS[:-2])

    @staticmethod
    def validate_chat_input(text: str, max_length: int = 4096) -> tuple[bool, str]:
        """Garante tamanho razoável e ausência de caracteres nulos ou ataques de buffer."""
        if not text:
            return False, "Mensagem vazia."
        if len(text) > max_length:
            return False, f"Tamanho excede o limite permitido de {max_length} caracteres."
        if "\x00" in text:
            return False, "Caractere nulo não permitido."
        return True, "OK"
