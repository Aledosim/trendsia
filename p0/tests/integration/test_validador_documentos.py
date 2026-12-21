"""Testes de integração offline entre ValidadorMapeamentoJSON, RepositorioDocumentosLocal e docxtpl."""

from dataclasses import dataclass, field
from pathlib import Path

import pytest
from docx import Document

from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from gerador_templates.nucleo.contratos import DadosPlanilha, ExtratorMapeamento
from gerador_templates.nucleo.erros import ValidacaoMapeamentoError
from gerador_templates.nucleo.gerador import GeradorTemplates
from gerador_templates.nucleo.validador import ValidadorMapeamentoJSON
from tests.helpers import (
    assert_satisfaz_protocolo,
    criar_docx,
    criar_xlsx,
    ler_paragrafos_docx,
    renderizar_docxtpl,
)


@dataclass
class FakeExtratorMapeamento:
    """Dublê enxuto de ExtratorMapeamento para testar Gerador + Validador + Documentos reais."""

    respostas: list[str]
    erros_anteriores: list[str | None] = field(default_factory=list)

    def extrair(
        self,
        texto_base: str,
        dados_planilha: DadosPlanilha,
        erro_anterior: str | None = None,
    ) -> str:
        _ = (texto_base, dados_planilha)
        self.erros_anteriores.append(erro_anterior)
        if not self.respostas:
            raise AssertionError("FakeExtratorMapeamento chamado sem respostas disponíveis.")
        return self.respostas.pop(0)


@pytest.fixture
def repo() -> RepositorioDocumentosLocal:
    return RepositorioDocumentosLocal()


@pytest.fixture
def validador() -> ValidadorMapeamentoJSON:
    return ValidadorMapeamentoJSON()


