"""Testes unitários do contrato LLMClient e validações de OpenAILLMClient."""

from typing import Any

import pytest

from gerador_templates.infra.openai_client import OpenAILLMClient
from gerador_templates.nucleo.contratos import LLMClient


class FakeLLMClient:
    """Implementação em memória que satisfaz o Protocol LLMClient."""

    def completar(self, system_prompt: str, user_prompt: str) -> str:
        return f"{system_prompt}|{user_prompt}"


class TestContratoLLMClient:
    def test_fake_satisfaz_protocolo_llm_client(self) -> None:
        fake = FakeLLMClient()
        assert isinstance(fake, LLMClient)
        assert fake.completar("sys", "usr") == "sys|usr"


class TestConfiguracaoPadrao:
    def test_usa_padroes_seguros(self) -> None:
        client = OpenAILLMClient(
            base_url="http://localhost:11434/v1",
            api_key="chave-teste",
            model="qwen3.5:9b-q4_K_M",
        )

        assert isinstance(client, LLMClient)
        assert client.temperature == 0.0
        assert client.max_tentativas >= 1
        assert client._sdk_client.max_retries == 0

    def test_aceita_timeout_como_int(self) -> None:
        client = OpenAILLMClient(
            base_url="http://localhost:11434/v1",
            api_key="chave-teste",
            model="qwen3.5:9b-q4_K_M",
            timeout=30,
        )

        assert client.timeout == 30.0

    @pytest.mark.parametrize("temperature", [0, 0.0, 0.7, 2])
    def test_aceita_temperature_valida(self, temperature: int | float) -> None:
        client = OpenAILLMClient(
            base_url="http://localhost:11434/v1",
            api_key="chave-teste",
            model="qwen3.5:9b-q4_K_M",
            temperature=temperature,
        )

        assert client.temperature == float(temperature)


class TestValidacaoParametros:
    @pytest.mark.parametrize("max_tentativas", [0, -1])
    def test_rejeita_max_tentativas_valor_invalido(self, max_tentativas: int) -> None:
        with pytest.raises(ValueError, match="max_tentativas"):
            OpenAILLMClient(
                base_url="http://localhost:11434/v1",
                api_key="chave-teste",
                model="qwen3.5:9b-q4_K_M",
                max_tentativas=max_tentativas,
            )

    @pytest.mark.parametrize("max_tentativas", [1.5, "3", True, None])
    def test_rejeita_max_tentativas_tipo_invalido(self, max_tentativas: Any) -> None:
        with pytest.raises(TypeError, match="max_tentativas"):
            OpenAILLMClient(
                base_url="http://localhost:11434/v1",
                api_key="chave-teste",
                model="qwen3.5:9b-q4_K_M",
                max_tentativas=max_tentativas,
            )

    @pytest.mark.parametrize("timeout", [0, -5.0])
    def test_rejeita_timeout_valor_invalido(self, timeout: float) -> None:
        with pytest.raises(ValueError, match="timeout"):
            OpenAILLMClient(
                base_url="http://localhost:11434/v1",
                api_key="chave-teste",
                model="qwen3.5:9b-q4_K_M",
                timeout=timeout,
            )

    @pytest.mark.parametrize("timeout", ["10", True, None])
    def test_rejeita_timeout_tipo_invalido(self, timeout: Any) -> None:
        with pytest.raises(TypeError, match="timeout"):
            OpenAILLMClient(
                base_url="http://localhost:11434/v1",
                api_key="chave-teste",
                model="qwen3.5:9b-q4_K_M",
                timeout=timeout,
            )

    def test_rejeita_espera_entre_tentativas_negativa(self) -> None:
        with pytest.raises(ValueError, match="espera_entre_tentativas"):
            OpenAILLMClient(
                base_url="http://localhost:11434/v1",
                api_key="chave-teste",
                model="qwen3.5:9b-q4_K_M",
                espera_entre_tentativas=-0.1,
            )

    @pytest.mark.parametrize("espera", ["1.0", False, None])
    def test_rejeita_espera_entre_tentativas_tipo_invalido(self, espera: Any) -> None:
        with pytest.raises(TypeError, match="espera_entre_tentativas"):
            OpenAILLMClient(
                base_url="http://localhost:11434/v1",
                api_key="chave-teste",
                model="qwen3.5:9b-q4_K_M",
                espera_entre_tentativas=espera,
            )

    def test_rejeita_temperature_negativa(self) -> None:
        with pytest.raises(ValueError, match="temperature"):
            OpenAILLMClient(
                base_url="http://localhost:11434/v1",
                api_key="chave-teste",
                model="qwen3.5:9b-q4_K_M",
                temperature=-0.1,
            )

    @pytest.mark.parametrize("temperature", ["0.0", True, None])
    def test_rejeita_temperature_tipo_invalido(self, temperature: Any) -> None:
        with pytest.raises(TypeError, match="temperature"):
            OpenAILLMClient(
                base_url="http://localhost:11434/v1",
                api_key="chave-teste",
                model="qwen3.5:9b-q4_K_M",
                temperature=temperature,
            )
