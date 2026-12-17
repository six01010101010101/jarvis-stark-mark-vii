"""v1.7.0 — voz gerada no PC (Piper): ~0,2 s por frase, sem internet, para cumprir os 3 s do Ken."""

from __future__ import annotations

import os
import time
import wave
from pathlib import Path

import pytest

from jarvis.services import neural_speaker as ns
from jarvis.speech import voice_tuning, voz_local
from tests.fakes import FakeSpeaker


def test_tom_e_velocidade_da_engrenagem_valem_para_a_voz_local():
    assert voz_local.fator_do_tom(-18) == pytest.approx(0.88)      # o tom do Ken: 12% mais grave
    assert voz_local.fator_do_tom(0) == 1.0
    assert voz_local.fator_do_tom(-99) == 0.8 and voz_local.fator_do_tom(99) == 1.2
    assert voz_local.escala_da_velocidade(175) == 1.0
    assert voz_local.escala_da_velocidade(350) == pytest.approx(175 / 300)


def test_sem_modelo_a_voz_local_fica_indisponivel(monkeypatch, tmp_path):
    monkeypatch.setattr(voz_local, "PASTA_VOZES", tmp_path)
    assert not voz_local.disponivel("pt_BR-cadu-medium")
    assert not voz_local.disponivel("voz-que-nao-existe")
    assert voz_local.sintetizar("Senhor, teste.", tmp_path / "a.wav") is False


@pytest.mark.skipif(not voz_local.disponivel(), reason="modelo da voz local não está na pasta vozes")
def test_voz_local_gera_wav_grave_rapido(tmp_path):
    voz_local.aquecer()
    destino = tmp_path / "fala.wav"
    inicio = time.monotonic()
    assert voz_local.sintetizar("Senhor, o dólar está em cinco reais hoje.", destino, tom_hz=-18)
    assert time.monotonic() - inicio < 2.0                            # no PC do Ken: ~0,2 s
    with wave.open(str(destino), "rb") as w:
        assert w.getframerate() == round(22050 * 0.88)               # tocado mais devagar = mais grave
        assert w.getnframes() / w.getframerate() > 1.0


def _voz(monkeypatch):
    tocou = []
    sp = ns.NeuralSpeaker(fallback=FakeSpeaker(), on_start=lambda: None, on_end=lambda: None)
    monkeypatch.setattr(ns, "play_mp3_native", lambda arquivo, stop_event=None, max_wait=16.0: tocou.append(arquivo) or True)
    monkeypatch.setattr(ns.voice_tuning, "CONFIG", {**ns.voice_tuning.CONFIG, "fala_por_frases": False})
    return sp, tocou


