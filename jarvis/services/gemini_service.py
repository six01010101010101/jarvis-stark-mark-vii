"""Serviço de IA Gemini Poliglota com Mente Coletiva, Autoconsciência Mark VII e Multi-Supplier."""

from __future__ import annotations

import json
import logging
import time
from google import genai
from google.genai import types

from jarvis.services.ai_providers import FreeAIProviders
from jarvis.services.collective_prompts import JARVIS_COLLECTIVE_MIND_PROMPT, MIND_CLASSIFICATION_PROMPT
from jarvis.services.conversational_engine import ConversationalEngine
from jarvis.services.local_brain import LocalStarkBrain
from jarvis.services.multi_ai_supplier import MultiAISupplierOrchestrator, is_network_error

logger = logging.getLogger(__name__)

TEMPERATURE = 0.75
# v1.4.0: depois de uma falha de REDE no Gemini, pula o Gemini por este tempo
# e vai direto às reservas — nada de cada frase esperar o timeout de novo.
GEMINI_COOLDOWN_SECONDS = 45.0
REQUEST_TIMEOUT_MS = 6_500
MAX_ATTEMPTS = 1


class GeminiAnswerService:
    """Mente Coletiva Poliglota com inteligência profunda, autoconsciência Stark Mark VII e diálogo humanizado."""

    def __init__(
        self, api_key: str, model: str, client: genai.Client | None = None,
        fallback: FreeAIProviders | None = None, fallback_order: list[str] | None = None,
        fallback_enabled: bool = True,
    ) -> None:
        clean_model = model.replace("models/", "") if model else "gemini-3.5-flash-lite"
        self._model = clean_model if ("3.5" in clean_model or "2.5" in clean_model) else "gemini-3.5-flash-lite"
        self._detected_language = "pt-BR"
        self._client = client or genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=REQUEST_TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(attempts=MAX_ATTEMPTS),
            ),
        )
        self._supplier = MultiAISupplierOrchestrator(client=self._client, api_key=api_key)
        self._conversational = ConversationalEngine(client=self._client, model=self._model)
        # Plano detectado (workstream IA): preenchido por apply_tier().
        self.detected_tier: str | None = None
        self.collective_mind_enabled = True
        # Histórico da conversa atual (turnos da ConversationSession): o
        # registry alimenta via set_session_history() a cada turno.
        self._session_history: str = ""
        # IAs gratuitas de reserva (Groq/OpenRouter/...): só agem com chave no .env.
        self._fallback = fallback if fallback is not None else (FreeAIProviders() if fallback_enabled else None)
        self._fallback_order = fallback_order
        self._memory: object | None = None
        self.use_shared_context = True
        # v1.4.0: qual IA respondeu por último (a tela mostra "IA: ...").
        self.last_provider = ""
        self._gemini_down_until = 0.0

    def gemini_available(self) -> bool:
        return time.monotonic() >= self._gemini_down_until

    def _mark_gemini_failure(self, exc: BaseException) -> None:
        if is_network_error(exc):
            self._gemini_down_until = time.monotonic() + GEMINI_COOLDOWN_SECONDS
            logger.warning("Gemini sem conexão (%s); usando reservas por %.0fs.", exc, GEMINI_COOLDOWN_SECONDS)

    def set_memory(self, memory: object | None) -> None:
        """Liga o banco de memória: prompts passam a lembrar do Ken."""
        self._memory = memory
        self._conversational.set_memory(memory)

    def set_session_history(self, history_text: str) -> None:
        """Alimenta o histórico da conversa atual (últimas trocas da sessão)."""
        self._session_history = (history_text or "").strip()

    def _memory_context(self) -> str:
        parts: list[str] = []
        if self._memory is not None and hasattr(self._memory, "build_memory_context"):
            try:
                parts.append(str(self._memory.build_memory_context()))
            except Exception as exc:
                logger.debug("Contexto de memória indisponível: %s", exc)
        # v1.4.0: a memória compartilhada das IAs (CONTEXTO.md) entra em TODO
        # prompt — antes só o motor de conversa de reserva a lia.
        if self.use_shared_context:
            try:
                from jarvis.services.shared_memory import read_shared_context

                shared = read_shared_context(limit=3000)
            except Exception as exc:
                logger.debug("Memória compartilhada indisponível: %s", exc)
                shared = ""
            if shared:
                parts.append("[MEMÓRIA COMPARTILHADA DAS IAS DO KEN]\n" + shared)
        return "\n\n".join(p for p in parts if p.strip())

    def set_model(self, model: str) -> None:
        """Troca o modelo padrão (usado ao liberar os recursos do plano Pro)."""
        clean_model = model.replace("models/", "") if model else "gemini-3.5-flash-lite"
        self._model = clean_model if ("3.5" in clean_model or "2.5" in clean_model) else "gemini-3.5-flash-lite"
        self._conversational._model = self._model

    def apply_tier(self, tier: str, model: str | None = None, collective_enabled: bool | None = None) -> None:
        """Aplica o plano detectado: modelo do plano e mente coletiva ligada/desligada."""
        self.detected_tier = tier
        if model:
            self.set_model(model)
        if collective_enabled is not None:
            self.collective_mind_enabled = bool(collective_enabled)

    def _build_system_prompt(self, include_memory: bool = True) -> str:
        from jarvis.services import communication_flow, persona
        if persona.estilo_jarvis():
            prompt = (f"{persona.prompt_base()}\n\n"
                      f"Responda SEMPRE no mesmo idioma em que o usuário falou ({self._detected_language}).")
        else:
            prompt = (
                f"{JARVIS_COLLECTIVE_MIND_PROMPT}\n\n"
                f"Responda SEMPRE no mesmo idioma em que o usuário falou ({self._detected_language}). "
                f"{communication_flow.build_friend_prompt_rules()}"
            )
        context = self._memory_context() if include_memory else ""
        if context:
            prompt += f"\n\n[MEMÓRIA DO KEN — lembre do que ele já contou, sem inventar]:\n{context}"
        if self._session_history:
            prompt += f"\n\n[CONVERSA ATUAL — últimas trocas, use para manter o fio]:\n{self._session_history}"
        return prompt

    def set_language(self, idioma_detectado: str) -> None:
        """Define o idioma detectado para resposta Poliglota dinâmica."""
        self._detected_language = idioma_detectado or "pt-BR"

    def ask(self, question: str) -> str:
        """Responde via Mente Coletiva com inteligência de domínio, Google Search e reservas."""
        from jarvis.services.domain_intelligence import build_precision_directive, classify_domain, detect_depth
        from jarvis.services.fact_grounder import try_exact_calculation

        profile = classify_domain(question)
        depth = detect_depth(question)
        exact = try_exact_calculation(question) or ""
        sys_prompt = f"{self._build_system_prompt()}\n\n{build_precision_directive(profile, depth, exact)}"
        ans = self._supplier.query_knowledge(question, system_instruction=sys_prompt)
        if ans:
            self.last_provider = "Gemini"
            return ans
        # Gemini falhou ou estourou a cota: tenta as IAs gratuitas de reserva
        # (só as que tiverem chave no .env), na ordem das configurações.
        if self._fallback is not None:
            try:
                text, provider = self._fallback.query_with_fallback(
                    question, sys_prompt, order=self._fallback_order,
                )
            except Exception as exc:
                logger.debug("Cadeia de IAs de reserva falhou: %s", exc)
                text, provider = None, None
            if text:
                logger.info("Resposta entregue pela IA de reserva: %s", provider)
                self.last_provider = str(provider)
                return text
        self.last_provider = "Conversa local"
        return self._conversational.generate_reply(
            question, lang=self._detected_language, session_history=self._session_history
        )

    def interpret_intent(self, utterance: str) -> dict[str, str]:
        """Decifra a intenção do usuário: comandos de sistema imediatos ou diálogo profundo."""
        local_res = LocalStarkBrain.resolve_intent(
            utterance, memory=self._memory, session_history=self._session_history
        )
        if local_res.get("action") in ("open_app", "open_url", "close_app", "close_tab", "close_window"):
            self.last_provider = "Cérebro local"
            return local_res

        from jarvis.services import persona
        cabeca = persona.prompt_base() if persona.estilo_jarvis() else JARVIS_COLLECTIVE_MIND_PROMPT
        sys_mind = f"{cabeca}\n\n{MIND_CLASSIFICATION_PROMPT.format(idioma_detectado=self._detected_language)}"
        context = self._memory_context()
        memory_block = f"\n\n[MEMÓRIA DO KEN]:\n{context}" if context else ""
        prompt = f"{sys_mind}{memory_block}\n\nKen disse:\n\"{utterance}\""
        gemini_ok = self.gemini_available()
        try:
            if not gemini_ok:
                raise RuntimeError("Gemini em espera após falha de rede")
            res = self._client.models.generate_content(
                model=self._model,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=TEMPERATURE),
            )
            raw = (res.text or "").strip()
            data = json.loads(raw)
            reply = str(data.get("reply", "")).strip()
            if reply:
                self.last_provider = f"Gemini ({self._model})"
                return {
                    "action": str(data.get("action", "chat")),
                    "target": str(data.get("target", "")),
                    "reply": reply,
                }
        except Exception as exc:
            logger.debug("Tentando supplier de conhecimento para oração (%s): %s", utterance, exc)
            if gemini_ok:
                self._mark_gemini_failure(exc)

        knowledge_reply = (
            self._supplier.query_knowledge(utterance, system_instruction=self._build_system_prompt())
            if self.gemini_available() else None
        )
        if knowledge_reply:
            self.last_provider = "Gemini"
            return {"action": "chat", "target": "", "reply": knowledge_reply}

        # v1.4.0: Gemini fora/sem cota -> reservas (nuvem com chave e, no fim,
        # Hub/Ollama locais) ANTES do cérebro local de frases prontas.
        if self._fallback is not None:
            try:
                text, provider = self._fallback.query_with_fallback(
                    utterance, self._build_system_prompt(), order=self._fallback_order,
                )
            except Exception as exc:
                logger.debug("Cadeia de IAs de reserva falhou: %s", exc)
                text, provider = None, None
            if text:
                self.last_provider = str(provider)
                return {"action": "chat", "target": "", "reply": text}

        self.last_provider = "Cérebro local"
        return local_res

    def transcribe_audio(self, wav_bytes: bytes) -> str | None:
        """Transcreve áudio Poliglota via API oficial autenticada do Gemini."""
        prompt = (
            "Transcreva rigorosamente apenas a fala humana presente neste áudio no idioma original falado. "
            "Se houver apenas ruído, latido, miado ou silêncio, retorne vazio. Sem aspas e sem explicações."
        )
        for m in ("gemini-3.5-flash-lite", "gemini-2.5-flash-lite"):
            try:
                res = self._client.models.generate_content(
                    model=m,
                    contents=[types.Part.from_bytes(data=wav_bytes, mime_type="audio/wav"), prompt],
                )
                text = (res.text or "").strip().strip('"').strip("'")
                if text:
                    return text
            except Exception as exc:
                logger.debug("Tentativa de transcrição com %s falhou: %s", m, exc)
                continue
        return None
