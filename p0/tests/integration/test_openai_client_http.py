"""Testes de integração offline de OpenAILLMClient contra servidor HTTP/HTTPS local."""

import json
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from pytest_mock import MockerFixture

from gerador_templates.infra.openai_client import OpenAILLMClient
from gerador_templates.nucleo.erros import LLMError


@dataclass
class RequisicaoRecebida:
    """Registro de uma requisição HTTP recebida pelo servidor mock local."""

    path: str
    headers: dict[str, str]
    body: dict[str, Any]


@dataclass
class ServidorMockLLM:
    """Servidor HTTP/HTTPS local que simula uma API OpenAI-compatível."""

    base_url: str
    requisicoes: list[RequisicaoRecebida] = field(default_factory=list)
    _respostas: list[Callable[[], tuple[int, dict[str, Any]]]] = field(default_factory=list)

    def enfileirar_sucesso(self, content: str | None) -> None:
        payload = {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 1700000000,
            "model": "qwen3.5:9b-q4_K_M",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
        }
        self._respostas.append(lambda: (200, payload))

    def enfileirar_payload(self, status: int, payload: dict[str, Any]) -> None:
        self._respostas.append(lambda: (status, payload))

    def enfileirar_erro(self, status: int, mensagem: str) -> None:
        payload = {"error": {"message": mensagem, "type": "api_error"}}
        self._respostas.append(lambda: (status, payload))

    def enfileirar_atraso(self, segundos: float, content: str = "ok") -> None:
        def _responder_lento() -> tuple[int, dict[str, Any]]:
            time.sleep(segundos)
            return (
                200,
                {
                    "id": "chatcmpl-slow",
                    "object": "chat.completion",
                    "created": 1700000000,
                    "model": "qwen3.5:9b-q4_K_M",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )

        self._respostas.append(_responder_lento)

    def proxima_resposta(self) -> tuple[int, dict[str, Any]]:
        if not self._respostas:
            return (500, {"error": {"message": "Nenhuma resposta enfileirada no mock."}})
        return self._respostas.pop(0)()


def _criar_servidor(ssl_context: ssl.SSLContext | None = None) -> tuple[ThreadingHTTPServer, ServidorMockLLM]:
    estado = ServidorMockLLM(base_url="")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            tamanho = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(tamanho).decode("utf-8") if tamanho else "{}"
            estado.requisicoes.append(
                RequisicaoRecebida(
                    path=self.path,
                    headers={k.lower(): v for k, v in self.headers.items()},
                    body=json.loads(raw_body),
                )
            )
            status, payload = estado.proxima_resposta()
            resposta_bytes = json.dumps(payload).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resposta_bytes)))
                self.end_headers()
                self.wfile.write(resposta_bytes)
            except (BrokenPipeError, ConnectionResetError):
                # O cliente pode encerrar a conexão antes da resposta em testes de timeout.
                pass

        def log_message(self, format: str, *args: object) -> None:
            return

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if ssl_context is not None:
        servidor.socket = ssl_context.wrap_socket(servidor.socket, server_side=True)
        esquema = "https"
    else:
        esquema = "http"

    porta = servidor.server_address[1]
    estado.base_url = f"{esquema}://127.0.0.1:{porta}/v1"
    return servidor, estado


@pytest.fixture
def servidor_http() -> Iterator[ServidorMockLLM]:
    servidor, estado = _criar_servidor()
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    try:
        yield estado
    finally:
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)


@pytest.fixture
def servidor_https_autoassinado(tmp_path: Path) -> Iterator[ServidorMockLLM]:
    cert_path = tmp_path / "cert.pem"
    key_path = tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )

    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_context.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))

    servidor, estado = _criar_servidor(ssl_context=ssl_context)
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    try:
        yield estado
    finally:
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)


