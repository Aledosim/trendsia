"""Fixtures compartilhadas entre os testes de integração de documentos."""

from pathlib import Path

import pytest

from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from tests.helpers import CenarioFixture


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
