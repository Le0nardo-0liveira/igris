"""Vigia as sessões do Claude Code (estilo "pet que cuida do seu Claude").

Lê o fim dos transcritos em ~/.claude/projects/*/*.jsonl a cada segundo e diz:
- o que cada sessão ativa está fazendo agora ("Lê auth.ts", "Edita LoginForm.tsx", "Pensando…");
- quando uma sessão termina a vez dela (concluído + trecho da resposta);
- quando uma ferramenta fica parada sem resultado: provavelmente pedindo permissão.

Só leitura: não mexe em nada do Claude Code.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

ROOT = Path.home() / ".claude" / "projects"
ACTIVE_S = 90        # sessão sem escrita há mais que isso não aparece como ativa
WAIT_S = 6           # ferramenta sem resultado há mais que isso: deve estar pedindo permissão
TAIL = 96 * 1024

VERB = {"Read": "Lê", "Edit": "Edita", "Write": "Escreve", "MultiEdit": "Edita", "NotebookEdit": "Edita",
        "Bash": "Roda", "Grep": "Pesquisa", "Glob": "Procura", "WebFetch": "Abre", "WebSearch": "Pesquisa",
        "Agent": "Delega", "Task": "Delega", "TodoWrite": "Planeja"}


def _short(s: str, n: int = 46) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _describe(tool: dict) -> str:
    name = tool.get("name") or "?"
    inp = tool.get("input") or {}
    verb = VERB.get(name, name.split("__")[-1])
    arg = (inp.get("file_path") or inp.get("path") or inp.get("pattern") or inp.get("command")
           or inp.get("query") or inp.get("url") or inp.get("description") or "")
    if inp.get("file_path"):
        arg = "/".join(Path(arg).parts[-2:])
    return _short(f"{verb} · {arg}" if arg else verb)


def _read_tail(p: Path) -> list[dict]:
    try:
        with p.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - TAIL))
            raw = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return []
    if size > TAIL:
        raw = raw[1:]           # primeira linha provavelmente cortada
    out = []
    for line in raw:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") in ("user", "assistant") and not d.get("isSidechain"):
            out.append(d)
    return out


def _state(entries: list[dict]) -> dict | None:
    """status: work | wait | done, com texto e detalhe."""
    if not entries:
        return None
    cwd = next((e.get("cwd") for e in reversed(entries) if e.get("cwd")), "") or ""
    project = Path(cwd).name or "claude"
    last = entries[-1]
    msg = last.get("message") or {}
    content = msg.get("content")
    blocks = content if isinstance(content, list) else [{"type": "text", "text": content or ""}]
    if last["type"] == "assistant":
        tools = [b for b in blocks if b.get("type") == "tool_use"]
        if tools:
            return {"project": project, "cwd": cwd, "status": "tool", "detail": _describe(tools[-1]),
                    "tool": tools[-1].get("name")}
        texts = [b.get("text", "") for b in blocks if b.get("type") == "text" and b.get("text")]
        if msg.get("stop_reason") == "end_turn" and texts:
            return {"project": project, "cwd": cwd, "status": "done", "detail": _short(texts[-1], 240)}
        return {"project": project, "cwd": cwd, "status": "work", "detail": "Pensando…"}
    # user: resultado de ferramenta ou mensagem nova -> modelo pensando
    return {"project": project, "cwd": cwd, "status": "work", "detail": "Pensando…"}


class ClaudeWatch(QObject):
    live = pyqtSignal(object)      # lista de sessões ativas [{project, detail, status, ...}]
    done = pyqtSignal(object)      # sessão terminou a vez: {project, detail, cwd}
    waiting = pyqtSignal(object)   # ferramenta parada: {project, detail, cwd}

    def __init__(self, parent=None):
        super().__init__(parent)
        self._seen: dict[str, tuple[float, str]] = {}   # arquivo -> (mtime, assinatura do último aviso)
        self._t = QTimer(self, interval=1000, timeout=self.poll)

    def start(self) -> None:
        self.poll(first=True)
        self._t.start()

    def stop(self) -> None:
        self._t.stop()

    def poll(self, first: bool = False) -> None:
        if not ROOT.is_dir():
            return
        now = time.time()
        active = []
        try:
            files = [p for p in ROOT.glob("*/*.jsonl") if now - p.stat().st_mtime < ACTIVE_S]
        except OSError:
            return
        for p in files:
            mt = p.stat().st_mtime
            st = _state(_read_tail(p))
            if not st:
                continue
            key = str(p)
            sig = f"{st['status']}|{st['detail']}"
            prev = self._seen.get(key, (0.0, ""))
            if st["status"] == "done":
                if prev[1] != sig and not first:
                    self.done.emit(st)
                self._seen[key] = (mt, sig)
                continue
            if st["status"] == "tool" and now - mt > WAIT_S:
                wsig = "wait|" + st["detail"]
                if prev[1] != wsig and not first:
                    self.waiting.emit(st)
                self._seen[key] = (mt, wsig)
                st = dict(st, status="wait")
            else:
                self._seen[key] = (mt, sig)
            active.append(st)
        self.live.emit(active)


watch: ClaudeWatch | None = None


def get() -> ClaudeWatch:
    global watch
    if watch is None:
        watch = ClaudeWatch()
    return watch
