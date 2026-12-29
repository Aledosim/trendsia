"""Fixtures compartilhadas entre os testes unitários de configuração."""

from pathlib import Path
from typing import Protocol

import pytest

_VARIAVEIS_LLM = (
    "LLM_BASE_URL",
    "LLM_PROXY_PORT",
    "LLM_API_KEY",
    "LLM_MODEL",
    "LLM_TIMEOUT",
    "LLM_VERIFY_SSL",
    "LLM_REASONING_EFFORT",
)


@pytest.fixture(autouse=True)
def ambiente_limpo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Isola os.environ e cwd em tmp_path para impedir vazamento de .env real da máquina."""
    for variavel in _VARIAVEIS_LLM:
        monkeypatch.delenv(variavel, raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


class _EscreverEnv(Protocol):
    def __call__(self, conteudo: str, nome: str = ".env") -> Path: ...


@pytest.fixture
def escrever_env(ambiente_limpo: Path) -> _EscreverEnv:
    """Cria um arquivo .env dentro do diretório atual isolado (ambiente_limpo)."""

    def _escrever(conteudo: str, nome: str = ".env") -> Path:
        caminho = ambiente_limpo / nome
        caminho.write_text(conteudo, encoding="utf-8")
        return caminho

    return _escrever
