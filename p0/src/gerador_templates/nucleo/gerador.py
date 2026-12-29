"""Orquestrador de domínio para geração de templates Jinja a partir de documentos e planilhas."""

from pathlib import Path
from typing import cast

from gerador_templates.nucleo.contratos import (
    CallbackProgresso,
    DadosPlanilha,
    EtapaGeracao,
    ExtratorMapeamento,
    RepositorioDocumentos,
    ResultadoGeracao,
    ValidadorMapeamento,
)
from gerador_templates.nucleo.erros import ValidacaoMapeamentoError
from gerador_templates.nucleo.regras_template import validar_caminho_saida

MAX_TENTATIVAS_PADRAO = 3
_LIMITE_ERRO_RETENTATIVA = 400


def _validar_max_tentativas(valor: object) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise TypeError("max_tentativas deve ser um número inteiro.")
    if valor < 1:
        raise ValueError("max_tentativas deve ser maior ou igual a 1.")
    return valor


def _validar_on_progresso(callback: object) -> CallbackProgresso | None:
    if callback is None:
        return None
    if not callable(callback):
        raise TypeError("on_progresso deve ser chamável ou None.")
    return cast(CallbackProgresso, callback)


def _resumir_erro_validacao(exc: ValidacaoMapeamentoError) -> str:
    """Normaliza e limita o motivo de falha para evitar ecoar payloads longos no prompt e na UI."""
    mensagem = str(exc).strip() or "Erro de validação no mapeamento."
    if len(mensagem) > _LIMITE_ERRO_RETENTATIVA:
        return mensagem[: _LIMITE_ERRO_RETENTATIVA - 3] + "..."
    return mensagem


class GeradorTemplates:
    """Coordena leitura, extração, validação com retentativas e gravação do template."""

    def __init__(
        self,
        documentos: RepositorioDocumentos,
        extrator: ExtratorMapeamento,
        validador: ValidadorMapeamento,
        *,
        max_tentativas: int = MAX_TENTATIVAS_PADRAO,
        on_progresso: CallbackProgresso | None = None,
    ) -> None:
        self._documentos = documentos
        self._extrator = extrator
        self._validador = validador
        self._max_tentativas = _validar_max_tentativas(max_tentativas)
        self._on_progresso = _validar_on_progresso(on_progresso)

    @property
    def max_tentativas(self) -> int:
        """Número máximo de tentativas de extração e validação."""
        return self._max_tentativas

    @property
    def on_progresso(self) -> CallbackProgresso | None:
        """Callback opcional notificado a cada etapa da geração."""
        return self._on_progresso

    def gerar(
        self,
        docx_entrada: Path,
        xlsx_entrada: Path,
        docx_saida: Path,
    ) -> ResultadoGeracao:
        """Executa o fluxo completo de geração de template e retorna `ResultadoGeracao`.

        Pré-valida `docx_saida` antes de ler arquivos ou chamar a LLM, retenta
        exclusivamente `ValidacaoMapeamentoError` (até `max_tentativas`) e propaga
        `DocumentoError` e `LLMError` imediatamente sem gravar saída.
        """
        validar_caminho_saida(docx_entrada, docx_saida)

        texto_base = self._documentos.ler_docx(docx_entrada)
        self._notificar(
            EtapaGeracao.LEITURA_DOCX,
            f"Documento base lido: {docx_entrada.name}",
        )

        dados_planilha = self._documentos.ler_planilha(xlsx_entrada)
        self._notificar(
            EtapaGeracao.LEITURA_PLANILHA,
            f"Planilha lida: {xlsx_entrada.name}",
        )

        self._notificar(
            EtapaGeracao.EXTRACAO_MAPEAMENTO,
            "Analisando documento e gerando mapeamento...",
        )
        mapeamento, tentativas_utilizadas = self._extrair_e_validar(texto_base, dados_planilha)

        resumo = "; ".join(f"{trecho} -> {coluna}" for trecho, coluna in mapeamento.items())
        self._notificar(
            EtapaGeracao.VALIDACAO_MAPEAMENTO,
            f"Campos mapeados: {resumo}",
        )

        self._documentos.salvar_template(docx_entrada, dict(mapeamento), docx_saida)
        self._notificar(
            EtapaGeracao.GRAVACAO_TEMPLATE,
            f"Template salvo em: {docx_saida}",
        )

        return ResultadoGeracao(
            mapeamento=mapeamento,
            caminho_saida=docx_saida,
            tentativas_utilizadas=tentativas_utilizadas,
        )

    def _extrair_e_validar(
        self,
        texto_base: str,
        dados_planilha: DadosPlanilha,
    ) -> tuple[dict[str, str], int]:
        erro_anterior: str | None = None
        for tentativa in range(1, self._max_tentativas + 1):
            resposta_bruta = self._extrator.extrair(
                texto_base,
                dados_planilha,
                erro_anterior=erro_anterior,
            )
            try:
                mapeamento = self._validador.validar(
                    resposta_bruta,
                    texto_base,
                    dados_planilha.colunas,
                )
                return mapeamento, tentativa
            except ValidacaoMapeamentoError as exc:
                if tentativa == self._max_tentativas:
                    raise
                erro_anterior = _resumir_erro_validacao(exc)
                self._notificar(
                    EtapaGeracao.RETENTATIVA_VALIDACAO,
                    f"Tentativa {tentativa}/{self._max_tentativas} falhou ({erro_anterior}). Tentando corrigir...",
                )

        raise AssertionError("Fluxo inalcançável (max_tentativas >= 1)")

    def _notificar(self, etapa: EtapaGeracao, mensagem: str) -> None:
        if self._on_progresso is not None:
            self._on_progresso(etapa, mensagem)
