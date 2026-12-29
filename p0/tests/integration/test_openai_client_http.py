"""Testes de integração offline de OpenAILLMClient contra servidor HTTP/HTTPS local."""

import socket
import ssl
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pytest_mock import MockerFixture

from gerador_templates.infra.openai_client import OpenAILLMClient
from gerador_templates.nucleo.erros import LLMError
from tests.integration.conftest import ServidorMockLLM, executar_servidor_mock

pytestmark = pytest.mark.usefixtures("ambiente_sem_proxy")

_PARAMETROS_PADRAO: dict[str, Any] = {
    "api_key": "sk-teste",
    "model": "qwen3.5:9b-q4_K_M",
    "timeout": 5.0,
    "max_tentativas": 1,
    "espera_entre_tentativas": 0.0,
}


@pytest.fixture(scope="module")
def certificado_tls_local(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    pasta_tls = tmp_path_factory.mktemp("tls")
    cert_path = pasta_tls / "cert.pem"
    key_path = pasta_tls / "key.pem"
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
    return cert_path, key_path


@pytest.fixture
def servidor_https_autoassinado(
    certificado_tls_local: tuple[Path, Path],
    ambiente_sem_proxy: None,
) -> Iterator[ServidorMockLLM]:
    cert_path, key_path = certificado_tls_local
    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_context.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))

    with executar_servidor_mock(ssl_context=ssl_context) as estado:
        yield estado


