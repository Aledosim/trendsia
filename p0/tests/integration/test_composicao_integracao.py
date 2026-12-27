"""Testes de integração offline do Composition Root (composicao.py) com HTTP mockado."""

from collections.abc import Iterator
import json
from pathlib import Path
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from pytest_mock import MockerFixture

from gerador_templates.composicao import criar_gerador
from gerador_templates.infra.config import ConfiguracaoLLM
from gerador_templates.infra.openai_client import OpenAILLMClient
from gerador_templates.nucleo.contratos import EtapaGeracao
from gerador_templates.nucleo.erros import DocumentoError
from tests.helpers import (
    criar_docx,
    criar_xlsx,
    ler_paragrafos_docx,
    renderizar_docxtpl,
)


class _ServidorHTTPDaemon(ThreadingHTTPServer):
    daemon_threads = True


class _ServidorMockCompositor:
    """Servidor HTTP local mínimo para exercitar OpenAILLMClient via composicao.py."""

    def __init__(self) -> None:
        self.base_url = ""
        self._lock = threading.Lock()
        self._respostas: list[tuple[int, dict[str, Any]]] = []
        self.requisicoes: list[dict[str, Any]] = []

    def enfileirar_sucesso(self, conteudo: str) -> None:
        payload = {
            "id": "chatcmpl-comp",
            "object": "chat.completion",
            "created": 1700000000,
            "model": "qwen3.5:9b-q4_K_M",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": conteudo},
                    "finish_reason": "stop",
                }
            ],
        }
        with self._lock:
            self._respostas.append((200, payload))

    def enfileirar_erro(self, status: int, mensagem: str) -> None:
        payload = {"error": {"message": mensagem, "type": "server_error"}}
        with self._lock:
            self._respostas.append((status, payload))

    def proxima_resposta(self) -> tuple[int, bytes]:
        with self._lock:
            status, payload = self._respostas.pop(0)
        return status, json.dumps(payload).encode("utf-8")


@pytest.fixture(autouse=True)
def ambiente_sem_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    for variavel in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        monkeypatch.delenv(variavel, raising=False)
        monkeypatch.delenv(variavel.lower(), raising=False)


@pytest.fixture
def servidor_http() -> Iterator[_ServidorMockCompositor]:
    estado = _ServidorMockCompositor()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            tamanho = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(tamanho).decode("utf-8") if tamanho else "{}"
            with estado._lock:
                estado.requisicoes.append(json.loads(raw_body))
            status, corpo = estado.proxima_resposta()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def log_message(self, format: str, *args: object) -> None:
            return

    servidor = _ServidorHTTPDaemon(("127.0.0.1", 0), Handler)
    porta = servidor.server_address[1]
    estado.base_url = f"http://127.0.0.1:{porta}/v1"

    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    try:
        yield estado
    finally:
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)


