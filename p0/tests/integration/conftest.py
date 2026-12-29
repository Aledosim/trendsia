"""Fixtures e utilitários compartilhados pelos testes de integração offline."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import ssl
import threading
from typing import Any

import pytest

_VARIAVEIS_PROXY = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")


@dataclass
class RequisicaoRecebida:
    """Registro de uma requisição HTTP recebida pelo servidor mock local."""

    path: str
    headers: dict[str, str]
    body: dict[str, Any]


@dataclass
class RespostaMock:
    """Resposta HTTP configurada para o servidor mock local."""

    status: int
    corpo: bytes
    content_type: str = "application/json"


class _ServidorHTTPDaemon(ThreadingHTTPServer):
    """ThreadingHTTPServer com threads daemon para não bloquear encerramento em testes."""

    daemon_threads = True


@dataclass
class ServidorMockLLM:
    """Servidor HTTP/HTTPS local que simula uma API OpenAI-compatível."""

    base_url: str
    _encerrando: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _requisicoes: list[RequisicaoRecebida] = field(default_factory=list)
    _respostas: list[Callable[[], RespostaMock]] = field(default_factory=list)

    @property
    def requisicoes(self) -> list[RequisicaoRecebida]:
        with self._lock:
            return list(self._requisicoes)

    def registrar_requisicao(self, requisicao: RequisicaoRecebida) -> None:
        with self._lock:
            self._requisicoes.append(requisicao)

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
        self.enfileirar_payload(200, payload)

    def enfileirar_payload(self, status: int, payload: dict[str, Any]) -> None:
        corpo = json.dumps(payload).encode("utf-8")
        with self._lock:
            self._respostas.append(lambda: RespostaMock(status=status, corpo=corpo))

    def enfileirar_erro(self, status: int, mensagem: str) -> None:
        self.enfileirar_payload(status, {"error": {"message": mensagem, "type": "api_error"}})

    def enfileirar_resposta_bruta(
        self,
        status: int,
        corpo: str,
        *,
        content_type: str = "text/html; charset=utf-8",
    ) -> None:
        corpo_bytes = corpo.encode("utf-8")
        with self._lock:
            self._respostas.append(
                lambda: RespostaMock(status=status, corpo=corpo_bytes, content_type=content_type)
            )

    def enfileirar_atraso(self, segundos: float, content: str = "ok") -> None:
        payload = {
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
        }
        corpo = json.dumps(payload).encode("utf-8")

        def _responder_lento() -> RespostaMock:
            self._encerrando.wait(segundos)
            return RespostaMock(status=200, corpo=corpo)

        with self._lock:
            self._respostas.append(_responder_lento)

    def proxima_resposta(self) -> RespostaMock:
        with self._lock:
            if not self._respostas:
                corpo = json.dumps(
                    {"error": {"message": "Nenhuma resposta enfileirada no mock."}}
                ).encode("utf-8")
                return RespostaMock(status=500, corpo=corpo)
            gerador = self._respostas.pop(0)
        return gerador()

    def sinalizar_encerramento(self) -> None:
        self._encerrando.set()


def _criar_servidor(
    ssl_context: ssl.SSLContext | None = None,
) -> tuple[_ServidorHTTPDaemon, ServidorMockLLM]:
    estado = ServidorMockLLM(base_url="")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            tamanho = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(tamanho).decode("utf-8") if tamanho else "{}"
            estado.registrar_requisicao(
                RequisicaoRecebida(
                    path=self.path,
                    headers={k.lower(): v for k, v in self.headers.items()},
                    body=json.loads(raw_body),
                )
            )
            resposta = estado.proxima_resposta()
            try:
                self.send_response(resposta.status)
                self.send_header("Content-Type", resposta.content_type)
                self.send_header("Content-Length", str(len(resposta.corpo)))
                self.end_headers()
                self.wfile.write(resposta.corpo)
            except (BrokenPipeError, ConnectionResetError):
                # O cliente pode encerrar a conexão antes da resposta em testes de timeout.
                pass

        def log_message(self, format: str, *args: object) -> None:
            return

    servidor = _ServidorHTTPDaemon(("127.0.0.1", 0), Handler)
    if ssl_context is not None:
        servidor.socket = ssl_context.wrap_socket(servidor.socket, server_side=True)
        esquema = "https"
    else:
        esquema = "http"

    porta = servidor.server_address[1]
    estado.base_url = f"{esquema}://127.0.0.1:{porta}/v1"
    return servidor, estado


@contextmanager
def executar_servidor_mock(
    ssl_context: ssl.SSLContext | None = None,
) -> Iterator[ServidorMockLLM]:
    """Inicia um `ServidorMockLLM` em thread daemon e garante encerramento limpo."""
    servidor, estado = _criar_servidor(ssl_context=ssl_context)
    thread = threading.Thread(
        target=servidor.serve_forever,
        kwargs={"poll_interval": 0.01},
        daemon=True,
    )
    thread.start()
    try:
        yield estado
    finally:
        estado.sinalizar_encerramento()
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)


@pytest.fixture
def ambiente_sem_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove variáveis de proxy do ambiente para chamadas ao servidor mock local."""
    for variavel in _VARIAVEIS_PROXY:
        monkeypatch.delenv(variavel, raising=False)
        monkeypatch.delenv(variavel.lower(), raising=False)


@pytest.fixture
def servidor_http(ambiente_sem_proxy: None) -> Iterator[ServidorMockLLM]:
    """Servidor HTTP local OpenAI-compatível para testes de integração offline."""
    with executar_servidor_mock() as estado:
        yield estado