class TestRequisicaoEResposta:
    def test_envia_headers_prompts_e_retorna_conteudo_bruto(
        self,
        servidor_http: ServidorMockLLM,
    ) -> None:
        resposta_bruta = '<think>raciocinio</think>\n{"João Silva": "Nome_Aluno"}'
        servidor_http.enfileirar_sucesso(resposta_bruta)

        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"api_key": "sk-segredo-teste"}),
            base_url=servidor_http.base_url,
            temperature=0.7,
        )

        resultado = client.completar("Você é um assistente.", "Mapeie o documento.")

        assert resultado == resposta_bruta
        assert len(servidor_http.requisicoes) == 1

        req = servidor_http.requisicoes[0]
        assert req.path == "/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer sk-segredo-teste"
        assert req.body["model"] == "qwen3.5:9b-q4_K_M"
        assert req.body["temperature"] == 0.7
        assert "reasoning_effort" not in req.body
        assert req.body["messages"] == [
            {"role": "system", "content": "Você é um assistente."},
            {"role": "user", "content": "Mapeie o documento."},
        ]

    def test_envia_reasoning_effort_no_payload_quando_configurado(
        self,
        servidor_http: ServidorMockLLM,
    ) -> None:
        servidor_http.enfileirar_sucesso('{"João Silva": "Nome_Aluno"}')

        client = OpenAILLMClient(
            **_PARAMETROS_PADRAO,
            base_url=servidor_http.base_url,
            reasoning_effort="none",
        )

        client.completar("Sistema", "Usuário")

        assert len(servidor_http.requisicoes) == 1
        assert servidor_http.requisicoes[0].body["reasoning_effort"] == "none"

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
            **(_PARAMETROS_PADRAO | {"max_tentativas": 3}),
            base_url=servidor_http.base_url,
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
            **(_PARAMETROS_PADRAO | {"max_tentativas": 3}),
            base_url=servidor_http.base_url,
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

    def test_retenta_erro_html_de_proxy_e_recupera(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        servidor_http.enfileirar_resposta_bruta(502, "<html><body>502 Bad Gateway</body></html>")
        servidor_http.enfileirar_sucesso("ok-pos-proxy")
        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"max_tentativas": 2}),
            base_url=servidor_http.base_url,
            on_retentativa=on_retentativa,
        )

        resultado = client.completar("sys", "usr")

        assert resultado == "ok-pos-proxy"
        assert len(servidor_http.requisicoes) == 2
        on_retentativa.assert_called_once_with(1, 2, mocker.ANY)
        assert "502" in on_retentativa.call_args.args[2]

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
            **(_PARAMETROS_PADRAO | {"max_tentativas": 2}),
            base_url=servidor_http.base_url,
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
        servidor_http.enfileirar_atraso(1.0, content="tarde demais")
        servidor_http.enfileirar_sucesso("resposta rapida")
        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"timeout": 0.15, "max_tentativas": 2}),
            base_url=servidor_http.base_url,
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
        servidor_http.enfileirar_atraso(1.0)
        servidor_http.enfileirar_atraso(1.0)
        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"timeout": 0.15, "max_tentativas": 2}),
            base_url=servidor_http.base_url,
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
            **(_PARAMETROS_PADRAO | {"timeout": 1.0, "max_tentativas": 2}),
            base_url=f"http://127.0.0.1:{porta_livre}/v1",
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
        mock_sleep = mocker.patch("gerador_templates.infra.openai_client.time.sleep")
        servidor_http.enfileirar_erro(503, "Indisponível 1")
        servidor_http.enfileirar_erro(503, "Indisponível 2")
        servidor_http.enfileirar_sucesso("sucesso")
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"max_tentativas": 3, "espera_entre_tentativas": 1.5}),
            base_url=servidor_http.base_url,
        )

        assert client.completar("sys", "usr") == "sucesso"
        assert mock_sleep.call_args_list == [mocker.call(1.5), mocker.call(1.5)]

    def test_nao_dorme_apos_esgotar_ultima_tentativa(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        mock_sleep = mocker.patch("gerador_templates.infra.openai_client.time.sleep")
        servidor_http.enfileirar_erro(503, "Indisponível 1")
        servidor_http.enfileirar_erro(503, "Indisponível 2")
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"max_tentativas": 2, "espera_entre_tentativas": 2.0}),
            base_url=servidor_http.base_url,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 2
        assert "503" in str(exc_info.value)
        mock_sleep.assert_called_once_with(2.0)

    def test_nao_chama_sleep_quando_espera_zero(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        mock_sleep = mocker.patch("gerador_templates.infra.openai_client.time.sleep")
        servidor_http.enfileirar_erro(503, "Indisponível 1")
        servidor_http.enfileirar_erro(503, "Indisponível 2")
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"max_tentativas": 2, "espera_entre_tentativas": 0.0}),
            base_url=servidor_http.base_url,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 2
        assert "503" in str(exc_info.value)
        mock_sleep.assert_not_called()

    def test_nao_retenta_erro_transitorio_quando_max_tentativas_e_um(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        mock_sleep = mocker.patch("gerador_templates.infra.openai_client.time.sleep")
        servidor_http.enfileirar_erro(503, "Indisponível")
        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"max_tentativas": 1, "espera_entre_tentativas": 2.0}),
            base_url=servidor_http.base_url,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 1
        assert "503" in str(exc_info.value)
        on_retentativa.assert_not_called()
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
            **(_PARAMETROS_PADRAO | {"api_key": "chave-invalida", "max_tentativas": 3}),
            base_url=servidor_http.base_url,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 1
        on_retentativa.assert_not_called()
        mensagem = str(exc_info.value).lower()
        assert "autentic" in mensagem or "chave" in mensagem or "401" in mensagem

    @pytest.mark.parametrize("status_code", [400, 403, 404, 422])
    def test_nao_retenta_erro_4xx_de_requisicao(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
        status_code: int,
    ) -> None:
        servidor_http.enfileirar_erro(status_code, "Request rejected")
        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"model": "modelo-inexistente", "max_tentativas": 3}),
            base_url=servidor_http.base_url,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 1
        on_retentativa.assert_not_called()
        assert str(status_code) in str(exc_info.value)
        assert "Request rejected" in str(exc_info.value)

    @pytest.mark.parametrize(
        ("corpo", "content_type"),
        [
            ("<html><body>Portal de login</body></html>", "text/html; charset=utf-8"),
            ("{json-malformado", "application/json"),
            ("[]", "application/json"),
            ('"apenas-texto"', "application/json"),
            ('{"choices": "abc"}', "application/json"),
            ('{"choices": [{}]}', "application/json"),
            ('{"choices": [{"message": {"content": 123}}]}', "application/json"),
        ],
    )
    def test_nao_retenta_resposta_200_nao_json_ou_formato_inesperado(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
        corpo: str,
        content_type: str,
    ) -> None:
        servidor_http.enfileirar_resposta_bruta(200, corpo, content_type=content_type)
        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"max_tentativas": 3}),
            base_url=servidor_http.base_url,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError):
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 1
        on_retentativa.assert_not_called()

    def test_traduz_api_response_validation_error_do_sdk_para_llm_error_sem_retentar(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        import httpx2 as httpx
        from openai import APIResponseValidationError

        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"max_tentativas": 3}),
            base_url=servidor_http.base_url,
            on_retentativa=on_retentativa,
        )
        resposta_http = httpx.Response(
            200,
            request=httpx.Request("POST", f"{servidor_http.base_url}/chat/completions"),
        )
        mocker.patch.object(
            client._sdk_client.chat.completions,
            "create",
            side_effect=APIResponseValidationError(resposta_http, body=None),
        )

        with pytest.raises(LLMError):
            client.completar("sys", "usr")

        on_retentativa.assert_not_called()

    def test_retenta_erro_408_request_timeout_como_transitorio(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        servidor_http.enfileirar_erro(408, "Request Timeout")
        servidor_http.enfileirar_sucesso("ok após 408")
        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"max_tentativas": 2, "espera_entre_tentativas": 0}),
            base_url=servidor_http.base_url,
            on_retentativa=on_retentativa,
        )

        resultado = client.completar("sys", "usr")

        assert resultado == "ok após 408"
        assert len(servidor_http.requisicoes) == 2
        on_retentativa.assert_called_once()

    @pytest.mark.parametrize(
        "corpo",
        [
            '{"choices":[{"finish_reason":"length","message":{"role":"assistant","content":"<think>trun"}}]}',
            '{"choices":[{"finish_reason":"length","message":{"role":"assistant","content":"","reasoning_content":"raciocinio"}}]}',
        ],
    )
    def test_rejeita_resposta_truncada_por_limite_de_tokens(
        self,
        servidor_http: ServidorMockLLM,
        mocker: MockerFixture,
        corpo: str,
    ) -> None:
        servidor_http.enfileirar_resposta_bruta(200, corpo, content_type="application/json")
        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"max_tentativas": 3}),
            base_url=servidor_http.base_url,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError, match="limite de tokens|truncada"):
            client.completar("sys", "usr")

        assert len(servidor_http.requisicoes) == 1
        on_retentativa.assert_not_called()

    @pytest.mark.parametrize(
        "corpo",
        [
            '{"choices": {}}',
            '{"choices": ""}',
            '{"choices": 0}',
        ],
    )
    def test_classifica_choices_falsy_nao_lista_como_choices_invalido(
        self,
        servidor_http: ServidorMockLLM,
        corpo: str,
    ) -> None:
        servidor_http.enfileirar_resposta_bruta(200, corpo, content_type="application/json")
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"max_tentativas": 1}),
            base_url=servidor_http.base_url,
        )

        with pytest.raises(LLMError, match="choices inválido"):
            client.completar("sys", "usr")


