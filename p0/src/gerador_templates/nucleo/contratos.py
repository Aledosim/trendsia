"""Contratos, fases do fluxo e modelos de dados do núcleo de domínio."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol, runtime_checkable


class EtapaGeracao(Enum):
    """Fases do fluxo principal de geração de template emitidas via on_progresso."""

    LEITURA_DOCX = "leitura_docx"
    LEITURA_PLANILHA = "leitura_planilha"
    EXTRACAO_MAPEAMENTO = "extracao_mapeamento"
    RETENTATIVA_VALIDACAO = "retentativa_validacao"
    VALIDACAO_MAPEAMENTO = "validacao_mapeamento"
    GRAVACAO_TEMPLATE = "gravacao_template"


CallbackProgresso = Callable[[EtapaGeracao, str], None]


@dataclass(frozen=True)
class DadosPlanilha:
    """Representação em memória das colunas e linhas de amostra da planilha."""

    colunas: tuple[str, ...]
    amostras: tuple[dict[str, object], ...]


@dataclass(frozen=True)
class ResultadoGeracao:
    """Resumo retornado ao concluir a geração de um template."""

    mapeamento: dict[str, str]
    caminho_saida: Path
    tentativas_utilizadas: int


@runtime_checkable
class LLMClient(Protocol):
    """Contrato mínimo para comunicação com um provedor de LLM."""

    def completar(self, system_prompt: str, user_prompt: str) -> str:
        """Envia os prompts de sistema e usuário à LLM e retorna o texto bruto da resposta.

        Deve levantar `LLMError` em falhas de transporte, autenticação ou resposta inválida.
        """
        ...


@runtime_checkable
class RepositorioDocumentos(Protocol):
    """Contrato de entrada e saída para leitura de documentos/planilhas e gravação do template."""

    def ler_docx(self, caminho: Path) -> str:
        """Lê o texto do `.docx` de entrada ou levanta `DocumentoError` se inválido/vazio."""
        ...

    def ler_planilha(self, caminho: Path) -> DadosPlanilha:
        """Lê cabeçalho e amostras da planilha `.xlsx` ou levanta `DocumentoError`."""
        ...

    def salvar_template(
        self,
        caminho_entrada: Path,
        mapeamento: dict[str, str],
        caminho_saida: Path,
    ) -> None:
        """Aplica `mapeamento` sobre `caminho_entrada` e grava o template em `caminho_saida`."""
        ...


@runtime_checkable
class ExtratorMapeamento(Protocol):
    """Contrato para extração bruta do mapeamento via prompts enviados à LLM."""

    def extrair(
        self,
        texto_base: str,
        dados_planilha: DadosPlanilha,
        erro_anterior: str | None = None,
    ) -> str:
        """Solicita à LLM o mapeamento JSON, incluindo `erro_anterior` em retentativas."""
        ...


@runtime_checkable
class ValidadorMapeamento(Protocol):
    """Contrato para limpeza, parse e validação estrita do mapeamento retornado pela LLM."""

    def validar(
        self,
        resposta_bruta: str,
        texto_base: str,
        colunas: tuple[str, ...],
    ) -> dict[str, str]:
        """Limpa, parseia e valida `resposta_bruta`, retornando `{trecho: coluna}`.

        Deve levantar `ValidacaoMapeamentoError` se o JSON ou o mapeamento for inválido.
        """
        ...
