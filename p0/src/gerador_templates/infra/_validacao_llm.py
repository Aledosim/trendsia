"""Regras de validação compartilhadas entre `infra/config.py` e `infra/openai_client.py`."""

from urllib.parse import urlparse


def validar_base_url(url: str, *, campo: str = "base_url") -> str:
    """Valida URL HTTP/HTTPS sem query string, fragmento, espaços ou caracteres de controle."""
    if not url:
        raise ValueError(f"{campo} não pode ser vazia.")
    try:
        partes_url = urlparse(url)
        porta = partes_url.port
    except ValueError as exc:
        raise ValueError(f"{campo} inválida ({url}): {exc}") from exc

    if (
        partes_url.scheme not in {"http", "https"}
        or not partes_url.hostname
        or partes_url.query
        or partes_url.fragment
        or "?" in url
        or "#" in url
        or any(
            caractere.isspace() or ord(caractere) < 32 or ord(caractere) == 127
            for caractere in url
        )
        or (porta is not None and not (1 <= porta <= 65535))
    ):
        raise ValueError(f"{campo} inválida: {url}")
    return url


def validar_api_key(chave: str, *, campo: str = "api_key") -> str:
    """Valida que a chave de API é não vazia e contém apenas ASCII sem quebras de linha."""
    if not chave:
        raise ValueError(f"{campo} não pode ser vazia.")
    if not chave.isascii() or "\n" in chave or "\r" in chave:
        raise ValueError(f"{campo} deve conter apenas caracteres ASCII sem quebras de linha.")
    return chave


def validar_reasoning_effort(esforco: str, *, campo: str = "reasoning_effort") -> str:
    """Valida e normaliza (`lower`) o nível de raciocínio em ASCII sem espaços/controles."""
    if not esforco:
        raise ValueError(f"{campo} não pode ser vazio.")
    if not esforco.isascii() or any(
        caractere.isspace() or ord(caractere) < 32 or ord(caractere) == 127
        for caractere in esforco
    ):
        raise ValueError(f"{campo} inválido: '{esforco}'.")
    return esforco.lower()
