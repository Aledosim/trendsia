"""Testes unitários em memória do adaptador de documentos (contrato e configuração)."""

from pathlib import Path
from typing import Any

import openpyxl
import pytest

from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from gerador_templates.nucleo.contratos import RepositorioDocumentos
from gerador_templates.nucleo.erros import DocumentoError, GeradorTemplatesError
from tests.helpers import assert_satisfaz_protocolo


class _FakeWorkbook:
    def __init__(self, active: object) -> None:
        self.active = active
        self.fechado = False

    def close(self) -> None:
        self.fechado = True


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


class TestValidacaoAbaPlanilha:
    def test_rejeita_planilha_sem_aba_ativa(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        caminho = tmp_path / "sem_aba_ativa.xlsx"
        caminho.touch()
        fake_wb = _FakeWorkbook(active=None)
        monkeypatch.setattr(
            "gerador_templates.infra.documentos.openpyxl.load_workbook",
            lambda *_args, **_kwargs: fake_wb,
        )

        with pytest.raises(DocumentoError, match="não possui aba ativa"):
            RepositorioDocumentosLocal().ler_planilha(caminho)

        assert fake_wb.fechado is True

    @pytest.mark.parametrize("usar_chartsheet", [True, False])
    def test_rejeita_planilha_com_aba_ativa_nao_tabular(
        self,
        usar_chartsheet: bool,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        caminho = tmp_path / "aba_nao_tabular.xlsx"
        caminho.touch()
        aba_invalida: object = (
            openpyxl.Workbook().create_chartsheet("Grafico")
            if usar_chartsheet
            else object()
        )
        fake_wb = _FakeWorkbook(active=aba_invalida)
        monkeypatch.setattr(
            "gerador_templates.infra.documentos.openpyxl.load_workbook",
            lambda *_args, **_kwargs: fake_wb,
        )

        with pytest.raises(DocumentoError, match="não é uma tabela de dados"):
            RepositorioDocumentosLocal().ler_planilha(caminho)

        assert fake_wb.fechado is True
