"""Abrir o Jarvis ao iniciar o Mac (LaunchAgent do usuário)."""
import plistlib
import sys
from pathlib import Path

from .paths import DATA, ROOT

PLIST = Path.home() / "Library" / "LaunchAgents" / "com.jarvis2.app.plist"


def enabled() -> bool:
    return PLIST.exists()


def set_enabled(on: bool) -> None:
    if not on:
        PLIST.unlink(missing_ok=True)
        return
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    with PLIST.open("wb") as f:
        plistlib.dump({
            "Label": "com.jarvis2.app",
            "ProgramArguments": [sys.executable, str(ROOT / "main.py")],
            "WorkingDirectory": str(ROOT),
            "RunAtLoad": True,
            "StandardOutPath": str(DATA / "jarvis.log"),
            "StandardErrorPath": str(DATA / "jarvis.log"),
        }, f)
