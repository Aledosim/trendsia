"""Configuração compartilhada e fixtures globais da suíte de testes."""

from pathlib import Path
import sys

import pytest

TESTS_DIR = Path(__file__).resolve().parent
PROJECT_DIR = TESTS_DIR.parent

# Garante que `import tests.helpers` funcione independentemente de como o pytest for invocado.
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))


@pytest.fixture
def fixtures_dir() -> Path:
    return TESTS_DIR / "fixtures"
