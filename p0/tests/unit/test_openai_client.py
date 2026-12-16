"""Testes unitários do contrato LLMClient e validações de OpenAILLMClient."""

import inspect
from typing import Any, get_protocol_members

import pytest

from gerador_templates.infra.openai_client import OpenAILLMClient
from gerador_templates.nucleo.contratos import LLMClient
from gerador_templates.nucleo.erros import GeradorTemplatesError, LLMError

_PARAMETROS_PADRAO: dict[str, Any] = {
    "base_url": "http://localhost:11434/v1",
    "api_key": "chave-teste",
    "model": "qwen3.5:9b-q4_K_M",
}


def _extrair_assinatura(
    funcao: Any,
    *,
    ignorar_self: bool = False,
) -> list[tuple[str, inspect._ParameterKind, object]]:
    parametros = list(inspect.signature(funcao).parameters.values())
    if ignorar_self:
        parametros = parametros[1:]
    return [(param.name, param.kind, param.default) for param in parametros]


class FakeLLMClient:
    """Implementação em memória que satisfaz o Protocol LLMClient."""

    def completar(self, system_prompt: str, user_prompt: str) -> str:
        return f"{system_prompt}|{user_prompt}"


class TestContratoLLMClient:
    def test_llm_error_herda_de_gerador_templates_error(self) -> None:
        assert issubclass(LLMError, GeradorTemplatesError)

    def test_fake_satisfaz_protocolo_llm_client(self) -> None:
        fake = FakeLLMClient()
        assert isinstance(fake, LLMClient)
        assert fake.completar("sys", "usr") == "sys|usr"

    def test_openai_client_satisfaz_protocolo_e_assinaturas(self) -> None:
        client = OpenAILLMClient(**_PARAMETROS_PADRAO)
        assert isinstance(client, LLMClient)

        for nome_metodo in sorted(get_protocol_members(LLMClient)):
            membro_protocolo = getattr(LLMClient, nome_metodo)
            if not callable(membro_protocolo):
                continue
            params_protocolo = _extrair_assinatura(membro_protocolo, ignorar_self=True)
            params_impl = _extrair_assinatura(getattr(client, nome_metodo))
            assert params_impl == params_protocolo


class TestConfiguracaoPadrao:
    def test_usa_padroes_seguros(self) -> None:
        client = OpenAILLMClient(**_PARAMETROS_PADRAO)

        assert isinstance(client, LLMClient)
        assert client.timeout == 300.0
        assert client.temperature == 0.0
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

    @pytest.mark.parametrize("temperature", [-0.1, float("nan"), float("inf"), float("-inf")])
    def test_rejeita_temperature_valor_invalido(self, temperature: float) -> None:
        with pytest.raises(ValueError, match="temperature"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, temperature=temperature)

    @pytest.mark.parametrize("temperature", ["0.0", True, False, None])
    def test_rejeita_temperature_tipo_invalido(self, temperature: Any) -> None:
        with pytest.raises(TypeError, match="temperature"):
            OpenAILLMClient(**_PARAMETROS_PADRAO, temperature=temperature)
