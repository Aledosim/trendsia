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

    def completar(self, system_prompt: str, user_prompt: str) -> str: ...


@runtime_checkable
class RepositorioDocumentos(Protocol):
    """Contrato de entrada e saída para leitura de documentos/planilhas e gravação do template."""

    def ler_docx(self, caminho: Path) -> str: ...

    def ler_planilha(self, caminho: Path) -> DadosPlanilha: ...

    def salvar_template(
        self,
        caminho_entrada: Path,
        mapeamento: dict[str, str],
        caminho_saida: Path,
    ) -> None: ...


@runtime_checkable
class ExtratorMapeamento(Protocol):
    """Contrato para extração bruta do mapeamento via prompts enviados à LLM."""

    def extrair(
        self,
        texto_base: str,
        dados_planilha: DadosPlanilha,
        erro_anterior: str | None = None,
    ) -> str: ...


@runtime_checkable
class ValidadorMapeamento(Protocol):
    """Contrato para limpeza, parse e validação estrita do mapeamento retornado pela LLM."""

    def validar(
        self,
        resposta_bruta: str,
        texto_base: str,
        colunas: tuple[str, ...],
    ) -> dict[str, str]: ...
