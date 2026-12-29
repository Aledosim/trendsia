"""Composition Root: conecta configuração, adaptadores de infraestrutura e núcleo."""

from collections.abc import Iterator
from contextlib import contextmanager

from gerador_templates.infra.config import ConfiguracaoLLM, carregar_configuracao_llm
from gerador_templates.infra.documentos import MAX_AMOSTRAS_PADRAO, RepositorioDocumentosLocal
from gerador_templates.infra.openai_client import (
    MAX_TENTATIVAS_PADRAO as MAX_TENTATIVAS_LLM_PADRAO,
    CallbackRetentativa,
    OpenAILLMClient,
)
from gerador_templates.nucleo.contratos import CallbackProgresso
from gerador_templates.nucleo.gerador import (
    MAX_TENTATIVAS_PADRAO as MAX_TENTATIVAS_VALIDACAO_PADRAO,
    GeradorTemplates,
)
from gerador_templates.nucleo.prompts import ExtratorMapeamentoLLM
from gerador_templates.nucleo.validador import ValidadorMapeamentoJSON


def _resolver_configuracao(config: ConfiguracaoLLM | None) -> ConfiguracaoLLM:
    """Retorna a configuração validada ou carrega do `.env`/ambiente quando `None`."""
    if config is None:
        return carregar_configuracao_llm()
    if not isinstance(config, ConfiguracaoLLM):
        raise TypeError("config deve ser uma instância de ConfiguracaoLLM ou None.")
    return config


@contextmanager
def criar_gerador(
    config: ConfiguracaoLLM | None = None,
    *,
    on_progresso: CallbackProgresso | None = None,
    on_retentativa: CallbackRetentativa | None = None,
    max_tentativas_validacao: int = MAX_TENTATIVAS_VALIDACAO_PADRAO,
    max_tentativas_llm: int = MAX_TENTATIVAS_LLM_PADRAO,
    max_amostras: int = MAX_AMOSTRAS_PADRAO,
) -> Iterator[GeradorTemplates]:
    """Instancia e conecta os componentes da aplicação, garantindo fechamento do cliente HTTP.

    Quando `config` é `None`, carrega a configuração via `carregar_configuracao_llm()`.
    Conecta `on_retentativa` ao `OpenAILLMClient`, `on_progresso` ao `GeradorTemplates`
    e encerra o pool HTTP automaticamente ao sair do bloco `with`.
    """
    config_resolvida = _resolver_configuracao(config)
    documentos = RepositorioDocumentosLocal(max_amostras=max_amostras)
    validador = ValidadorMapeamentoJSON()

    with OpenAILLMClient(
        base_url=config_resolvida.base_url,
        api_key=config_resolvida.api_key,
        model=config_resolvida.model,
        timeout=config_resolvida.timeout,
        verify_ssl=config_resolvida.verify_ssl,
        reasoning_effort=config_resolvida.reasoning_effort,
        max_tentativas=max_tentativas_llm,
        on_retentativa=on_retentativa,
    ) as llm_client:
        extrator = ExtratorMapeamentoLLM(llm_client=llm_client)
        yield GeradorTemplates(
            documentos=documentos,
            extrator=extrator,
            validador=validador,
            max_tentativas=max_tentativas_validacao,
            on_progresso=on_progresso,
        )
