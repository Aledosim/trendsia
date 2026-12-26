"""Carregamento e validação das configurações de acesso à LLM via .env e ambiente."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values
from dotenv.variables import parse_variables

from gerador_templates.nucleo.erros import ConfiguracaoError

_HOST_PROXY_INSTITUCIONAL = "http://devel-llm.eastus.cloudapp.azure.com"
_MODELO_PADRAO = "qwen3.5:9b-q4_K_M"
_TIMEOUT_PADRAO = 300.0
_VERIFY_SSL_PADRAO = True
_VALORES_VERDADEIROS = frozenset({"true", "1", "yes", "sim", "s", "y"})
_VALORES_FALSOS = frozenset({"false", "0", "no", "nao", "não", "n"})


@dataclass(frozen=True)
class ConfiguracaoLLM:
    """Configuração imutável validada para instanciação do cliente de LLM."""

    base_url: str
    api_key: str = field(repr=False)
    model: str = _MODELO_PADRAO
    timeout: float = _TIMEOUT_PADRAO
    verify_ssl: bool = _VERIFY_SSL_PADRAO
    reasoning_effort: str | None = None


def _interpolar_valor_dotenv(
    valor_bruto: str,
    valores_anteriores: Mapping[str, str],
    ambiente: Mapping[str, str],
) -> str:
    """Resolve referências `${VAR}` apenas contra chaves anteriores do `.env` e `ambiente`.

    Não usamos `dotenv_values(..., interpolate=True)` porque o `python-dotenv`
    lê diretamente `os.environ`, vazando variáveis reais do host mesmo quando um
    `environ` isolado é injetado.
    """
    env_interpolacao: dict[str, str | None] = {}
    env_interpolacao.update(valores_anteriores)
    env_interpolacao.update(ambiente)
    return "".join(atom.resolve(env_interpolacao) for atom in parse_variables(valor_bruto))


def _carregar_dotenv(
    caminho_env: Path | None,
    ambiente: Mapping[str, str],
) -> dict[str, str]:
    if caminho_env is not None:
        if caminho_env.is_dir():
            raise ConfiguracaoError(f"O caminho .env aponta para um diretório: {caminho_env}")
        if not caminho_env.is_file():
            raise ConfiguracaoError(f"Arquivo .env não encontrado: {caminho_env}")
        alvo = caminho_env
    else:
        alvo = Path(".env")
        if not alvo.is_file():
            return {}

    try:
        # `interpolate=False` evita que o python-dotenv consulte `os.environ` do processo.
        bruto = dotenv_values(alvo, encoding="utf-8", interpolate=False)
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfiguracaoError(f"Não foi possível ler o arquivo .env '{alvo}': {exc}") from exc

    valores: dict[str, str] = {}
    for chave, valor in bruto.items():
        if valor is None:
            valores[chave] = ""
        else:
            valores[chave] = _interpolar_valor_dotenv(valor, valores, ambiente)
    return valores


def _obter_valor(
    chave: str,
    ambiente: Mapping[str, str],
    valores_env: Mapping[str, str],
) -> str | None:
    if chave in ambiente:
        return ambiente[chave].strip()
    if chave in valores_env:
        return valores_env[chave].strip()
    return None


def _validar_base_url(url: str) -> str:
    if not url:
        raise ConfiguracaoError("LLM_BASE_URL não pode ser vazia.")
    try:
        partes_url = urlparse(url)
        porta = partes_url.port
    except ValueError as exc:
        raise ConfiguracaoError(f"LLM_BASE_URL inválida ({url}): {exc}") from exc

    if (
        partes_url.scheme not in {"http", "https"}
        or not partes_url.hostname
        or partes_url.query
        or partes_url.fragment
        or "?" in url
        or "#" in url
        or any(caractere.isspace() or ord(caractere) < 32 or ord(caractere) == 127 for caractere in url)
        or (porta is not None and not (1 <= porta <= 65535))
    ):
        raise ConfiguracaoError(f"LLM_BASE_URL inválida: {url}")
    return url


def _compor_url_proxy(porta_bruta: str) -> str:
    if not (porta_bruta.isascii() and porta_bruta.isdigit()):
        raise ConfiguracaoError(f"LLM_PROXY_PORT inválida: '{porta_bruta}'")
    porta = int(porta_bruta)
    if not (1 <= porta <= 65535):
        raise ConfiguracaoError(f"LLM_PROXY_PORT deve estar entre 1 e 65535: {porta}")
    return f"{_HOST_PROXY_INSTITUCIONAL}:{porta}/v1"


def _resolver_base_url(
    ambiente: Mapping[str, str],
    valores_env: Mapping[str, str],
) -> str:
    for fonte in (ambiente, valores_env):
        if "LLM_BASE_URL" in fonte:
            return _validar_base_url(fonte["LLM_BASE_URL"].strip())
        if "LLM_PROXY_PORT" in fonte:
            return _compor_url_proxy(fonte["LLM_PROXY_PORT"].strip())
    raise ConfiguracaoError("Defina LLM_BASE_URL ou LLM_PROXY_PORT.")


def _resolver_timeout(valor: str | None) -> float:
    if not valor:
        return _TIMEOUT_PADRAO
    try:
        timeout = float(valor)
    except ValueError as exc:
        raise ConfiguracaoError(f"LLM_TIMEOUT inválido: '{valor}'") from exc
    if not math.isfinite(timeout) or timeout <= 0:
        raise ConfiguracaoError(f"LLM_TIMEOUT deve ser um número positivo: '{valor}'")
    return timeout


def _resolver_verify_ssl(valor: str | None) -> bool:
    if not valor:
        return _VERIFY_SSL_PADRAO
    normalizado = valor.lower()
    if normalizado in _VALORES_VERDADEIROS:
        return True
    if normalizado in _VALORES_FALSOS:
        return False
    raise ConfiguracaoError(f"LLM_VERIFY_SSL inválido: '{valor}'")


def _resolver_reasoning_effort(valor: str | None) -> str | None:
    if not valor:
        return None
    if not valor.isascii() or any(
        caractere.isspace() or ord(caractere) < 32 or ord(caractere) == 127
        for caractere in valor
    ):
        raise ConfiguracaoError(f"LLM_REASONING_EFFORT inválido: '{valor}'")
    return valor.lower()


def carregar_configuracao_llm(
    *,
    caminho_env: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> ConfiguracaoLLM:
    """Lê variáveis de ambiente e `.env` e retorna uma `ConfiguracaoLLM` validada.

    Quando `caminho_env` é `None`, procura `.env` no diretório de trabalho atual
    e segue normalmente se não existir; quando informado explicitamente, exige
    que seja um arquivo legível. Variáveis em `environ` têm precedência sobre o
    `.env`, e `LLM_BASE_URL` tem precedência sobre `LLM_PROXY_PORT` na mesma fonte.
    """
    ambiente = os.environ if environ is None else environ
    valores_env = _carregar_dotenv(caminho_env, ambiente)

    erros: list[str] = []
    base_url = ""
    try:
        base_url = _resolver_base_url(ambiente, valores_env)
    except ConfiguracaoError as exc:
        erros.append(str(exc))

    api_key = _obter_valor("LLM_API_KEY", ambiente, valores_env) or ""
    if not api_key:
        erros.append("LLM_API_KEY é obrigatória e não pode ser vazia.")
    elif not api_key.isascii() or "\n" in api_key or "\r" in api_key:
        erros.append("LLM_API_KEY deve conter apenas caracteres ASCII sem quebras de linha.")

    if erros:
        raise ConfiguracaoError(" ".join(erros))

    model = _obter_valor("LLM_MODEL", ambiente, valores_env) or _MODELO_PADRAO
    timeout = _resolver_timeout(_obter_valor("LLM_TIMEOUT", ambiente, valores_env))
    verify_ssl = _resolver_verify_ssl(_obter_valor("LLM_VERIFY_SSL", ambiente, valores_env))
    reasoning_effort = _resolver_reasoning_effort(
        _obter_valor("LLM_REASONING_EFFORT", ambiente, valores_env)
    )

    return ConfiguracaoLLM(
        base_url=base_url,
        api_key=api_key,
        model=model,
        timeout=timeout,
        verify_ssl=verify_ssl,
        reasoning_effort=reasoning_effort,
    )
