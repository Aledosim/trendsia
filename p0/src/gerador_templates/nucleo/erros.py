"""Exceções de domínio do gerador de templates."""


class GeradorTemplatesError(Exception):
    """Exceção base para todos os erros de domínio da aplicação."""


class LLMError(GeradorTemplatesError):
    """Erro na comunicação ou resposta do serviço de LLM."""
