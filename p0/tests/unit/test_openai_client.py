"""Testes unitários do contrato LLMClient e validações de OpenAILLMClient."""

from typing import Any

import pytest

from gerador_templates.infra.openai_client import OpenAILLMClient
from gerador_templates.nucleo.contratos import LLMClient
from gerador_templates.nucleo.erros import GeradorTemplatesError, LLMError
from tests.helpers import assert_satisfaz_protocolo

_PARAMETROS_PADRAO: dict[str, Any] = {
    "base_url": "http://localhost:11434/v1",
    "api_key": "chave-teste",
    "model": "qwen3.5:9b-q4_K_M",
}


class FakeLLMClient:
    """Implementação em memória que satisfaz o Protocol LLMClient."""

    def completar(self, system_prompt: str, user_prompt: str) -> str:
        return f"{system_prompt}|{user_prompt}"


class TestContratoLLMClient:
    def test_llm_error_herda_de_gerador_templates_error(self) -> None:
        assert issubclass(LLMError, GeradorTemplatesError)

    def test_fake_satisfaz_protocolo_llm_client(self) -> None:
        fake = FakeLLMClient()
        assert_satisfaz_protocolo(fake, LLMClient)
        assert fake.completar("sys", "usr") == "sys|usr"

    def test_openai_client_satisfaz_protocolo_e_assinaturas(self) -> None:
        client = OpenAILLMClient(**_PARAMETROS_PADRAO)
        assert_satisfaz_protocolo(client, LLMClient)


class TestConfiguracaoPadrao:
    def test_usa_padroes_seguros(self) -> None:
        client = OpenAILLMClient(**_PARAMETROS_PADRAO)

        assert isinstance(client, LLMClient)
        assert client.timeout == 300.0
        assert client.temperature == 0.0
        assert client.reasoning_effort is None
        assert client.max_tentativas == 3
        assert client.espera_entre_tentativas == 1.0
        assert client._sdk_client.max_retries == 0

    def test_aceita_timeout_como_int(self) -> None:
        client = OpenAILLMClient(**_PARAMETROS_PADRAO, timeout=30)

        assert client.timeout == 30.0
        assert isinstance(client.timeout, float)

    def test_aceita_valores_de_fronteira_validos(self) -> None:
        client = OpenAILLMClient(
            **_PARAMETROS_PADRAO,
            max_tentativas=1,
            espera_entre_tentativas=0,
        )

        assert client.max_tentativas == 1
        assert client.espera_entre_tentativas == 0.0
        assert isinstance(client.espera_entre_tentativas, float)

    @pytest.mark.parametrize("temperature", [0, 0.0, 0.7, 2])
    def test_aceita_temperature_valida(self, temperature: int | float) -> None:
        client = OpenAILLMClient(**_PARAMETROS_PADRAO, temperature=temperature)

        assert client.temperature == float(temperature)
        assert isinstance(client.temperature, float)

    @pytest.mark.parametrize(
        ("reasoning_effort", "esperado"),
        [("none", "none"), ("low", "low"), ("  HIGH  ", "high")],
    )
    def test_aceita_reasoning_effort_valido_e_normaliza(
        self,
        reasoning_effort: str,
        esperado: str,
    ) -> None:
        client = OpenAILLMClient(**_PARAMETROS_PADRAO, reasoning_effort=reasoning_effort)

        assert client.reasoning_effort == esperado

    def test_aceita_on_retentativa_chamavel(self) -> None:
        def callback(tentativa: int, max_tentativas: int, motivo: str) -> None:
            return None

        client = OpenAILLMClient(**_PARAMETROS_PADRAO, on_retentativa=callback)

        assert client._on_retentativa is callback


