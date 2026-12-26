"""Adaptador de infraestrutura para provedores de LLM compatíveis com a API OpenAI."""

import json
import math
import ssl
import time
from collections.abc import Callable
from types import TracebackType
from typing import Self
from urllib.parse import urlparse

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    DefaultHttpxClient,
    OpenAI,
)

from gerador_templates.nucleo.erros import LLMError

CallbackRetentativa = Callable[[int, int, str], None]


class _ErroTransitorioLLM(Exception):
    """Sinaliza falha temporária elegível para retentativa explícita."""


def _contem_erro_ssl(exc: BaseException) -> bool:
    """Verifica na cadeia de exceções se a causa raiz foi falha de certificado/TLS."""
    atual: BaseException | None = exc
    visitados: set[int] = set()
    while atual is not None and id(atual) not in visitados:
        if isinstance(atual, ssl.SSLError):
            return True
        visitados.add(id(atual))
        atual = atual.__cause__ or atual.__context__
    return False


def _validar_numero(
    valor: object,
    nome: str,
    *,
    apenas_int: bool = False,
    minimo_exclusivo: float | None = None,
    minimo_inclusivo: float | None = None,
    maximo_inclusivo: float | None = None,
) -> int | float:
    # Em Python, bool é subclasse de int (isinstance(True, int) == True),
    # por isso precisamos rejeitar bool explicitamente.
    if apenas_int:
        if isinstance(valor, bool) or not isinstance(valor, int):
            raise TypeError(f"{nome} deve ser um número inteiro.")
        numero: int | float = valor
    else:
        if isinstance(valor, bool) or not isinstance(valor, int | float):
            raise TypeError(f"{nome} deve ser um número (int ou float).")
        numero = float(valor)
        if not math.isfinite(numero):
            raise ValueError(f"{nome} deve ser um número finito.")

    if minimo_exclusivo is not None and numero <= minimo_exclusivo:
        raise ValueError(f"{nome} deve ser maior que {minimo_exclusivo}.")
    if minimo_inclusivo is not None and numero < minimo_inclusivo:
        raise ValueError(f"{nome} deve ser maior ou igual a {minimo_inclusivo}.")
    if maximo_inclusivo is not None and numero > maximo_inclusivo:
        raise ValueError(f"{nome} deve ser menor ou igual a {maximo_inclusivo}.")
    return numero


def _validar_base_url(valor: object) -> str:
    if not isinstance(valor, str):
        raise TypeError("base_url deve ser uma string.")
    url = valor.strip()
    if not url:
        raise ValueError("base_url não pode ser vazia.")
    try:
        partes_url = urlparse(url)
        porta = partes_url.port
    except ValueError as exc:
        raise ValueError(f"base_url inválida ({url}): {exc}") from exc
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
        raise ValueError(f"base_url inválida: {url}")
    return url


def _validar_api_key(valor: object) -> str:
    if not isinstance(valor, str):
        raise TypeError("api_key deve ser uma string.")
    chave = valor.strip()
    if not chave:
        raise ValueError("api_key não pode ser vazia.")
    if not chave.isascii() or "\n" in chave or "\r" in chave:
        raise ValueError("api_key deve conter apenas caracteres ASCII sem quebras de linha.")
    return chave


def _validar_model(valor: object) -> str:
    if not isinstance(valor, str):
        raise TypeError("model deve ser uma string.")
    modelo = valor.strip()
    if not modelo:
        raise ValueError("model não pode ser vazio.")
    return modelo


def _validar_reasoning_effort(valor: object) -> str | None:
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise TypeError("reasoning_effort deve ser uma string ou None.")
    esforco = valor.strip()
    if not esforco:
        raise ValueError("reasoning_effort não pode ser vazio.")
    if not esforco.isascii() or any(
        caractere.isspace() or ord(caractere) < 32 or ord(caractere) == 127
        for caractere in esforco
    ):
        raise ValueError(f"reasoning_effort inválido: '{valor}'.")
    return esforco.lower()


