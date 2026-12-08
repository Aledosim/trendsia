"""Adaptador de infraestrutura para leitura de .docx/.xlsx e gravação de templates Jinja."""

from pathlib import Path

from gerador_templates.nucleo.contratos import DadosPlanilha


class RepositorioDocumentosLocal:
    """Lê arquivos .docx e .xlsx do disco e grava o template .docx com placeholders Jinja."""

    def ler_docx(self, caminho: Path) -> str:
        return None  # type: ignore[return-value]

    def ler_planilha(self, caminho: Path) -> DadosPlanilha:
        return None  # type: ignore[return-value]

    def salvar_template(
        self,
        caminho_entrada: Path,
        mapeamento: dict[str, str],
        caminho_saida: Path,
    ) -> None:
        pass
