"""Testes de integração offline para leitura de planilhas .xlsx."""

from datetime import datetime
from pathlib import Path
import re
import zipfile

import openpyxl
import pytest

from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from gerador_templates.nucleo.contratos import DadosPlanilha
from gerador_templates.nucleo.erros import DocumentoError
from tests.helpers import CenarioFixture, criar_xlsx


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


class TestLeituraPlanilha:
    def test_le_fixture_real_xlsx_entrada(
        self,
        cenario_fixture: CenarioFixture,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        dados = repo.ler_planilha(cenario_fixture.xlsx_entrada)

        assert isinstance(dados, DadosPlanilha)
        assert dados.colunas == (
            "Nome_Aluno",
            "Nome_Responsavel",
            "Faltas",
            "Disciplina",
        )
        assert len(dados.amostras) >= 1
        assert set(dados.amostras[0].keys()) == set(dados.colunas)

    def test_le_tipos_variados_e_celulas_vazias_do_xlsx(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        data_referencia = datetime(2026, 9, 15, 0, 0)
        caminho = criar_xlsx(
            tmp_path / "variados.xlsx",
            [
                [" Nome_Cliente ", "Idade", "Valor", "Data_Vencimento", "Ativo"],
                ["Ana Clara", 30, 1250.75, data_referencia, True],
                ["Bruno Lima", None, 0, None, False],
            ],
        )

        dados = repo.ler_planilha(caminho)

        assert dados.colunas == (
            "Nome_Cliente",
            "Idade",
            "Valor",
            "Data_Vencimento",
            "Ativo",
        )
        assert dados.amostras == (
            {
                "Nome_Cliente": "Ana Clara",
                "Idade": 30,
                "Valor": 1250.75,
                "Data_Vencimento": data_referencia,
                "Ativo": True,
            },
            {
                "Nome_Cliente": "Bruno Lima",
                "Idade": None,
                "Valor": 0,
                "Data_Vencimento": None,
                "Ativo": False,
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
            aba_1.append(["Ignorar"])
            aba_1.append(["Valor"])

            aba_2 = workbook.create_sheet("Alunos")
            aba_2.append(["Aluno", "Disciplina"])
            aba_2.append(["Pedro Henrique", "Física"])
            workbook.active = aba_2
            workbook.save(str(caminho))
        finally:
            workbook.close()

        dados = repo.ler_planilha(caminho)

        assert dados.colunas == ("Aluno", "Disciplina")
        assert dados.amostras == ({"Aluno": "Pedro Henrique", "Disciplina": "Física"},)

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
            tmp_path / "formula.xlsx",
            [
                ["Valor", "Dobro"],
                [10, "=A2*2"],
            ],
        )

        dados = repo.ler_planilha(caminho)

        assert dados.amostras == ({"Valor": 10, "Dobro": None},)

    def test_preenche_com_none_linhas_curtas_em_xlsx_sem_tag_dimension(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = _criar_xlsx_sem_dimension(
            tmp_path / "sem_dimension_curto.xlsx",
            [
                ["Aluno", "Faltas", "Observacao"],
                ["Ana", 2],
            ],
        )

        dados = repo.ler_planilha(caminho)

        assert dados.amostras == ({"Aluno": "Ana", "Faltas": 2, "Observacao": None},)

    def test_descarta_colunas_extras_a_direita_em_xlsx_sem_tag_dimension(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = _criar_xlsx_sem_dimension(
            tmp_path / "sem_dimension_largo.xlsx",
            [
                ["Aluno", "Faltas"],
                ["Ana", 2, "extra-fora-da-tabela"],
            ],
        )

        dados = repo.ler_planilha(caminho)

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
