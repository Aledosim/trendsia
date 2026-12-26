"""Testes unitários de montagem de prompts e extração via ExtratorMapeamentoLLM."""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import json
from typing import Any

import pytest

from gerador_templates.nucleo.contratos import DadosPlanilha, ExtratorMapeamento, LLMClient
from gerador_templates.nucleo.erros import LLMError
from gerador_templates.nucleo.prompts import (
    SYSTEM_PROMPT,
    ExtratorMapeamentoLLM,
    montar_user_prompt,
)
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
_DADOS_PADRAO = DadosPlanilha(
    colunas=_COLUNAS_PADRAO,
    amostras=(
        {
            "Nome_Responsavel": "Ana Souza",
            "Nome_Aluno": "Carlos Souza",
            "Faltas": 3,
            "Disciplina": "História",
        },
    ),
)


@dataclass(frozen=True)
class ChamadaCapturada:
    """Par de prompts enviado ao cliente LLM falso."""

    system_prompt: str
    user_prompt: str


@dataclass
class FakeLLMClient:
    """Cliente LLM em memória para isolar o comportamento de ExtratorMapeamentoLLM."""

    respostas: list[str | Exception] = field(default_factory=list)
    chamadas: list[ChamadaCapturada] = field(default_factory=list)

    def completar(self, system_prompt: str, user_prompt: str) -> str:
        self.chamadas.append(ChamadaCapturada(system_prompt=system_prompt, user_prompt=user_prompt))
        if not self.respostas:
            raise AssertionError("FakeLLMClient chamado sem respostas configuradas.")
        item = self.respostas.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class TestContratoEArquitetura:
    def test_extrator_e_fake_satisfazem_protocolos_e_assinaturas(self) -> None:
        cliente = FakeLLMClient()
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)
        assert_satisfaz_protocolo(cliente, LLMClient)
        assert_satisfaz_protocolo(extrator, ExtratorMapeamento)

    @pytest.mark.parametrize(
        "cliente_invalido",
        [None, 123, "cliente", object()],
    )
    def test_rejeita_llm_client_invalido_no_construtor(self, cliente_invalido: Any) -> None:
        with pytest.raises(TypeError, match="llm_client"):
            ExtratorMapeamentoLLM(llm_client=cliente_invalido)

    def test_rejeita_llm_client_com_completar_nao_chamavel(self) -> None:
        class _ClienteInvalido:
            completar = "nao_chamavel"

        with pytest.raises(TypeError, match="llm_client"):
            ExtratorMapeamentoLLM(llm_client=_ClienteInvalido())  # type: ignore[arg-type]

    def test_instancia_e_stateless_entre_chamadas_sucesso_erro_e_retentativa(self) -> None:
        cliente = FakeLLMClient(
            respostas=[
                '{"Maria Silva": "Nome_Responsavel"}',
                LLMError("Timeout temporário."),
                '{"Maria Silva": "Nome_Responsavel"}',
            ]
        )
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        extrator.extrair(
            _TEXTO_PADRAO,
            _DADOS_PADRAO,
            erro_anterior="Coluna 'Responsavel' inexistente.",
        )
        with pytest.raises(LLMError, match="Timeout"):
            extrator.extrair(_TEXTO_PADRAO, _DADOS_PADRAO)
        extrator.extrair(_TEXTO_PADRAO, _DADOS_PADRAO)

        assert len(cliente.chamadas) == 3
        assert "Coluna 'Responsavel' inexistente." in cliente.chamadas[0].user_prompt
        assert "<erro_anterior>" not in cliente.chamadas[1].user_prompt
        assert "<erro_anterior>" not in cliente.chamadas[2].user_prompt


