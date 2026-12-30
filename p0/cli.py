"""Ponto de entrada de terminal para o Gerador Inteligente de Templates DOCX."""

import sys
from pathlib import Path

_SRC_DIR = str(Path(__file__).resolve().parent / "src")
if not sys.path or sys.path[0] != _SRC_DIR:
    sys.path.insert(0, _SRC_DIR)

from cli.app import main

if __name__ == "__main__":
    raise SystemExit(main())
