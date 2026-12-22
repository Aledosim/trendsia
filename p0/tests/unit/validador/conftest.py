"""Fixtures compartilhadas entre os testes unitários do ValidadorMapeamentoJSON."""

import pytest

from gerador_templates.nucleo.validador import ValidadorMapeamentoJSON


@pytest.fixture
def validador() -> ValidadorMapeamentoJSON:
    return ValidadorMapeamentoJSON()
