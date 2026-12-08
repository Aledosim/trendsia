"""Orquestrador de domínio para geração de templates Jinja a partir de documentos e planilhas."""

from pathlib import Path

from gerador_templates.nucleo.contratos import (
    CallbackProgresso,
    ExtratorMapeamento,
    RepositorioDocumentos,
    ResultadoGeracao,
    ValidadorMapeamento,
)


class GeradorTemplates:
    """Coordena leitura, extração, validação com retentativas e gravação do template."""

    def __init__(
        self,
        documentos: RepositorioDocumentos,
        extrator: ExtratorMapeamento,
        validador: ValidadorMapeamento,
        *,
        max_tentativas: int = 3,
        on_progresso: CallbackProgresso | None = None,
    ) -> None:
        pass

    def gerar(
        self,
        docx_entrada: Path,
        xlsx_entrada: Path,
        docx_saida: Path,
    ) -> ResultadoGeracao:
        return None  # type: ignore[return-value]