class TestValidacaoArgumentos:
    @pytest.mark.parametrize(
        "texto_invalido",
        [None, 123, True, False, ["texto"], {"texto": 1}],
    )
    def test_rejeita_texto_base_tipo_invalido_sem_chamar_llm(
        self,
        texto_invalido: Any,
    ) -> None:
        cliente = FakeLLMClient()
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        with pytest.raises(TypeError, match="texto_base"):
            extrator.extrair(texto_invalido, _DADOS_PADRAO)

        assert cliente.chamadas == []

    @pytest.mark.parametrize("texto_vazio", ["", "   ", "\t\n  "])
    def test_rejeita_texto_base_vazio_ou_apenas_espacos_sem_chamar_llm(
        self,
        texto_vazio: str,
    ) -> None:
        cliente = FakeLLMClient()
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        with pytest.raises(ValueError, match="texto_base"):
            extrator.extrair(texto_vazio, _DADOS_PADRAO)

        assert cliente.chamadas == []

    @pytest.mark.parametrize(
        "dados_invalidos",
        [
            None,
            "planilha",
            {"colunas": ("Nome_Aluno",), "amostras": ({"Nome_Aluno": "Ana"},)},
            object(),
        ],
    )
    def test_rejeita_dados_planilha_tipo_invalido_sem_chamar_llm(
        self,
        dados_invalidos: Any,
    ) -> None:
        cliente = FakeLLMClient()
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        with pytest.raises(TypeError, match="dados_planilha"):
            extrator.extrair(_TEXTO_PADRAO, dados_invalidos)

        assert cliente.chamadas == []

    @pytest.mark.parametrize(
        "colunas_invalidas",
        [
            None,
            123,
            "Nome_Aluno",
            ["Nome_Aluno"],
            {"Nome_Aluno"},
            ("Nome_Aluno", 123),
            (None,),
            (True,),
        ],
    )
    def test_rejeita_colunas_tipo_invalido_sem_chamar_llm(
        self,
        colunas_invalidas: Any,
    ) -> None:
        dados = DadosPlanilha(colunas=colunas_invalidas, amostras=({"Nome_Aluno": "Ana"},))
        cliente = FakeLLMClient()
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        with pytest.raises(TypeError, match="colunas"):
            extrator.extrair(_TEXTO_PADRAO, dados)

        assert cliente.chamadas == []

    @pytest.mark.parametrize(
        "colunas_invalidas",
        [
            (),
            ("",),
            ("   ",),
            (" Nome_Aluno ",),
            ("Nome_Aluno\n",),
            ("Nome_Aluno", "Nome_Aluno"),
        ],
    )
    def test_rejeita_colunas_vazia_espacos_ou_duplicada_sem_chamar_llm(
        self,
        colunas_invalidas: tuple[str, ...],
    ) -> None:
        dados = DadosPlanilha(colunas=colunas_invalidas, amostras=({"Nome_Aluno": "Ana"},))
        cliente = FakeLLMClient()
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        with pytest.raises(ValueError, match="colunas"):
            extrator.extrair(_TEXTO_PADRAO, dados)

        assert cliente.chamadas == []

    @pytest.mark.parametrize(
        "amostras_invalidas",
        [
            None,
            [{"Nome_Aluno": "Ana"}],
            ("linha_texto",),
            (123,),
            (None,),
        ],
    )
    def test_rejeita_amostras_tipo_invalido_sem_chamar_llm(
        self,
        amostras_invalidas: Any,
    ) -> None:
        dados = DadosPlanilha(colunas=("Nome_Aluno",), amostras=amostras_invalidas)
        cliente = FakeLLMClient()
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        with pytest.raises(TypeError, match="amostras"):
            extrator.extrair(_TEXTO_PADRAO, dados)

        assert cliente.chamadas == []

    def test_rejeita_amostras_vazia_com_value_error_sem_chamar_llm(self) -> None:
        dados = DadosPlanilha(colunas=("Nome_Aluno",), amostras=())
        cliente = FakeLLMClient()
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        with pytest.raises(ValueError, match="amostras"):
            extrator.extrair(_TEXTO_PADRAO, dados)

        assert cliente.chamadas == []

    @pytest.mark.parametrize("erro_invalido", [123, True, False, ["erro"], {"erro": 1}])
    def test_rejeita_erro_anterior_tipo_invalido_sem_chamar_llm(
        self,
        erro_invalido: Any,
    ) -> None:
        cliente = FakeLLMClient()
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        with pytest.raises(TypeError, match="erro_anterior"):
            extrator.extrair(_TEXTO_PADRAO, _DADOS_PADRAO, erro_anterior=erro_invalido)

        assert cliente.chamadas == []

    @pytest.mark.parametrize("erro_vazio", ["", "   ", "\t\n"])
    def test_rejeita_erro_anterior_vazio_sem_chamar_llm(self, erro_vazio: str) -> None:
        cliente = FakeLLMClient()
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        with pytest.raises(ValueError, match="erro_anterior"):
            extrator.extrair(_TEXTO_PADRAO, _DADOS_PADRAO, erro_anterior=erro_vazio)

        assert cliente.chamadas == []


