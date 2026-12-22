"""Testes unitários isolados de ValidadorMapeamentoJSON (nucleo/validador.py)."""

import json
from typing import Any

import pytest

from gerador_templates.nucleo.contratos import ValidadorMapeamento
from gerador_templates.nucleo.erros import (
    GeradorTemplatesError,
    ValidacaoMapeamentoError,
)
from gerador_templates.nucleo.validador import ValidadorMapeamentoJSON
from tests.helpers import assert_satisfaz_protocolo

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


@pytest.fixture
def validador() -> ValidadorMapeamentoJSON:
    return ValidadorMapeamentoJSON()


class TestContratoEArquitetura:
    def test_validacao_mapeamento_error_herda_de_gerador_templates_error(self) -> None:
        assert issubclass(ValidacaoMapeamentoError, GeradorTemplatesError)

    def test_validador_satisfaz_protocolo_e_assinaturas(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        assert_satisfaz_protocolo(validador, ValidadorMapeamento)

    def test_instancia_e_stateless_entre_chamadas_sucesso_e_erro(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        resposta_1 = '{"Maria Silva": "Nome_Responsavel", "5": "Faltas"}'
        resultado_1 = validador.validar(resposta_1, _TEXTO_PADRAO, _COLUNAS_PADRAO)
        assert resultado_1 == {"Maria Silva": "Nome_Responsavel", "5": "Faltas"}

        # Mutação externa do dicionário retornado não pode contaminar a instância.
        resultado_1["INJETADO"] = "Coluna_Injetada"

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar("resposta sem json", _TEXTO_PADRAO, _COLUNAS_PADRAO)

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar('{"Maria Silva": "Coluna_Falsa"}', _TEXTO_PADRAO, _COLUNAS_PADRAO)

        texto_2 = "Recebemos de Luciana Prado a quantia de R$ 320,00."
        colunas_2 = ("Pagador", "Valor")
        resposta_2 = (
            "<think>Conferindo recibo...</think>\n"
            "```json\n"
            '{"Luciana Prado": "Pagador", "R$ 320,00": "Valor"}\n'
            "```"
        )
        resultado_2 = validador.validar(resposta_2, texto_2, colunas_2)
        assert resultado_2 == {"Luciana Prado": "Pagador", "R$ 320,00": "Valor"}

        resultado_1_repetido = validador.validar(resposta_1, _TEXTO_PADRAO, _COLUNAS_PADRAO)
        assert resultado_1_repetido == {"Maria Silva": "Nome_Responsavel", "5": "Faltas"}


class TestValidacaoArgumentos:
    @pytest.mark.parametrize(
        "resposta_invalida",
        [None, 123, 4.5, True, False, ["a"], {"Maria Silva": "Nome_Responsavel"}],
    )
    def test_rejeita_resposta_bruta_tipo_invalido(
        self,
        validador: ValidadorMapeamentoJSON,
        resposta_invalida: Any,
    ) -> None:
        with pytest.raises(TypeError, match="resposta_bruta"):
            validador.validar(resposta_invalida, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "texto_invalido",
        [None, 123, True, False, ["texto"], {"texto": 1}],
    )
    def test_rejeita_texto_base_tipo_invalido(
        self,
        validador: ValidadorMapeamentoJSON,
        texto_invalido: Any,
    ) -> None:
        with pytest.raises(TypeError, match="texto_base"):
            validador.validar(
                '{"Maria Silva": "Nome_Responsavel"}',
                texto_invalido,
                _COLUNAS_PADRAO,
            )

    @pytest.mark.parametrize("texto_vazio", ["", "   ", "\t\n  "])
    def test_rejeita_texto_base_vazio_ou_apenas_espacos(
        self,
        validador: ValidadorMapeamentoJSON,
        texto_vazio: str,
    ) -> None:
        with pytest.raises(ValueError, match="texto_base"):
            validador.validar(
                '{"Maria Silva": "Nome_Responsavel"}',
                texto_vazio,
                _COLUNAS_PADRAO,
            )

    @pytest.mark.parametrize(
        "colunas_invalidas",
        [
            None,
            123,
            True,
            False,
            "Nome_Responsavel",
            b"Nome_Responsavel",
            ["Nome_Responsavel"],
            {"Nome_Responsavel"},
            {"Nome_Responsavel": 1},
        ],
    )
    def test_rejeita_colunas_tipo_invalido_inclusive_str_pura(
        self,
        validador: ValidadorMapeamentoJSON,
        colunas_invalidas: Any,
    ) -> None:
        with pytest.raises(TypeError, match="colunas"):
            validador.validar(
                '{"Maria Silva": "Nome_Responsavel"}',
                _TEXTO_PADRAO,
                colunas_invalidas,
            )

    @pytest.mark.parametrize(
        "colunas_invalidas",
        [
            ("Nome_Responsavel", 123),
            (None,),
            (True, "Faltas"),
            (["Nome_Responsavel"],),
        ],
    )
    def test_rejeita_colunas_com_elemento_nao_textual(
        self,
        validador: ValidadorMapeamentoJSON,
        colunas_invalidas: Any,
    ) -> None:
        with pytest.raises(TypeError, match="colunas"):
            validador.validar(
                '{"Maria Silva": "Nome_Responsavel"}',
                _TEXTO_PADRAO,
                colunas_invalidas,
            )

    @pytest.mark.parametrize(
        "colunas_invalidas",
        [
            (),
            ("",),
            ("   ",),
            ("Nome_Responsavel", "\t\n"),
            (" Nome_Responsavel ",),
            ("Nome_Responsavel\n",),
        ],
    )
    def test_rejeita_colunas_vazia_ou_com_nome_em_branco_ou_espacos_nas_bordas(
        self,
        validador: ValidadorMapeamentoJSON,
        colunas_invalidas: tuple[str, ...],
    ) -> None:
        with pytest.raises(ValueError, match="colunas"):
            validador.validar(
                '{"Maria Silva": "Nome_Responsavel"}',
                _TEXTO_PADRAO,
                colunas_invalidas,
            )


class TestLimpezaEParseSucesso:
    def test_valida_json_puro_compacto_e_multilinha(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        esperado = {
            "Maria Silva": "Nome_Responsavel",
            "João Silva": "Nome_Aluno",
            "5": "Faltas",
            "Matemática": "Disciplina",
        }
        json_compacto = json.dumps(esperado, ensure_ascii=False)
        json_multilinha = f"\n  {json.dumps(esperado, ensure_ascii=False, indent=2)}  \n"

        resultado_compacto = validador.validar(json_compacto, _TEXTO_PADRAO, _COLUNAS_PADRAO)
        resultado_multilinha = validador.validar(json_multilinha, _TEXTO_PADRAO, _COLUNAS_PADRAO)

        assert resultado_compacto == esperado
        assert list(resultado_compacto.keys()) == list(esperado.keys())
        assert resultado_multilinha == esperado
        assert list(resultado_multilinha.keys()) == list(esperado.keys())

    def test_preserva_acentos_moeda_datas_percentual_e_simbolos(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = (
            "Valor R$ 1.250,00 (líquido) com 5% até 10/08/2026 "
            "no pedido PED-1042 da turma C++ [A+B] para Patrícia Gomes."
        )
        colunas = (
            "Valor",
            "Desconto",
            "Vencimento",
            "Codigo_Pedido",
            "Curso",
            "Turma",
            "Convidada",
        )
        esperado = {
            "R$ 1.250,00 (líquido)": "Valor",
            "5%": "Desconto",
            "10/08/2026": "Vencimento",
            "PED-1042": "Codigo_Pedido",
            "C++": "Curso",
            "[A+B]": "Turma",
            "Patrícia Gomes": "Convidada",
        }

        resultado = validador.validar(
            json.dumps(esperado, ensure_ascii=False),
            texto,
            colunas,
        )

        assert resultado == esperado

    def test_aceita_subconjunto_das_colunas_da_planilha(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        colunas_com_extras = (*_COLUNAS_PADRAO, "Observacao_Interna", "Turma")
        resposta = '{"Maria Silva": "Nome_Responsavel", "João Silva": "Nome_Aluno"}'

        resultado = validador.validar(resposta, _TEXTO_PADRAO, colunas_com_extras)

        assert resultado == {
            "Maria Silva": "Nome_Responsavel",
            "João Silva": "Nome_Aluno",
        }

    def test_aceita_multiplos_trechos_distintos_mapeados_para_mesma_coluna(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = "Prezado João Silva, confirmamos a inscrição de João no evento."
        colunas = ("Nome_Aluno",)
        resposta = '{"João Silva": "Nome_Aluno", "João": "Nome_Aluno"}'

        resultado = validador.validar(resposta, texto, colunas)

        assert resultado == {"João Silva": "Nome_Aluno", "João": "Nome_Aluno"}

    @pytest.mark.parametrize(
        "resposta_com_think",
        [
            '<think>Analisando campos...</think>{"Maria Silva": "Nome_Responsavel"}',
            (
                "<think>\n"
                "1. Responsável: Maria Silva\n"
                "2. Coluna: Nome_Responsavel\n"
                "</think>\n"
                '{"Maria Silva": "Nome_Responsavel"}'
            ),
            '  <THINK>Tag em maiúsculas</THINK>  \n{"Maria Silva": "Nome_Responsavel"}\n',
        ],
    )
    def test_remove_bloco_think_simples_multilinha_e_case_insensitive(
        self,
        validador: ValidadorMapeamentoJSON,
        resposta_com_think: str,
    ) -> None:
        resultado = validador.validar(resposta_com_think, _TEXTO_PADRAO, _COLUNAS_PADRAO)

        assert resultado == {"Maria Silva": "Nome_Responsavel"}

    def test_ignora_rascunho_json_e_cercas_dentro_de_bloco_think(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        resposta = (
            "<think>\n"
            'Rascunho inicial: {"Trecho_Falso": "Coluna_Inexistente"}\n'
            "```json\n"
            '{"Outro_Rascunho": "Coluna_Errada"}\n'
            "```\n"
            "Corrigindo para os dados reais do documento.\n"
            "</think>\n"
            '{"Maria Silva": "Nome_Responsavel", "5": "Faltas"}'
        )

        resultado = validador.validar(resposta, _TEXTO_PADRAO, _COLUNAS_PADRAO)

        assert resultado == {"Maria Silva": "Nome_Responsavel", "5": "Faltas"}

    def test_remove_multiplos_blocos_think_e_aninhados_fechados(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        resposta_multiplos = (
            "<think>Passo 1: leitura do texto.</think>\n"
            "<think>Passo 2: cruzamento com cabeçalho.</think>\n"
            '{"Maria Silva": "Nome_Responsavel"}'
        )
        resposta_aninhada = (
            "<think>Passo 1 <think>sub-raciocínio</think> concluído</think>\n"
            '{"Maria Silva": "Nome_Responsavel"}'
        )

        assert validador.validar(resposta_multiplos, _TEXTO_PADRAO, _COLUNAS_PADRAO) == {
            "Maria Silva": "Nome_Responsavel"
        }
        assert validador.validar(resposta_aninhada, _TEXTO_PADRAO, _COLUNAS_PADRAO) == {
            "Maria Silva": "Nome_Responsavel"
        }

    @pytest.mark.parametrize(
        "resposta_cercada",
        [
            '```json\n{"Maria Silva": "Nome_Responsavel"}\n```',
            '```JSON\n{"Maria Silva": "Nome_Responsavel"}\n```',
            '```\n{"Maria Silva": "Nome_Responsavel"}\n```',
            '  ```json   \n  {"Maria Silva": "Nome_Responsavel"}  \n  ```  ',
            '```json {"Maria Silva": "Nome_Responsavel"} ```',
            '```json{"Maria Silva": "Nome_Responsavel"}```',
            '```{"Maria Silva": "Nome_Responsavel"}```',
        ],
    )
    def test_remove_cercas_markdown_com_e_sem_linguagem(
        self,
        validador: ValidadorMapeamentoJSON,
        resposta_cercada: str,
    ) -> None:
        resultado = validador.validar(resposta_cercada, _TEXTO_PADRAO, _COLUNAS_PADRAO)

        assert resultado == {"Maria Silva": "Nome_Responsavel"}

    def test_preserva_json_puro_contendo_crases_triplas_no_trecho(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = "Exemplo com bloco ``` codigo ``` no texto."
        resposta = '{"``` codigo ```": "Trecho_Codigo"}'

        resultado = validador.validar(resposta, texto, ("Trecho_Codigo",))

        assert resultado == {"``` codigo ```": "Trecho_Codigo"}

    def test_preserva_json_cercado_contendo_crases_triplas_no_trecho(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = "Exemplo com bloco ``` codigo ``` no texto."
        resposta = '```json\n{"``` codigo ```": "Trecho_Codigo"}\n```'

        resultado = validador.validar(resposta, texto, ("Trecho_Codigo",))

        assert resultado == {"``` codigo ```": "Trecho_Codigo"}

    def test_remove_cerca_markdown_com_json_multilinha_iniciando_na_linha_da_cerca(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        resposta = '```json {"Maria Silva": "Nome_Responsavel",\n"5": "Faltas"}\n```'

        resultado = validador.validar(resposta, _TEXTO_PADRAO, _COLUNAS_PADRAO)

        assert resultado == {"Maria Silva": "Nome_Responsavel", "5": "Faltas"}

    def test_combina_bloco_think_com_cerca_markdown_json(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = (
            "Prezado Roberto Martins, sua cota 5 do bloco 15 vence em 10/08/2026.\n"
            "Valor para pagamento: R$ 480,00."
        )
        colunas = ("Morador", "Numero_Cota", "Vencimento", "Valor")
        resposta = (
            "<think>Identificando os campos variáveis no aviso...</think>\n"
            "```json\n"
            "{\n"
            '  "Roberto Martins": "Morador",\n'
            '  "5": "Numero_Cota",\n'
            '  "10/08/2026": "Vencimento",\n'
            '  "R$ 480,00": "Valor"\n'
            "}\n"
            "```"
        )

        resultado = validador.validar(resposta, texto, colunas)

        assert resultado == {
            "Roberto Martins": "Morador",
            "5": "Numero_Cota",
            "10/08/2026": "Vencimento",
            "R$ 480,00": "Valor",
        }

    @pytest.mark.parametrize(
        "resposta",
        [
            (
                "Segue o mapeamento solicitado:\n"
                "```json\n"
                '{"Maria Silva": "Nome_Responsavel", "5": "Faltas"}\n'
                "```\n"
                "Concluído."
            ),
            (
                "[Mapeamento]:\n"
                "```json\n"
                '{"Maria Silva": "Nome_Responsavel", "5": "Faltas"}\n'
                "```"
            ),
        ],
    )
    def test_extrai_bloco_cercado_mesmo_com_frase_curta_fora_da_cerca(
        self,
        validador: ValidadorMapeamentoJSON,
        resposta: str,
    ) -> None:
        resultado = validador.validar(resposta, _TEXTO_PADRAO, _COLUNAS_PADRAO)

        assert resultado == {"Maria Silva": "Nome_Responsavel", "5": "Faltas"}

    def test_descarta_conteudo_anterior_a_tag_think_de_fechamento_orfa(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        resposta = (
            "1. Identificando Maria Silva como responsável.\n"
            "2. Mapeando faltas para Faltas.\n"
            "</think>\n"
            '{"Maria Silva": "Nome_Responsavel", "5": "Faltas"}'
        )

        resultado = validador.validar(resposta, _TEXTO_PADRAO, _COLUNAS_PADRAO)

        assert resultado == {"Maria Silva": "Nome_Responsavel", "5": "Faltas"}

    def test_remove_think_e_cerca_com_quebra_de_linha_windows_crlf(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        resposta = (
            "<think>Analisando...\r\n</think>\r\n"
            "```json\r\n"
            '{"Maria Silva": "Nome_Responsavel"}\r\n'
            "```\r\n"
        )

        resultado = validador.validar(resposta, _TEXTO_PADRAO, _COLUNAS_PADRAO)

        assert resultado == {"Maria Silva": "Nome_Responsavel"}

    def test_normaliza_espacos_nas_extremidades_do_nome_da_coluna_preservando_trecho(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        texto = "Prezada Maria Silva, valor R$  50,00 confirmado."
        colunas = ("Nome_Responsavel", "Valor")
        resposta = '{"Maria Silva": "  Nome_Responsavel\\t", "R$  50,00": "\\nValor "}'

        resultado = validador.validar(resposta, texto, colunas)

        assert resultado == {
            "Maria Silva": "Nome_Responsavel",
            "R$  50,00": "Valor",
        }

    def test_nao_aplica_strip_na_chave_do_trecho(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(
                '{" Maria Silva ": "Nome_Responsavel"}',
                _TEXTO_PADRAO,
                _COLUNAS_PADRAO,
            )


class TestErrosEstruturaisJSON:
    @pytest.mark.parametrize("resposta_vazia", ["", "   ", "\n\t  "])
    def test_rejeita_resposta_vazia_ou_apenas_espacos(
        self,
        validador: ValidadorMapeamentoJSON,
        resposta_vazia: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta_vazia, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "resposta_sem_conteudo",
        [
            "<think>Analisando o documento...</think>",
            "<think>Concluído</think>\n   \t",
            "```json\n```",
            "```json\n   \n```",
            "<think>ok</think>\n```\n  \n```",
        ],
    )
    def test_rejeita_resposta_contendo_apenas_bloco_think_ou_cerca_vazia(
        self,
        validador: ValidadorMapeamentoJSON,
        resposta_sem_conteudo: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta_sem_conteudo, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "think_truncado",
        [
            '<think>Analisando: {"Maria Silva": "Nome_Responsavel"}',
            '<think>Passo 1</think>\n<think>Truncado: {"Maria Silva": "Nome_Responsavel"}',
            '<think>Passo 1 <think>sub</think> {"Maria Silva": "Nome_Responsavel"}',
        ],
    )
    def test_rejeita_bloco_think_nao_fechado_mesmo_com_json_interno(
        self,
        validador: ValidadorMapeamentoJSON,
        think_truncado: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(think_truncado, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "cerca_nao_fechada",
        [
            '```json\n{"Maria Silva": "Nome_Responsavel"}',
            '```\n{"Maria Silva": "Nome_Responsavel"}',
            'Segue o mapeamento:\n```json\n{"Maria Silva": "Nome_Responsavel"}',
            '```json\n{"Maria Silva": "Nome_Responsavel"}\n```\n```',
        ],
    )
    def test_rejeita_cerca_markdown_nao_fechada(
        self,
        validador: ValidadorMapeamentoJSON,
        cerca_nao_fechada: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(cerca_nao_fechada, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "resposta_linguagem_invalida",
        [
            '```python\n{"Maria Silva": "Nome_Responsavel"}\n```',
            '```python {"Maria Silva": "Nome_Responsavel"} ```',
            '```python 123```',
        ],
    )
    def test_rejeita_cerca_markdown_com_linguagem_nao_json(
        self,
        validador: ValidadorMapeamentoJSON,
        resposta_linguagem_invalida: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta_linguagem_invalida, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "cerca_linha_unica_sem_objeto",
        [
            "```json```",
            "```json []```",
        ],
    )
    def test_rejeita_cerca_markdown_em_linha_unica_sem_objeto_json(
        self,
        validador: ValidadorMapeamentoJSON,
        cerca_linha_unica_sem_objeto: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(cerca_linha_unica_sem_objeto, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    def test_rejeita_multiplas_cercas_markdown_fora_de_think(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        resposta_ambigua = (
            '```json\n{"Maria Silva": "Nome_Responsavel"}\n```\n'
            "Ou alternativa:\n"
            '```json\n{"5": "Faltas"}\n```'
        )

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta_ambigua, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "json_invalido",
        [
            "Não foram encontrados campos variáveis no documento.",
            'Segue o mapeamento sem cerca: {"Maria Silva": "Nome_Responsavel"}',
            "{'Maria Silva': 'Nome_Responsavel'}",
            '{"Maria Silva": "Nome_Responsavel",}',
            '{"Maria Silva": "Nome_Resp',
            '{"Maria Silva": "Nome_Responsavel"}\n{"5": "Faltas"}',
        ],
    )
    def test_rejeita_texto_livre_sem_cerca_ou_json_malformado(
        self,
        validador: ValidadorMapeamentoJSON,
        json_invalido: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(json_invalido, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    def test_rejeita_json_com_aninhamento_profundo_sem_vazar_recursion_error(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        profundidade = 2000
        json_profundo = '{"Maria Silva": ' + ("[" * profundidade) + ("]" * profundidade) + "}"

        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(json_profundo, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "raiz_nao_objeto",
        [
            "[]",
            '[{"Maria Silva": "Nome_Responsavel"}]',
            '"Maria Silva"',
            "123",
            "true",
            "false",
            "null",
            "NaN",
            "Infinity",
        ],
    )
    def test_rejeita_json_cuja_raiz_nao_e_objeto(
        self,
        validador: ValidadorMapeamentoJSON,
        raiz_nao_objeto: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(raiz_nao_objeto, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "objeto_vazio",
        [
            "{}",
            "<think>Nada encontrado</think>\n```json\n{}\n```",
        ],
    )
    def test_rejeita_objeto_json_vazio(
        self,
        validador: ValidadorMapeamentoJSON,
        objeto_vazio: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(objeto_vazio, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "resposta_valor_invalido",
        [
            '{"Maria Silva": null}',
            '{"Maria Silva": 123}',
            '{"Maria Silva": 4.5}',
            '{"Maria Silva": true}',
            '{"Maria Silva": false}',
            '{"Maria Silva": NaN}',
            '{"Maria Silva": Infinity}',
            '{"Maria Silva": -Infinity}',
            '{"Maria Silva": ["Nome_Responsavel"]}',
            '{"Maria Silva": {"coluna": "Nome_Responsavel"}}',
        ],
    )
    def test_rejeita_valores_nao_textuais_no_objeto_json(
        self,
        validador: ValidadorMapeamentoJSON,
        resposta_valor_invalido: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(resposta_valor_invalido, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "json_chaves_duplicadas",
        [
            '{"Maria Silva": "Coluna_Inexistente", "Maria Silva": "Nome_Responsavel"}',
            '{"Maria Silva": "Nome_Responsavel", "Maria Silva": "Nome_Aluno"}',
        ],
    )
    def test_rejeita_chaves_duplicadas_no_json(
        self,
        validador: ValidadorMapeamentoJSON,
        json_chaves_duplicadas: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(json_chaves_duplicadas, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "json_chave_vazia",
        [
            '{"": "Nome_Responsavel"}',
            '{"   ": "Nome_Responsavel"}',
            '{"\\t\\n": "Nome_Responsavel"}',
        ],
    )
    def test_rejeita_chave_de_trecho_vazia_ou_apenas_espacos(
        self,
        validador: ValidadorMapeamentoJSON,
        json_chave_vazia: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(json_chave_vazia, _TEXTO_PADRAO, _COLUNAS_PADRAO)

    @pytest.mark.parametrize(
        "json_coluna_vazia",
        [
            '{"Maria Silva": ""}',
            '{"Maria Silva": "   "}',
            '{"Maria Silva": "\\t\\n"}',
        ],
    )
    def test_rejeita_valor_de_coluna_vazio_ou_apenas_espacos(
        self,
        validador: ValidadorMapeamentoJSON,
        json_coluna_vazia: str,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar(json_coluna_vazia, _TEXTO_PADRAO, _COLUNAS_PADRAO)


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

