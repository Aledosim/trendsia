"""Testes de integração offline de compatibilidade com docxtpl e fixtures."""

from pathlib import Path
import warnings
import zipfile

import pytest
from docx import Document

from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from tests.helpers import CenarioFixture, ler_paragrafos_docx, renderizar_docxtpl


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
