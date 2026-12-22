"""Regras de domínio compartilhadas para colunas Jinja, casamento de trechos e caminhos."""

from collections.abc import Iterable, Mapping
from pathlib import Path
import re


def validar_nome_coluna(valor: object) -> str:
    """Valida e normaliza um nome de coluna para uso como variável Jinja em `{{ Coluna }}`."""
    raise NotImplementedError


def validar_colunas(colunas_brutas: Iterable[object]) -> tuple[str, ...]:
    """Valida e normaliza os nomes das colunas do cabeçalho da planilha."""
    raise NotImplementedError


def formatar_placeholder(
    coluna: str,
    *,
    prefixo_chave: bool = False,
    sufixo_chave: bool = False,
) -> str:
    """Formata o nome validado da coluna na sintaxe de expressão Jinja (`{{ Coluna }}`)."""
    raise NotImplementedError


def montar_padrao_trecho(trecho: str) -> str:
    """Constrói a subexpressão regex literal para `trecho` com fronteiras de palavra."""
    raise NotImplementedError


def trecho_existe_no_texto(texto_base: str, trecho: str) -> bool:
    """Verifica se `trecho` ocorre em `texto_base` respeitando fronteiras de palavra."""
    raise NotImplementedError


def compilar_padrao_mapeamento(trechos: Iterable[str]) -> re.Pattern[str]:
    """Compila uma regex única ordenada por comprimento decrescente para os trechos."""
    raise NotImplementedError


def substituir_trechos_texto(texto: str, mapeamento: Mapping[str, str]) -> str:
    """Substitui trechos exatos no texto por placeholders `{{ Coluna }}` em passagem única."""
    raise NotImplementedError


def validar_caminho_saida(caminho_entrada: Path, caminho_saida: Path) -> None:
    """Valida que `caminho_saida` não é diretório nem coincide com `caminho_entrada`."""
    raise NotImplementedError
