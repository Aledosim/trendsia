"""Testes de integração offline para substituição de trechos e gravação de templates .docx."""

from pathlib import Path

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from gerador_templates.nucleo.erros import DocumentoError
from tests.helpers import criar_docx, ler_paragrafos_docx, renderizar_docxtpl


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


class TestSubstituicaoEstruturasDocx:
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

    def test_remove_tab_intermediario_quando_match_atravessa_no_especial(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "match_atravessa_tab.docx"
        saida = tmp_path / "template_atravessa_tab.docx"

        doc = Document()
        paragrafo = doc.add_paragraph()
        run = paragrafo.add_run("Maria")
        run._r.append(OxmlElement("w:tab"))
        t_final = OxmlElement("w:t")
        t_final.text = "Silva"
        run._r.append(t_final)
        doc.save(str(entrada))

        repo.salvar_template(entrada, {"Maria\tSilva": "Nome_Aluno"}, saida)

        doc_saida = Document(str(saida))
        run_saida = doc_saida.paragraphs[0].runs[0]
        assert [p.text for p in doc_saida.paragraphs] == ["{{ Nome_Aluno }}"]
        assert run_saida._r.findall(qn("w:tab")) == []

    def test_converte_tab_inicial_em_w_t_quando_match_inicia_no_no_especial(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
    ) -> None:
        entrada = tmp_path / "match_inicia_tab.docx"
        saida = tmp_path / "template_inicia_tab.docx"

        doc = Document()
        paragrafo = doc.add_paragraph()
        run = paragrafo.add_run("Aluna:")
        run._r.append(OxmlElement("w:tab"))
        t_final = OxmlElement("w:t")
        t_final.text = "Maria"
        run._r.append(t_final)
        doc.save(str(entrada))

        repo.salvar_template(entrada, {"\tMaria": "Nome_Aluno"}, saida)

        doc_saida = Document(str(saida))
        run_saida = doc_saida.paragraphs[0].runs[0]
        assert [p.text for p in doc_saida.paragraphs] == ["Aluna:{{ Nome_Aluno }}"]
        assert run_saida._r.findall(qn("w:tab")) == []


class TestGravacaoEErrosSaida:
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
            repo.salvar_template(tmp_path, {"João": "Nome"}, tmp_path / "saida.docx")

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
