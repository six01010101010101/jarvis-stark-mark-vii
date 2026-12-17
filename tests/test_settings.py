"""Testes do sistema de configurações (configuracoes.json)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jarvis.settings import DEFAULT_SETTINGS, JarvisSettings


def test_load_creates_file_from_defaults(tmp_path: Path) -> None:
    target = tmp_path / "configuracoes.json"
    settings = JarvisSettings.load(target)
    assert target.exists()
    assert settings.get_str("geral.palavra_de_ativacao") == "jarvis"
    assert settings.get_str("inteligencia_artificial.gemini.plano") == "auto"
    assert settings.get_int("atualizacoes.intervalo_de_verificacao_horas") == 12


def test_user_values_are_never_overwritten_on_load(tmp_path: Path) -> None:
    target = tmp_path / "configuracoes.json"
    custom = {
        "geral": {"nome_do_usuario": "Ken", "palavra_de_ativacao": "computador"},
        "audio_e_microfone": {"sensibilidade": 4.5, "microfone_indice": 3},
        "minha_chave_customizada": {"x": 1},
    }
    target.write_text(json.dumps(custom), encoding="utf-8")

    settings = JarvisSettings.load(target)

    assert settings.get_str("geral.nome_do_usuario") == "Ken"
    assert settings.get_str("geral.palavra_de_ativacao") == "computador"
    assert settings.get_float("audio_e_microfone.sensibilidade") == 4.5
    assert settings.get_int("audio_e_microfone.microfone_indice") == 3
    # Chaves que faltavam foram completadas com o padrão, sem apagar as do usuário:
    assert settings.get_str("inteligencia_artificial.gemini.plano") == "auto"
    assert settings.get("minha_chave_customizada") == {"x": 1}
    # E o arquivo em disco continua com os valores do usuário após o load:
    on_disk = json.loads(target.read_text(encoding="utf-8"))
    assert on_disk["geral"]["nome_do_usuario"] == "Ken"


def test_set_save_and_reload_roundtrip(tmp_path: Path) -> None:
    target = tmp_path / "configuracoes.json"
    settings = JarvisSettings.load(target)
    settings.set("atualizacoes.modo", "avisar")
    settings.set("audio_e_microfone.microfone_indice", 7)
    settings.set("inteligencia_artificial.gemini.plano_detectado", "pro")
    assert settings.save() is True

    reloaded = JarvisSettings.load(target)
    assert reloaded.get_str("atualizacoes.modo") == "avisar"
    assert reloaded.get_int("audio_e_microfone.microfone_indice") == 7
    assert reloaded.get_str("inteligencia_artificial.gemini.plano_detectado") == "pro"


def test_typed_getters_with_defaults_for_missing_keys() -> None:
    settings = JarvisSettings(data={"geral": {"idioma": "pt-BR"}})
    assert settings.get_str("geral.idioma") == "pt-BR"
    assert settings.get_str("geral.inexistente", "padrao") == "padrao"
    assert settings.get_bool("atualizacoes.verificar_ao_abrir") is True
    assert settings.get_bool("privacidade_e_permissoes.acesso_total_ao_windows") is False
    assert settings.get_list("inteligencia_artificial.outras_ias_gratuitas.ordem_de_reserva")[0] == "groq"
    assert settings.get("audio_e_microfone.microfone_indice") is None


def test_defaults_match_the_schema_given_to_ken() -> None:
    schema_path = Path(__file__).resolve().parent.parent / "configuracoes.json"
    if not schema_path.exists():   # cópia nova (clone do GitHub): o arquivo nasce na 1ª abertura
        pytest.skip("configuracoes.json só existe depois da 1ª abertura do Jarvis")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    for section in (
        "atualizacoes", "audio_e_microfone", "desenvolvedor", "geral",
        "inteligencia_artificial", "interface", "privacidade_e_permissoes", "voz_do_jarvis",
    ):
        assert section in DEFAULT_SETTINGS
        # v1.4.0: o configuracoes.json da raiz é o arquivo VIVO do Ken (ele
        # muda sensibilidade, microfone...). Comparar VALORES quebrava o teste
        # a cada ajuste dele; o contrato é: toda chave do arquivo existe nos
        # padrões, com tipo compatível.
        def _compatible(default: object, value: object) -> bool:
            if default is None or value is None:
                return True
            if isinstance(default, bool) or isinstance(value, bool):
                return isinstance(default, bool) and isinstance(value, bool)
            if isinstance(default, (int, float)) and isinstance(value, (int, float)):
                return True
            return type(default) is type(value)

        for key, value in schema[section].items():
            if key.startswith("_"):
                continue
            assert key in DEFAULT_SETTINGS[section], f"{section}.{key} sem padrão"
            if isinstance(value, dict):
                for sub_key, sub_value in value.items():
                    if sub_key.startswith("_"):
                        continue
                    assert sub_key in DEFAULT_SETTINGS[section][key], f"{section}.{key}.{sub_key} sem padrão"
                    assert _compatible(DEFAULT_SETTINGS[section][key][sub_key], sub_value)
            else:
                assert _compatible(DEFAULT_SETTINGS[section][key], value), f"{section}.{key}"
