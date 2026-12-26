"""Regras de domínio compartilhadas para colunas Jinja, casamento de trechos e caminhos."""

from collections.abc import Iterable, Mapping
import keyword
from pathlib import Path
import re
import unicodedata

from gerador_templates.nucleo.erros import DocumentoError

_PALAVRAS_RESERVADAS_JINJA = frozenset({"true", "false", "none", "self"})
_REGEX_CARACTERE_PALAVRA = re.compile(r"\w")
# Em textos Unicode NFD, acentos vêm como marcas combinantes (ex.: \u0300-\u036f)
# logo após a letra base; incluí-las na fronteira negativa evita casar "a" antes de "´".
_SUFIXO_FRONTEIRA_PALAVRA = r"(?![\w\u0300-\u036f])"


def validar_nome_coluna(valor: object) -> str:
    """Valida e normaliza um nome de coluna para uso como variável Jinja em `{{ Coluna }}`.

    Remove espaços nas extremidades e verifica sequencialmente: tipo textual,
    não vazio, ausência de espaços internos, restrição ASCII, identificador
    Python válido e ausência de conflito com palavras reservadas do Python/Jinja.
    """
    if not isinstance(valor, str):
        raise DocumentoError("Nome de coluna deve ser um texto válido.")
    nome = valor.strip()
    if not nome:
        raise DocumentoError("Nome de coluna não pode ser vazio.")
    if any(caractere.isspace() for caractere in nome):
        raise DocumentoError(f"Nome de coluna inválido (contém espaços): '{nome}'.")
    if not nome.isascii():
        raise DocumentoError(
            f"Nome de coluna inválido (use apenas caracteres ASCII sem acentos): '{nome}'."
        )
    if not nome.isidentifier() or keyword.iskeyword(nome) or nome in _PALAVRAS_RESERVADAS_JINJA:
        raise DocumentoError(f"Nome de coluna inválido para template Jinja: '{nome}'.")
    return nome


def validar_colunas(colunas_brutas: Iterable[object]) -> tuple[str, ...]:
    """Valida e normaliza os nomes das colunas do cabeçalho da planilha."""
    colunas: list[str] = []
    vistas: set[str] = set()
    for bruto in colunas_brutas:
        nome = validar_nome_coluna(bruto)
        if nome in vistas:
            raise DocumentoError(f"Coluna duplicada na planilha: '{nome}'.")
        vistas.add(nome)
        colunas.append(nome)

    if not colunas:
        raise DocumentoError("A planilha não possui colunas no cabeçalho.")
    return tuple(colunas)


def formatar_placeholder(
    coluna: str,
    *,
    prefixo_chave: bool = False,
    sufixo_chave: bool = False,
) -> str:
    """Formata o nome validado da coluna na sintaxe de expressão Jinja (`{{ Coluna }}`).

    Quando há `{` imediatamente antes ou `}` imediatamente depois no texto, insere
    delimitadores com remoção de espaço (` {{- ` / ` -}} `) para evitar `{{{` ou `}}}`
    sem alterar os caracteres literais ao redor após a renderização.
    """
    abertura = " {{-" if prefixo_chave else "{{"
    fechamento = "-}} " if sufixo_chave else "}}"
    return f"{abertura} {coluna} {fechamento}"


def _eh_caractere_palavra_ou_marca(caractere: str) -> bool:
    """Retorna True para caractere de palavra (`\\w`) ou marca diacrítica Unicode (`M*`)."""
    return bool(_REGEX_CARACTERE_PALAVRA.fullmatch(caractere)) or unicodedata.category(
        caractere
    ).startswith("M")


def montar_padrao_trecho(trecho: str) -> str:
    """Constrói a subexpressão regex literal para `trecho` com fronteiras de palavra.

    Pré-condição: `trecho` deve ser não vazio (indexa `trecho[0]` e `trecho[-1]`).
    """
    prefixo = r"(?<!\w)" if _eh_caractere_palavra_ou_marca(trecho[0]) else ""
    sufixo = _SUFIXO_FRONTEIRA_PALAVRA if _eh_caractere_palavra_ou_marca(trecho[-1]) else ""
    return f"{prefixo}{re.escape(trecho)}{sufixo}"


def trecho_existe_no_texto(texto_base: str, trecho: str) -> bool:
    """Verifica se `trecho` ocorre em `texto_base` respeitando fronteiras de palavra."""
    if not trecho:
        return False
    padrao = re.compile(montar_padrao_trecho(trecho))
    return padrao.search(texto_base) is not None


def compilar_padrao_mapeamento(trechos: Iterable[str]) -> re.Pattern[str]:
    """Compila uma regex única ordenada por comprimento decrescente para os trechos."""
    partes = [
        montar_padrao_trecho(trecho)
        for trecho in sorted(trechos, key=len, reverse=True)
    ]
    return re.compile("|".join(partes))


def formatar_placeholder_match(
    texto: str,
    match: re.Match[str],
    mapeamento: Mapping[str, str],
) -> str:
    """Formata o placeholder do `match` tratando chaves `{`/`}` adjacentes em `texto`."""
    return formatar_placeholder(
        mapeamento[match.group(0)],
        prefixo_chave=match.start() > 0 and texto[match.start() - 1] == "{",
        sufixo_chave=match.end() < len(texto) and texto[match.end()] == "}",
    )


def preparar_mapeamento_substituicao(
    mapeamento: Mapping[str, str],
) -> tuple[re.Pattern[str], dict[str, str]]:
    """Valida/normaliza colunas do mapeamento e compila a regex única de substituição."""
    if not mapeamento:
        raise DocumentoError("O mapeamento de substituição não pode ser vazio.")

    mapeamento_normalizado: dict[str, str] = {}
    for trecho, coluna_bruta in mapeamento.items():
        if not isinstance(trecho, str) or not trecho.strip():
            raise DocumentoError("O mapeamento não pode conter trechos vazios ou não textuais.")
        mapeamento_normalizado[trecho] = validar_nome_coluna(coluna_bruta)

    return compilar_padrao_mapeamento(mapeamento_normalizado.keys()), mapeamento_normalizado


def substituir_trechos_texto(texto: str, mapeamento: Mapping[str, str]) -> str:
    """Substitui trechos exatos no texto por placeholders `{{ Coluna }}` em passagem única."""
    padrao, mapeamento_normalizado = preparar_mapeamento_substituicao(mapeamento)
    return padrao.sub(
        lambda match: formatar_placeholder_match(texto, match, mapeamento_normalizado),
        texto,
    )


def validar_caminho_saida(caminho_entrada: Path, caminho_saida: Path) -> None:
    """Valida que `caminho_saida` não é diretório nem coincide com `caminho_entrada`.

    Consulta metadados do sistema de arquivos (`is_dir()` e `resolve()`) para
    falhar rápido antes da leitura dos documentos e da chamada à LLM.
    """
    if caminho_saida.is_dir():
        raise DocumentoError(
            f"O caminho de saída aponta para um diretório: {caminho_saida}"
        )
    if caminho_entrada.resolve() == caminho_saida.resolve():
        raise DocumentoError(
            f"O caminho de saída não pode ser o mesmo que o documento de entrada: {caminho_saida}"
        )
