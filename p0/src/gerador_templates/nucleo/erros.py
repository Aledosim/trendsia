"""Exceções de domínio do gerador de templates."""


class GeradorTemplatesError(Exception):
    """Exceção base para todos os erros de domínio da aplicação."""


class ConfiguracaoError(GeradorTemplatesError):
    """Erro na leitura ou validação das configurações da aplicação."""


class LLMError(GeradorTemplatesError):
    """Erro na comunicação ou resposta do serviço de LLM."""


class DocumentoError(GeradorTemplatesError):
    """Erro na leitura, validação ou gravação de arquivos .docx e .xlsx."""


class ValidacaoMapeamentoError(GeradorTemplatesError):
    """Erro estrutural ou semântico no mapeamento retornado pela LLM."""
