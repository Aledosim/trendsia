"""Testes de integração real contra a LLM configurada no .env."""

from pathlib import Path

import pytest

from gerador_templates.infra.config import carregar_configuracao_llm
from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from gerador_templates.infra.openai_client import OpenAILLMClient
from gerador_templates.nucleo.gerador import GeradorTemplates
from gerador_templates.nucleo.prompts import ExtratorMapeamentoLLM
from gerador_templates.nucleo.validador import ValidadorMapeamentoJSON
from tests.helpers import CenarioFixture, ler_paragrafos_docx, renderizar_docxtpl


def obter_cenarios_fixture(fixtures_dir: Path) -> list[CenarioFixture]:
    """Retorna os cenários de arquivo usados nos testes contra a LLM real."""
    return [
        CenarioFixture(
            docx_entrada=fixtures_dir / "bilhete_base.docx",
            xlsx_entrada=fixtures_dir / "dados_alunos.xlsx",
            docx_esperado=fixtures_dir / "docx_esperado.docx",
            mapeamento={
                "Maria Silva": "Nome_Responsavel",
                "João Silva": "Nome_Aluno",
                "5": "Faltas",
                "Matemática": "Disciplina",
            },
        ),
    ]


@pytest.fixture
def cenarios_fixture(fixtures_dir: Path) -> list[CenarioFixture]:
    """Lista de cenários disponíveis para os testes de integração com a LLM real."""
    return obter_cenarios_fixture(fixtures_dir)


@pytest.mark.llm
def test_openai_llm_client_responde_na_llm_real() -> None:
    config = carregar_configuracao_llm()

    with OpenAILLMClient(
        base_url=config.base_url,
        api_key=config.api_key,
        model=config.model,
        timeout=config.timeout,
        verify_ssl=config.verify_ssl,
        reasoning_effort=config.reasoning_effort,
    ) as client:
        resposta = client.completar(
            system_prompt="Responda de forma extremamente breve.",
            user_prompt="Responda apenas com a palavra: OK",
        )

    assert isinstance(resposta, str)
    assert resposta.strip() != ""


@pytest.mark.llm
def test_gerador_templates_gera_template_na_llm_real(
    tmp_path: Path,
    cenarios_fixture: list[CenarioFixture],
) -> None:
    config = carregar_configuracao_llm()
    repositorio = RepositorioDocumentosLocal()

    with OpenAILLMClient(
        base_url=config.base_url,
        api_key=config.api_key,
        model=config.model,
        timeout=config.timeout,
        verify_ssl=config.verify_ssl,
        reasoning_effort=config.reasoning_effort or "none",
    ) as client:
        gerador = GeradorTemplates(
            documentos=repositorio,
            extrator=ExtratorMapeamentoLLM(llm_client=client),
            validador=ValidadorMapeamentoJSON(),
            max_tentativas=3,
        )

        for indice, cenario in enumerate(cenarios_fixture):
            docx_saida = tmp_path / f"template_gerado_{indice}.docx"
            resultado = gerador.gerar(
                cenario.docx_entrada,
                cenario.xlsx_entrada,
                docx_saida,
            )

            assert docx_saida.is_file()
            assert resultado.caminho_saida == docx_saida
            assert 1 <= resultado.tentativas_utilizadas <= 3
            assert ler_paragrafos_docx(docx_saida) == ler_paragrafos_docx(
                cenario.docx_esperado
            )

            dados = repositorio.ler_planilha(cenario.xlsx_entrada)
            doc_renderizado = renderizar_docxtpl(
                docx_saida,
                dados.amostras[0],
                tmp_path / f"renderizado_llm_{indice}.docx",
            )
            doc_esperado = renderizar_docxtpl(
                cenario.docx_esperado,
                dados.amostras[0],
                tmp_path / f"renderizado_esperado_{indice}.docx",
            )
            assert [p.text for p in doc_renderizado.paragraphs] == [
                p.text for p in doc_esperado.paragraphs
            ]
