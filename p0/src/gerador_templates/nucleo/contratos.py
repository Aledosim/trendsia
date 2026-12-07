"""Contratos do núcleo de domínio."""

from typing import Protocol, runtime_checkable


@runtime_checkable
class LLMClient(Protocol):
    """Contrato mínimo para comunicação com um provedor de LLM."""

    def completar(self, system_prompt: str, user_prompt: str) -> str: ...