class TestSimetriaEstruturasDocxEPlanilhaReais:
    def test_valida_e_gera_template_identico_a_fixture_e2e_renderizando_primeira_linha(
        self,
        tmp_path: Path,
        fixtures_dir: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        docx_entrada = fixtures_dir / "bilhete_base.docx"
        xlsx_entrada = fixtures_dir / "dados_alunos.xlsx"
        docx_esperado = fixtures_dir / "docx_esperado.docx"
        docx_saida = tmp_path / "template_bilhete.docx"

        texto_base = repo.ler_docx(docx_entrada)
        dados = repo.ler_planilha(xlsx_entrada)
        resposta_llm = (
            "<think>Identificando dados variáveis do bilhete escolar...</think>\n"
            "```json\n"
            "{\n"
            '  "Maria Silva": "Nome_Responsavel",\n'
            '  "João Silva": "Nome_Aluno",\n'
            '  "5": "Faltas",\n'
            '  "Matemática": "Disciplina"\n'
            "}\n"
            "```"
        )

        mapeamento = validador.validar(resposta_llm, texto_base, dados.colunas)
        repo.salvar_template(docx_entrada, mapeamento, docx_saida)

        assert ler_paragrafos_docx(docx_saida) == ler_paragrafos_docx(docx_esperado)

        doc_renderizado = renderizar_docxtpl(
            caminho_template=docx_saida,
            contexto=dados.amostras[0],
            caminho_destino=tmp_path / "bilhete_renderizado.docx",
        )
        doc_previsto = renderizar_docxtpl(
            caminho_template=docx_esperado,
            contexto=dados.amostras[0],
            caminho_destino=tmp_path / "bilhete_previsto.docx",
        )
        texto_renderizado = "\n".join(p.text for p in doc_renderizado.paragraphs)
        texto_previsto = "\n".join(p.text for p in doc_previsto.paragraphs)
        assert "{{" not in texto_renderizado and "}}" not in texto_renderizado
        assert texto_renderizado == texto_previsto

    def test_valida_e_substitui_trecho_dividido_em_multiplos_runs_preservando_formatacao(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        docx_entrada = tmp_path / "multiplos_runs.docx"
        doc = Document()
        paragrafo = doc.add_paragraph()
        paragrafo.add_run("Prezada ")
        run_negrito = paragrafo.add_run("Maria ")
        run_negrito.bold = True
        run_italico = paragrafo.add_run("Sil")
        run_italico.italic = True
        paragrafo.add_run("va, valor ")
        paragrafo.add_run("R$ ")
        paragrafo.add_run("480,00.")
        doc.save(str(docx_entrada))

        xlsx_entrada = criar_xlsx(
            tmp_path / "cobrancas.xlsx",
            [
                ["Nome_Responsavel", "Valor"],
                ["Helena Castro", "R$ 510,00"],
            ],
        )
        docx_saida = tmp_path / "template_runs.docx"

        texto_base = repo.ler_docx(docx_entrada)
        dados = repo.ler_planilha(xlsx_entrada)
        mapeamento = validador.validar(
            '{"Maria Silva": "Nome_Responsavel", "R$ 480,00": "Valor"}',
            texto_base,
            dados.colunas,
        )
        repo.salvar_template(docx_entrada, mapeamento, docx_saida)

        doc_template = Document(str(docx_saida))
        assert doc_template.paragraphs[0].text == (
            "Prezada {{ Nome_Responsavel }}, valor {{ Valor }}."
        )
        runs_placeholder = [
            run for run in doc_template.paragraphs[0].runs if "{{ Nome_Responsavel }}" in run.text
        ]
        assert len(runs_placeholder) == 1
        assert runs_placeholder[0].bold is True

        doc_renderizado = renderizar_docxtpl(
            caminho_template=docx_saida,
            contexto=dados.amostras[0],
            caminho_destino=tmp_path / "cobranca_helena.docx",
        )
        assert [p.text for p in doc_renderizado.paragraphs] == [
            "Prezada Helena Castro, valor R$ 510,00."
        ]

    def test_valida_e_substitui_trechos_em_tabelas_celulas_mescladas_e_subtabelas(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        docx_entrada = tmp_path / "contrato_tabela.docx"
        doc = Document()
        doc.add_paragraph("Resumo do Contrato CTR-900")
        tabela = doc.add_table(rows=3, cols=2)
        celula_mesclada = tabela.cell(0, 0).merge(tabela.cell(0, 1))
        celula_mesclada.text = "Cliente: Empresa Alpha"
        tabela.cell(1, 0).text = "Valor Mensal"
        tabela.cell(1, 1).text = "R$ 1.200,00"
        celula_aninhada = tabela.cell(2, 0).merge(tabela.cell(2, 1))
        celula_aninhada.text = "Responsáveis"
        subtabela = celula_aninhada.add_table(rows=1, cols=1)
        subtabela.cell(0, 0).text = "Gestor: Bruno Lima"
        doc.save(str(docx_entrada))

        xlsx_entrada = criar_xlsx(
            tmp_path / "contratos.xlsx",
            [
                ["Numero_Contrato", "Cliente", "Valor", "Gestor"],
                ["CTR-901", "Empresa Beta", "R$ 2.500,00", "Carla Souza"],
            ],
        )
        docx_saida = tmp_path / "template_contrato.docx"

        texto_base = repo.ler_docx(docx_entrada)
        dados = repo.ler_planilha(xlsx_entrada)
        resposta_llm = (
            "```json\n"
            "{\n"
            '  "CTR-900": "Numero_Contrato",\n'
            '  "Empresa Alpha": "Cliente",\n'
            '  "R$ 1.200,00": "Valor",\n'
            '  "Bruno Lima": "Gestor"\n'
            "}\n"
            "```"
        )

        mapeamento = validador.validar(resposta_llm, texto_base, dados.colunas)
        repo.salvar_template(docx_entrada, mapeamento, docx_saida)

        caminho_renderizado = tmp_path / "contrato_beta.docx"
        renderizar_docxtpl(
            caminho_template=docx_saida,
            contexto=dados.amostras[0],
            caminho_destino=caminho_renderizado,
        )
        texto_renderizado = repo.ler_docx(caminho_renderizado)
        assert "{{" not in texto_renderizado and "}}" not in texto_renderizado
        for valor_original in ("CTR-900", "Empresa Alpha", "R$ 1.200,00", "Bruno Lima"):
            assert valor_original not in texto_renderizado
        assert "Resumo do Contrato CTR-901" in texto_renderizado
        assert "Cliente: Empresa Beta" in texto_renderizado
        assert "R$ 2.500,00" in texto_renderizado
        assert "Gestor: Carla Souza" in texto_renderizado

    def test_normaliza_espacos_em_cabecalho_xlsx_e_json_da_llm_ate_renderizacao_docxtpl(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        docx_entrada = criar_docx(
            tmp_path / "matricula_base.docx",
            ["Aluno João Silva matriculado em Matemática."],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "matriculas.xlsx",
            [
                ["  Nome_Aluno  ", "\tDisciplina\n"],
                ["Eduardo Nunes", "Física"],
            ],
        )
        docx_saida = tmp_path / "template_matricula.docx"

        texto_base = repo.ler_docx(docx_entrada)
        dados = repo.ler_planilha(xlsx_entrada)
        mapeamento = validador.validar(
            '{"João Silva": " Nome_Aluno\\t", "Matemática": "  Disciplina "}',
            texto_base,
            dados.colunas,
        )
        repo.salvar_template(docx_entrada, mapeamento, docx_saida)

        assert ler_paragrafos_docx(docx_saida) == [
            "Aluno {{ Nome_Aluno }} matriculado em {{ Disciplina }}."
        ]
        doc_renderizado = renderizar_docxtpl(
            caminho_template=docx_saida,
            contexto=dados.amostras[0],
            caminho_destino=tmp_path / "matricula_eduardo.docx",
        )
        assert [p.text for p in doc_renderizado.paragraphs] == [
            "Aluno Eduardo Nunes matriculado em Física."
        ]

    def test_permite_multiplos_trechos_para_mesma_coluna_substituindo_ambos_no_docx_real(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        docx_entrada = criar_docx(
            tmp_path / "confirmacao.docx",
            ["Prezado João Silva, confirmamos a matrícula de João no semestre."],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "alunos.xlsx",
            [
                ["Nome_Aluno"],
                ["Carlos Eduardo"],
            ],
        )
        docx_saida = tmp_path / "template_confirmacao.docx"

        texto_base = repo.ler_docx(docx_entrada)
        dados = repo.ler_planilha(xlsx_entrada)
        # O trecho menor vem antes do maior no JSON para garantir que a validação e a
        # ordenação por comprimento em salvar_template operem juntas sem sobra parcial.
        mapeamento = validador.validar(
            '{"João": "Nome_Aluno", "João Silva": "Nome_Aluno"}',
            texto_base,
            dados.colunas,
        )
        repo.salvar_template(docx_entrada, mapeamento, docx_saida)

        assert ler_paragrafos_docx(docx_saida) == [
            "Prezado {{ Nome_Aluno }}, confirmamos a matrícula de {{ Nome_Aluno }} no semestre."
        ]
        doc_renderizado = renderizar_docxtpl(
            caminho_template=docx_saida,
            contexto=dados.amostras[0],
            caminho_destino=tmp_path / "confirmacao_carlos.docx",
        )
        assert [p.text for p in doc_renderizado.paragraphs] == [
            "Prezado Carlos Eduardo, confirmamos a matrícula de Carlos Eduardo no semestre."
        ]

    def test_substitui_em_passagem_unica_sem_cascata_ate_renderizacao_docxtpl(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        docx_entrada = criar_docx(
            tmp_path / "sem_cascata.docx",
            ["Olá Maria, veja o Nome abaixo."],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "dados.xlsx",
            [
                ["Nome", "Titulo"],
                ["Clara", "Certificado"],
            ],
        )
        docx_saida = tmp_path / "template_sem_cascata.docx"

        texto_base = repo.ler_docx(docx_entrada)
        dados = repo.ler_planilha(xlsx_entrada)
        mapeamento = validador.validar(
            '{"Maria": "Nome", "Nome": "Titulo"}',
            texto_base,
            dados.colunas,
        )
        repo.salvar_template(docx_entrada, mapeamento, docx_saida)

        assert ler_paragrafos_docx(docx_saida) == [
            "Olá {{ Nome }}, veja o {{ Titulo }} abaixo."
        ]
        doc_renderizado = renderizar_docxtpl(
            caminho_template=docx_saida,
            contexto=dados.amostras[0],
            caminho_destino=tmp_path / "renderizado_sem_cascata.docx",
        )
        assert [p.text for p in doc_renderizado.paragraphs] == [
            "Olá Clara, veja o Certificado abaixo."
        ]


class TestProtecaoDeFronteiraAntesDeSalvarTemplate:
    def test_bloqueia_trecho_atravessando_paragrafos_do_corpo_unidos_por_ler_docx(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        docx_entrada = criar_docx(
            tmp_path / "dois_paragrafos.docx",
            ["Prezada Maria Silva", "Assunto: Aviso Escolar"],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "dados.xlsx",
            [["Responsavel"], ["Ana Souza"]],
        )

        texto_base = repo.ler_docx(docx_entrada)
        dados = repo.ler_planilha(xlsx_entrada)
        assert "Maria Silva\nAssunto" in texto_base

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(
                '{"Maria Silva\\nAssunto": "Responsavel"}',
                texto_base,
                dados.colunas,
            )

    def test_bloqueia_trecho_atravessando_celulas_de_tabela_unidas_por_ler_docx(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        docx_entrada = tmp_path / "tabela_duas_celulas.docx"
        doc = Document()
        tabela = doc.add_table(rows=1, cols=2)
        tabela.cell(0, 0).text = "Aluno"
        tabela.cell(0, 1).text = "João Silva"
        doc.save(str(docx_entrada))

        xlsx_entrada = criar_xlsx(
            tmp_path / "dados.xlsx",
            [["Nome_Aluno"], ["Carlos Souza"]],
        )

        texto_base = repo.ler_docx(docx_entrada)
        dados = repo.ler_planilha(xlsx_entrada)
        assert texto_base == "Aluno\nJoão Silva"

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(
                '{"Aluno\\nJoão Silva": "Nome_Aluno"}',
                texto_base,
                dados.colunas,
            )

    @pytest.mark.parametrize(
        "resposta_subpalavra",
        [
            '{"5": "Numero_Cota"}',
            '{"Ana": "Cargo"}',
        ],
    )
    def test_bloqueia_subpalavra_que_geraria_template_docx_sem_nenhum_placeholder(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
        resposta_subpalavra: str,
    ) -> None:
        docx_entrada = criar_docx(
            tmp_path / "subpalavras.docx",
            ["Aviso do bloco 15 para o cargo de Analista."],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "dados.xlsx",
            [
                ["Numero_Cota", "Cargo"],
                [8, "Coordenadora"],
            ],
        )

        texto_base = repo.ler_docx(docx_entrada)
        dados = repo.ler_planilha(xlsx_entrada)
        assert "5" in texto_base and "Ana" in texto_base

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta_subpalavra, texto_base, dados.colunas)


class TestOrquestracaoComGeradorEDocumentosReais:
    """Exercita GeradorTemplates + RepositorioDocumentosLocal + ValidadorMapeamentoJSON sem acoplamento a prompts.py."""

    def test_gerador_recupera_de_erro_real_do_validador_e_grava_template_renderizavel(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        docx_entrada = criar_docx(
            tmp_path / "declaracao.docx",
            ["Declaramos que Gustavo Barros concluiu 40 horas."],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "participantes.xlsx",
            [
                ["Participante", "Carga_Horaria"],
                ["Camila Moura", 60],
            ],
        )
        docx_saida = tmp_path / "template_declaracao.docx"

        extrator = FakeExtratorMapeamento(
            respostas=[
                '{"Gustavo Barros": "Nome_Participante", "40": "Carga_Horaria"}',
                (
                    "<think>Corrigindo o nome da coluna...</think>\n"
                    "```json\n"
                    '{"Gustavo Barros": "Participante", "40": "Carga_Horaria"}\n'
                    "```"
                ),
            ]
        )
        assert_satisfaz_protocolo(extrator, ExtratorMapeamento)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=3,
        )

        resultado = gerador.gerar(docx_entrada, xlsx_entrada, docx_saida)

        assert len(extrator.erros_anteriores) == 2
        assert extrator.erros_anteriores[0] is None
        assert extrator.erros_anteriores[1] is not None
        assert "Nome_Participante" in extrator.erros_anteriores[1]
        assert "Participante" in extrator.erros_anteriores[1]
        assert resultado.tentativas_utilizadas == 2
        assert docx_saida.is_file()

        doc_renderizado = renderizar_docxtpl(
            caminho_template=docx_saida,
            contexto={"Participante": "Camila Moura", "Carga_Horaria": 60},
            caminho_destino=tmp_path / "declaracao_camila.docx",
        )
        assert [p.text for p in doc_renderizado.paragraphs] == [
            "Declaramos que Camila Moura concluiu 60 horas."
        ]

    def test_gerador_aborta_sem_criar_docx_quando_validador_rejeita_subpalavra_em_todas_tentativas(
        self,
        tmp_path: Path,
        repo: RepositorioDocumentosLocal,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        docx_entrada = criar_docx(
            tmp_path / "aviso_bloco.docx",
            ["Aviso geral do bloco 15."],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "cotas.xlsx",
            [
                ["Numero_Cota"],
                [8],
            ],
        )
        docx_saida = tmp_path / "template_nao_deve_existir.docx"
        extrator = FakeExtratorMapeamento(
            respostas=[
                '{"5": "Numero_Cota"}',
                '{"5": "Numero_Cota"}',
            ]
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=2,
        )

        with pytest.raises(ValidacaoMapeamentoError):
            gerador.gerar(docx_entrada, xlsx_entrada, docx_saida)

        assert len(extrator.erros_anteriores) == 2
        assert extrator.erros_anteriores[0] is None
        assert extrator.erros_anteriores[1] is not None
        assert "5" in extrator.erros_anteriores[1]
        assert not docx_saida.exists()
