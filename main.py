"""Jarvis 2 — ponto de entrada.  Rode:  python3 main.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from jarvis.app import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run())