class TestSSL:
    def test_https_autoassinado_aceito_quando_verify_ssl_false(
        self,
        servidor_https_autoassinado: ServidorMockLLM,
    ) -> None:
        servidor_https_autoassinado.enfileirar_sucesso("pong")
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"api_key": "anything"}),
            base_url=servidor_https_autoassinado.base_url,
            verify_ssl=False,
        )

        assert client.completar("sys", "ping") == "pong"
        assert len(servidor_https_autoassinado.requisicoes) == 1

    def test_https_autoassinado_rejeitado_sem_retentar_quando_verify_ssl_true(
        self,
        servidor_https_autoassinado: ServidorMockLLM,
        mocker: MockerFixture,
    ) -> None:
        servidor_https_autoassinado.enfileirar_sucesso("pong")
        on_retentativa = mocker.Mock()
        client = OpenAILLMClient(
            **(_PARAMETROS_PADRAO | {"api_key": "anything", "max_tentativas": 3}),
            base_url=servidor_https_autoassinado.base_url,
            verify_ssl=True,
            on_retentativa=on_retentativa,
        )

        with pytest.raises(LLMError) as exc_info:
            client.completar("sys", "ping")

        assert len(servidor_https_autoassinado.requisicoes) == 0
        on_retentativa.assert_not_called()
        assert "ssl" in str(exc_info.value).lower() or "certificado" in str(exc_info.value).lower()
