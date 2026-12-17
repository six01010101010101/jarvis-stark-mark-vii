"""Agente do Jarvis: responde qualquer coisa e age no PC com as ferramentas.

v1.5.0 — o "ambiente total":
- uma só chamada ao modelo com ferramentas (function calling): conversa ou
  pergunta vira texto; ação vira chamada das ferramentas do ``PCToolbox`` (até
  ``MAX_STEPS`` passos) e depois o Jarvis fala o resultado em poucas frases;
- ação perigosa: o loop PARA e o Jarvis pergunta "Confirma?". O "sim" (voz,
  texto ou botão) executa e o modelo resume; "não" cancela. A pendência expira
  em ``PENDING_TTL_SECONDS``;
- cérebros, em ordem: Gemini (modelo por pedido via ``ModelRouter``: rápido no
  dia a dia, forte no difícil) -> reservas compatíveis com OpenAI que rodam no
  PC (Hub LiteLLM com chave, Ollama). A cota gratuita do Gemini acaba rápido;
  sem ela (ou sem internet) o Ollama continua agindo no PC;
- sem nenhum cérebro devolve ``None`` e o registro cai no caminho antigo.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from jarvis.services.model_router import ModelRouter
from jarvis.services.pc_tools import PCToolbox, ToolResult, redact
from jarvis.text_utils import normalize

logger = logging.getLogger(__name__)

MAX_STEPS = 6
PENDING_TTL_SECONDS = 90
REQUEST_TIMEOUT_MS = 45_000

# v1.7.0 — pedido FALADO com prazo (``handle(..., prazo_s=...)``): quando o Claude está fora, a
# reserva tem que responder logo ou desistir logo. Antes, cada modelo do Gemini sobrecarregado
# segurava 45 s (o servidor só desistia aí) e um pedido chegou a passar de 90 s em silêncio.
GEMINI_POR_TENTATIVA_S = 8.0   # cada modelo do Gemini tem no máximo isso (o servidor também para aí)
GEMINI_TENTATIVA_MIN_S = 3.0
SOBRA_LOCAL_S = 6.0            # parte do prazo guardada para a reserva do PC (Ollama / Hub local)
FOLGA_MINIMA_S = 1.0           # com menos que isso no prazo, nem começa outra tentativa

AGENT_INSTRUCTIONS = """
[MODO AGENTE — VOCÊ TEM AS MÃOS NO PC DO KEN]
Você é o J.A.R.V.I.S., o assistente pessoal do Ken no Windows, com ferramentas para agir no PC dele.
- Responda QUALQUER pergunta ou pedido. Se dá para resolver com uma ferramenta, USE a ferramenta em vez de explicar como fazer.
- Para fatos atuais (notícias, preços, cotações, clima, resultados, lançamentos) use pesquisar_internet; se ela falhar, use abrir_pesquisa.
- Trabalho de programação, criar/editar projetos, organizar muitos arquivos ou tarefas longas: use delegar_claude_code
  (o Claude Code trabalha e aparece no escritório virtual). Escreva a tarefa completa e específica.
- Para o PC: prefira as ferramentas específicas (abrir, info_sistema, listar_processos, procurar_arquivos, docker, github);
  use executar_comando (PowerShell) só quando nenhuma outra resolver.
- Nunca leia, mostre ou peça senhas, chaves, tokens ou códigos. Nunca mexa no WhatsApp nem no container evolution.
- Quando uma ferramenta devolver "Bloqueado por segurança", explique em uma frase e ofereça alternativa.
- Sua resposta final será FALADA em voz alta: português do Brasil, 1 a 4 frases curtas, sem markdown, sem listas longas,
  sem caminhos enormes (resuma). Seja direto, amigo e útil; dê a solução, não só o diagnóstico.