class TestMontagemDePrompts:
    def test_system_prompt_define_contrato_json_e_regras_essenciais(self) -> None:
        assert isinstance(SYSTEM_PROMPT, str)
        assert SYSTEM_PROMPT.strip() != ""
        prompt_lower = SYSTEM_PROMPT.lower()
        assert "json" in prompt_lower
        assert "<documento_base>" in SYSTEM_PROMPT
        assert "<colunas_planilha>" in SYSTEM_PROMPT
        assert "<amostras_planilha>" in SYSTEM_PROMPT
        assert "{{" in SYSTEM_PROMPT and "}}" in SYSTEM_PROMPT

    def test_user_prompt_preserva_texto_literal_colunas_e_amostras(self) -> None:
        texto_literal = (
            "Valor R$  1.250,00 (líquido) com 5% até 10/08/2026.\n"
            "Turma C++ [A+B] - Aluna Patrícia Gomes."
        )
        dados = DadosPlanilha(
            colunas=("Valor", "Desconto", "Vencimento", "Aluna"),
            amostras=(
                {
                    "Valor": "R$ 900,00",
                    "Desconto": "10%",
                    "Vencimento": "15/09/2026",
                    "Aluna": "Camila Moura",
                },
            ),
        )

        prompt = montar_user_prompt(texto_literal, dados)

        assert "<documento_base>" in prompt
        assert texto_literal in prompt
        assert "<colunas_planilha>" in prompt
        assert '["Valor", "Desconto", "Vencimento", "Aluna"]' in prompt
        assert "<amostras_planilha>" in prompt
        assert "R$ 900,00" in prompt
        assert "Camila Moura" in prompt
        assert "<erro_anterior>" not in prompt

    def test_serializa_tipos_especiais_de_planilha_e_projeta_na_ordem_das_colunas(self) -> None:
        amostra_original: dict[str, object] = {
            "Extra_Ignorada": "nao_deve_vazar",
            "Total": Decimal("1234.50"),
            "Ativo": True,
            "Inativo": False,
            "Quantidade": 42,
            "Media": 3.5,
            "Data": date(2026, 8, 10),
            "Horario": time(14, 30, 0),
            "Atualizado": datetime(2026, 8, 10, 14, 30),
            "Duracao": timedelta(hours=2),
            "Taxa": float("nan"),
            "Limite": float("inf"),
            "Piso": float("-inf"),
            "Obs": None,
        }
        segunda_amostra: dict[str, object] = {
            "Total": Decimal("50.00"),
            "Ativo": False,
            "Inativo": True,
            "Quantidade": 10,
            "Media": 8.0,
        }
        copia_original = dict(amostra_original)
        dados = DadosPlanilha(
            colunas=(
                "Data",
                "Horario",
                "Atualizado",
                "Duracao",
                "Total",
                "Quantidade",
                "Media",
                "Ativo",
                "Inativo",
                "Taxa",
                "Limite",
                "Piso",
                "Obs",
                "Faltante",
            ),
            amostras=(amostra_original, segunda_amostra),
        )

        prompt = montar_user_prompt("Registro de atendimento.", dados)

        assert amostra_original == copia_original
        assert "Extra_Ignorada" not in prompt
        assert "nao_deve_vazar" not in prompt
        assert "2026-08-10" in prompt
        assert "14:30:00" in prompt
        assert "2026-08-10T14:30:00" in prompt
        assert "1234.50" in prompt
        assert "true" in prompt
        assert "false" in prompt
        assert "null" in prompt

        bloco_amostras = prompt.split("<amostras_planilha>\n", 1)[1].split(
            "\n</amostras_planilha>", 1
        )[0]
        amostras_parseadas = json.loads(bloco_amostras)
        assert len(amostras_parseadas) == 2
        assert list(amostras_parseadas[0].keys()) == list(dados.colunas)
        assert amostras_parseadas[0]["Quantidade"] == 42
        assert amostras_parseadas[0]["Media"] == 3.5
        assert amostras_parseadas[0]["Ativo"] is True
        assert amostras_parseadas[0]["Inativo"] is False
        assert amostras_parseadas[0]["Taxa"] == "nan"
        assert amostras_parseadas[0]["Limite"] == "inf"
        assert amostras_parseadas[0]["Piso"] == "-inf"
        assert amostras_parseadas[0]["Faltante"] is None
        assert amostras_parseadas[1]["Total"] == "50.00"
        assert amostras_parseadas[1]["Obs"] is None

    def test_inclui_erro_anterior_normalizado_apenas_quando_informado(self) -> None:
        erro_com_espacos = "  Coluna 'Cliente' inexistente na planilha.  "
        prompt_sem_erro = montar_user_prompt(_TEXTO_PADRAO, _DADOS_PADRAO)
        prompt_com_erro = montar_user_prompt(
            _TEXTO_PADRAO,
            _DADOS_PADRAO,
            erro_anterior=erro_com_espacos,
        )

        assert "<erro_anterior>" not in prompt_sem_erro
        assert "<erro_anterior>" in prompt_com_erro
        assert "Coluna 'Cliente' inexistente na planilha." in prompt_com_erro
        assert erro_com_espacos not in prompt_com_erro


class TestDelegacaoLLM:
    def test_envia_system_e_user_prompt_e_retorna_resposta_bruta_sem_alteracoes(self) -> None:
        resposta_bruta = (
            "<think>Analisando campos...</think>\n"
            "```json\n"
            '{"Maria Silva": "Nome_Responsavel"}\n'
            "```\n"
        )
        cliente = FakeLLMClient(respostas=[resposta_bruta])
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        retorno = extrator.extrair(_TEXTO_PADRAO, _DADOS_PADRAO)

        assert retorno == resposta_bruta
        assert len(cliente.chamadas) == 1
        assert cliente.chamadas[0].system_prompt == SYSTEM_PROMPT
        assert cliente.chamadas[0].user_prompt == montar_user_prompt(
            _TEXTO_PADRAO,
            _DADOS_PADRAO,
        )

    def test_propaga_llm_error_sem_retentar(self) -> None:
        cliente = FakeLLMClient(respostas=[LLMError("Falha de autenticação (HTTP 401).")])
        extrator = ExtratorMapeamentoLLM(llm_client=cliente)

        with pytest.raises(LLMError, match="401"):
            extrator.extrair(_TEXTO_PADRAO, _DADOS_PADRAO)

        assert len(cliente.chamadas) == 1
