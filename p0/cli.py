"""Ponto de entrada de terminal para o Gerador Inteligente de Templates DOCX."""

from pathlib import Path
import sys

_SRC_DIR = str(Path(__file__).resolve().parent / "src")
if not sys.path or sys.path[0] != _SRC_DIR:
    sys.path.insert(0, _SRC_DIR)

from cli.app import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
