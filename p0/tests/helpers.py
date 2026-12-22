"""Utilitários compartilhados entre testes unitários, de integração e E2E."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import inspect
from pathlib import Path
from typing import Any, get_protocol_members

from docx import Document
from docx.document import Document as DocxDocument
from docxtpl import DocxTemplate
import openpyxl


@dataclass(frozen=True)
class CenarioFixture:
    """Conjunto de arquivos de fixture e mapeamento esperado."""

    docx_entrada: Path
    xlsx_entrada: Path
    docx_esperado: Path
    mapeamento: dict[str, str]


def extrair_assinatura(
    funcao: Any,
    *,
    ignorar_self: bool = False,
) -> list[tuple[str, inspect._ParameterKind, object]]:
    """Extrai (nome, tipo_passagem, valor_padrao) dos parâmetros de um método ou função."""
    parametros = list(inspect.signature(funcao).parameters.values())
    if ignorar_self:
        parametros = parametros[1:]
    return [(param.name, param.kind, param.default) for param in parametros]


def assert_satisfaz_protocolo(implementacao: object, protocolo: type) -> None:
    """Valida que a implementação satisfaz o Protocol e preserva suas assinaturas."""
    assert isinstance(implementacao, protocolo)
    for nome_metodo in sorted(get_protocol_members(protocolo)):
        membro_protocolo = getattr(protocolo, nome_metodo)
        if not callable(membro_protocolo):
            continue
        params_protocolo = extrair_assinatura(membro_protocolo, ignorar_self=True)
        params_impl = extrair_assinatura(getattr(implementacao, nome_metodo))
        assert params_impl == params_protocolo, (
            f"Assinatura incompatível em {type(implementacao).__name__}.{nome_metodo}: "
            f"esperado {params_protocolo}, obtido {params_impl}"
        )


def criar_docx(caminho: Path, paragrafos: Sequence[str]) -> Path:
    """Cria e salva um documento .docx com os parágrafos informados."""
    doc = Document()
    for texto in paragrafos:
        doc.add_paragraph(texto)
    doc.save(str(caminho))
    return caminho


def criar_xlsx(
    caminho: Path,
    linhas: Sequence[Sequence[object]],
    *,
    nome_aba: str = "Dados",
) -> Path:
    """Cria e salva uma planilha .xlsx garantindo o fechamento do workbook."""
    workbook = openpyxl.Workbook()
    try:
        planilha = workbook.active
        assert planilha is not None
        planilha.title = nome_aba
        for linha in linhas:
            planilha.append(list(linha))
        workbook.save(str(caminho))
    finally:
        workbook.close()
    return caminho


def ler_paragrafos_docx(caminho: Path) -> list[str]:
    """Retorna a lista de textos dos parágrafos do corpo de um arquivo .docx."""
    doc = Document(str(caminho))
    return [p.text for p in doc.paragraphs]


def renderizar_docxtpl(
    caminho_template: Path,
    contexto: Mapping[str, object],
    caminho_destino: Path,
) -> DocxDocument:
    """Renderiza um template Jinja .docx com docxtpl, salva no destino e reabre o documento."""
    template = DocxTemplate(str(caminho_template))
    template.render(dict(contexto))
    template.save(str(caminho_destino))
    return Document(str(caminho_destino))
