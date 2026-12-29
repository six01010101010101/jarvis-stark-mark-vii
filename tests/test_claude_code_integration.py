import io
import json

from jarvis.commands.claude_commands import extrair_tarefa
from jarvis.services.claude_code_service import ClaudeCodeService


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_extrai_tarefa_delegada():
    assert extrair_tarefa("manda pro Claude Code criar um site") == "criar um site"
    assert extrair_tarefa("pede para o Claude Code: corrigir o login") == "corrigir o login"


def test_servico_chama_webhook_do_n8n():
    captured = {}

    def opener(request, timeout):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return FakeResponse(json.dumps({"resposta": "pronto"}).encode("utf-8"))

    service = ClaudeCodeService(opener=opener, check_services=False)
    assert service.delegar("criar arquivo") == "Claude Code terminou: pronto"
    assert captured["url"].endswith("/webhook/claude-code")
    assert captured["payload"] == {"tarefa": "criar arquivo", "projeto": "teste-escritorio"}
