"""Smoke test de integração real do OpenAILLMClient contra a LLM configurada no .env."""

import os

import pytest
from dotenv import load_dotenv

from gerador_templates.infra.openai_client import OpenAILLMClient


@pytest.mark.llm
def test_openai_llm_client_responde_na_llm_real() -> None:
    load_dotenv()

    base_url = os.environ.get("LLM_BASE_URL")
    api_key = os.environ.get("LLM_API_KEY")
    model = os.environ.get("LLM_MODEL")
    assert base_url and api_key and model, (
        "Defina LLM_BASE_URL, LLM_API_KEY e LLM_MODEL no .env ou no ambiente para rodar testes -m llm."
    )

    timeout = float(os.environ.get("LLM_TIMEOUT", "300"))
    verify_ssl = os.environ.get("LLM_VERIFY_SSL", "true").strip().lower() not in {"0", "false", "no"}

    client = OpenAILLMClient(
        base_url=base_url,
        api_key=api_key,
        model=model,
        timeout=timeout,
        verify_ssl=verify_ssl,
    )

    resposta = client.completar(
        system_prompt="Responda de forma extremamente breve.",
        user_prompt="Responda apenas com a palavra: OK",
    )

    assert isinstance(resposta, str)
    assert resposta.strip() != ""
