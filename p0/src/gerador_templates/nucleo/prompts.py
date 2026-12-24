"""Montagem de prompts e extração bruta de mapeamento via Protocol LLMClient."""

from gerador_templates.nucleo.contratos import DadosPlanilha, LLMClient


SYSTEM_PROMPT = ""


def montar_user_prompt(
    texto_base: str,
    dados_planilha: DadosPlanilha,
    erro_anterior: str | None = None,
) -> str:
    """Constrói o prompt de usuário com o documento base, colunas e amostras da planilha."""
    raise NotImplementedError


class ExtratorMapeamentoLLM:
    """Constrói system_prompt e user_prompt e consulta o provedor de LLM."""

    def __init__(self, llm_client: LLMClient) -> None:
        self._llm_client = llm_client

    def extrair(
        self,
        texto_base: str,
        dados_planilha: DadosPlanilha,
        erro_anterior: str | None = None,
    ) -> str:
        """Stub pendente de implementação: montará os prompts e chamará `self._llm_client`."""
        return None  # type: ignore[return-value]