class TestValidacaoParametros:
    @pytest.mark.parametrize("max_tentativas", [0, -1])
    def test_rejeita_max_tentativas_valor_invalido(self, max_tentativas: int) -> None:
        with pytest.raises(ValueError, match="max_tentativas"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, max_tentativas=max_tentativas)

    @pytest.mark.parametrize("max_tentativas", [1.5, "3", True, False, None])
    def test_rejeita_max_tentativas_tipo_invalido(self, max_tentativas: Any) -> None:
        with pytest.raises(TypeError, match="max_tentativas"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, max_tentativas=max_tentativas)

    @pytest.mark.parametrize(
        "timeout",
        [0, -5.0, float("nan"), float("inf"), float("-inf")],
    )
    def test_rejeita_timeout_valor_invalido(self, timeout: float) -> None:
        with pytest.raises(ValueError, match="timeout"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, timeout=timeout)

    @pytest.mark.parametrize("timeout", ["10", True, False, None])
    def test_rejeita_timeout_tipo_invalido(self, timeout: Any) -> None:
        with pytest.raises(TypeError, match="timeout"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, timeout=timeout)

    @pytest.mark.parametrize("espera", [-0.1, float("nan"), float("inf"), float("-inf")])
    def test_rejeita_espera_entre_tentativas_valor_invalido(self, espera: float) -> None:
        with pytest.raises(ValueError, match="espera_entre_tentativas"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, espera_entre_tentativas=espera)

    @pytest.mark.parametrize("espera", ["1.0", True, False, None])
    def test_rejeita_espera_entre_tentativas_tipo_invalido(self, espera: Any) -> None:
        with pytest.raises(TypeError, match="espera_entre_tentativas"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, espera_entre_tentativas=espera)

    @pytest.mark.parametrize("temperature", [-0.1, 2.1, float("nan"), float("inf"), float("-inf")])
    def test_rejeita_temperature_valor_invalido(self, temperature: float) -> None:
        with pytest.raises(ValueError, match="temperature"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, temperature=temperature)

    @pytest.mark.parametrize("temperature", ["0.0", True, False, None])
    def test_rejeita_temperature_tipo_invalido(self, temperature: Any) -> None:
        with pytest.raises(TypeError, match="temperature"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, temperature=temperature)

    @pytest.mark.parametrize("on_retentativa", ["texto", 123, True, False, object()])
    def test_rejeita_on_retentativa_nao_chamavel(self, on_retentativa: Any) -> None:
        with pytest.raises(TypeError, match="on_retentativa"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, on_retentativa=on_retentativa)

    @pytest.mark.parametrize("verify_ssl", ["false", "true", 0, 1, None, object()])
    def test_rejeita_verify_ssl_tipo_invalido(self, verify_ssl: Any) -> None:
        with pytest.raises(TypeError, match="verify_ssl"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, verify_ssl=verify_ssl)

    @pytest.mark.parametrize("api_key", [None, 123, ["chave"]])
    def test_rejeita_api_key_tipo_invalido_no_construtor(self, api_key: Any) -> None:
        params = _PARAMETROS_PADRAO | {"api_key": api_key}
        with pytest.raises(TypeError, match="api_key"):
            OpenAILLMClient(**params)

    @pytest.mark.parametrize("api_key", ["", "   ", "chave-ação", "chave\nlinha", "chave\r\nlinha"])
    def test_rejeita_api_key_invalida_no_construtor(self, api_key: str) -> None:
        params = _PARAMETROS_PADRAO | {"api_key": api_key}
        with pytest.raises(ValueError, match="api_key"):
            OpenAILLMClient(**params)

    @pytest.mark.parametrize("base_url", [None, 123, ["http://localhost:11434/v1"]])
    def test_rejeita_base_url_tipo_invalido_no_construtor(self, base_url: Any) -> None:
        params = _PARAMETROS_PADRAO | {"base_url": base_url}
        with pytest.raises(TypeError, match="base_url"):
            OpenAILLMClient(**params)

    @pytest.mark.parametrize("base_url", ["", "   ", "not-a-url", "ftp://host/v1", "http://[::1"])
    def test_rejeita_base_url_invalida_no_construtor(self, base_url: str) -> None:
        params = _PARAMETROS_PADRAO | {"base_url": base_url}
        with pytest.raises(ValueError, match="base_url"):
            OpenAILLMClient(**params)

    @pytest.mark.parametrize("model", [None, 123, ["qwen3.5:9b-q4_K_M"]])
    def test_rejeita_model_tipo_invalido_no_construtor(self, model: Any) -> None:
        params = _PARAMETROS_PADRAO | {"model": model}
        with pytest.raises(TypeError, match="model"):
            OpenAILLMClient(**params)

    @pytest.mark.parametrize("model", ["", "   "])
    def test_rejeita_model_vazio_no_construtor(self, model: str) -> None:
        params = _PARAMETROS_PADRAO | {"model": model}
        with pytest.raises(ValueError, match="model"):
            OpenAILLMClient(**params)

    @pytest.mark.parametrize("reasoning_effort", [123, True, False, ["none"]])
    def test_rejeita_reasoning_effort_tipo_invalido(self, reasoning_effort: Any) -> None:
        with pytest.raises(TypeError, match="reasoning_effort"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, reasoning_effort=reasoning_effort)

    @pytest.mark.parametrize(
        "reasoning_effort",
        ["", "   ", "low medium", "médio", "\x00", "low\x1bhigh", "none\x7f"],
    )
    def test_rejeita_reasoning_effort_valor_invalido(self, reasoning_effort: str) -> None:
        with pytest.raises(ValueError, match="reasoning_effort"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, reasoning_effort=reasoning_effort)


class TestGerenciamentoDeRecursos:
    def test_close_fecha_cliente_sdk_e_pool_http_de_forma_idempotente(self) -> None:
        client = OpenAILLMClient(**_PARAMETROS_PADRAO)
        assert not client._sdk_client._client.is_closed

        client.close()
        assert client._sdk_client._client.is_closed

        # Chamadas repetidas a close() não devem falhar.
        client.close()
        assert client._sdk_client._client.is_closed

    def test_suporta_context_manager_fechando_ao_sair_do_bloco(self) -> None:
        with OpenAILLMClient(**_PARAMETROS_PADRAO) as client:
            assert isinstance(client, OpenAILLMClient)
            assert not client._sdk_client._client.is_closed

        assert client._sdk_client._client.is_closed

    def test_context_manager_fecha_cliente_mesmo_em_caso_de_excecao(self) -> None:
        client = OpenAILLMClient(**_PARAMETROS_PADRAO)

        with pytest.raises(RuntimeError, match="falha simulada"):
            with client:
                raise RuntimeError("falha simulada")

        assert client._sdk_client._client.is_closed


