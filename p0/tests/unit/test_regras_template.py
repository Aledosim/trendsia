"""Testes unitários das regras de domínio compartilhadas em nucleo/regras_template.py."""

from pathlib import Path

import pytest

from gerador_templates.nucleo.erros import DocumentoError
from gerador_templates.nucleo.regras_template import (
    compilar_padrao_mapeamento,
    formatar_placeholder,
    montar_padrao_trecho,
    substituir_trechos_texto,
    trecho_existe_no_texto,
    validar_caminho_saida,
    validar_colunas,
    validar_nome_coluna,
)


class TestValidacaoColunas:
    def test_validar_nome_coluna_aceita_ascii_valido_e_remove_espacos_nas_bordas(self) -> None:
        assert validar_nome_coluna("  Nome_Aluno_2 ") == "Nome_Aluno_2"

    @pytest.mark.parametrize(
        "coluna_invalida",
        ["", "   ", "Nome Aluno", "Responsável", "1Coluna", "class", "true", "self"],
    )
    def test_validar_nome_coluna_rejeita_identificadores_invalidos(
        self,
        coluna_invalida: str,
    ) -> None:
        with pytest.raises(DocumentoError):
            validar_nome_coluna(coluna_invalida)

    def test_validar_colunas_rejeita_duplicatas_e_cabecalho_vazio(self) -> None:
        assert validar_colunas([" Aluno ", "Faltas"]) == ("Aluno", "Faltas")
        with pytest.raises(DocumentoError):
            validar_colunas(["Aluno", " Aluno "])
        with pytest.raises(DocumentoError):
            validar_colunas([])


class TestFormatacaoEBuscaDeTrechos:
    def test_formatar_placeholder_padrao_e_chaves_adjacentes(self) -> None:
        assert formatar_placeholder("Nome") == "{{ Nome }}"
        assert formatar_placeholder("Nome", prefixo_chave=True) == " {{- Nome }}"
        assert formatar_placeholder("Nome", sufixo_chave=True) == "{{ Nome -}} "
        assert (
            formatar_placeholder("Nome", prefixo_chave=True, sufixo_chave=True)
            == " {{- Nome -}} "
        )

    def test_montar_padrao_trecho_e_trecho_existe_no_texto_respeitam_fronteiras(self) -> None:
        padrao = montar_padrao_trecho("Ana")
        assert r"(?<!\w)" in padrao
        assert trecho_existe_no_texto("Ana chegou.", "Ana")
        assert not trecho_existe_no_texto("Banana", "Ana")
        assert not trecho_existe_no_texto("Ca\u0303o fiel.", "Ca\u0303")
        assert not trecho_existe_no_texto("Ca\u0303o fiel.", "Ca")

    def test_compilar_padrao_mapeamento_prioriza_trecho_mais_longo(self) -> None:
        padrao = compilar_padrao_mapeamento(["Silva", "Maria Silva"])
        matches = [m.group(0) for m in padrao.finditer("Prezada Maria Silva e Silva.")]
        assert matches == ["Maria Silva", "Silva"]

    def test_substituir_trechos_texto_aplica_passagem_unica_e_chaves_adjacentes(self) -> None:
        resultado = substituir_trechos_texto(
            "Código: {Maria}, amigo de Maria Silva.",
            {"Maria": "Nome", "Maria Silva": "Responsavel"},
        )
        assert resultado == "Código: { {{- Nome -}} }, amigo de {{ Responsavel }}."


class TestValidacaoCaminhoSaida:
    def test_aceita_caminhos_distintos_quando_saida_nao_e_diretorio(self, tmp_path: Path) -> None:
        entrada = tmp_path / "entrada.docx"
        entrada.write_bytes(b"conteudo")
        saida = tmp_path / "saida.docx"

        validar_caminho_saida(entrada, saida)

    def test_rejeita_saida_igual_a_entrada_ou_diretorio_existente(self, tmp_path: Path) -> None:
        entrada = tmp_path / "entrada.docx"
        entrada.write_bytes(b"conteudo")

        with pytest.raises(DocumentoError):
            validar_caminho_saida(entrada, entrada)

        with pytest.raises(DocumentoError):
            validar_caminho_saida(entrada, tmp_path)
