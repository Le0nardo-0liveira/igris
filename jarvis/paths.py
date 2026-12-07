"""Caminhos do projeto. Tudo que é do usuário (chaves, memória) fica em data/."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PLUGINS = ROOT / "plugins"
SKILLS = ROOT / "jarvis" / "skills"

DATA.mkdir(exist_ok=True)
