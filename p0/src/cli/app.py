"""Interface de linha de comando para geração de templates Jinja (.docx)."""

import argparse
from collections.abc import Sequence
from pathlib import Path
import sys

from gerador_templates.composicao import criar_gerador
from gerador_templates.nucleo.contratos import EtapaGeracao
from gerador_templates.nucleo.erros import GeradorTemplatesError


_PREFIXOS_ETAPA: dict[EtapaGeracao, str] = {
    EtapaGeracao.EXTRACAO_MAPEAMENTO: "[...]",
    EtapaGeracao.RETENTATIVA_VALIDACAO: "[Aviso]",
}


def criar_parser() -> argparse.ArgumentParser:
    """Constrói o parser de argumentos da CLI com o subcomando `gerar-template`."""
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description=(
            "Gera um template Jinja (.docx) a partir de um documento Word base "
            "e uma planilha Excel (.xlsx)."
        ),
    )
    subparsers = parser.add_subparsers(dest="comando", required=True)

    gerar_parser = subparsers.add_parser(
        "gerar-template",
        help="Analisa o documento base e a planilha para gerar o template .docx.",
        description=(
            "Lê um documento .docx de exemplo e uma planilha .xlsx, mapeia os "
            "campos variáveis com a LLM e grava o template Jinja no caminho de saída."
        ),
    )
    gerar_parser.add_argument(
        "docx",
        type=Path,
        help="Caminho do documento Word (.docx) usado como exemplo base.",
    )
    gerar_parser.add_argument(
        "xlsx",
        type=Path,
        help="Caminho da planilha Excel (.xlsx) com cabeçalhos e amostras.",
    )
    gerar_parser.add_argument(
        "-o",
        "--saida",
        required=True,
        type=Path,
        help="Caminho do arquivo .docx de template que será gerado.",
    )
    return parser


def _exibir_progresso(etapa: EtapaGeracao, mensagem: str) -> None:
    """Imprime o andamento de cada etapa do fluxo principal na saída padrão."""
    prefixo = _PREFIXOS_ETAPA.get(etapa, "[OK]")
    print(f"{prefixo} {mensagem}", flush=True)


def _exibir_retentativa(tentativa_atual: int, max_tentativas: int, motivo: str) -> None:
    """Imprime avisos de retentativa de rede/HTTP da LLM na saída de erro."""
    print(
        f"[Aviso] Falha temporária na comunicação com a LLM "
        f"(tentativa {tentativa_atual}/{max_tentativas}): {motivo}",
        file=sys.stderr,
        flush=True,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Executa a CLI a partir de `argv` (ou `sys.argv`) e retorna o código de saída."""
    parser = criar_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        with criar_gerador(
            on_progresso=_exibir_progresso,
            on_retentativa=_exibir_retentativa,
        ) as gerador:
            gerador.gerar(args.docx, args.xlsx, args.saida)
    except GeradorTemplatesError as exc:
        print(f"Erro: {exc}", file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        print("\nOperação cancelada pelo usuário.", file=sys.stderr, flush=True)
        return 130

    return 0