class TestRequisicaoEResposta:
    def test_envia_headers_prompts_e_retorna_conteudo_bruto(
        self,
        servidor_http: ServidorMockLLM,
    ) -> None:
        resposta_bruta = '<think>raciocinio</think>\n{"João Silva": "Nome_Aluno"}'
        servidor_http.enfileirar_sucesso(resposta_bruta)

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="sk-segredo-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            max_tentativas=1,
            espera_entre_tentativas=0.0,
        )

        resultado = client.completar("Você é um assistente.", "Mapeie o documento.")

        assert resultado == resposta_bruta
        assert len(servidor_http.requisicoes) == 1

        req = servidor_http.requisicoes[0]
        assert req.path == "/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer sk-segredo-teste"
        assert req.body["model"] == "qwen3.5:9b-q4_K_M"
        assert req.body["temperature"] == 0.0
        assert req.body["messages"] == [
            {"role": "system", "content": "Você é um assistente."},
            {"role": "user", "content": "Mapeie o documento."},
        ]

    @pytest.mark.parametrize(
        "payload",
        [
            {
                "id": "chatcmpl-empty",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "qwen3.5:9b-q4_K_M",
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}
                ],
            },
            {
                "id": "chatcmpl-spaces",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "qwen3.5:9b-q4_K_M",
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": "   \n\t "}, "finish_reason": "stop"}
                ],
            },
            {
                "id": "chatcmpl-none",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "qwen3.5:9b-q4_K_M",
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": None}, "finish_reason": "stop"}
                ],
            },
            {
                "id": "chatcmpl-no-choices",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "qwen3.5:9b-q4_K_M",
                "choices": [],
            },
        ],
    )
    def test_resposta_vazia_lanca_llm_error_sem_retentar(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
        payload: dict[str, Any],
    ) -> None:
        servidor_http.enfileirar_payload(200, payload)
        on_retentativa = mocker.Mock()

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            max_tentativas=3,
            espera_entre_tentativas=0.0,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 1
        on_retentativa.assert_not_called()
        assert "vazia" in str(exc_info.value).lower()


class TestRetentativasExplicitas:
    @pytest.mark.parametrize("codigos_erro", [(429, 503), (500, 502)])
    def test_retenta_explicitamente_em_erro_http_transitorio_ate_sucesso(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
        codigos_erro: tuple[int, int],
    ) -> None:
        for codigo in codigos_erro:
            servidor_http.enfileirar_erro(codigo, f"Erro temporário {codigo}")
        servidor_http.enfileirar_sucesso('{"João Silva": "Nome_Aluno"}')
        on_retentativa = mocker.Mock()

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            max_tentativas=3,
            espera_entre_tentativas=0.0,
            on_retentativa=on_retentativa,
        )

        resultado = client.completar("sys", "usr")

        assert resultado == '{"João Silva": "Nome_Aluno"}'
        assert len(servidor_http.requisicoes) == 3
        assert on_retentativa.call_args_list == [
            mocker.call(1, 3, mocker.ANY),
            mocker.call(2, 3, mocker.ANY),
        ]
        assert str(codigos_erro[0]) in on_retentativa.call_args_list[0].args[2]
        assert str(codigos_erro[1]) in on_retentativa.call_args_list[1].args[2]

    @pytest.mark.parametrize("status_code", [429, 500, 502, 503, 504])
    def test_esgota_retentativas_em_erro_http_transitorio_e_lanca_llm_error(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
        status_code: int,
    ) -> None:
        servidor_http.enfileirar_erro(status_code, "Temporarily unavailable")
        servidor_http.enfileirar_erro(status_code, "Temporarily unavailable")
        on_retentativa = mocker.Mock()

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            max_tentativas=2,
            espera_entre_tentativas=0.0,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 2
        on_retentativa.assert_called_once_with(1, 2, mocker.ANY)
        assert str(status_code) in str(exc_info.value)

    def test_retenta_em_timeout_e_recupera_na_segunda_tentativa(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        servidor_http.enfileirar_atraso(0.4, content="tarde demais")
        servidor_http.enfileirar_sucesso("resposta rapida")
        on_retentativa = mocker.Mock()

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=0.15,
            max_tentativas=2,
            espera_entre_tentativas=0.0,
            on_retentativa=on_retentativa,
        )

        resultado = client.completar("sys", "usr")

        assert resultado == "resposta rapida"
        assert len(servidor_http.requisicoes) == 2
        on_retentativa.assert_called_once_with(1, 2, mocker.ANY)
        motivo = on_retentativa.call_args.args[2].lower()
        assert "tempo" in motivo or "timeout" in motivo

    def test_esgota_retentativas_em_timeout_e_lanca_llm_error(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        servidor_http.enfileirar_atraso(0.4)
        servidor_http.enfileirar_atraso(0.4)
        on_retentativa = mocker.Mock()

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=0.1,
            max_tentativas=2,
            espera_entre_tentativas=0.0,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 2
        on_retentativa.assert_called_once_with(1, 2, mocker.ANY)
        mensagem = str(exc_info.value).lower()
        assert "tempo" in mensagem or "timeout" in mensagem

    def test_erro_de_conexao_retenta_explicitamente_e_lanca_llm_error(
        self,
        mocker: MockerFixture,
    ) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            porta_livre = s.getsockname()[1]

        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            base_url=f"http://127.0.0.1:{porta_livre}/v1",
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=1.0,
            max_tentativas=2,
            espera_entre_tentativas=0.0,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "usr")

        on_retentativa.assert_called_once_with(1, 2, mocker.ANY)
        mensagem = str(exc_info.value).lower()
        assert "conex" in mensagem or "conectar" in mensagem

    def test_aguarda_espera_entre_tentativas_antes_de_retentar(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        mock_sleep = mocker.patch("time.sleep")
        servidor_http.enfileirar_erro(503, "Indisponível 1")
        servidor_http.enfileirar_erro(503, "Indisponível 2")
        servidor_http.enfileirar_sucesso("sucesso")

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            max_tentativas=3,
            espera_entre_tentativas=1.5,
        )

        assert client.completar("sys", "usr") == "sucesso"
        assert mock_sleep.call_args_list == [mocker.call(1.5), mocker.call(1.5)]

    def test_nao_dorme_apos_esgotar_ultima_tentativa(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        mock_sleep = mocker.patch("time.sleep")
        servidor_http.enfileirar_erro(503, "Indisponível 1")
        servidor_http.enfileirar_erro(503, "Indisponível 2")

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            max_tentativas=2,
            espera_entre_tentativas=2.0,
        )

        with pytest.raises(LLMError):
            client.completar("sys", "usr")

        mock_sleep.assert_called_once_with(2.0)

    def test_nao_chama_sleep_quando_espera_zero(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        mock_sleep = mocker.patch("time.sleep")
        servidor_http.enfileirar_erro(503, "Indisponível 1")
        servidor_http.enfileirar_erro(503, "Indisponível 2")

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            max_tentativas=2,
            espera_entre_tentativas=0.0,
        )

        with pytest.raises(LLMError):
            client.completar("sys", "usr")

        mock_sleep.assert_not_called()


