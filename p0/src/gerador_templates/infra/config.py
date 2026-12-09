"""Carregamento e validação das configurações de acesso à LLM via .env e ambiente."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

_HOST_PROXY_INSTITUCIONAL = "http://devel-llm.eastus.cloudapp.azure.com"
_MODELO_PADRAO = "qwen3.5:9b-q4_K_M"
_TIMEOUT_PADRAO = 300.0
_VERIFY_SSL_PADRAO = True


@dataclass(frozen=True)
class ConfiguracaoLLM:
    """Configuração imutável validada para instanciação do cliente de LLM."""

    base_url: str
    api_key: str = field(repr=False)
    model: str = _MODELO_PADRAO
    timeout: float = _TIMEOUT_PADRAO
    verify_ssl: bool = _VERIFY_SSL_PADRAO


def carregar_configuracao_llm(
    *,
    caminho_env: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> ConfiguracaoLLM:
    """Lê variáveis de ambiente e arquivo .env e retorna uma ConfiguracaoLLM válida."""
    return None  # type: ignore[return-value]
