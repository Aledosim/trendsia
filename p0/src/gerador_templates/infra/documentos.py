"""Adaptador de infraestrutura para leitura de .docx/.xlsx e gravação de templates Jinja."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import keyword
from pathlib import Path
import re
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from docx import Document
from docx.document import Document as DocxDocument
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.hyperlink import Hyperlink
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from lxml.etree import XMLSyntaxError
import openpyxl
from openpyxl.utils.exceptions import InvalidFileException

from gerador_templates.nucleo.contratos import DadosPlanilha
from gerador_templates.nucleo.erros import DocumentoError

_PALAVRAS_RESERVADAS_JINJA = frozenset({"true", "false", "none", "self"})
_REGEX_CARACTERE_PALAVRA = re.compile(r"\w")
_TAG_W_T = qn("w:t")
_ATTR_XML_SPACE = qn("xml:space")
_XPATH_CONTEUDO_TEXTUAL_RUN = "w:br | w:cr | w:noBreakHyphen | w:ptab | w:t | w:tab"
_ERROS_LEITURA_DOCX = (
    PackageNotFoundError,
    BadZipFile,
    KeyError,
    OSError,
    ValueError,
    XMLSyntaxError,
    ParseError,
)
_ERROS_LEITURA_XLSX = (
    InvalidFileException,
    BadZipFile,
    KeyError,
    OSError,
    ValueError,
    XMLSyntaxError,
    ParseError,
)


@dataclass(frozen=True)
class _SegmentoTextoRun:
    """Intervalo de índices [inicio, fim) que um nó textual ocupa no texto do parágrafo."""

    indice: int
    inicio: int
    fim: int
    elemento: object
    eh_texto_w_t: bool


def _validar_max_amostras(valor: object) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise TypeError("max_amostras deve ser um número inteiro.")
    if valor <= 0:
        raise ValueError("max_amostras deve ser maior que zero.")
    return valor


def _validar_nome_coluna(valor: object) -> str:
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
        nome = _validar_nome_coluna(bruto)
        if nome in vistas:
            raise DocumentoError(f"Coluna duplicada na planilha: '{nome}'.")
        vistas.add(nome)
        colunas.append(nome)

    if not colunas:
        raise DocumentoError("A planilha não possui colunas no cabeçalho.")
    return tuple(colunas)


def _eh_caractere_palavra(caractere: str) -> bool:
    return bool(_REGEX_CARACTERE_PALAVRA.fullmatch(caractere))


def _formatar_placeholder(coluna: str) -> str:
    return "{{ " + coluna + " }}"


def _compilar_regex_e_normalizar_mapeamento(
    mapeamento: Mapping[str, str],
) -> tuple[re.Pattern[str], dict[str, str]]:
    """Valida/normaliza colunas do mapeamento e compila a regex única de substituição."""
    if not mapeamento:
        raise DocumentoError("O mapeamento de substituição não pode ser vazio.")

    mapeamento_normalizado: dict[str, str] = {}
    for trecho, coluna_bruta in mapeamento.items():
        if not isinstance(trecho, str) or not trecho.strip():
            raise DocumentoError("O mapeamento não pode conter trechos vazios ou não textuais.")
        mapeamento_normalizado[trecho] = _validar_nome_coluna(coluna_bruta)

    partes: list[str] = []
    for trecho in sorted(mapeamento_normalizado.keys(), key=len, reverse=True):
        # (?<!\w) (lookbehind negativo): exige que o caractere logo antes não seja
        # letra, número ou _ (evitando pegar o "5" de "15" ou "Ana" de "Banana").
        # (?!\w) (lookahead negativo): exige que o caractere logo depois também não
        # seja letra, número ou _ (evitando pegar o "Ana" de "Análise").
        # Aplicação condicional: só adiciona essas bordas quando a ponta do trecho
        # é um caractere de palavra; em símbolos como "5%" ou "[A+B]", elas não
        # são necessárias.
        prefixo = r"(?<!\w)" if _eh_caractere_palavra(trecho[0]) else ""
        sufixo = r"(?!\w)" if _eh_caractere_palavra(trecho[-1]) else ""
        partes.append(f"{prefixo}{re.escape(trecho)}{sufixo}")

    # Passagem única sem cascata: uma única expressão a|b|c avalia o texto da
    # esquerda para a direita e avança após cada match, sem reprocessar o texto
    # já substituído. Como `partes` é ordenada do maior comprimento para o menor,
    # evita substituições parciais em trechos sobrepostos (ex.: colocar
    # "Maria Silva" antes de "Silva" impede que "Silva" case primeiro e deixe
    # "Maria " sobrando).
    return re.compile("|".join(partes)), mapeamento_normalizado


def substituir_trechos_texto(texto: str, mapeamento: Mapping[str, str]) -> str:
    """Substitui trechos exatos no texto por placeholders {{ Coluna }} em passagem única."""
    padrao, mapeamento_normalizado = _compilar_regex_e_normalizar_mapeamento(mapeamento)
    return padrao.sub(
        lambda match: _formatar_placeholder(mapeamento_normalizado[match.group(0)]),
        texto,
    )


def _iterar_paragrafos_tabela(tabela: Table, celulas_vistas: set[object]) -> Iterable[Paragraph]:
    for linha in tabela.rows:
        for celula in linha.cells:
            # `_Cell._tc` (Table Cell) é o atributo interno do python-docx que aponta
            # para o elemento XML `<w:tc>` subjacente. Em células mescladas (horizontal
            # ou verticalmente), `row.cells` cria múltiplos wrappers `_Cell` apontando
            # para o mesmo `<w:tc>`; deduplicar por `celula._tc` evita ler ou alterar
            # o mesmo conteúdo mais de uma vez.
            tc = celula._tc
            if tc in celulas_vistas:
                continue
            celulas_vistas.add(tc)
            yield from celula.paragraphs
            for subtabela in celula.tables:
                yield from _iterar_paragrafos_tabela(subtabela, celulas_vistas)


def _iterar_todos_paragrafos(documento: DocxDocument) -> Iterable[Paragraph]:
    yield from documento.paragraphs
    celulas_vistas: set[object] = set()
    for tabela in documento.tables:
        yield from _iterar_paragrafos_tabela(tabela, celulas_vistas)


def _definir_texto_w_t(elemento: object, texto: str) -> None:
    elemento.text = texto  # type: ignore[attr-defined]
    if texto != texto.strip():
        elemento.set(_ATTR_XML_SPACE, "preserve")  # type: ignore[attr-defined]
    elif _ATTR_XML_SPACE in elemento.attrib:  # type: ignore[attr-defined]
        del elemento.attrib[_ATTR_XML_SPACE]  # type: ignore[attr-defined]


def _substituir_elemento_por_w_t(elemento: object, texto: str) -> None:
    pai = elemento.getparent()  # type: ignore[attr-defined]
    if pai is None:
        return
    if not texto:
        pai.remove(elemento)
        return
    novo_t = OxmlElement("w:t")
    _definir_texto_w_t(novo_t, texto)
    pai.replace(elemento, novo_t)


def _atualizar_segmento(segmento: _SegmentoTextoRun, texto: str) -> None:
    if segmento.eh_texto_w_t:
        _definir_texto_w_t(segmento.elemento, texto)
    else:
        _substituir_elemento_por_w_t(segmento.elemento, texto)


def _coletar_segmentos_paragrafo(runs: Sequence[Run]) -> tuple[str, list[_SegmentoTextoRun]]:
    segmentos: list[_SegmentoTextoRun] = []
    partes_texto: list[str] = []
    cursor = 0
    for run in runs:
        for elemento in run._r.xpath(_XPATH_CONTEUDO_TEXTUAL_RUN):
            eh_w_t = elemento.tag == _TAG_W_T
            texto_elem = (elemento.text or "") if eh_w_t else str(elemento)
            if not texto_elem:
                continue
            fim = cursor + len(texto_elem)
            segmentos.append(
                _SegmentoTextoRun(
                    indice=len(segmentos),
                    inicio=cursor,
                    fim=fim,
                    elemento=elemento,
                    eh_texto_w_t=eh_w_t,
                )
            )
            partes_texto.append(texto_elem)
            cursor = fim
    return "".join(partes_texto), segmentos


def _encontrar_segmento_do_caractere(
    segmentos: list[_SegmentoTextoRun],
    pos_caractere: int,
) -> _SegmentoTextoRun:
    for segmento in segmentos:
        if segmento.inicio <= pos_caractere < segmento.fim:
            return segmento
    raise AssertionError(f"Posição de caractere {pos_caractere} fora dos segmentos de texto.")


def _coletar_runs_incluindo_hyperlinks(paragrafo: Paragraph) -> list[Run]:
    """Coleta runs diretos do parágrafo e runs dentro de `<w:hyperlink>` na ordem do texto."""
    runs: list[Run] = []
    for item in paragrafo.iter_inner_content():
        if isinstance(item, Hyperlink):
            runs.extend(item.runs)
        else:
            runs.append(item)
    return runs


def _substituir_em_paragrafo(
    paragrafo: Paragraph,
    padrao: re.Pattern[str],
    mapeamento: Mapping[str, str],
) -> None:
    runs = _coletar_runs_incluindo_hyperlinks(paragrafo)
    if not runs:
        return

    texto_completo, segmentos = _coletar_segmentos_paragrafo(runs)
    matches = list(padrao.finditer(texto_completo))
    if not matches:
        return

    # Percorremos os matches de trás para frente (do fim do parágrafo para o início)
    # para que a alteração de comprimento em um match não desloque os índices dos
    # matches anteriores que ainda faltam substituir.
    for match in reversed(matches):
        placeholder = _formatar_placeholder(mapeamento[match.group(0)])

        # Encontra o segmento onde começa e onde termina o trecho encontrado pela regex
        # (`match.end() - 1` aponta para o último caractere incluído no match).
        seg_inicio = _encontrar_segmento_do_caractere(segmentos, match.start())
        seg_fim = _encontrar_segmento_do_caractere(segmentos, match.end() - 1)

        # Converte os índices globais do parágrafo para offsets relativos ao segmento correspondente.
        corte_inicio = match.start() - seg_inicio.inicio
        corte_fim = match.end() - seg_fim.inicio

        # Quando o match está em um único segmento, preserva todos os elementos irmãos no XML
        # (ex.: <w:drawing>, <w:br w:type="page"/>, <w:tab/>).
        if seg_inicio.indice == seg_fim.indice:
            texto_atual = (
                (seg_inicio.elemento.text or "")
                if seg_inicio.eh_texto_w_t
                else str(seg_inicio.elemento)
            )
            _atualizar_segmento(
                seg_inicio,
                texto_atual[:corte_inicio] + placeholder + texto_atual[corte_fim:],
            )
        else:
            # Para segmentos diferentes, mantém o trecho anterior ao match ([:corte_inicio])
            # colocando o placeholder no segmento inicial (herdando a formatação do run).
            # Esvazia os segmentos intermediários preservando nós não textuais dos runs e
            # mantém o trecho posterior ([corte_fim:]) no segmento final.
            texto_inicio = (
                (seg_inicio.elemento.text or "")
                if seg_inicio.eh_texto_w_t
                else str(seg_inicio.elemento)
            )
            _atualizar_segmento(seg_inicio, texto_inicio[:corte_inicio] + placeholder)

            for idx_meio in range(seg_inicio.indice + 1, seg_fim.indice):
                _atualizar_segmento(segmentos[idx_meio], "")

            texto_fim = (
                (seg_fim.elemento.text or "")
                if seg_fim.eh_texto_w_t
                else str(seg_fim.elemento)
            )
            _atualizar_segmento(seg_fim, texto_fim[corte_fim:])


def _validar_arquivo_legivel(caminho: Path, descricao: str) -> None:
    if caminho.is_dir():
        raise DocumentoError(f"O caminho informado para {descricao} é um diretório: {caminho}")
    if not caminho.is_file():
        raise DocumentoError(f"Arquivo {descricao} não encontrado: {caminho}")


def _abrir_docx(caminho: Path, descricao: str) -> DocxDocument:
    _validar_arquivo_legivel(caminho, descricao)
    try:
        return Document(str(caminho))
    except _ERROS_LEITURA_DOCX as exc:
        raise DocumentoError(f"Não foi possível ler o arquivo .docx '{caminho}': {exc}") from exc


class RepositorioDocumentosLocal:
    """Lê arquivos .docx e .xlsx do disco e grava o template .docx com placeholders Jinja."""

    def __init__(self, *, max_amostras: int = 5) -> None:
        self._max_amostras = _validar_max_amostras(max_amostras)

    @property
    def max_amostras(self) -> int:
        """Quantidade máxima de linhas de amostra lidas da planilha."""
        return self._max_amostras

    def ler_docx(self, caminho: Path) -> str:
        documento = _abrir_docx(caminho, "documento .docx")
        textos = [paragrafo.text for paragrafo in _iterar_todos_paragrafos(documento)]
        texto_completo = "\n".join(textos)
        if not texto_completo.strip():
            raise DocumentoError(f"O documento .docx está vazio: {caminho}")
        return texto_completo

    def ler_planilha(self, caminho: Path) -> DadosPlanilha:
        _validar_arquivo_legivel(caminho, "planilha .xlsx")
        workbook: openpyxl.Workbook | None = None
        try:
            workbook = openpyxl.load_workbook(caminho, data_only=True, read_only=True)
            planilha = workbook.active
            if planilha is None:
                raise DocumentoError(f"A planilha não possui aba ativa: {caminho}")

            # Por padrão, `iter_rows()` gera tuplas de objetos `Cell` (ou `ReadOnlyCell`
            # no modo `read_only=True`); com `values_only=True`, o iterador retorna
            # diretamente tuplas com os valores brutos das células.
            # Docs: https://openpyxl.readthedocs.io/en/stable/api/openpyxl.worksheet.worksheet.html#openpyxl.worksheet.worksheet.Worksheet.iter_rows
            iterador = planilha.iter_rows(values_only=True)
            cabecalho = next(iterador, None)
            if cabecalho is None:
                raise DocumentoError(f"A planilha está vazia: {caminho}")

            colunas = validar_colunas(cabecalho)
            qtd_colunas = len(colunas)
            amostras: list[dict[str, object]] = []

            for linha in iterador:
                # Fatiamento descarta eventuais colunas extras à direita além do cabeçalho
                # (ex.: células formatadas vazias fora da tabela) e converte a tupla em
                # `list` mutável para permitir o preenchimento de colunas omitidas abaixo.
                # Sobre dimensões em `read_only=True`:
                # https://openpyxl.readthedocs.io/en/stable/optimized.html
                valores = list(linha[:qtd_colunas])
                if len(valores) < qtd_colunas:
                    # Células vazias no meio da linha já vêm como `None` na posição correta
                    # (o openpyxl posiciona cada célula pela coordenada da coluna). Porém,
                    # em arquivos sem tag `<dimension>` completa ou linhas curtas no modo
                    # `read_only=True`, células vazias ao final podem ser omitidas da tupla;
                    # preenchemos à direita com `None` antes do `zip(..., strict=True)`.
                    # Ref.: https://openpyxl.readthedocs.io/en/stable/optimized.html
                    valores.extend([None] * (qtd_colunas - len(valores)))
                if all(valor is None for valor in valores):
                    continue
                amostras.append(dict(zip(colunas, valores, strict=True)))
                if len(amostras) >= self._max_amostras:
                    break

            if not amostras:
                raise DocumentoError(f"A planilha não possui linhas de dados: {caminho}")

            return DadosPlanilha(colunas=colunas, amostras=tuple(amostras))
        except _ERROS_LEITURA_XLSX as exc:
            raise DocumentoError(
                f"Não foi possível ler a planilha .xlsx '{caminho}': {exc}"
            ) from exc
        finally:
            if workbook is not None:
                workbook.close()

    def salvar_template(
        self,
        caminho_entrada: Path,
        mapeamento: dict[str, str],
        caminho_saida: Path,
    ) -> None:
        if caminho_saida.is_dir():
            raise DocumentoError(
                f"O caminho de saída aponta para um diretório: {caminho_saida}"
            )

        padrao, mapeamento_normalizado = _compilar_regex_e_normalizar_mapeamento(mapeamento)
        documento = _abrir_docx(caminho_entrada, "documento .docx de entrada")

        for paragrafo in _iterar_todos_paragrafos(documento):
            _substituir_em_paragrafo(paragrafo, padrao, mapeamento_normalizado)

        try:
            caminho_saida.parent.mkdir(parents=True, exist_ok=True)
            documento.save(str(caminho_saida))
        except OSError as exc:
            raise DocumentoError(
                f"Não foi possível salvar o template .docx '{caminho_saida}': {exc}"
            ) from exc
