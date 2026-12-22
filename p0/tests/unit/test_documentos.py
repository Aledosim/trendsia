"""Testes unitários em memória do adaptador de documentos (contrato e configuração)."""

from typing import Any

import pytest

from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from gerador_templates.nucleo.contratos import RepositorioDocumentos
from gerador_templates.nucleo.erros import DocumentoError, GeradorTemplatesError
from tests.helpers import assert_satisfaz_protocolo


class TestContratoEConfiguracao:
    def test_documento_error_herda_de_gerador_templates_error(self) -> None:
        assert issubclass(DocumentoError, GeradorTemplatesError)

    def test_repositorio_satisfaz_protocolo_e_assinaturas(self) -> None:
        repo = RepositorioDocumentosLocal()
        assert_satisfaz_protocolo(repo, RepositorioDocumentos)

    def test_max_amostras_usa_padrao_seguro(self) -> None:
        repo = RepositorioDocumentosLocal()
        assert repo.max_amostras == 5

    @pytest.mark.parametrize("max_amostras", [1, 3, 10])
    def test_aceita_max_amostras_inteiro_positivo(self, max_amostras: int) -> None:
        repo = RepositorioDocumentosLocal(max_amostras=max_amostras)
        assert repo.max_amostras == max_amostras

    @pytest.mark.parametrize("max_amostras", [True, False, "5", 2.5, None])
    def test_rejeita_max_amostras_tipo_invalido(self, max_amostras: Any) -> None:
        with pytest.raises(TypeError, match="max_amostras"):
            RepositorioDocumentosLocal(max_amostras=max_amostras)

    @pytest.mark.parametrize("max_amostras", [0, -1, -10])
    def test_rejeita_max_amostras_menor_ou_igual_a_zero(self, max_amostras: int) -> None:
        with pytest.raises(ValueError, match="max_amostras"):
            RepositorioDocumentosLocal(max_amostras=max_amostras)