class TestComposicaoIntegracao:
    def test_executa_fluxo_completo_e_renderiza_com_docxtpl(
        self,
        tmp_path: Path,
        servidor_http: _ServidorMockCompositor,
    ) -> None:
        docx_entrada = criar_docx(
            tmp_path / "recibo_base.docx",
            ["Recebemos de Luciana Prado a quantia de 320 reais referente a Consultoria."],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "recibos.xlsx",
            [
                ["Pagador", "Quantia", "Servico"],
                ["André Teixeira", 750, "Treinamento"],
            ],
        )
        docx_saida = tmp_path / "recibo_template.docx"

        servidor_http.enfileirar_sucesso(
            json.dumps(
                {
                    "Luciana Prado": "Pagador",
                    "320": "Quantia",
                    "Consultoria": "Servico",
                },
                ensure_ascii=False,
            )
        )

        config = ConfiguracaoLLM(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            verify_ssl=True,
            reasoning_effort="low",
        )
        etapas: list[EtapaGeracao] = []
        retentativas: list[tuple[int, int, str]] = []

        with criar_gerador(
            config,
            on_progresso=lambda etapa, _msg: etapas.append(etapa),
            on_retentativa=lambda t, m, motivo: retentativas.append((t, m, motivo)),
        ) as gerador:
            resultado = gerador.gerar(docx_entrada, xlsx_entrada, docx_saida)

        assert resultado.caminho_saida == docx_saida
        assert resultado.tentativas_utilizadas == 1
        assert retentativas == []
        assert etapas == [
            EtapaGeracao.LEITURA_DOCX,
            EtapaGeracao.LEITURA_PLANILHA,
            EtapaGeracao.EXTRACAO_MAPEAMENTO,
            EtapaGeracao.VALIDACAO_MAPEAMENTO,
            EtapaGeracao.GRAVACAO_TEMPLATE,
        ]
        assert ler_paragrafos_docx(docx_saida) == [
            "Recebemos de {{ Pagador }} a quantia de {{ Quantia }} reais referente a {{ Servico }}."
        ]
        assert servidor_http.requisicoes[0]["reasoning_effort"] == "low"

        doc_renderizado = renderizar_docxtpl(
            docx_saida,
            {"Pagador": "André Teixeira", "Quantia": 750, "Servico": "Treinamento"},
            tmp_path / "renderizado.docx",
        )
        assert [p.text for p in doc_renderizado.paragraphs] == [
            "Recebemos de André Teixeira a quantia de 750 reais referente a Treinamento."
        ]

    def test_aciona_retentativa_http_e_retentativa_de_validacao_nos_callbacks_distintos(
        self,
        tmp_path: Path,
        servidor_http: _ServidorMockCompositor,
        mocker: MockerFixture,
    ) -> None:
        mocker.patch("gerador_templates.infra.openai_client.time.sleep")
        docx_entrada = criar_docx(
            tmp_path / "aviso.docx",
            ["Prezado Carlos Souza, sua nota foi 9."],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "notas.xlsx",
            [
                ["Aluno", "Nota"],
                ["Beatriz Lima", 10],
            ],
        )
        docx_saida = tmp_path / "aviso_template.docx"

        # 1a chamada HTTP falha com 503 -> retentativa de transporte -> 200 com coluna inválida ->
        # retentativa de validação -> 200 com mapeamento válido.
        servidor_http.enfileirar_erro(503, "indisponível temporariamente")
        servidor_http.enfileirar_sucesso('{"Carlos Souza": "ColunaInexistente"}')
        servidor_http.enfileirar_sucesso('{"Carlos Souza": "Aluno", "9": "Nota"}')

        config = ConfiguracaoLLM(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
        )
        etapas: list[EtapaGeracao] = []
        retentativas_http: list[tuple[int, int, str]] = []

        with criar_gerador(
            config,
            on_progresso=lambda etapa, _msg: etapas.append(etapa),
            on_retentativa=lambda t, m, motivo: retentativas_http.append((t, m, motivo)),
            max_tentativas_llm=2,
            max_tentativas_validacao=2,
        ) as gerador:
            resultado = gerador.gerar(docx_entrada, xlsx_entrada, docx_saida)

        assert resultado.tentativas_utilizadas == 2
        assert len(retentativas_http) == 1
        assert retentativas_http[0][0] == 1
        assert retentativas_http[0][1] == 2
        assert EtapaGeracao.RETENTATIVA_VALIDACAO in etapas
        assert len(servidor_http.requisicoes) == 3

    def test_fecha_cliente_http_ao_encerrar_with_mesmo_com_erro_de_documento(
        self,
        tmp_path: Path,
        servidor_http: _ServidorMockCompositor,
        mocker: MockerFixture,
    ) -> None:
        spy_close = mocker.spy(OpenAILLMClient, "close")
        config = ConfiguracaoLLM(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
        )

        with pytest.raises(DocumentoError):
            with criar_gerador(config) as gerador:
                gerador.gerar(
                    tmp_path / "inexistente.docx",
                    tmp_path / "inexistente.xlsx",
                    tmp_path / "saida.docx",
                )

        spy_close.assert_called_once()
