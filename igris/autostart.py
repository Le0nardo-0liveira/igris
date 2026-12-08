"""Abrir o Igris ao iniciar o Mac (LaunchAgent do usuário)."""
import plistlib
import sys
from pathlib import Path

from .paths import DATA, ROOT

PLIST = Path.home() / "Library" / "LaunchAgents" / "com.igris.app.plist"


def enabled() -> bool:
    return PLIST.exists()


def set_enabled(on: bool) -> None:
    if not on:
        PLIST.unlink(missing_ok=True)
        return
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    with PLIST.open("wb") as f:
        plistlib.dump({
            "Label": "com.igris.app",
            "ProgramArguments": [sys.executable, str(ROOT / "main.py")],
            "WorkingDirectory": str(ROOT),
            "RunAtLoad": True,
            "StandardOutPath": str(DATA / "igris.log"),
            "StandardErrorPath": str(DATA / "igris.log"),
        }, f)
