"""Testes unitários das regras de domínio compartilhadas em nucleo/regras_template.py."""

import keyword
from pathlib import Path
from typing import Any

import pytest

from gerador_templates.nucleo.erros import DocumentoError
from gerador_templates.nucleo.regras_template import (
    compilar_padrao_mapeamento,
    formatar_placeholder,
    formatar_placeholder_match,
    montar_padrao_trecho,
    preparar_mapeamento_substituicao,
    substituir_trechos_texto,
    trecho_existe_no_texto,
    validar_caminho_saida,
    validar_colunas,
    validar_nome_coluna,
)


class TestValidacaoColunas:
    def test_validar_nome_coluna_aceita_ascii_valido_e_remove_espacos_nas_bordas(self) -> None:
        assert validar_nome_coluna("  Nome_Aluno_2 ") == "Nome_Aluno_2"

    def test_aceita_identificadores_validos_e_remove_espacos_nas_extremidades(self) -> None:
        colunas = validar_colunas([" Nome_Aluno ", "\tDisciplina_2\n", "_Codigo"])
        assert colunas == ("Nome_Aluno", "Disciplina_2", "_Codigo")

    def test_rejeita_lista_de_colunas_vazia(self) -> None:
        with pytest.raises(DocumentoError):
            validar_colunas([])

    @pytest.mark.parametrize("cabecalho_vazio", [None, "", "   ", "\t\n"])
    def test_rejeita_cabecalho_com_celula_vazia(self, cabecalho_vazio: object) -> None:
        with pytest.raises(DocumentoError):
            validar_colunas(["Nome_Aluno", cabecalho_vazio, "Disciplina"])

    @pytest.mark.parametrize("valor_nao_texto", [123, 4.5, True, False])
    def test_rejeita_cabecalho_com_valor_nao_textual(self, valor_nao_texto: object) -> None:
        with pytest.raises(DocumentoError):
            validar_colunas([valor_nao_texto, "Disciplina"])

    @pytest.mark.parametrize(
        "coluna_invalida",
        ["Nome Participante", "Nome\tAluno", "Nome\nAluno"],
    )
    def test_rejeita_coluna_com_espacos_internos(self, coluna_invalida: str) -> None:
        with pytest.raises(DocumentoError):
            validar_colunas([coluna_invalida, "Disciplina"])

    def test_rejeita_colunas_duplicadas_inclusive_apos_strip(self) -> None:
        with pytest.raises(DocumentoError):
            validar_colunas(["Aluno", " Aluno "])

    @pytest.mark.parametrize(
        "identificador_invalido",
        ["Nome-Aluno", "1Coluna", "Valor(R$)", "col.nome", "email@dominio"],
    )
    def test_rejeita_coluna_que_nao_e_identificador_valido(
        self,
        identificador_invalido: str,
    ) -> None:
        with pytest.raises(DocumentoError):
            validar_colunas([identificador_invalido, "Disciplina"])

    @pytest.mark.parametrize(
        "coluna_nao_ascii",
        ["Responsável", "Número_Matrícula", "Situação", "Mês", "Аluno"],
    )
    def test_rejeita_coluna_com_caracteres_nao_ascii(
        self,
        coluna_nao_ascii: str,
    ) -> None:
        with pytest.raises(DocumentoError):
            validar_colunas([coluna_nao_ascii, "Disciplina"])

    @pytest.mark.parametrize(
        "palavra_reservada",
        [*keyword.kwlist, "true", "false", "none", "self"],
    )
    def test_rejeita_coluna_com_palavra_reservada_python_ou_jinja(
        self,
        palavra_reservada: str,
    ) -> None:
        with pytest.raises(DocumentoError):
            validar_colunas([palavra_reservada, "Disciplina"])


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
        assert not trecho_existe_no_texto("texto", "")

    def test_compilar_padrao_mapeamento_prioriza_trecho_mais_longo(self) -> None:
        padrao = compilar_padrao_mapeamento(["Silva", "Maria Silva"])
        matches = [m.group(0) for m in padrao.finditer("Prezada Maria Silva e Silva.")]
        assert matches == ["Maria Silva", "Silva"]

    def test_formatar_placeholder_match_detecta_chaves_adjacentes_no_texto(self) -> None:
        padrao, mapeamento = preparar_mapeamento_substituicao(
            {"Maria": " Nome_Aluno\t", "Maria Silva": "Responsavel"}
        )
        assert mapeamento == {"Maria": "Nome_Aluno", "Maria Silva": "Responsavel"}

        texto = "{Maria} e Maria Silva"
        matches = list(padrao.finditer(texto))
        placeholders = [formatar_placeholder_match(texto, match, mapeamento) for match in matches]
        assert placeholders == [" {{- Nome_Aluno -}} ", "{{ Responsavel }}"]


