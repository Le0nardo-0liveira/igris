"""terminal_run: roda um comando de terminal (zsh) — sempre com confirmação na tela.

Usado principalmente para executar tutoriais (learn_from_link goal=fazer): instalar
algo com brew/pip/npm, criar pastas, rodar scripts. Nunca roda sem você aprovar.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from jarvis import board
from jarvis.tools import tool

# coisas que nem com confirmação valem o risco de vir de um vídeo/página
_BLOCK = [r"\brm\s+-[a-z]*r[a-z]*f?\s+(/|~|\$HOME)\s*($|;|&)", r"\bsudo\b", r"\bmkfs\b", r"\bdd\s+if=",
          r":\(\)\s*\{", r"\bshutdown\b", r"\breboot\b", r"diskutil\s+erase", r"curl[^|]*\|\s*(sudo\s+)?(ba|z)?sh",
          r"wget[^|]*\|\s*(sudo\s+)?(ba|z)?sh", r"sh\s+-c\s+[\"']?\$\(\s*(curl|wget)"]


def _confirm(args: dict) -> str:
    where = args.get("cwd") or "~"
    return f"Rodar no Terminal (em {where}):\n\n{args.get('command', '')}"


@tool(description="Roda um comando de terminal (zsh) no Mac e devolve a saída. SEMPRE pede confirmação na tela "
                  "mostrando o comando. Use para executar tutoriais (instalar com brew/pip/npm, criar projeto, "
                  "rodar script) quando o usuário pediu para você FAZER. Um comando por vez; confira a saída "
                  "antes do próximo. Não use sudo nem comandos destrutivos.",
      params={"command": "string: o comando exato",
              "cwd": "string?: pasta onde rodar (padrão: pasta pessoal)",
              "timeout": "integer?: segundos até desistir (padrão 180, máx. 900)"},
      confirm=_confirm)
def terminal_run(command, cwd="", timeout=180):
    for pat in _BLOCK:
        if re.search(pat, command, re.I):
            return {"error": "comando bloqueado por segurança (sudo, apagar tudo, formatar, curl|sh…). "
                             "Mostre o comando para o usuário rodar ele mesmo, se ele quiser."}
    folder = Path(os.path.expanduser(cwd or "~"))
    if not folder.is_dir():
        return {"error": f"a pasta {folder} não existe"}
    try:
        r = subprocess.run(["/bin/zsh", "-lc", command], cwd=folder, capture_output=True, text=True,
                           timeout=max(5, min(900, int(timeout or 180))), stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"error": f"o comando passou de {timeout}s e foi interrompido"}
    out = (r.stdout or "")[-6000:]
    err = (r.stderr or "")[-3000:]
    board.show(f"⌨ {command[:60]}", f"```\n$ {command}\n{out}{err}\n```\ncódigo de saída: {r.returncode}",
               kind="code")
    return {"ok": r.returncode == 0, "codigo_saida": r.returncode, "saida": out, "erros": err}