class TestErrosDefinitivos:
    def test_nao_retenta_erro_401_de_autenticacao(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        servidor_http.enfileirar_erro(401, "Invalid API key")
        on_retentativa = mocker.Mock()

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="chave-invalida",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            max_tentativas=3,
            espera_entre_tentativas=0.0,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 1
        on_retentativa.assert_not_called()
        mensagem = str(exc_info.value).lower()
        assert "autentic" in mensagem or "chave" in mensagem or "401" in mensagem

    def test_nao_retenta_erro_404_de_requisicao(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        servidor_http.enfileirar_erro(404, "Model not found")
        on_retentativa = mocker.Mock()

        client = OpenAILLMClient(
            base_url=servidor_http.base_url,
            api_key="sk-teste",
            model="modelo-inexistente",
            timeout=5.0,
            max_tentativas=3,
            espera_entre_tentativas=0.0,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError):
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 1
        on_retentativa.assert_not_called()


class TestSSL:
    def test_https_autoassinado_aceito_quando_verify_ssl_false(
        self,
        servidor_https_autoassinado: ServidorMockLLM,
    ) -> None:
        servidor_https_autoassinado.enfileirar_sucesso("pong")

        client = OpenAILLMClient(
            base_url=servidor_https_autoassinado.base_url,
            api_key="anything",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            verify_ssl=False,
            max_tentativas=1,
            espera_entre_tentativas=0.0,
        )

        assert client.completar("sys", "ping") == "pong"

    def test_https_autoassinado_rejeitado_sem_retentar_quando_verify_ssl_true(
        self,
        servidor_https_autoassinado: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        servidor_https_autoassinado.enfileirar_sucesso("pong")
        on_retentativa = mocker.Mock()

        client = OpenAILLMClient(
            base_url=servidor_https_autoassinado.base_url,
            api_key="anything",
            model="qwen3.5:9b-q4_K_M",
            timeout=5.0,
            verify_ssl=True,
            max_tentativas=3,
            espera_entre_tentativas=0.0,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "ping")

        on_retentativa.assert_not_called()
        assert "ssl" in str(exc_info.value).lower() or "certificado" in str(exc_info.value).lower()
