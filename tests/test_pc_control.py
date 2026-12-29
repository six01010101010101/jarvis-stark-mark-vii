"""Testes TDD para jarvis/pc_control (volume, print, energia, janelas e arquivos com trava)."""

from __future__ import annotations

from pathlib import Path
import zipfile

from jarvis.pc_control import file_ops, machine_tools, system_controls


def test_set_volume_uses_proportional_steps() -> None:
    taps: list[tuple[int, int]] = []
    res = system_controls.set_volume(40, tap=lambda vk, n: taps.append((vk, n)))
    assert res.ok is True
    assert "40%" in res.text
    assert taps == [(system_controls.VK_VOLUME_DOWN, 50), (system_controls.VK_VOLUME_UP, 20)]


def test_power_action_requires_confirmation_and_executes_when_confirmed() -> None:
    ran: list[list[str]] = []
    res_block = system_controls.power_action("reiniciar", confirmed=False, runner=lambda cmd, **k: ran.append(cmd))
    assert res_block.needs_confirmation is True
    assert not ran

    res_ok = system_controls.power_action("reiniciar", confirmed=True, runner=lambda cmd, **k: ran.append(cmd))
    assert res_ok.ok is True
    assert ran and ran[0][0] == "shutdown"


def test_capture_screenshot_saves_png(tmp_path: Path) -> None:
    class _FakeImg:
        def save(self, target: str) -> None:
            Path(target).write_bytes(b"\x89PNG\r\n\x1a\n")

    res = system_controls.capture_screenshot(dest_dir=tmp_path, grabber=lambda: _FakeImg())
    assert res.ok is True
    saved = list(tmp_path.glob("print-*.png"))
    assert len(saved) == 1


def test_file_ops_create_copy_move_delete_and_blocks_secrets(tmp_path: Path) -> None:
    # Criar pasta nova roda direto (SAFE)
    nova = tmp_path / "pasta_nova"
    r_mkdir = file_ops.create_folder(str(nova))
    assert r_mkdir.ok is True and nova.is_dir()

    # Copiar arquivo novo roda direto; sobrescrever pede confirmacao
    src = tmp_path / "a.txt"
    src.write_text("oi", encoding="utf-8")
    dst = tmp_path / "b.txt"
    assert file_ops.copy_entry(str(src), str(dst)).ok is True
    assert dst.read_text(encoding="utf-8") == "oi"
    r_over = file_ops.copy_entry(str(src), str(dst), confirmed=False)
    assert r_over.needs_confirmation is True

    # Mover/renomear sempre pede confirmacao (risco medio)
    moved = tmp_path / "c.txt"
    assert file_ops.move_or_rename(str(dst), str(moved), confirmed=False).needs_confirmation is True
    assert file_ops.move_or_rename(str(dst), str(moved), confirmed=True).ok is True
    assert moved.exists() and not dst.exists()

    # Apagar pede confirmacao (risco alto)
    assert file_ops.delete_entry(str(moved), confirmed=False).needs_confirmation is True
    assert file_ops.delete_entry(str(moved), confirmed=True, use_trash=False).ok is True
    assert not moved.exists()

    # Segredos (.env) e pasta Windows sao SEMPRE bloqueados
    assert file_ops.delete_entry(str(tmp_path / ".env"), confirmed=True).blocked is True
    assert file_ops.delete_entry(r"C:\Windows\System32", confirmed=True).blocked is True


def test_extract_zip_blocks_zip_slip_and_extracts_valid(tmp_path: Path) -> None:
    good_zip = tmp_path / "ok.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("sub/nota.txt", "conteudo")
    out_dir = tmp_path / "extraido"
    res_ok = file_ops.extract_zip(str(good_zip), str(out_dir))
    assert res_ok.ok is True and (out_dir / "sub" / "nota.txt").exists()

    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../fora.txt", "nope")
    res_evil = file_ops.extract_zip(str(evil_zip), str(tmp_path / "alvo"))
    assert res_evil.blocked is True


def test_machine_tools_dispatcher_routes_actions(tmp_path: Path) -> None:
    r = machine_tools.handle_file_ops({"acao": "criar_pasta", "origem": str(tmp_path / "proj")}, confirmed=False)
    assert r.ok is True and (tmp_path / "proj").is_dir()
    r_pwr = machine_tools.handle_system_control({"acao": "desligar"}, confirmed=False)
    assert r_pwr.needs_confirmation is True
