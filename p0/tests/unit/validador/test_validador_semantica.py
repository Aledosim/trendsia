"""Testes unitários de validação semântica e mensagens de retentativa do ValidadorMapeamentoJSON."""

import json

import pytest

from gerador_templates.nucleo.erros import ValidacaoMapeamentoError
from gerador_templates.nucleo.validador import ValidadorMapeamentoJSON

_TEXTO_PADRAO = (
    "Prezada Maria Silva, informamos que o aluno João Silva "
    "possui 5 faltas na disciplina de Matemática."
)
_COLUNAS_PADRAO: tuple[str, ...] = (
    "Nome_Responsavel",
    "Nome_Aluno",
    "Faltas",
    "Disciplina",
)


class TestValidacaoSemantica:
    def test_rejeita_trecho_inexistente_no_texto_base(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        # Simula alucinação clássica em que a LLM devolve o valor da amostra da planilha
        # ("Camila Moura") em vez do trecho presente no documento base ("Gustavo Barros").
        texto = "Declaramos que Gustavo Barros concluiu 40 horas."
        colunas = ("Participante", "Carga_Horaria")

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar('{"Camila Moura": "Participante"}', texto, colunas)

    def test_validacao_de_trecho_e_case_sensitive(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(
                '{"maria silva": "Nome_Responsavel"}',
                _TEXTO_PADRAO,
                _COLUNAS_PADRAO,
            )

    @pytest.mark.parametrize(
        ("texto_base", "resposta_bruta", "colunas"),
        [
            ("Bloco 15 e lote 50.", '{"5": "Numero_Cota"}', ("Numero_Cota",)),
            ("Desconto de 15% à vista.", '{"5%": "Desconto"}', ("Desconto",)),
            (
                "Cargo de Analista para quem gosta de banana.",
                '{"Ana": "Nome_Aluno"}',
                ("Nome_Aluno",),
            ),
            ("Identificador ABC_123 ativo.", '{"ABC": "Codigo"}', ("Codigo",)),
            ("Reação imediata ao comunicado.", '{"ação": "Tipo"}', ("Tipo",)),
        ],
    )
    def test_rejeita_trecho_que_so_aparece_como_subpalavra_dentro_de_outra_palavra(
        self,
        validador: ValidadorMapeamentoJSON,
        texto_base: str,
        resposta_bruta: str,
        colunas: tuple[str, ...],
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta_bruta, texto_base, colunas)

    def test_rejeita_subpalavra_em_texto_nfd_terminada_em_marca_combinante(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto_nfd = "Ca\u0303o fiel."
        resposta_nfd = json.dumps({"Ca\u0303": "Animal"}, ensure_ascii=False)

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta_nfd, texto_nfd, ("Animal",))

    @pytest.mark.parametrize(
        ("texto_base", "resposta_bruta"),
        [
            ("Valor R$ 100,00.", '{"100.00": "Valor"}'),
            ("Valor R$ 100,00.", '{"R.*": "Valor"}'),
            ("Turma AAA ativa.", '{"A+": "Valor"}'),
        ],
    )
    def test_trata_metacaracteres_regex_no_trecho_de_forma_literal(
        self,
        validador: ValidadorMapeamentoJSON,
        texto_base: str,
        resposta_bruta: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta_bruta, texto_base, ("Valor",))

    def test_aceita_trecho_isolado_mesmo_que_tambem_apareca_como_subpalavra(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = (
            "Cota 5 do bloco 15. Ana atua como analista. "
            "Desconto de 5% na turma [A+B] para João/Maria."
        )
        colunas = ("Cota", "Nome", "Desconto", "Turma", "Aluno_1", "Aluno_2")
        esperado = {
            "5": "Cota",
            "Ana": "Nome",
            "5%": "Desconto",
            "[A+B]": "Turma",
            "João": "Aluno_1",
            "Maria": "Aluno_2",
        }

        resultado = validador.validar(
            json.dumps(esperado, ensure_ascii=False),
            texto,
            colunas,
        )

        assert resultado == esperado

    @pytest.mark.parametrize("quebra", ["\n", "\r\n", "\r"])
    def test_rejeita_trecho_com_quebra_de_linha_atravessando_paragrafos(
        self,
        validador: ValidadorMapeamentoJSON,
        quebra: str,
    ) -> None:
        texto = f"Prezada Maria Silva{quebra}Aluno João Silva"
        trecho_multilinha = f"Maria Silva{quebra}Aluno"
        resposta = json.dumps({trecho_multilinha: "Nome_Responsavel"}, ensure_ascii=False)

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta, texto, _COLUNAS_PADRAO)

    def test_rejeita_coluna_inexistente_na_planilha(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = "Declaramos que Gustavo Barros concluiu 40 horas."
        colunas = ("Participante", "Carga_Horaria")
        resposta = '{"Gustavo Barros": "Nome_Participante", "40": "Carga_Horaria"}'

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta, texto, colunas)

    def test_validacao_de_coluna_e_case_sensitive(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(
                '{"Maria Silva": "nome_responsavel"}',
                _TEXTO_PADRAO,
                _COLUNAS_PADRAO,
            )

    def test_rejeita_coluna_enviada_com_chaves_jinja(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(
                '{"Maria Silva": "{{ Nome_Responsavel }}"}',
                _TEXTO_PADRAO,
                _COLUNAS_PADRAO,
            )

    @pytest.mark.parametrize(
        ("texto_base", "resposta_bruta", "colunas"),
        [
            (
                "Prezada Maria Silva, bom dia.",
                '{"Maria Silva": "Nome_Responsavel", "Maria": "Nome_Aluno"}',
                ("Nome_Responsavel", "Nome_Aluno"),
            ),
            (
                "Prezada Maria Silva, bom dia.",
                '{"Maria Silva": "Nome_Responsavel", "Silva": "Sobrenome"}',
                ("Nome_Responsavel", "Sobrenome"),
            ),
            (
                "Data de entrega: 15/09/2026.",
                '{"15/09/2026": "Data_Entrega", "09": "Mes"}',
                ("Data_Entrega", "Mes"),
            ),
            (
                "Aluna Maria Silva Gomes.",
                '{"Maria Silva": "Col_A", "Silva Gomes": "Col_B"}',
                ("Col_A", "Col_B"),
            ),
        ],
    )
    def test_rejeita_trecho_sombreado_por_trecho_maior_ou_sobreposto(
        self,
        validador: ValidadorMapeamentoJSON,
        texto_base: str,
        resposta_bruta: str,
        colunas: tuple[str, ...],
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta_bruta, texto_base, colunas)

    def test_aceita_trecho_menor_quando_tambem_possui_ocorrencia_nao_sombreada(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = "Prezada Maria Silva, a aluna Maria tirou 10."
        colunas = ("Nome_Responsavel", "Nome_Aluno")
        esperado = {
            "Maria Silva": "Nome_Responsavel",
            "Maria": "Nome_Aluno",
        }

        resultado = validador.validar(
            json.dumps(esperado, ensure_ascii=False),
            texto,
            colunas,
        )

        assert resultado == esperado


class TestMensagensDeErroParaRetentativa:
    def test_erro_de_coluna_inexistente_inclui_nome_da_coluna_invalida_e_colunas_validas(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = "Declaramos que Gustavo Barros concluiu 40 horas."
        colunas = ("Participante", "Carga_Horaria")

        with pytest.raises(ValidacaoMapeamentoError) as exc_info:
            validador.validar(
                '{"Gustavo Barros": "Nome_Participante", "40": "Carga_Horaria"}',
                texto,
                colunas,
            )

        mensagem = str(exc_info.value)
        assert "Nome_Participante" in mensagem
        assert "Participante" in mensagem
        assert "Carga_Horaria" in mensagem

    @pytest.mark.parametrize(
        ("texto_base", "trecho_invalido"),
        [
            ("Declaramos que Gustavo Barros concluiu 40 horas.", "Trecho Inventado"),
            ("Bloco 128 e lote 300.", "28"),
        ],
    )
    def test_erro_de_trecho_inexistente_inclui_trecho_exato_que_falhou(
        self,
        validador: ValidadorMapeamentoJSON,
        texto_base: str,
        trecho_invalido: str,
    ) -> None:
        resposta = json.dumps({trecho_invalido: "Participante"}, ensure_ascii=False)

        with pytest.raises(ValidacaoMapeamentoError) as exc_info:
            validador.validar(resposta, texto_base, ("Participante",))

        assert trecho_invalido in str(exc_info.value)

    def test_erro_de_chave_duplicada_inclui_chave_repetida(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        resposta = '{"Maria Silva": "Nome_Responsavel", "Maria Silva": "Nome_Aluno"}'

        with pytest.raises(ValidacaoMapeamentoError) as exc_info:
            validador.validar(resposta, _TEXTO_PADRAO, _COLUNAS_PADRAO)

        assert "Maria Silva" in str(exc_info.value)

    def test_erro_de_json_invalido_orienta_formato_esperado(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError) as exc_info:
            validador.validar("texto sem formato esperado", _TEXTO_PADRAO, _COLUNAS_PADRAO)

        assert "json" in str(exc_info.value).lower()

    def test_erro_de_objeto_vazio_informa_ausencia_de_campos(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError) as exc_info:
            validador.validar("{}", _TEXTO_PADRAO, _COLUNAS_PADRAO)

        mensagem = str(exc_info.value).lower()
        assert "vazio" in mensagem or "campo" in mensagem or "mapeamento" in mensagem

    def test_erro_de_trecho_sombreado_inclui_trecho_nao_substituivel(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = "Prezada Maria Silva, bom dia."
        resposta = '{"Maria Silva": "Nome_Responsavel", "Maria": "Nome_Aluno"}'

        with pytest.raises(ValidacaoMapeamentoError) as exc_info:
            validador.validar(resposta, texto, ("Nome_Responsavel", "Nome_Aluno"))

        assert "Maria" in str(exc_info.value)