class OpenAILLMClient:
    """Cliente OpenAI-compatível com retentativas explícitas e tradução de erros.

    Gerencia um pool HTTP subjacente (`httpx`); recomenda-se usar como *context
    manager* (`with OpenAILLMClient(...) as client:`) ou chamar `close()` ao final.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 300.0,
        verify_ssl: bool = True,
        temperature: float = 0.0,
        reasoning_effort: str | None = None,
        max_tentativas: int = 3,
        espera_entre_tentativas: float = 1.0,
        on_retentativa: CallbackRetentativa | None = None,
    ) -> None:
        """Valida parâmetros de conexão/retentativa e inicializa o cliente `OpenAI`."""
        base_url_validada = _validar_base_url(base_url)
        api_key_validada = _validar_api_key(api_key)
        self.model = _validar_model(model)
        self.timeout = float(_validar_numero(timeout, "timeout", minimo_exclusivo=0.0))
        self.temperature = float(
            _validar_numero(
                temperature,
                "temperature",
                minimo_inclusivo=0.0,
                maximo_inclusivo=2.0,
            )
        )
        self.reasoning_effort = _validar_reasoning_effort(reasoning_effort)
        self.max_tentativas = int(
            _validar_numero(
                max_tentativas,
                "max_tentativas",
                apenas_int=True,
                minimo_inclusivo=1,
            )
        )
        self.espera_entre_tentativas = float(
            _validar_numero(
                espera_entre_tentativas,
                "espera_entre_tentativas",
                minimo_inclusivo=0.0,
            )
        )
        if on_retentativa is not None and not callable(on_retentativa):
            raise TypeError("on_retentativa deve ser um chamável ou None.")
        if not isinstance(verify_ssl, bool):
            raise TypeError("verify_ssl deve ser um booleano.")
        self._on_retentativa = on_retentativa

        http_client = DefaultHttpxClient(verify=verify_ssl, timeout=self.timeout)
        self._sdk_client = OpenAI(
            base_url=base_url_validada,
            api_key=api_key_validada,
            timeout=self.timeout,
            max_retries=0,
            http_client=http_client,
        )

    def close(self) -> None:
        """Fecha o cliente SDK e o pool de conexões HTTP subjacente."""
        self._sdk_client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def completar(self, system_prompt: str, user_prompt: str) -> str:
        """Envia prompts à LLM e retorna o texto bruto da resposta.

        Retenta automaticamente apenas falhas transitórias (HTTP 5xx, 408, 429,
        timeout e erro de conexão sem causa SSL), notificando `on_retentativa`.
        Erros definitivos (como HTTP 401, falha SSL ou truncamento por
        `finish_reason == "length"`) falham imediatamente com `LLMError`.
        """
        for tentativa in range(1, self.max_tentativas + 1):
            try:
                return self._executar_chamada(system_prompt, user_prompt)
            except _ErroTransitorioLLM as erro:
                if tentativa == self.max_tentativas:
                    raise LLMError(str(erro)) from erro.__cause__
                if self._on_retentativa is not None:
                    self._on_retentativa(tentativa, self.max_tentativas, str(erro))
                if self.espera_entre_tentativas > 0:
                    time.sleep(self.espera_entre_tentativas)

        # Garante ao verificador de tipos que o método nunca retorna None (max_tentativas >= 1).
        raise AssertionError("Fluxo inalcançável (max_tentativas >= 1)")

    def _executar_chamada(self, system_prompt: str, user_prompt: str) -> str:
        try:
            parametros: dict[str, object] = {
                "model": self.model,
                "temperature": self.temperature,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            if self.reasoning_effort is not None:
                parametros["reasoning_effort"] = self.reasoning_effort
            resposta = self._sdk_client.chat.completions.create(**parametros)  # type: ignore[call-overload]
        except AuthenticationError as exc:
            raise LLMError(
                "Falha de autenticação (HTTP 401): verifique a chave de API configurada."
            ) from exc
        except APITimeoutError as exc:
            raise _ErroTransitorioLLM(
                f"Tempo limite excedido ({self.timeout}s) ao aguardar resposta da LLM."
            ) from exc
        except APIConnectionError as exc:
            # O SDK `openai` encapsula falhas TLS/SSL dentro de `APIConnectionError`;
            # erros de certificado não são transitórios e devem falhar imediatamente.
            if _contem_erro_ssl(exc):
                raise LLMError(
                    "Falha de verificação do certificado SSL ao conectar ao serviço de LLM."
                ) from exc
            raise _ErroTransitorioLLM(
                "Não foi possível conectar ao serviço de LLM. Verifique o endereço configurado."
            ) from exc
        except APIStatusError as exc:
            if exc.status_code >= 500 or exc.status_code in {408, 429}:
                raise _ErroTransitorioLLM(
                    f"Erro temporário no servidor da LLM (HTTP {exc.status_code})."
                ) from exc
            raise LLMError(
                f"A requisição foi rejeitada pelo serviço de LLM (HTTP {exc.status_code}): {exc.message}"
            ) from exc
        except APIError as exc:
            raise LLMError(f"Erro na resposta do serviço de LLM: {exc.message}") from exc
        except json.JSONDecodeError as exc:
            raise LLMError(
                "A LLM retornou uma resposta inválida (JSON malformado)."
            ) from exc

        if not hasattr(resposta, "choices"):
            raise LLMError("A LLM retornou uma resposta em formato inesperado.")

        choices = resposta.choices
        if not isinstance(choices, list):
            raise LLMError("A LLM retornou uma resposta em formato inesperado (choices inválido).")
        if not choices:
            raise LLMError("A LLM retornou uma resposta vazia (sem opções geradas).")

        if getattr(choices[0], "finish_reason", None) == "length":
            raise LLMError(
                "A resposta da LLM foi truncada por atingir o limite de tokens."
            )

        mensagem = getattr(choices[0], "message", None)
        if mensagem is None or not hasattr(mensagem, "content"):
            raise LLMError("A LLM retornou uma resposta em formato inesperado (mensagem ausente).")

        conteudo = mensagem.content
        if conteudo is None:
            raise LLMError("A LLM retornou uma resposta vazia.")
        if not isinstance(conteudo, str):
            raise LLMError("A LLM retornou uma resposta em formato inesperado (conteúdo inválido).")
        if conteudo.strip() == "":
            raise LLMError("A LLM retornou uma resposta vazia.")

        return conteudo
