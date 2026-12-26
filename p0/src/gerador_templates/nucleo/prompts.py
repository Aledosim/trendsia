"""Montagem de prompts e extração bruta de mapeamento via Protocol LLMClient."""

from collections.abc import Mapping
from datetime import date, datetime, time
import json
import math

from gerador_templates.nucleo.contratos import DadosPlanilha, LLMClient

SYSTEM_PROMPT = """Mapeie os valores variáveis de <documento_base> para as colunas de <colunas_planilha>, usando <amostras_planilha> apenas como referência de tipo e formato. Seja direto, não escreva explicações nem raciocínio longo.

Regras:
1. Retorne apenas um único objeto JSON válido: {"trecho_exato_do_documento": "Nome_Coluna"}, sem texto extra, chaves duplicadas ou objeto vazio.
2. As chaves devem ser trechos literais de <documento_base> (mesmas maiúsculas, acentos, pontuação e espaços). Nunca use valores de <amostras_planilha> como chaves.
3. Não inclua quebras de linha, subpalavras parciais nem trechos sobrepostos ou contidos entre si.
4. Os valores devem ser nomes exatos de <colunas_planilha>, sem {{ Coluna }}. Omita colunas sem correspondência em <documento_base>.

Exemplo:
<documento_base>
Confirmamos o pagamento de R$ 250,00 realizado por Carla Mendes.
</documento_base>
<colunas_planilha>
["Pagador", "Valor", "Observacao"]
</colunas_planilha>
<amostras_planilha>
[{"Pagador": "Bruno Lima", "Valor": "R$ 180,00", "Observacao": "Mensalidade"}]
</amostras_planilha>
Resposta:
{"Carla Mendes": "Pagador", "R$ 250,00": "Valor"}"""


def _validar_texto_base(texto_base: object) -> str:
    """Valida que `texto_base` é uma string não vazia."""
    if not isinstance(texto_base, str):
        raise TypeError("texto_base deve ser uma string.")
    if not texto_base.strip():
        raise ValueError("texto_base não pode ser vazio.")
    return texto_base


def _validar_colunas(colunas: object) -> tuple[str, ...]:
    """Valida que `colunas` é uma tupla não vazia de nomes únicos sem espaços nas bordas."""
    if not isinstance(colunas, tuple):
        raise TypeError("colunas deve ser uma tupla de strings.")
    if not colunas:
        raise ValueError("colunas não pode ser vazia.")
    vistas: set[str] = set()
    for coluna in colunas:
        if not isinstance(coluna, str):
            raise TypeError("Todos os elementos de colunas devem ser strings.")
        if not coluna or coluna != coluna.strip():
            raise ValueError(
                "colunas não pode conter nomes vazios ou com espaços nas extremidades."
            )
        if coluna in vistas:
            raise ValueError(f"colunas não pode conter nomes duplicados: '{coluna}'.")
        vistas.add(coluna)
    return colunas


def _validar_amostras(amostras: object) -> tuple[Mapping[str, object], ...]:
    """Valida que `amostras` é uma tupla não vazia de mapeamentos."""
    if not isinstance(amostras, tuple):
        raise TypeError("amostras deve ser uma tupla de mapeamentos.")
    if not amostras:
        raise ValueError("amostras não pode ser vazia.")
    for amostra in amostras:
        if not isinstance(amostra, Mapping):
            raise TypeError("Todos os elementos de amostras devem ser mapeamentos.")
    return amostras


def _validar_erro_anterior(erro_anterior: object) -> str | None:
    """Valida e normaliza (`strip`) o feedback opcional de erro da tentativa anterior."""
    if erro_anterior is None:
        return None
    if not isinstance(erro_anterior, str):
        raise TypeError("erro_anterior deve ser uma string ou None.")
    erro_limpo = erro_anterior.strip()
    if not erro_limpo:
        raise ValueError("erro_anterior não pode ser vazio.")
    return erro_limpo


def _normalizar_valor_amostra(valor: object) -> object:
    """Converte tipos de células da planilha (datas, Decimal, NaN/Inf) para JSON estrito."""
    if valor is None or isinstance(valor, bool | int | str):
        return valor
    if isinstance(valor, float):
        return valor if math.isfinite(valor) else str(valor)
    if isinstance(valor, datetime | date | time):
        return valor.isoformat()
    return str(valor)


def montar_user_prompt(
    texto_base: str,
    dados_planilha: DadosPlanilha,
    erro_anterior: str | None = None,
) -> str:
    """Constrói o prompt de usuário com o documento base, colunas e amostras da planilha."""
    texto_validado = _validar_texto_base(texto_base)
    if not isinstance(dados_planilha, DadosPlanilha):
        raise TypeError("dados_planilha deve ser uma instância de DadosPlanilha.")
    colunas = _validar_colunas(dados_planilha.colunas)
    amostras = _validar_amostras(dados_planilha.amostras)
    erro_validado = _validar_erro_anterior(erro_anterior)

    amostras_normalizadas = [
        {coluna: _normalizar_valor_amostra(amostra.get(coluna)) for coluna in colunas}
        for amostra in amostras
    ]
    colunas_json = json.dumps(list(colunas), ensure_ascii=False)
    amostras_json = json.dumps(
        amostras_normalizadas,
        ensure_ascii=False,
        indent=2,
        allow_nan=False,
    )

    secoes = [
        f"<documento_base>\n{texto_validado}\n</documento_base>",
        f"<colunas_planilha>\n{colunas_json}\n</colunas_planilha>",
        f"<amostras_planilha>\n{amostras_json}\n</amostras_planilha>",
    ]
    if erro_validado is not None:
        secoes.append(
            "<erro_anterior>\n"
            f"A tentativa anterior falhou na validação com o erro: {erro_validado}\n"
            "Corrija o mapeamento respeitando todas as regras e retorne apenas o JSON válido.\n"
            "</erro_anterior>"
        )
    return "\n\n".join(secoes)


class ExtratorMapeamentoLLM:
    """Constrói system_prompt e user_prompt e consulta o provedor de LLM."""

    def __init__(self, llm_client: LLMClient) -> None:
        """Valida que `llm_client` satisfaz o protocolo `LLMClient`."""
        if not isinstance(llm_client, LLMClient) or not callable(
            getattr(llm_client, "completar", None)
        ):
            raise TypeError("llm_client deve implementar o protocolo LLMClient.")
        self._llm_client = llm_client

    def extrair(
        self,
        texto_base: str,
        dados_planilha: DadosPlanilha,
        erro_anterior: str | None = None,
    ) -> str:
        """Monta o prompt do usuário e delega a extração bruta ao `LLMClient`."""
        user_prompt = montar_user_prompt(
            texto_base,
            dados_planilha,
            erro_anterior=erro_anterior,
        )
        return self._llm_client.completar(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )
