"""Testes TDD da trava PT-BR (só troca sob ordem explícita) e higienização fonética."""

from __future__ import annotations

from jarvis.speech.language_guard import (
    detect_strict_language,
    language_instruction,
    normalize_for_tts,
    qwen_language_name,
)


def test_never_auto_switches_language_without_explicit_command() -> None:
    for frase in (
        "Jarvis, como você está?",
        "Jarvis, abrir Chrome",
        "Jarvis Open",
        "Jarvis Stop",
        "Qual time ganhou ontem?",
        "Hola Jarvis, como estas?",
        "Hello Jarvis, what time is it?",
        "Buenos días amigo",
        "Abrir o VS Code e rodar pytest",
    ):
        assert detect_strict_language(frase, current="pt") == "pt", f"Não deveria trocar sem ordem: {frase}"


def test_switches_language_only_when_user_explicitly_orders() -> None:
    assert detect_strict_language("Jarvis, fala em espanhol comigo agora", current="pt") == "es"
    assert detect_strict_language("Responde em inglês por favor", current="pt") == "en"
    assert detect_strict_language("Muda o idioma para francês", current="pt") == "fr"
    assert detect_strict_language("Volta para o português", current="es") == "pt"
    assert detect_strict_language("Fala em português agora", current="en") == "pt"


def test_normalize_for_tts_cleans_acronyms_and_tech_terms_in_pt_only() -> None:
    pt_out = normalize_for_tts("O J.A.R.V.I.S. abriu o PDF no Chrome com AdsPower e VS Code.", lang="pt")
    assert "Járvis" in pt_out
    assert "pê dê éfe" in pt_out
    assert "Éds-Páuer" in pt_out
    assert "vê ésse côude" in pt_out
    assert "PDF" not in pt_out

    es_out = normalize_for_tts("Hola, estoy listo para ayudarte con tu PDF.", lang="es")
    assert "pê dê éfe" not in es_out


def test_qwen_language_map_and_instruction() -> None:
    assert qwen_language_name("pt-BR") == "Portuguese"
    assert qwen_language_name("es-ES") == "Spanish"
    assert "APENAS PORTUGUÊS DO BRASIL" in language_instruction("pt")
    assert "ESPANHOL" in language_instruction("es")
