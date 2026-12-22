"""Fixtures compartilhadas entre os testes unitários do GeradorTemplates."""

import pytest

from tests.unit.gerador.fakes import CenarioEntrada, criar_cenario


@pytest.fixture
def cenario() -> CenarioEntrada:
    return criar_cenario()