"""

_YES = re.compile(r"^(sim|s|confirmo|confirma|confirmado|pode|pode sim|pode fazer|pode ir|pode mandar|manda ver|manda|faz|faca|"
                  r"faz isso|autorizo|autorizado|ok|ok pode|beleza pode|isso|vai|vai la|claro|com certeza|positivo|afirmativo)"
                  r"(\s+(jarvis|por favor|pode|sim))*$")
_NO = re.compile(r"^(nao|n|negativo|cancela|cancelar|cancelado|deixa|deixa pra la|esquece|nao faz|nao precisa|para|pare|"
                 r"melhor nao|nem pensar)(\s+(jarvis|por favor|nao|isso))*$")


def classify_confirmation(utterance: str) -> bool | None:
    text = normalize(utterance or "").strip()
    text = re.sub(r"^jarvis\s+", "", text)
    if _YES.match(text):
        return True
    if _NO.match(text):
        return False
    return None


# ------------------------------------------------------------ reservas --
class OpenAICompatBackend:
    """Cérebro compatível com a API da OpenAI (Ollama, Hub LiteLLM) com ferramentas."""

    def __init__(self, name: str, url: str, model: str, api_key: str = "", *, timeout: float = 90.0,
                 opener: Callable[..., Any] = urllib.request.urlopen) -> None:
        self.name, self.url, self.model, self._key = name, url, model, api_key
        self.timeout = timeout
        self._opener = opener

    @property
    def label(self) -> str:
        return f"{self.name} ({self.model})"

    def alive(self) -> bool:
        from jarvis.services.service_status import http_alive

        base = self.url.split("/v1/")[0]
        return http_alive(base + ("/api/tags" if "11434" in base else "/health/liveliness"), timeout=1.0)

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        body = {"model": self.model, "messages": messages, "tools": tools, "stream": False, "temperature": 0.4}
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        req = urllib.request.Request(self.url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        with self._opener(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]

    def warm_up(self) -> None:
        """Carrega o modelo na memória (o 1º pedido do Ollama leva ~45 s)."""
        if "11434" not in self.url:
            return
        try:
            base = self.url.split("/v1/")[0]
            req = urllib.request.Request(base + "/api/generate", data=json.dumps(
                {"model": self.model, "prompt": "ok", "stream": False, "keep_alive": "10m",
                 "options": {"num_predict": 1}}).encode("utf-8"), headers={"Content-Type": "application/json"})
            with self._opener(req, timeout=180) as resp:
                resp.read()
            logger.info("Reserva local %s pronta.", self.label)
        except Exception as exc:
            logger.info("Reserva local %s não aqueceu: %s", self.label, exc)


@dataclass
class PendingAction:
    name: str
    args: dict[str, Any]
    prompt: str
    contents: list[Any]
    call_part: Any
    model: str
    created: float = field(default_factory=time.monotonic)
    backend: Any = None  # None = Gemini; senão o OpenAICompatBackend


class PCAgent:
    def __init__(
        self,
        client: Any,
        toolbox: PCToolbox,
        router: ModelRouter,
        *,
        system_prompt: Callable[[], str] = lambda: "",
        on_activity: Callable[[str, str], None] | None = None,
        on_event: Callable[[str, str], None] | None = None,
        enabled: bool = True,
        clock: Callable[[], float] = time.monotonic,
        backends: Sequence[OpenAICompatBackend] = (),
        on_espera: Callable[[], None] | None = None,
    ) -> None:
        self._on_espera = on_espera
        self._avisou = False
        self._client = client
        self._tools = toolbox
        self._router = router
        self._system_prompt = system_prompt
        self._on_activity = on_activity or (lambda _k, _t: None)
        self._on_event = on_event or (lambda _k, _t: None)
        self._backends = list(backends)
        self.enabled = enabled and (client is not None or bool(self._backends))
        self._clock = clock
        self._pending: PendingAction | None = None
        self._lock = threading.Lock()
        self._raw = ""
        self.last_model = ""
        self._types = None
        self._ate: float | None = None      # prazo (monotônico) para o 1º cérebro responder
        self._sobra_local = 0.0

    # --------------------------------------------------------- texto cru --
    def set_raw_utterance(self, raw: str) -> None:
        self._raw = raw or ""

    def _pick_text(self, utterance: str) -> str:
        """Usa o texto original (com pontuação/caminhos) quando é a mesma frase."""
        raw, self._raw = self._raw, ""
        if raw and normalize(utterance) and normalize(utterance) in normalize(raw):
            return re.sub(r"^\s*jarvis[\s,!.:;-]*", "", raw, flags=re.IGNORECASE).strip() or utterance
        return utterance

    # --------------------------------------------------------- pendência --
    def has_pending(self) -> bool:
        with self._lock:
            p = self._pending
            if p and self._clock() - p.created > PENDING_TTL_SECONDS:
                self._pending = None
                self._on_activity("cancelado", f"Confirmação expirou: {self._tools.describe(p.name, p.args)}")
                return False
            return p is not None

    def pending_prompt(self) -> str:
        with self._lock:
            return self._pending.prompt if self._pending else ""

    def cancel_pending(self) -> str:
        with self._lock:
            p, self._pending = self._pending, None
        if p:
            self._on_activity("cancelado", f"Cancelado: {self._tools.describe(p.name, p.args)}")
            return "Tudo bem, cancelei. Não mexi em nada."
        return ""

    def resolve_pending(self, approved: bool) -> str:
        """Executa (sim) ou cancela (não) a ação pendente; devolve a fala."""
        if not approved:
            return self.cancel_pending() or "Não havia nada esperando confirmação."
        with self._lock:
            p, self._pending = self._pending, None
        if p is None:
            return "Não havia nada esperando confirmação."
        self._on_activity("executando", self._tools.describe(p.name, p.args))
        result = self._tools.call(p.name, p.args, confirmed=True)
        self._report(p.name, p.args, result)
        try:
            if p.backend is not None:
                messages = list(p.contents) + [
                    {"role": "assistant", "content": "", "tool_calls": [p.call_part]},
                    self._tool_message(p.call_part, p.name, result),
                ]
                return self._loop_openai(p.backend, messages, MAX_STEPS - 1) or self._fallback_text(result)
            contents = list(p.contents) + [self._content("model", [p.call_part]),
                                           self._content("user", [self._fn_response(p.name, result)])]
            return self._loop(contents, [p.model], steps_left=MAX_STEPS - 1) or self._fallback_text(result)
        except _NeedsConfirmation as nc:
            return nc.prompt
        except Exception as exc:
            logger.debug("Resumo após confirmação falhou: %s", exc)
            return self._fallback_text(result)

    # ------------------------------------------------------------ pedido --
    def handle(self, utterance: str, *, force_deep: bool = False, prazo_s: float | None = None) -> str | None:
        """Responde/age. ``None`` = nenhum cérebro disponível (use o caminho antigo).

        ``prazo_s`` (pedido falado): tempo máximo até ALGUM cérebro começar a responder — os
        modelos do Gemini dividem o prazo e sobra uma parte para a reserva do PC."""
        if not self.enabled:
            return None
        if self.has_pending():
            self.cancel_pending()  # Ken mudou de assunto: a ação antiga não roda
        text = self._pick_text(utterance)
        self._avisou = False
        self._ate = (time.monotonic() + prazo_s) if prazo_s else None
        self._sobra_local = 0.0
        if self._ate is not None and self._client is not None:
            self._sobra_local = SOBRA_LOCAL_S if any(self._viva(b) for b in self._backends) else 0.0
        try:
            return self._responder(text, force_deep)
        finally:
            self._ate = None

    def avisou(self) -> None:
        """Quem chamou já falou o "um instante": as ferramentas lentas não repetem."""
        self._avisou = True

    def aquecer_reservas(self) -> None:
        """Carrega os modelos do PC (o 1º pedido frio do Ollama demora). Em segundo plano."""
        for backend in self._backends:
            threading.Thread(target=lambda b=backend: self._viva(b) and b.warm_up(),
                             name="jarvis-warmup", daemon=True).start()

    @staticmethod
    def _viva(backend: Any) -> bool:
        try:
            return bool(backend.alive())
        except Exception:
            return False

    def _restante(self) -> float | None:
        return None if self._ate is None else self._ate - time.monotonic()

    def _responder(self, text: str, force_deep: bool) -> str | None:
        if self._client is not None:
            models = self._router.candidates(text, force_deep=force_deep)
            contents = [self._content("user", [self._text_part(text)])]
            try:
                return self._loop(contents, models, steps_left=MAX_STEPS)
            except _NeedsConfirmation as nc:
                return nc.prompt
            except _AllModelsFailed as exc:
                logger.info("Gemini indisponível (%s); tentando as reservas locais.", exc)
        for backend in self._backends:
            restante = self._restante()
            if restante is not None and restante < FOLGA_MINIMA_S:
                logger.info("Reservas sem tempo para responder dentro do prazo do pedido falado.")
                break
            if not self._viva(backend):
                continue
            messages = [{"role": "system", "content": self._local_system_prompt()},
                        {"role": "user", "content": text}]
            try:
                return self._loop_openai(backend, messages, MAX_STEPS, prazo_s=restante)
            except _NeedsConfirmation as nc:
                return nc.prompt
            except Exception as exc:
                logger.info("Reserva %s falhou: %s", backend.label, str(exc)[:160])
        return None

    # ------------------------------------------------------ loop Gemini --
    def _loop(self, contents: list[Any], models: list[str], steps_left: int) -> str | None:
        t = self._t()
        config = t.GenerateContentConfig(
            system_instruction=(self._system_prompt() or "") + "\n" + AGENT_INSTRUCTIONS,
            tools=[t.Tool(function_declarations=self._tools.declarations())],
            automatic_function_calling=t.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.6,
            http_options=t.HttpOptions(timeout=REQUEST_TIMEOUT_MS),
        )
        model_queue = list(models)
        while steps_left > 0:
            response, model = self._generate(contents, model_queue, config)
            model_queue = [model]  # o resto do pedido segue no modelo que respondeu
            calls = list(getattr(response, "function_calls", None) or [])
            if not calls:
                text = (getattr(response, "text", None) or "").strip()
                return redact(_speakable(text)) if text else None
            candidate = response.candidates[0].content
            contents.append(candidate)
            responses = []
            for call in calls:
                name, args = call.name, dict(call.args or {})
                result = self._run_tool(name, args)
                if result.needs_confirmation:
                    contents.pop()  # para aqui: guarda tudo para continuar depois do "sim"
                    call_part = next((p for p in candidate.parts if getattr(p, "function_call", None)
                                      and p.function_call.name == name), candidate.parts[0])
                    self._set_pending(PendingAction(name, args, result.confirm_prompt, list(contents), call_part,
                                                    model, self._clock()))
                    raise _NeedsConfirmation(result.confirm_prompt)
                responses.append(self._fn_response(name, result))
            contents.append(self._content("user", responses))
            steps_left -= 1
        return "Fiz o que deu em várias etapas, mas o pedido ficou longo demais. Quer que eu mande pro Claude Code terminar?"

    def _generate(self, contents: list[Any], models: list[str], config: Any) -> tuple[Any, str]:
        from jarvis.services.multi_ai_supplier import is_network_error

        last_exc: BaseException | None = None
        for model in models:
            if not self._router.available(model):
                continue
            cfg = config
            restante = self._restante()
            if restante is not None:
                # pedido falado: o Gemini usa o prazo menos a parte guardada para a reserva do PC
                folga = restante - self._sobra_local
                if folga < FOLGA_MINIMA_S:
                    last_exc = last_exc or TimeoutError("prazo do pedido falado")
                    break
                cfg = self._com_timeout(config, min(GEMINI_POR_TENTATIVA_S, max(GEMINI_TENTATIVA_MIN_S, folga)))
            try:
                response = self._client.models.generate_content(model=model, contents=contents, config=cfg)
                self._router.mark_success(model)
                self.last_model = model
                self._ate = None   # um cérebro respondeu: o resto do pedido segue no tempo normal
                return response, model
            except Exception as exc:
                last_exc = exc
                kind = self._router.mark_failure(model, exc)
                logger.info("Modelo %s indisponível (%s): %s", model, kind, str(exc)[:120])
                if is_network_error(exc):
                    break  # sem internet: nenhum outro modelo do Gemini vai responder
        raise _AllModelsFailed(str(last_exc)[:200] if last_exc else "nenhum modelo disponível")

    def _com_timeout(self, config: Any, segundos: float) -> Any:
        """Mesma configuração com outro tempo limite (o servidor do Gemini também desiste nele)."""
        try:
            t = self._t()
            return config.model_copy(update={"http_options": t.HttpOptions(timeout=int(segundos * 1000))})
        except Exception:
            return config

    # ----------------------------------------------- loop compatível OpenAI --
    def _loop_openai(self, backend: OpenAICompatBackend, messages: list[dict[str, Any]], steps_left: int,
                     prazo_s: float | None = None) -> str | None:
        tools = self._openai_tools()
        while steps_left > 0:
            msg = self._chat_com_prazo(backend, messages, tools, prazo_s)
            prazo_s = None   # só a 1ª resposta tem prazo; as ferramentas seguem no tempo normal
            self.last_model = backend.label
            calls = msg.get("tool_calls") or []
            if not calls:
                text = (msg.get("content") or "").strip()
                text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
                return redact(_speakable(text)) if text else None
            messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
            for call in calls:
                fn = call.get("function") or {}
                name = fn.get("name", "")
                try:
                    args = json.loads(fn.get("arguments") or "{}") if isinstance(fn.get("arguments"), str) else dict(fn.get("arguments") or {})
                except ValueError:
                    args = {}
                result = self._run_tool(name, args)
                if result.needs_confirmation:
                    messages.pop()
                    self._set_pending(PendingAction(name, args, result.confirm_prompt, list(messages), call,
                                                    backend.model, self._clock(), backend))
                    raise _NeedsConfirmation(result.confirm_prompt)
                messages.append(self._tool_message(call, name, result))
            steps_left -= 1
        return "Fiz o que deu em várias etapas, mas o pedido ficou longo demais. Quer que eu mande pro Claude Code terminar?"

    @staticmethod
    def _chat_com_prazo(backend: Any, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                        prazo_s: float | None) -> dict[str, Any]:
        antigo = getattr(backend, "timeout", None)
        if prazo_s is not None and isinstance(antigo, (int, float)):
            backend.timeout = max(1.0, min(float(antigo), prazo_s))
        try:
            return backend.chat(messages, tools)
        finally:
            if prazo_s is not None and isinstance(antigo, (int, float)):
                backend.timeout = antigo

    def _openai_tools(self) -> list[dict[str, Any]]:
        out = []
        for d in self._tools.declarations():
            params = d.get("parameters", {})
            out.append({"type": "function", "function": {
                "name": d["name"], "description": d["description"],
                "parameters": {"type": "object",
                               "properties": {k: {"type": v["type"].lower(), "description": v["description"]}
                                              for k, v in params.get("properties", {}).items()},
                               "required": params.get("required", [])}}})
        return out

    def _tool_message(self, call: dict[str, Any], name: str, result: ToolResult) -> dict[str, Any]:
        return {"role": "tool", "tool_call_id": call.get("id") or name, "name": name,
                "content": json.dumps({"ok": result.ok, "resultado": redact(result.text)[:4000]}, ensure_ascii=False)}

    def _local_system_prompt(self) -> str:
        persona = (self._system_prompt() or "")[:3500]
        return f"{persona}\n{AGENT_INSTRUCTIONS}"

    # ------------------------------------------------------------ apoio --
    # Ferramentas que costumam demorar: antes da primeira, o Jarvis diz "Um instante, Senhor."
    FERRAMENTAS_LENTAS = frozenset({"pesquisar_internet", "consultar_ias", "delegar_claude_code", "agencia", "executar_comando",
                                    "procurar_arquivos", "github", "docker", "leads_funil"})

    def _run_tool(self, name: str, args: dict[str, Any]) -> ToolResult:
        if name in self.FERRAMENTAS_LENTAS and not self._avisou and self._on_espera is not None:
            self._avisou = True
            try:
                self._on_espera()
            except Exception:
                pass
        desc = self._tools.describe(name, args)
        result = self._tools.call(name, args, confirmed=False)
        # v1.5.1: toda ferramenta usada fica no log (redigida) — antes, "abri
        # o Fortnite" não deixava rastro e não dava para saber se rodou.
        state = ("confirmar" if result.needs_confirmation else
                 "ok" if result.ok else ("bloqueado" if result.blocked else "falhou"))
        logger.info("Ferramenta %s [%s]: %s", name, state, redact(desc)[:200])
        if result.needs_confirmation:
            self._on_activity("confirmar", desc)
            return result
        self._on_activity("ok" if result.ok else ("bloqueado" if result.blocked else "erro"), desc)
        self._report(name, args, result)
        return result

    def _set_pending(self, pending: PendingAction) -> None:
        with self._lock:
            self._pending = pending

    def _report(self, name: str, args: dict[str, Any], result: ToolResult) -> None:
        if name in ("ler_arquivo", "pesquisar_internet", "status_servicos", "info_sistema", "listar_processos"):
            return  # consulta não vira evento
        status = "ok" if result.ok else ("bloqueado" if result.blocked else "falhou")
        try:
            self._on_event("acao_pc", redact(f"[{status}] {self._tools.describe(name, args)}")[:300])
        except Exception as exc:
            logger.debug("Evento da ação não enviado: %s", exc)

    @staticmethod
    def _fallback_text(result: ToolResult) -> str:
        text = _speakable(result.text)
        return text[:400] if text else "Pronto."

    def _t(self) -> Any:
        if self._types is None:
            from google.genai import types

            self._types = types
        return self._types

    def _content(self, role: str, parts: list[Any]) -> Any:
        return self._t().Content(role=role, parts=parts)

    def _text_part(self, text: str) -> Any:
        return self._t().Part(text=text)

    def _fn_response(self, name: str, result: ToolResult) -> Any:
        return self._t().Part.from_function_response(
            name=name, response={"ok": result.ok, "resultado": redact(result.text)[:6000]})


class _NeedsConfirmation(Exception):
    def __init__(self, prompt: str) -> None:
        super().__init__(prompt)
        self.prompt = prompt


class _AllModelsFailed(Exception):
    pass


def _speakable(text: str) -> str:
    """Tira markdown para a fala e para o chat ficarem limpos."""
    text = re.sub(r"```.*?```", "", text or "", flags=re.S)
    text = re.sub(r"[*`#>]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