class TestSubstituicaoTextoPura:
    def test_substitui_campos_basicos(self) -> None:
        texto = "Prezada Maria Silva, o aluno João Silva teve 5 faltas."
        resultado = substituir_trechos_texto(
            texto,
            {
                "Maria Silva": "Nome_Responsavel",
                "João Silva": "Nome_Aluno",
                "5": "Faltas",
            },
        )
        assert resultado == (
            "Prezada {{ Nome_Responsavel }}, o aluno {{ Nome_Aluno }} teve {{ Faltas }} faltas."
        )

    def test_ordena_por_comprimento_decrescente_para_trechos_sobrepostos(self) -> None:
        resultado = substituir_trechos_texto(
            "Prezada Maria Silva, assinatura de Silva.",
            {
                "Silva": "Sobrenome",
                "Maria Silva": "Nome_Completo",
            },
        )
        assert resultado == "Prezada {{ Nome_Completo }}, assinatura de {{ Sobrenome }}."

    def test_respeita_fronteiras_de_palavra_evitando_substituicao_parcial(self) -> None:
        resultado = substituir_trechos_texto(
            "Cota 5 do bloco 15 e lote 50. Ana comeu banana como analista; Ana confirmou.",
            {"5": "Cota", "Ana": "Nome"},
        )
        assert resultado == (
            "Cota {{ Cota }} do bloco 15 e lote 50. "
            "{{ Nome }} comeu banana como analista; {{ Nome }} confirmou."
        )

    @pytest.mark.parametrize(
        ("texto", "mapeamento", "esperado"),
        [
            (
                "Desconto de 15% à vista e 5% no boleto.",
                {"5%": "Desconto"},
                "Desconto de 15% à vista e {{ Desconto }} no boleto.",
            ),
            (
                "Meta -50 ajustada para -5 hoje.",
                {"-5": "Delta"},
                "Meta -50 ajustada para {{ Delta }} hoje.",
            ),
        ],
    )
    def test_respeita_fronteira_de_palavra_em_trecho_com_ponta_nao_alfanumerica(
        self,
        texto: str,
        mapeamento: dict[str, str],
        esperado: str,
    ) -> None:
        assert substituir_trechos_texto(texto, mapeamento) == esperado

    @pytest.mark.parametrize(
        ("texto_nfd", "trecho_nfd"),
        [
            ("Ca\u0303o fiel.", "Ca\u0303"),
            ("Ca\u0303o fiel.", "Ca"),
        ],
    )
    def test_nao_substitui_subpalavra_em_texto_nfd_com_marca_combinante(
        self,
        texto_nfd: str,
        trecho_nfd: str,
    ) -> None:
        assert substituir_trechos_texto(texto_nfd, {trecho_nfd: "Animal"}) == texto_nfd

    def test_substitui_trechos_com_moeda_data_percentual_acentos_e_metacaracteres_regex(
        self,
    ) -> None:
        resultado = substituir_trechos_texto(
            (
                "Valor R$ 1.250,00 (líquido) com 5% até 10/08/2026 "
                "na turma C++ [A+B] para João/Maria."
            ),
            {
                "R$ 1.250,00 (líquido)": "Valor",
                "5%": "Desconto",
                "10/08/2026": "Vencimento",
                "C++": "Curso",
                "[A+B]": "Turma",
                "João": "Aluno_1",
                "Maria": "Aluno_2",
            },
        )
        assert resultado == (
            "Valor {{ Valor }} com {{ Desconto }} até {{ Vencimento }} "
            "na turma {{ Curso }} {{ Turma }} para {{ Aluno_1 }}/{{ Aluno_2 }}."
        )

    def test_substituicao_em_passagem_unica_sem_cascata(self) -> None:
        resultado = substituir_trechos_texto(
            "Olá Maria, veja o Nome abaixo.",
            {"Maria": "Nome", "Nome": "Titulo"},
        )
        assert resultado == "Olá {{ Nome }}, veja o {{ Titulo }} abaixo."

    def test_substitui_trechos_texto_aplica_chaves_adjacentes(self) -> None:
        resultado = substituir_trechos_texto(
            "Código: {Maria}, amigo de Maria Silva.",
            {"Maria": "Nome", "Maria Silva": "Responsavel"},
        )
        assert resultado == "Código: { {{- Nome -}} }, amigo de {{ Responsavel }}."

    def test_substitui_multiplas_ocorrencias_e_preserva_texto_sem_correspondencia(self) -> None:
        resultado = substituir_trechos_texto(
            "Aluno João Silva compareceu; João Silva assinou.",
            {"João Silva": "Aluno", "Ausente": "Outro"},
        )
        assert resultado == "Aluno {{ Aluno }} compareceu; {{ Aluno }} assinou."

    def test_substituicao_e_sensivel_a_maiusculas_e_minusculas(self) -> None:
        resultado = substituir_trechos_texto(
            "Prezada maria silva, Maria Silva confirmou.",
            {"Maria Silva": "Nome_Responsavel"},
        )
        assert resultado == "Prezada maria silva, {{ Nome_Responsavel }} confirmou."

    def test_preserva_texto_vazio(self) -> None:
        assert substituir_trechos_texto("", {"João": "Aluno"}) == ""

    def test_rejeita_mapeamento_vazio(self) -> None:
        with pytest.raises(DocumentoError):
            substituir_trechos_texto("Texto qualquer", {})

    @pytest.mark.parametrize("trecho_invalido", ["", "   "])
    def test_rejeita_trecho_vazio_ou_em_branco_no_mapeamento(
        self,
        trecho_invalido: str,
    ) -> None:
        with pytest.raises(DocumentoError):
            substituir_trechos_texto("Texto qualquer", {trecho_invalido: "Coluna"})

    @pytest.mark.parametrize("trecho_nao_texto", [123, None, True])
    def test_rejeita_trecho_nao_textual_no_mapeamento(
        self,
        trecho_nao_texto: Any,
    ) -> None:
        with pytest.raises(DocumentoError):
            substituir_trechos_texto("Texto 123", {trecho_nao_texto: "Coluna"})

    @pytest.mark.parametrize(
        "coluna_invalida",
        ["", "Nome Coluna", "1Coluna", "class", "Responsável"],
    )
    def test_rejeita_coluna_invalida_no_mapeamento(self, coluna_invalida: str) -> None:
        with pytest.raises(DocumentoError):
            substituir_trechos_texto("Texto com João", {"João": coluna_invalida})

    @pytest.mark.parametrize("coluna_invalida", ["", "   ", 123, None])
    def test_coluna_invalida_no_mapeamento_levanta_erro_com_descricao_generica(
        self,
        coluna_invalida: Any,
    ) -> None:
        with pytest.raises(DocumentoError) as exc_info:
            substituir_trechos_texto("Texto com João", {"João": coluna_invalida})

        mensagem = str(exc_info.value).lower()
        assert "coluna" in mensagem
        assert "planilha" not in mensagem

    def test_normaliza_espacos_nas_bordas_da_coluna_no_mapeamento(self) -> None:
        resultado = substituir_trechos_texto(
            "Prezado João.",
            {"João": " Nome_Aluno\t"},
        )
        assert resultado == "Prezado {{ Nome_Aluno }}."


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
