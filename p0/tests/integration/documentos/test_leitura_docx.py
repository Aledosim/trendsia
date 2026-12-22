"""Testes de integração offline para leitura de arquivos .docx."""

from pathlib import Path
import zipfile

import pytest
from docx import Document

from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from gerador_templates.nucleo.erros import DocumentoError
from tests.helpers import CenarioFixture, criar_docx, ler_paragrafos_docx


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

    def test_rejeita_documento_vazio_ou_apenas_espacos(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        caminho = criar_docx(tmp_path / "vazio.docx", ["", "   \t  "])

        with pytest.raises(DocumentoError):
            repo.ler_docx(caminho)
