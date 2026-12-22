"""Testes de integração offline do adaptador de documentos (.docx/.xlsx) e templates Jinja."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
import warnings
import zipfile

import openpyxl
import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from gerador_templates.nucleo.contratos import DadosPlanilha
from gerador_templates.nucleo.erros import DocumentoError
from tests.helpers import (
    criar_docx,
    criar_xlsx,
    ler_paragrafos_docx,
    renderizar_docxtpl,
)


@dataclass(frozen=True)
class CenarioFixture:
    """Conjunto de arquivos de fixture e mapeamento esperado.

    Atualmente aponta para os arquivos já existentes do teste E2E; se outros
    conjuntos de fixture forem adicionados no futuro, a fixture `cenario_fixture`
    pode ser atualizada ou parametrizada com novos cenários.
    """

    docx_entrada: Path
    xlsx_entrada: Path
    docx_esperado: Path
    mapeamento: dict[str, str]


@pytest.fixture
def repo() -> RepositorioDocumentosLocal:
    return RepositorioDocumentosLocal()


@pytest.fixture
def cenario_fixture(fixtures_dir: Path) -> CenarioFixture:
    """Cenário baseado nos arquivos já existentes do teste E2E."""
    return CenarioFixture(
        docx_entrada=fixtures_dir / "bilhete_base.docx",
        xlsx_entrada=fixtures_dir / "dados_alunos.xlsx",
        docx_esperado=fixtures_dir / "docx_esperado.docx",
        mapeamento={
            "Maria Silva": "Nome_Responsavel",
            "João Silva": "Nome_Aluno",
            "5": "Faltas",
            "Matemática": "Disciplina",
        },
    )


def _criar_xlsx_sem_dimension(
    caminho: Path,
    linhas: list[list[object]],
) -> Path:
    bruto = caminho.with_suffix(".bruto.xlsx")
    criar_xlsx(bruto, linhas)
    with zipfile.ZipFile(bruto, "r") as zip_origem, zipfile.ZipFile(caminho, "w") as zip_destino:
        for info in zip_origem.infolist():
            conteudo = zip_origem.read(info.filename)
            if info.filename == "xl/worksheets/sheet1.xml":
                conteudo = re.sub(rb"<dimension[^>]*/>", b"", conteudo)
            zip_destino.writestr(info, conteudo)
    bruto.unlink()
    return caminho


def _reescrever_rels_estilo_libreoffice(origem: Path, destino: Path) -> Path:
    uri_opc = b"http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
    uri_libreoffice = (
        b"http://schemas.openxmlformats.org/officedocument/2006/relationships/metadata/core-properties"
    )
    with (
        zipfile.ZipFile(origem, "r") as zip_origem,
        zipfile.ZipFile(destino, "w") as zip_destino,
    ):
        for info in zip_origem.infolist():
            conteudo = zip_origem.read(info.filename)
            if info.filename == "_rels/.rels":
                assert uri_opc in conteudo
                conteudo = conteudo.replace(uri_opc, uri_libreoffice)
            zip_destino.writestr(info, conteudo)
    return destino


def _adicionar_hyperlink(
    paragrafo: object,
    textos_runs: list[str],
    *,
    negrito_primeiro_run: bool = False,
) -> None:
    """Insere um elemento `<w:hyperlink>` com um ou mais runs `<w:r>` no parágrafo."""
    hyperlink = OxmlElement("w:hyperlink")
    for idx, texto in enumerate(textos_runs):
        run = OxmlElement("w:r")
        if idx == 0 and negrito_primeiro_run:
            r_pr = OxmlElement("w:rPr")
            r_pr.append(OxmlElement("w:b"))
            run.append(r_pr)
        t = OxmlElement("w:t")
        if texto.startswith(" ") or texto.endswith(" "):
            t.set(qn("xml:space"), "preserve")
        t.text = texto
        run.append(t)
        hyperlink.append(run)
    paragrafo._p.append(hyperlink)  # type: ignore[attr-defined]


class TestLeituraDocx:
    def test_le_paragrafo_unico_preservando_acentos_e_caracteres_especiais(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        texto = "Cobrança de R$ 480,00 (10% de desconto) até 15/09/2026 — João & Maria."
        caminho = criar_docx(tmp_path / "unico.docx", [texto])

        assert repo.ler_docx(caminho) == texto

    def test_le_multiplos_paragrafos_preservando_ordem(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        paragrafos = [
            "Prezada Maria Silva,",
            "Informamos que o aluno João Silva possui 5 faltas.",
            "Atenciosamente, Secretaria.",
        ]
        caminho = criar_docx(tmp_path / "multiplos.docx", paragrafos)

        assert repo.ler_docx(caminho) == "\n".join(paragrafos)

    def test_le_paragrafo_com_multiplos_runs_e_formatacao_mista(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "runs.docx"
        doc = Document()
        paragrafo = doc.add_paragraph()
        paragrafo.add_run("Prezada ")
        run2 = paragrafo.add_run("Maria ")
        run2.bold = True
        run3 = paragrafo.add_run("Sil")
        run3.italic = True
        paragrafo.add_run("va, sua nota é 9,5.")
        doc.save(str(caminho))

        assert repo.ler_docx(caminho) == "Prezada Maria Silva, sua nota é 9,5."

    def test_le_texto_em_paragrafos_e_tabelas(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "com_tabela.docx"
        doc = Document()
        doc.add_paragraph("Resumo do Contrato")
        tabela = doc.add_table(rows=2, cols=2)
        tabela.cell(0, 0).text = "Cliente"
        tabela.cell(0, 1).text = "Valor"
        tabela.cell(1, 0).text = "Empresa Alpha"
        tabela.cell(1, 1).text = "R$ 1.200,00"
        doc.save(str(caminho))

        texto = repo.ler_docx(caminho)

        assert "Resumo do Contrato" in texto
        assert "Cliente" in texto
        assert "Empresa Alpha" in texto
        assert "R$ 1.200,00" in texto

    def test_le_paragrafos_e_tabelas_na_ordem_natural_do_documento(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "ordem_natural.docx"
        doc = Document()
        doc.add_paragraph("P1 antes da tabela")
        tabela = doc.add_table(rows=1, cols=1)
        tabela.cell(0, 0).text = "Celula T1"
        doc.add_paragraph("P2 depois da tabela")
        doc.save(str(caminho))

        assert repo.ler_docx(caminho) == "P1 antes da tabela\nCelula T1\nP2 depois da tabela"

    def test_le_tabela_sem_duplicar_celulas_mescladas(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "tabela_mesclada.docx"
        doc = Document()
        tabela = doc.add_table(rows=2, cols=2)
        celula_mesclada = tabela.cell(0, 0).merge(tabela.cell(0, 1))
        celula_mesclada.text = "Cabeçalho Único Mesclado"
        tabela.cell(1, 0).text = "Empresa Alpha"
        tabela.cell(1, 1).text = "R$ 1.200,00"
        doc.save(str(caminho))

        texto = repo.ler_docx(caminho)

        assert texto.count("Cabeçalho Único Mesclado") == 1
        assert "Empresa Alpha" in texto
        assert "R$ 1.200,00" in texto

    def test_le_tabela_sem_duplicar_celulas_mescladas_verticalmente(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "tabela_mesclada_vertical.docx"
        doc = Document()
        tabela = doc.add_table(rows=2, cols=2)
        celula_vertical = tabela.cell(0, 0).merge(tabela.cell(1, 0))
        celula_vertical.text = "Bloco Vertical Único"
        tabela.cell(0, 1).text = "Linha 1"
        tabela.cell(1, 1).text = "Linha 2"
        doc.save(str(caminho))

        texto = repo.ler_docx(caminho)

        assert texto.count("Bloco Vertical Único") == 1
        assert "Linha 1" in texto
        assert "Linha 2" in texto

    def test_le_texto_em_subtabela_aninhada(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "subtabela.docx"
        doc = Document()
        tabela = doc.add_table(rows=1, cols=1)
        celula = tabela.cell(0, 0)
        celula.text = "Tabela Principal"
        subtabela = celula.add_table(rows=1, cols=1)
        subtabela.cell(0, 0).text = "Conteúdo da Subtabela"
        doc.save(str(caminho))

        texto = repo.ler_docx(caminho)

        assert "Tabela Principal" in texto
        assert "Conteúdo da Subtabela" in texto

    def test_le_documento_com_texto_apenas_em_tabela_sem_paragrafos_no_corpo(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "apenas_tabela.docx"
        doc = Document()
        tabela = doc.add_table(rows=1, cols=2)
        tabela.cell(0, 0).text = "Aluno"
        tabela.cell(0, 1).text = "João Silva"
        doc.save(str(caminho))

        texto = repo.ler_docx(caminho)

        assert texto == "Aluno\nJoão Silva"

    def test_le_fixture_real_docx_entrada(
        self,
        cenario_fixture: CenarioFixture,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        texto = repo.ler_docx(cenario_fixture.docx_entrada)

        assert texto == "\n".join(ler_paragrafos_docx(cenario_fixture.docx_entrada))

    def test_rejeita_docx_inexistente(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "inexistente.docx"

        with pytest.raises(DocumentoError, match="inexistente.docx"):
            repo.ler_docx(caminho)

    def test_rejeita_caminho_que_aponta_para_diretorio(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        with pytest.raises(DocumentoError):
            repo.ler_docx(tmp_path)

    def test_rejeita_arquivo_docx_corrompido(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "corrompido.docx"
        caminho.write_text("isso nao e um arquivo docx valido", encoding="utf-8")

        with pytest.raises(DocumentoError):
            repo.ler_docx(caminho)

    def test_rejeita_documento_vazio_ou_apenas_espacos(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = criar_docx(tmp_path / "vazio.docx", ["", "   \t  "])

        with pytest.raises(DocumentoError):
            repo.ler_docx(caminho)


class TestLeituraPlanilha:
    def test_le_fixture_real_xlsx_entrada(
        self,
        cenario_fixture: CenarioFixture,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        dados = repo.ler_planilha(cenario_fixture.xlsx_entrada)

        workbook = openpyxl.load_workbook(cenario_fixture.xlsx_entrada, data_only=True)
        try:
            linhas = list(workbook.active.iter_rows(values_only=True))  # type: ignore[union-attr]
        finally:
            workbook.close()
        colunas_esperadas = tuple(str(col).strip() for col in linhas[0])
        primeira_amostra_esperada = dict(zip(colunas_esperadas, linhas[1], strict=True))

        assert isinstance(dados, DadosPlanilha)
        assert dados.colunas == colunas_esperadas
        assert len(dados.amostras) >= 1
        assert dados.amostras[0] == primeira_amostra_esperada

    def test_le_tipos_variados_e_celulas_vazias_do_xlsx(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        data_matricula = datetime(2026, 8, 10)
        caminho = criar_xlsx(
            tmp_path / "tipos.xlsx",
            [
                ["Aluno", "Faltas", "Media", "Ativo", "Matricula", "Observacao"],
                ["João", 5, 8.75, True, data_matricula, None],
            ],
        )
        dados = repo.ler_planilha(caminho)

        assert dados.colunas == (
            "Aluno",
            "Faltas",
            "Media",
            "Ativo",
            "Matricula",
            "Observacao",
        )
        assert dados.amostras == (
            {
                "Aluno": "João",
                "Faltas": 5,
                "Media": 8.75,
                "Ativo": True,
                "Matricula": data_matricula,
                "Observacao": None,
            },
        )

    def test_le_aba_ativa_quando_planilha_possui_multiplas_abas(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "multiplas_abas.xlsx"
        workbook = openpyxl.Workbook()
        try:
            aba_1 = workbook.active
            assert aba_1 is not None
            aba_1.title = "Resumo"
            aba_1.append(["Coluna_Ignorada"])
            aba_1.append(["Valor_Ignorado"])

            aba_2 = workbook.create_sheet("Alunos")
            aba_2.append(["Aluno", "Faltas"])
            aba_2.append(["Ana", 2])
            workbook.active = 1
            workbook.save(str(caminho))
        finally:
            workbook.close()

        dados = repo.ler_planilha(caminho)

        assert dados.colunas == ("Aluno", "Faltas")
        assert dados.amostras == ({"Aluno": "Ana", "Faltas": 2},)

    def test_ignora_linhas_totalmente_vazias_entre_e_apos_os_dados(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = criar_xlsx(
            tmp_path / "linhas_vazias.xlsx",
            [
                ["Aluno", "Faltas"],
                [None, None],
                ["Ana", 2],
                [None, None],
                ["Bruno", 4],
                [None, None],
            ],
        )
        dados = repo.ler_planilha(caminho)

        assert dados.amostras == (
            {"Aluno": "Ana", "Faltas": 2},
            {"Aluno": "Bruno", "Faltas": 4},
        )

    def test_descarta_colunas_none_a_direita_no_cabecalho(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = criar_xlsx(
            tmp_path / "cabecalho_trailing_none.xlsx",
            [
                ["Nome_Aluno", "Disciplina", None, None],
                ["João", "Matemática", None, None],
            ],
        )

        dados = repo.ler_planilha(caminho)

        assert dados.colunas == ("Nome_Aluno", "Disciplina")
        assert dados.amostras == ({"Nome_Aluno": "João", "Disciplina": "Matemática"},)

    def test_ignora_linhas_com_apenas_strings_vazias_ou_espacos(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = criar_xlsx(
            tmp_path / "linhas_strings_vazias.xlsx",
            [
                ["Aluno", "Faltas"],
                ["", "   "],
                ["Ana", 2],
                ["\t", ""],
                ["Bruno", 4],
            ],
        )

        dados = repo.ler_planilha(caminho)

        assert dados.amostras == (
            {"Aluno": "Ana", "Faltas": 2},
            {"Aluno": "Bruno", "Faltas": 4},
        )

    def test_respeita_limite_max_amostras(self, tmp_path: Path) -> None:
        linhas: list[list[object]] = [["Aluno", "Faltas"]]
        for indice in range(1, 21):
            linhas.append([f"Aluno_{indice}", indice])

        caminho = criar_xlsx(tmp_path / "muitas_linhas.xlsx", linhas)
        repo_limitado = RepositorioDocumentosLocal(max_amostras=3)
        dados = repo_limitado.ler_planilha(caminho)

        assert len(dados.amostras) == 3
        assert [amostra["Aluno"] for amostra in dados.amostras] == [
            "Aluno_1",
            "Aluno_2",
            "Aluno_3",
        ]

    def test_abre_planilha_com_data_only_sem_retornar_texto_de_formula(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = criar_xlsx(
            tmp_path / "formulas.xlsx",
            [
                ["Base", "Dobro"],
                [5, "=A2*2"],
            ],
        )
        dados = repo.ler_planilha(caminho)

        # Sem recálculo salvo no Excel, data_only=True lê None em vez da fórmula literal "=A2*2".
        assert dados.amostras == ({"Base": 5, "Dobro": None},)

    def test_preenche_com_none_linhas_curtas_em_xlsx_sem_tag_dimension(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = _criar_xlsx_sem_dimension(
            tmp_path / "linha_curta.xlsx",
            [
                ["Aluno", "Faltas", "Observacao"],
                ["Ana", 2],
            ],
        )

        dados = repo.ler_planilha(caminho)

        assert dados.colunas == ("Aluno", "Faltas", "Observacao")
        assert dados.amostras == ({"Aluno": "Ana", "Faltas": 2, "Observacao": None},)

    def test_descarta_colunas_extras_a_direita_em_xlsx_sem_tag_dimension(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = _criar_xlsx_sem_dimension(
            tmp_path / "colunas_extras.xlsx",
            [
                ["Aluno", "Faltas"],
                ["Ana", 2, "ColunaExtra", 99],
            ],
        )

        dados = repo.ler_planilha(caminho)

        assert dados.colunas == ("Aluno", "Faltas")
        assert dados.amostras == ({"Aluno": "Ana", "Faltas": 2},)

    def test_rejeita_xlsx_inexistente(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "ausente.xlsx"

        with pytest.raises(DocumentoError, match="ausente.xlsx"):
            repo.ler_planilha(caminho)

    def test_rejeita_xlsx_quando_caminho_e_diretorio(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        with pytest.raises(DocumentoError):
            repo.ler_planilha(tmp_path)

    def test_rejeita_arquivo_xlsx_corrompido(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "invalido.xlsx"
        caminho.write_bytes(b"nao-e-um-zip-xlsx")

        with pytest.raises(DocumentoError):
            repo.ler_planilha(caminho)

    def test_rejeita_planilha_cuja_aba_ativa_e_chartsheet(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "chartsheet.xlsx"
        wb = openpyxl.Workbook()
        try:
            grafico = wb.create_chartsheet("Grafico")
            wb.active = grafico
            wb.save(str(caminho))
        finally:
            wb.close()

        with pytest.raises(DocumentoError):
            repo.ler_planilha(caminho)

    def test_rejeita_docx_com_content_types_xml_invalido(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = tmp_path / "content_types_invalido.docx"
        with zipfile.ZipFile(caminho, "w") as zf:
            zf.writestr("[Content_Types].xml", "<Types/>")

        with pytest.raises(DocumentoError):
            repo.ler_docx(caminho)

    def test_rejeita_docx_quando_leitura_levanta_zlib_error(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import zlib

        caminho = tmp_path / "truncado.docx"
        caminho.write_bytes(b"placeholder")

        def _falhar_zlib(*_args: object, **_kwargs: object) -> None:
            raise zlib.error("Error -3 while decompressing data")

        monkeypatch.setattr("gerador_templates.infra.documentos.Document", _falhar_zlib)

        with pytest.raises(DocumentoError):
            repo.ler_docx(caminho)

    def test_rejeita_planilha_completamente_vazia(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = criar_xlsx(tmp_path / "vazia.xlsx", [])

        with pytest.raises(DocumentoError):
            repo.ler_planilha(caminho)

    @pytest.mark.parametrize(
        "linhas_sem_dados",
        [
            [["Nome_Aluno", "Disciplina"]],
            [["Nome_Aluno", "Disciplina"], [None, None]],
        ],
    )
    def test_rejeita_planilha_apenas_com_cabecalho_sem_linhas_de_dados(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        linhas_sem_dados: list[list[object]],
    ) -> None:
        caminho = criar_xlsx(tmp_path / "sem_dados.xlsx", linhas_sem_dados)

        with pytest.raises(DocumentoError):
            repo.ler_planilha(caminho)

    @pytest.mark.parametrize("coluna_invalida", ["Nome Participante", "Responsável"])
    def test_rejeita_planilha_quando_validacao_de_cabecalho_falha(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        coluna_invalida: str,
    ) -> None:
        caminho = criar_xlsx(
            tmp_path / "cabecalho_invalido.xlsx",
            [
                [coluna_invalida, "Disciplina"],
                ["Carlos", "História"],
            ],
        )

        with pytest.raises(DocumentoError):
            repo.ler_planilha(caminho)


class TestSalvarTemplate:
    def test_salva_template_substituido_preservando_arquivo_original(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        originais = [
            "Prezada Maria Silva, o aluno João Silva teve 5 faltas.",
            "Disciplina: Matemática.",
        ]
        entrada = criar_docx(tmp_path / "entrada.docx", originais)
        saida = tmp_path / "template.docx"

        repo.salvar_template(
            entrada,
            {
                "Maria Silva": "Nome_Responsavel",
                "João Silva": "Nome_Aluno",
                "5": "Faltas",
                "Matemática": "Disciplina",
            },
            saida,
        )

        assert ler_paragrafos_docx(saida) == [
            "Prezada {{ Nome_Responsavel }}, o aluno {{ Nome_Aluno }} teve {{ Faltas }} faltas.",
            "Disciplina: {{ Disciplina }}.",
        ]
        assert ler_paragrafos_docx(entrada) == originais

    def test_substitui_trechos_divididos_entre_runs_preservando_formatacao(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "multiplos_runs.docx"
        doc = Document()
        paragrafo = doc.add_paragraph()
        run_prefixo = paragrafo.add_run("Prezada ")
        run_prefixo.italic = True

        run_inicio_nome = paragrafo.add_run("Maria ")
        run_inicio_nome.bold = True
        run_inicio_nome.font.size = Pt(14)

        run_meio_nome = paragrafo.add_run("Sil")
        run_meio_nome.underline = True

        run_meio_texto = paragrafo.add_run("va, nota ")
        run_meio_texto.italic = True

        run_nota = paragrafo.add_run("9,5")
        run_nota.underline = True

        run_fim_sufixo = paragrafo.add_run(" confirmada!")
        run_fim_sufixo.italic = True
        doc.save(str(entrada))

        saida = tmp_path / "saida_runs.docx"
        repo.salvar_template(
            entrada,
            {"Maria Silva": "Nome_Responsavel", "9,5": "Nota"},
            saida,
        )

        doc_saida = Document(str(saida))
        paragrafo_saida = doc_saida.paragraphs[0]
        assert paragrafo_saida.text == (
            "Prezada {{ Nome_Responsavel }}, nota {{ Nota }} confirmada!"
        )

        runs_nao_vazios = [r for r in paragrafo_saida.runs if r.text]
        assert runs_nao_vazios[0].text == "Prezada "
        assert runs_nao_vazios[0].italic is True

        run_nome = next(r for r in runs_nao_vazios if "{{ Nome_Responsavel }}" in r.text)
        assert run_nome.bold is True
        assert run_nome.font.size == Pt(14)

        run_intermediario = next(r for r in runs_nao_vazios if ", nota " in r.text)
        assert run_intermediario.text == ", nota "
        assert run_intermediario.italic is True

        run_nota_saida = next(r for r in runs_nao_vazios if "{{ Nota }}" in r.text)
        assert run_nota_saida.underline is True

        assert runs_nao_vazios[-1].text == " confirmada!"
        assert runs_nao_vazios[-1].italic is True

    def test_substitui_multiplos_trechos_no_mesmo_run_preservando_indices(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "mesmo_run.docx"
        doc = Document()
        paragrafo = doc.add_paragraph()
        run_unico = paragrafo.add_run("Prezada Maria Silva, o aluno João Silva teve 5 faltas.")
        run_unico.bold = True
        doc.save(str(entrada))

        saida = tmp_path / "saida_mesmo_run.docx"
        repo.salvar_template(
            entrada,
            {
                "Maria Silva": "Nome_Responsavel",
                "João Silva": "Nome_Aluno",
                "5": "Faltas",
            },
            saida,
        )

        doc_saida = Document(str(saida))
        assert len(doc_saida.paragraphs[0].runs) == 1
        run_saida = doc_saida.paragraphs[0].runs[0]
        assert run_saida.text == (
            "Prezada {{ Nome_Responsavel }}, o aluno {{ Nome_Aluno }} teve {{ Faltas }} faltas."
        )
        assert run_saida.bold is True

    def test_substitui_trechos_adjacentes_que_compartilham_um_run_e_com_run_vazio_intermediario(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "runs_adjacentes.docx"
        doc = Document()
        paragrafo = doc.add_paragraph()
        run_0 = paragrafo.add_run("Maria")
        run_0.bold = True
        paragrafo.add_run("")
        run_2 = paragrafo.add_run(" Silva e João")
        run_2.underline = True
        run_3 = paragrafo.add_run(" Silva.")
        run_3.italic = True
        doc.save(str(entrada))

        saida = tmp_path / "saida_runs_adjacentes.docx"
        repo.salvar_template(
            entrada,
            {"Maria Silva": "Nome_Responsavel", "João Silva": "Nome_Aluno"},
            saida,
        )

        doc_saida = Document(str(saida))
        paragrafo_saida = doc_saida.paragraphs[0]
        assert paragrafo_saida.text == "{{ Nome_Responsavel }} e {{ Nome_Aluno }}."
        runs_nao_vazios = [r for r in paragrafo_saida.runs if r.text]
        assert [(r.text, r.bold, r.underline, r.italic) for r in runs_nao_vazios] == [
            ("{{ Nome_Responsavel }}", True, None, None),
            (" e {{ Nome_Aluno }}", None, True, None),
            (".", None, None, True),
        ]

    def test_salva_template_com_texto_apenas_em_tabela(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "apenas_tabela.docx"
        doc = Document()
        tabela = doc.add_table(rows=1, cols=1)
        tabela.cell(0, 0).text = "Aluno: João Silva"
        doc.save(str(entrada))

        saida = tmp_path / "saida_apenas_tabela.docx"
        repo.salvar_template(entrada, {"João Silva": "Nome_Aluno"}, saida)

        doc_saida = Document(str(saida))
        assert doc_saida.paragraphs == []
        assert doc_saida.tables[0].cell(0, 0).text == "Aluno: {{ Nome_Aluno }}"

    def test_substitui_trechos_em_celulas_de_tabelas(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "tabela.docx"
        doc = Document()
        doc.add_paragraph("Recibo para Maria Silva")
        tabela = doc.add_table(rows=2, cols=2)
        tabela.cell(0, 0).text = "Responsável"
        tabela.cell(0, 1).text = "Valor"
        celula_detalhe = tabela.cell(1, 0)
        celula_detalhe.text = "João Silva"
        celula_detalhe.add_paragraph("Curso: Matemática")
        tabela.cell(1, 1).text = "R$ 480,00"
        doc.save(str(entrada))

        saida = tmp_path / "saida_tabela.docx"
        repo.salvar_template(
            entrada,
            {
                "Maria Silva": "Nome_Responsavel",
                "João Silva": "Nome_Aluno",
                "Matemática": "Disciplina",
                "R$ 480,00": "Valor",
            },
            saida,
        )

        doc_saida = Document(str(saida))
        assert [p.text for p in doc_saida.paragraphs] == ["Recibo para {{ Nome_Responsavel }}"]
        tabela_saida = doc_saida.tables[0]
        assert [p.text for p in tabela_saida.cell(1, 0).paragraphs] == [
            "{{ Nome_Aluno }}",
            "Curso: {{ Disciplina }}",
        ]
        assert tabela_saida.cell(1, 1).text == "{{ Valor }}"

    def test_substitui_trechos_em_celulas_mescladas_de_tabela(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "tabela_mesclada.docx"
        doc = Document()
        tabela = doc.add_table(rows=2, cols=2)
        celula_topo = tabela.cell(0, 0).merge(tabela.cell(0, 1))
        celula_topo.text = "Responsável: Maria Silva"
        tabela.cell(1, 0).text = "Disciplina"
        tabela.cell(1, 1).text = "Matemática"
        doc.save(str(entrada))

        saida = tmp_path / "saida_tabela_mesclada.docx"
        repo.salvar_template(
            entrada,
            {"Maria Silva": "Nome_Responsavel", "Matemática": "Disciplina"},
            saida,
        )

        doc_saida = Document(str(saida))
        tabela_saida = doc_saida.tables[0]
        assert tabela_saida.cell(0, 0).text == "Responsável: {{ Nome_Responsavel }}"
        assert tabela_saida.cell(1, 1).text == "{{ Disciplina }}"

    def test_substitui_trechos_em_subtabela_aninhada(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "subtabela.docx"
        doc = Document()
        tabela = doc.add_table(rows=1, cols=1)
        celula = tabela.cell(0, 0)
        celula.text = "Aluno: João Silva"
        subtabela = celula.add_table(rows=1, cols=1)
        subtabela.cell(0, 0).text = "Disciplina: Matemática"
        doc.save(str(entrada))

        saida = tmp_path / "saida_subtabela.docx"
        repo.salvar_template(
            entrada,
            {"João Silva": "Nome_Aluno", "Matemática": "Disciplina"},
            saida,
        )

        doc_saida = Document(str(saida))
        celula_saida = doc_saida.tables[0].cell(0, 0)
        assert celula_saida.paragraphs[0].text == "Aluno: {{ Nome_Aluno }}"
        assert celula_saida.tables[0].cell(0, 0).text == "Disciplina: {{ Disciplina }}"

    def test_cria_diretorios_pai_inexistentes_ao_salvar(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = criar_docx(tmp_path / "base.docx", ["Aluno João Silva."])
        saida = tmp_path / "aninhado" / "subpasta" / "template.docx"

        repo.salvar_template(entrada, {"João Silva": "Nome_Aluno"}, saida)

        assert saida.is_file()
        assert ler_paragrafos_docx(saida) == ["Aluno {{ Nome_Aluno }}."]

    def test_rejeita_salvar_quando_entrada_inexistente(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        with pytest.raises(DocumentoError):
            repo.salvar_template(
                tmp_path / "nao_existe.docx",
                {"João": "Nome"},
                tmp_path / "saida.docx",
            )

    def test_rejeita_salvar_quando_entrada_e_diretorio(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        with pytest.raises(DocumentoError):
            repo.salvar_template(
                tmp_path,
                {"João": "Nome"},
                tmp_path / "saida.docx",
            )

    def test_rejeita_salvar_quando_entrada_corrompida(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "corrompida.docx"
        entrada.write_text("invalido", encoding="utf-8")

        with pytest.raises(DocumentoError):
            repo.salvar_template(
                entrada,
                {"João": "Nome"},
                tmp_path / "saida.docx",
            )

    def test_rejeita_salvar_com_mapeamento_vazio_sem_criar_saida(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = criar_docx(tmp_path / "base.docx", ["Aluno João Silva."])
        saida = tmp_path / "saida.docx"

        with pytest.raises(DocumentoError):
            repo.salvar_template(entrada, {}, saida)

        assert not saida.exists()

    def test_rejeita_salvar_quando_caminho_saida_e_diretorio(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = criar_docx(tmp_path / "base.docx", ["Aluno João Silva."])
        diretorio_saida = tmp_path / "pasta_existente"
        diretorio_saida.mkdir()

        with pytest.raises(DocumentoError):
            repo.salvar_template(entrada, {"João Silva": "Nome_Aluno"}, diretorio_saida)

    def test_rejeita_salvar_quando_diretorio_pai_e_um_arquivo(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = criar_docx(tmp_path / "base.docx", ["Aluno João Silva."])
        pai_arquivo = tmp_path / "nao_e_pasta"
        pai_arquivo.write_text("bloqueio", encoding="utf-8")

        with pytest.raises(DocumentoError):
            repo.salvar_template(
                entrada,
                {"João Silva": "Nome_Aluno"},
                pai_arquivo / "template.docx",
            )

    def test_sobrescreve_arquivo_de_saida_existente(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = criar_docx(tmp_path / "base.docx", ["Aluno João Silva."])
        saida_existente = criar_docx(tmp_path / "template.docx", ["Conteúdo antigo"])
        assert saida_existente.is_file()
        assert ler_paragrafos_docx(saida_existente) == ["Conteúdo antigo"]

        repo.salvar_template(entrada, {"João Silva": "Nome_Aluno"}, saida_existente)

        assert ler_paragrafos_docx(saida_existente) == ["Aluno {{ Nome_Aluno }}."]

    def test_traduz_os_error_ao_salvar_documento_para_documento_error(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        entrada = criar_docx(tmp_path / "base.docx", ["Aluno João Silva."])
        saida = tmp_path / "template.docx"

        def _falhar_save(*_args: object, **_kwargs: object) -> None:
            raise OSError("Disco cheio")

        monkeypatch.setattr("docx.document.Document.save", _falhar_save)

        with pytest.raises(DocumentoError, match="Disco cheio"):
            repo.salvar_template(entrada, {"João Silva": "Nome_Aluno"}, saida)

    def test_rejeita_salvar_quando_caminho_saida_e_o_mesmo_que_entrada(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = criar_docx(tmp_path / "original.docx", ["Aluno João Silva."])

        with pytest.raises(DocumentoError):
            repo.salvar_template(entrada, {"João Silva": "Nome_Aluno"}, entrada)

        assert ler_paragrafos_docx(entrada) == ["Aluno João Silva."]

    def test_nao_corrompe_arquivo_de_saida_existente_se_gravacao_falhar(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        entrada = criar_docx(tmp_path / "base.docx", ["Aluno João Silva."])
        saida_existente = criar_docx(tmp_path / "template.docx", ["Conteúdo íntegro"])

        def _falhar_save_parcial(self_doc: object, caminho_destino: str) -> None:
            Path(caminho_destino).write_bytes(b"lixo-parcial-corrompido")
            raise OSError("Erro de I/O no meio da gravação")

        monkeypatch.setattr("docx.document.Document.save", _falhar_save_parcial)

        with pytest.raises(DocumentoError, match="Erro de I/O"):
            repo.salvar_template(entrada, {"João Silva": "Nome_Aluno"}, saida_existente)

        assert ler_paragrafos_docx(saida_existente) == ["Conteúdo íntegro"]
        assert [p.name for p in tmp_path.iterdir() if p.name not in {"base.docx", "template.docx"}] == []

    def test_preserva_chaves_literais_adjacentes_ao_placeholder_para_renderizacao_docxtpl(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = criar_docx(tmp_path / "chaves_adjacentes.docx", ["Código: {Maria}."])
        saida = tmp_path / "template_chaves.docx"
        renderizado = tmp_path / "renderizado_chaves.docx"

        repo.salvar_template(entrada, {"Maria": "Nome"}, saida)

        doc_renderizado = renderizar_docxtpl(saida, {"Nome": "Ana"}, renderizado)
        assert [p.text for p in doc_renderizado.paragraphs] == ["Código: {Ana}."]

    def test_substitui_trecho_dentro_de_hyperlink_em_paragrafo(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "com_hyperlink.docx"
        saida = tmp_path / "template_hyperlink.docx"
        renderizado = tmp_path / "renderizado_hyperlink.docx"

        doc = Document()
        paragrafo = doc.add_paragraph("Contato: ")
        _adicionar_hyperlink(paragrafo, ["maria@escola.com"])
        doc.save(str(entrada))

        assert repo.ler_docx(entrada) == "Contato: maria@escola.com"

        repo.salvar_template(entrada, {"maria@escola.com": "Email"}, saida)

        assert ler_paragrafos_docx(saida) == ["Contato: {{ Email }}"]
        doc_saida = Document(str(saida))
        assert doc_saida.paragraphs[0]._p.findall(qn("w:hyperlink"))

        doc_renderizado = renderizar_docxtpl(
            saida,
            {"Email": "ana@escola.com"},
            renderizado,
        )
        assert [p.text for p in doc_renderizado.paragraphs] == ["Contato: ana@escola.com"]

    def test_substitui_trecho_dividido_entre_runs_dentro_de_hyperlink(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "hyperlink_multirun.docx"
        saida = tmp_path / "template_hyperlink_multirun.docx"

        doc = Document()
        paragrafo = doc.add_paragraph("Portal: ")
        _adicionar_hyperlink(
            paragrafo,
            ["https://escola.com/", "joao.silva"],
            negrito_primeiro_run=True,
        )
        doc.save(str(entrada))

        repo.salvar_template(
            entrada,
            {"https://escola.com/joao.silva": "Link_Aluno"},
            saida,
        )

        assert ler_paragrafos_docx(saida) == ["Portal: {{ Link_Aluno }}"]
        doc_saida = Document(str(saida))
        hyperlinks = doc_saida.paragraphs[0]._p.findall(qn("w:hyperlink"))
        assert len(hyperlinks) == 1
        runs_hl = hyperlinks[0].findall(qn("w:r"))
        assert runs_hl[0].find(qn("w:rPr")) is not None

    def test_substitui_trecho_abrangendo_run_externo_e_hyperlink(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "hyperlink_fronteira.docx"
        saida = tmp_path / "template_hyperlink_fronteira.docx"

        doc = Document()
        paragrafo = doc.add_paragraph()
        paragrafo.add_run("Aluno: ")
        paragrafo.add_run("João ")
        _adicionar_hyperlink(paragrafo, ["Silva"])
        doc.save(str(entrada))

        repo.salvar_template(entrada, {"João Silva": "Nome_Aluno"}, saida)

        assert ler_paragrafos_docx(saida) == ["Aluno: {{ Nome_Aluno }}"]

    def test_substitui_trecho_em_hyperlink_dentro_de_tabela(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "tabela_hyperlink.docx"
        saida = tmp_path / "template_tabela_hyperlink.docx"
        renderizado = tmp_path / "renderizado_tabela_hyperlink.docx"

        doc = Document()
        tabela = doc.add_table(rows=1, cols=2)
        tabela.cell(0, 0).text = "E-mail"
        paragrafo_celula = tabela.cell(0, 1).paragraphs[0]
        _adicionar_hyperlink(paragrafo_celula, ["contato@empresa.com"])
        doc.save(str(entrada))

        repo.salvar_template(entrada, {"contato@empresa.com": "Email_Contato"}, saida)

        doc_saida = Document(str(saida))
        assert doc_saida.tables[0].cell(0, 1).text == "{{ Email_Contato }}"

        doc_renderizado = renderizar_docxtpl(
            saida,
            {"Email_Contato": "financeiro@cliente.com"},
            renderizado,
        )
        assert doc_renderizado.tables[0].cell(0, 1).text == "financeiro@cliente.com"

    def test_preserva_drawing_no_mesmo_run_ao_substituir_trecho(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "run_com_drawing.docx"
        saida = tmp_path / "template_drawing.docx"

        doc = Document()
        paragrafo = doc.add_paragraph()
        run = paragrafo.add_run("Logo Maria")
        run._r.append(OxmlElement("w:drawing"))
        doc.save(str(entrada))

        repo.salvar_template(entrada, {"Maria": "Nome"}, saida)

        doc_saida = Document(str(saida))
        assert [p.text for p in doc_saida.paragraphs] == ["Logo {{ Nome }}"]
        assert doc_saida.paragraphs[0].runs[0]._r.findall(qn("w:drawing"))

    def test_preserva_quebra_de_pagina_no_mesmo_run_ao_substituir_trecho(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "run_com_quebra.docx"
        saida = tmp_path / "template_quebra.docx"
        renderizado = tmp_path / "renderizado_quebra.docx"

        doc = Document()
        paragrafo = doc.add_paragraph()
        run = paragrafo.add_run("Página 1 ")
        br = OxmlElement("w:br")
        br.set(qn("w:type"), "page")
        run._r.append(br)
        t_final = OxmlElement("w:t")
        t_final.text = "Maria"
        run._r.append(t_final)
        doc.save(str(entrada))

        repo.salvar_template(entrada, {"Maria": "Nome"}, saida)

        doc_saida = Document(str(saida))
        run_saida = doc_saida.paragraphs[0].runs[0]
        assert run_saida.text == "Página 1 {{ Nome }}"
        quebras = run_saida._r.findall(qn("w:br"))
        assert len(quebras) == 1
        assert quebras[0].get(qn("w:type")) == "page"

        doc_renderizado = renderizar_docxtpl(saida, {"Nome": "Ana"}, renderizado)
        assert [p.text for p in doc_renderizado.paragraphs] == ["Página 1 Ana"]
        assert len(doc_renderizado.paragraphs[0].runs[0]._r.findall(qn("w:br"))) == 1

    def test_preserva_tab_no_mesmo_run_entre_dois_trechos_t(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "run_com_tab.docx"
        saida = tmp_path / "template_tab.docx"

        doc = Document()
        paragrafo = doc.add_paragraph()
        run = paragrafo.add_run("Nome:")
        run._r.append(OxmlElement("w:tab"))
        t_valor = OxmlElement("w:t")
        t_valor.text = "Maria Silva"
        run._r.append(t_valor)
        doc.save(str(entrada))

        repo.salvar_template(entrada, {"Maria Silva": "Nome_Aluno"}, saida)

        doc_saida = Document(str(saida))
        run_saida = doc_saida.paragraphs[0].runs[0]
        assert run_saida.text == "Nome:\t{{ Nome_Aluno }}"
        assert len(run_saida._r.findall(qn("w:tab"))) == 1

    def test_preserva_quebra_de_pagina_em_substituicao_entre_multiplos_runs(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "multirun_com_quebra.docx"
        saida = tmp_path / "template_multirun_quebra.docx"

        doc = Document()
        paragrafo = doc.add_paragraph()
        paragrafo.add_run("Aluna Maria ")
        run_meio = paragrafo.add_run("Sil")
        br = OxmlElement("w:br")
        br.set(qn("w:type"), "page")
        run_meio._r.append(br)
        paragrafo.add_run("va fim")
        doc.save(str(entrada))

        repo.salvar_template(entrada, {"Maria Silva": "Nome_Aluno"}, saida)

        doc_saida = Document(str(saida))
        assert [p.text for p in doc_saida.paragraphs] == ["Aluna {{ Nome_Aluno }} fim"]
        quebras_restantes = doc_saida.paragraphs[0]._p.findall(f".//{qn('w:br')}")
        assert len(quebras_restantes) == 1
        assert quebras_restantes[0].get(qn("w:type")) == "page"


class TestCompatibilidadeDocxTplEFixtures:
    def test_gera_template_identico_ao_docx_esperado_das_fixtures(
        self,
        tmp_path: Path,
        cenario_fixture: CenarioFixture,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        saida = tmp_path / "template_gerado.docx"

        repo.salvar_template(
            cenario_fixture.docx_entrada,
            cenario_fixture.mapeamento,
            saida,
        )

        assert ler_paragrafos_docx(saida) == ler_paragrafos_docx(
            cenario_fixture.docx_esperado
        )

    def test_renderiza_template_gerado_com_docxtpl_e_dados_da_planilha(
        self,
        tmp_path: Path,
        cenario_fixture: CenarioFixture,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        template_gerado = tmp_path / "template_gerado.docx"
        dados = repo.ler_planilha(cenario_fixture.xlsx_entrada)

        repo.salvar_template(
            cenario_fixture.docx_entrada,
            cenario_fixture.mapeamento,
            template_gerado,
        )

        contexto = dict(dados.amostras[0])
        doc_renderizado = renderizar_docxtpl(
            template_gerado,
            contexto,
            tmp_path / "renderizado.docx",
        )
        doc_previsto = renderizar_docxtpl(
            cenario_fixture.docx_esperado,
            contexto,
            tmp_path / "previsto_renderizado.docx",
        )

        texto_renderizado = "\n".join(p.text for p in doc_renderizado.paragraphs)
        texto_previsto = "\n".join(p.text for p in doc_previsto.paragraphs)

        assert "{{" not in texto_renderizado and "}}" not in texto_renderizado
        assert texto_renderizado == texto_previsto

    def test_renderiza_template_com_multiplos_runs_e_tabela_via_docxtpl(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "complexo.docx"
        doc = Document()
        paragrafo = doc.add_paragraph()
        paragrafo.add_run("Olá ").bold = True
        paragrafo.add_run("Maria ")
        paragrafo.add_run("Silva")
        paragrafo.add_run(".")

        tabela = doc.add_table(rows=1, cols=2)
        tabela.cell(0, 0).text = "Disciplina"
        tabela.cell(0, 1).text = "Matemática"
        doc.save(str(entrada))

        template_gerado = tmp_path / "template_complexo.docx"
        repo.salvar_template(
            entrada,
            {"Maria Silva": "Nome_Responsavel", "Matemática": "Disciplina"},
            template_gerado,
        )

        doc_renderizado = renderizar_docxtpl(
            template_gerado,
            {"Nome_Responsavel": "Ana Souza", "Disciplina": "História"},
            tmp_path / "complexo_renderizado.docx",
        )

        assert [p.text for p in doc_renderizado.paragraphs] == ["Olá Ana Souza."]
        assert doc_renderizado.tables[0].cell(0, 1).text == "História"

    @pytest.mark.xfail(
        reason=(
            "Bug conhecido no python-docx/docxtpl ao renderizar .docx com relação "
            "officedocument/2006/.../core-properties (LibreOffice): "
            "https://github.com/python-openxml/python-docx/issues/1037"
        ),
        strict=False,
    )
    def test_canario_docxtpl_nao_duplica_core_xml_em_docx_do_libreoffice(
        self,
        tmp_path: Path,
    ) -> None:
        # Canário para monitorar correção upstream no python-docx/docxtpl: se um dia
        # este teste passar (XPASS), o filtro global de warnings em `pytest.ini` pode ser removido.
        rascunho = tmp_path / "rascunho.docx"
        doc = Document()
        doc.core_properties.author = "Secretaria Escolar"
        doc.add_paragraph("Prezada {{ Nome_Responsavel }}.")
        doc.save(str(rascunho))

        template_libreoffice = _reescrever_rels_estilo_libreoffice(
            rascunho,
            tmp_path / "template_libreoffice.docx",
        )
        caminho_renderizado = tmp_path / "renderizado_canario.docx"

        with warnings.catch_warnings(record=True) as avisos:
            warnings.simplefilter("always")
            doc_renderizado = renderizar_docxtpl(
                template_libreoffice,
                {"Nome_Responsavel": "Ana Souza"},
                caminho_renderizado,
            )

        avisos_duplicados = [
            str(aviso.message) for aviso in avisos if "docProps/core.xml" in str(aviso.message)
        ]
        assert avisos_duplicados == []

        with zipfile.ZipFile(caminho_renderizado, "r") as zip_renderizado:
            assert zip_renderizado.namelist().count("docProps/core.xml") == 1

        assert doc_renderizado.core_properties.author == "Secretaria Escolar"
