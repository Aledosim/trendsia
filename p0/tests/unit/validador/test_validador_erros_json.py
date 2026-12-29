"""Testes unitários de erros estruturais de JSON e cerca Markdown no ValidadorMapeamentoJSON."""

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

    def test_rejeita_cerca_markdown_vazia_seguida_de_cerca_extra(
        self,
        validador: ValidadorMapeamentoJSON,
    ) -> None:
        with pytest.raises(ValidacaoMapeamentoError):
            validador.validar("```json\n```\n```", _TEXTO_PADRAO, _COLUNAS_PADRAO)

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
