"""Smoke test de integração real do OpenAILLMClient contra a LLM configurada no .env."""

import pytest

from gerador_templates.infra.config import carregar_configuracao_llm
from gerador_templates.infra.openai_client import OpenAILLMClient


@pytest.mark.llm
def test_openai_llm_client_responde_na_llm_real() -> None:
    config = carregar_configuracao_llm()

    client = OpenAILLMClient(
        base_url=config.base_url,
        api_key=config.api_key,
        model=config.model,
        timeout=config.timeout,
        verify_ssl=config.verify_ssl,
    )

    resposta = client.completar(
        system_prompt="Responda de forma extremamente breve.",
        user_prompt="Responda apenas com a palavra: OK",
    )

    assert isinstance(resposta, str)
    assert resposta.strip() != ""
