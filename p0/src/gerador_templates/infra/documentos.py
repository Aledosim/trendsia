"""Adaptador de infraestrutura para leitura de .docx/.xlsx e gravação de templates Jinja."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import keyword
import os
from pathlib import Path
import re
import tempfile
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile
import zlib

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
from openpyxl.chartsheet import Chartsheet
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
    zlib.error,
    EOFError,
    AttributeError,
    KeyError,
    OSError,
    ValueError,
    XMLSyntaxError,
    ParseError,
)
_ERROS_LEITURA_XLSX = (
    InvalidFileException,
    BadZipFile,
    zlib.error,
    EOFError,
    AttributeError,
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
    """Valida que `max_amostras` é um inteiro estritamente positivo.

    Rejeita `bool` explicitamente (subclasse de `int` em Python) antes de validar
    que o valor é maior que zero.
    """
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise TypeError("max_amostras deve ser um número inteiro.")
    if valor <= 0:
        raise ValueError("max_amostras deve ser maior que zero.")
    return valor


def _validar_nome_coluna(valor: object) -> str:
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
    """Valida e normaliza os nomes das colunas do cabeçalho da planilha.

    Percorre cada célula do cabeçalho aplicando `_validar_nome_coluna`, garante
    unicidade com um conjunto de nomes já vistos e rejeita cabeçalhos vazios.
    """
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
    """Indica se um único caractere pertence à classe de palavra (`\\w`)."""
    return bool(_REGEX_CARACTERE_PALAVRA.fullmatch(caractere))


def _formatar_placeholder(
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


def _compilar_regex_e_normalizar_mapeamento(
    mapeamento: Mapping[str, str],
) -> tuple[re.Pattern[str], dict[str, str]]:
    """Valida/normaliza colunas do mapeamento e compila a regex única de substituição.

    Algoritmo: valida trechos não vazios e normaliza os nomes de coluna; em seguida
    ordena os trechos por comprimento decrescente, envolve cada extremidade de
    palavra com fronteiras `(?<!\\w)`/`(?!\\w)` e une tudo com `|` para evitar
    casamentos parciais ou reprocessamento em cascata.
    """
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
    """Substitui trechos exatos no texto por placeholders {{ Coluna }} em passagem única.

    Compila a regex combinada via `_compilar_regex_e_normalizar_mapeamento` e
    troca cada ocorrência encontrada pelo placeholder da coluna correspondente.
    """
    padrao, mapeamento_normalizado = _compilar_regex_e_normalizar_mapeamento(mapeamento)
    return padrao.sub(
        lambda match: _formatar_placeholder(
            mapeamento_normalizado[match.group(0)],
            prefixo_chave=match.start() > 0 and texto[match.start() - 1] == "{",
            sufixo_chave=match.end() < len(texto) and texto[match.end()] == "}",
        ),
        texto,
    )


def _iterar_paragrafos_tabela(tabela: Table, celulas_vistas: set[object]) -> Iterable[Paragraph]:
    """Itera os parágrafos de uma tabela e suas subtabelas sem repetir células mescladas.

    Percorre linhas e células usando o elemento XML `<w:tc>` em `celulas_vistas`
    para deduplicar células mescladas e desce recursivamente em `celula.tables`.
    """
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
    """Produz todos os parágrafos do corpo do `.docx` e de suas tabelas na ordem do documento.

    Usa `documento.iter_inner_content()` para preservar a intercalação natural
    entre parágrafos e tabelas, delegando cada tabela a `_iterar_paragrafos_tabela`
    com compartilhamento de `celulas_vistas`.
    """
    celulas_vistas: set[object] = set()
    for item in documento.iter_inner_content():
        if isinstance(item, Paragraph):
            yield item
        else:
            yield from _iterar_paragrafos_tabela(item, celulas_vistas)


def _definir_texto_w_t(elemento: object, texto: str) -> None:
    """Atualiza o texto de um nó `<w:t>` mantendo o atributo `xml:space` coerente.

    Define `elemento.text` e acrescenta `xml:space="preserve"` quando há espaços
    nas extremidades para que o Word não os descarte; remove o atributo caso
    contrário.
    """
    elemento.text = texto  # type: ignore[attr-defined]
    if texto != texto.strip():
        elemento.set(_ATTR_XML_SPACE, "preserve")  # type: ignore[attr-defined]
    elif _ATTR_XML_SPACE in elemento.attrib:  # type: ignore[attr-defined]
        del elemento.attrib[_ATTR_XML_SPACE]  # type: ignore[attr-defined]


def _substituir_elemento_por_w_t(elemento: object, texto: str) -> None:
    """Converte ou remove um nó não-`<w:t>` (como `<w:tab>` ou `<w:br>`) após corte parcial.

    Quando o novo texto está vazio (nó consumido por um match entre segmentos),
    remove o elemento do run pai; caso contrário, cria um `<w:t>` com o texto
    restante e substitui o nó original na mesma posição do XML.
    """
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
    """Aplica o novo texto a um segmento conforme seu tipo XML (`<w:t>` ou especial)."""
    if segmento.eh_texto_w_t:
        _definir_texto_w_t(segmento.elemento, texto)
    else:
        _substituir_elemento_por_w_t(segmento.elemento, texto)


def _coletar_segmentos_paragrafo(runs: Sequence[Run]) -> tuple[str, list[_SegmentoTextoRun]]:
    """Mapeia cada nó XML textual dos runs para intervalos contínuos `[inicio, fim)`.

    Percorre os runs em ordem e consulta os filhos textuais via XPath
    (`w:br | w:cr | w:noBreakHyphen | w:ptab | w:t | w:tab`), ignorando nós
    vazios e acumulando o texto concatenado e o índice de posições no parágrafo.
    """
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
    """Localiza o segmento cujo intervalo `[inicio, fim)` contém `pos_caractere`."""
    for segmento in segmentos:
        if segmento.inicio <= pos_caractere < segmento.fim:
            return segmento
    raise AssertionError(f"Posição de caractere {pos_caractere} fora dos segmentos de texto.")


def _coletar_runs_incluindo_hyperlinks(paragrafo: Paragraph) -> list[Run]:
    """Coleta runs diretos do parágrafo e runs dentro de `<w:hyperlink>` na ordem do texto.

    Itera `paragrafo.iter_inner_content()` expandindo cada `Hyperlink` para seus
    `runs` internos e anexando diretamente os demais itens (`Run`).
    """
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
    """Substitui ocorrências de `padrao` nos nós textuais do parágrafo preservando formatação.

    Algoritmo:
    1. Coleta os runs diretos e de hyperlinks, construindo o texto linear e os
       segmentos XML correspondentes.
    2. Executa `padrao.finditer` sobre o texto completo do parágrafo.
    3. Percorre os matches em ordem reversa para manter válidos os offsets dos
       segmentos ainda não editados, trocando apenas os nós textuais atingidos
       sem apagar elementos irmãos no run (como `<w:drawing>` ou `<w:br>`).
    """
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
        placeholder = _formatar_placeholder(
            mapeamento[match.group(0)],
            prefixo_chave=match.start() > 0 and texto_completo[match.start() - 1] == "{",
            sufixo_chave=match.end() < len(texto_completo) and texto_completo[match.end()] == "}",
        )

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
    """Garante que `caminho` aponta para um arquivo existente e não para um diretório."""
    if caminho.is_dir():
        raise DocumentoError(f"O caminho informado para {descricao} é um diretório: {caminho}")
    if not caminho.is_file():
        raise DocumentoError(f"Arquivo {descricao} não encontrado: {caminho}")


def _abrir_docx(caminho: Path, descricao: str) -> DocxDocument:
    """Valida e abre um arquivo `.docx`, traduzindo falhas de leitura para `DocumentoError`."""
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
            if isinstance(planilha, Chartsheet) or not hasattr(planilha, "iter_rows"):
                raise DocumentoError(f"A aba ativa da planilha não é uma tabela de dados: {caminho}")

            # Por padrão, `iter_rows()` gera tuplas de objetos `Cell` (ou `ReadOnlyCell`
            # no modo `read_only=True`); com `values_only=True`, o iterador retorna
            # diretamente tuplas com os valores brutos das células.
            # Docs: https://openpyxl.readthedocs.io/en/stable/api/openpyxl.worksheet.worksheet.html#openpyxl.worksheet.worksheet.Worksheet.iter_rows
            iterador = planilha.iter_rows(values_only=True)
            cabecalho_bruto = next(iterador, None)
            if cabecalho_bruto is None:
                raise DocumentoError(f"A planilha está vazia: {caminho}")

            cabecalho = list(cabecalho_bruto)
            while cabecalho and cabecalho[-1] is None:
                cabecalho.pop()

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
                if all(
                    valor is None or (isinstance(valor, str) and not valor.strip())
                    for valor in valores
                ):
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
        if caminho_entrada.resolve() == caminho_saida.resolve():
            raise DocumentoError(
                f"O caminho de saída não pode ser o mesmo que o documento de entrada: {caminho_saida}"
            )

        padrao, mapeamento_normalizado = _compilar_regex_e_normalizar_mapeamento(mapeamento)
        documento = _abrir_docx(caminho_entrada, "documento .docx de entrada")

        for paragrafo in _iterar_todos_paragrafos(documento):
            _substituir_em_paragrafo(paragrafo, padrao, mapeamento_normalizado)

        caminho_temporario: Path | None = None
        try:
            caminho_saida.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                dir=caminho_saida.parent,
                prefix=".tmp-",
                suffix=".docx",
                delete=False,
            ) as arquivo_tmp:
                caminho_temporario = Path(arquivo_tmp.name)
            documento.save(str(caminho_temporario))
            os.replace(caminho_temporario, caminho_saida)
            caminho_temporario = None
        except OSError as exc:
            raise DocumentoError(
                f"Não foi possível salvar o template .docx '{caminho_saida}': {exc}"
            ) from exc
        finally:
            if caminho_temporario is not None:
                caminho_temporario.unlink(missing_ok=True)