def test_com_a_voz_local_ligada_nao_usa_a_microsoft(monkeypatch, tmp_path):
    sp, tocou = _voz(monkeypatch)
    monkeypatch.setitem(ns.voice_tuning.CONFIG, "provedor", "local")
    monkeypatch.setattr(ns, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(voz_local, "disponivel", lambda voz=None: True)
    gerou = []

    def sintetizar(texto, destino, **k):
        gerou.append((texto, k["tom_hz"]))
        Path(destino).write_bytes(b"RIFF")
        return True

    monkeypatch.setattr(voz_local, "sintetizar", sintetizar)
    monkeypatch.setattr(sp, "_synthesize_edge", lambda *a: pytest.fail("não devia usar a Microsoft"))
    sp.say("Tudo em ordem por aqui.")
    assert gerou and tocou and tocou[0].suffix == ".wav"
    assert "no PC" in sp.get_voice()
    sp.say("Tudo em ordem por aqui.")
    assert len(gerou) == 1 and len(tocou) == 2                        # a 2ª vez sai do cache


def test_voz_local_falhou_cai_na_microsoft(monkeypatch, tmp_path):
    sp, tocou = _voz(monkeypatch)
    monkeypatch.setitem(ns.voice_tuning.CONFIG, "provedor", "local")
    monkeypatch.setattr(ns, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(voz_local, "disponivel", lambda voz=None: True)
    monkeypatch.setattr(voz_local, "sintetizar", lambda *a, **k: False)
    edge = []
    monkeypatch.setattr(sp, "_synthesize_edge", lambda texto, destino: edge.append(texto) or destino.write_bytes(b"x") or True)
    sp.say("Tudo em ordem por aqui.")
    assert edge == ["Tudo em ordem por aqui."] and tocou[0].suffix == ".mp3"


def test_ouvir_estilo_da_microsoft_usa_a_microsoft_mesmo_com_a_local_ligada(monkeypatch):
    sp, _ = _voz(monkeypatch)
    monkeypatch.setitem(ns.voice_tuning.CONFIG, "provedor", "local")
    monkeypatch.setattr(voz_local, "disponivel", lambda voz=None: True)
    sp._voz_forcada = "pt-PT-DuarteNeural"
    assert not sp._usa_local()
    sp._voz_forcada = None
    assert sp._usa_local()


def test_cache_da_voz_local_tem_limite(tmp_path):
    for i in range(5):
        arquivo = tmp_path / f"tts_lc_{i}.wav"
        arquivo.write_bytes(b"0" * 400_000)
        os.utime(arquivo, (1000 + i, 1000 + i))
    (tmp_path / "tts_abc.mp3").write_bytes(b"0" * 900_000)          # mp3 da Microsoft: não mexe
    assert voz_local.limpar_cache(tmp_path, limite_mb=1.0) == 3
    assert sorted(f.name for f in tmp_path.iterdir()) == ["tts_abc.mp3", "tts_lc_3.wav", "tts_lc_4.wav"]


def _app_falso(tmp_path):
    from types import SimpleNamespace

    from jarvis.settings import JarvisSettings
    cfg = JarvisSettings(path=tmp_path / "c.json")
    app = SimpleNamespace(_app_settings=cfg, _root_ref=SimpleNamespace(after=lambda _ms, f: None), _settings_mtime=0,
                          _mtime_settings=lambda: 1, _apply_app_settings=lambda c: None, _mic_devices=[],
                          _window=SimpleNamespace(is_speaking=False), _thread=None, _session=None, _speaker=None)
    return app, cfg


def test_engrenagem_liga_a_voz_local_e_estilo_da_microsoft_volta_para_ela(tmp_path, monkeypatch):
    from jarvis.services.esfera_ponte import EsferaPonte
    monkeypatch.setattr(voice_tuning, "CONFIG", dict(voice_tuning.CONFIG))   # configurar() abaixo não vaza
    app, cfg = _app_falso(tmp_path)
    ponte = EsferaPonte(app)
    assert ponte._salvar_config({"chave": "voz_do_jarvis.provedor", "valor": "local"})["ok"]
    assert ponte._salvar_config({"chave": "voz_do_jarvis.voz_local", "valor": "pt_BR-faber-medium"})["ok"]
    assert cfg.get("voz_do_jarvis.provedor") == "local" and cfg.get("voz_do_jarvis.voz_local") == "pt_BR-faber-medium"
    assert ponte._salvar_config({"chave": "voz_do_jarvis.provedor", "valor": "elevenlabs"})["ok"] is False   # custo: só no arquivo
    assert ponte._salvar_config({"chave": "voz_do_jarvis.voz_local", "valor": "../../x"})["ok"] is False
    r = ponte._salvar_config({"chave": "voz_do_jarvis.estilo", "valor": "mordomo"})
    assert r["ok"] and cfg.get("voz_do_jarvis.provedor") == "edge"
    voice_tuning.configurar(cfg)
    assert voice_tuning.CONFIG["voz_local"] == "pt_BR-faber-medium"


def test_voz_local_ja_carrega_na_abertura_e_ao_trocar_de_voz(monkeypatch):
    sp, _ = _voz(monkeypatch)
    monkeypatch.setitem(ns.voice_tuning.CONFIG, "provedor", "local")
    monkeypatch.setattr(voz_local, "disponivel", lambda voz=None: True)
    monkeypatch.setattr(voz_local, "aquecida", lambda voz=None: False)
    aqueceu = []
    monkeypatch.setattr(voz_local, "aquecer", lambda voz=None: aqueceu.append(voz) or True)
    monkeypatch.setattr(sp, "_preparar", lambda frase: Path("x.wav"))
    assert sp.aquecer_frases(["Um instante."]) == 1
    assert aqueceu == ["pt_BR-cadu-medium"]
    sp._aquecer_voz_rapida()                                          # fim da fala do Senhor: em segundo plano
    for _ in range(50):
        if len(aqueceu) == 2:
            break
        time.sleep(0.02)
    assert aqueceu == ["pt_BR-cadu-medium"] * 2
