"""Lembretes com hora: o Jarvis avisa por voz, no quadro e com notificação do macOS.

Ficam salvos em data/reminders.json, então sobrevivem a reiniciar o Jarvis.
Se o Jarvis estava fechado na hora, avisa assim que abrir (até 12 h de atraso).
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
import uuid
from datetime import datetime, timedelta

from jarvis import board, runtime, undo
from jarvis.paths import DATA
from jarvis.tools import tool

FILE = DATA / "reminders.json"
_lock = threading.Lock()
_WD = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def _load() -> list[dict]:
    try:
        return json.loads(FILE.read_text())
    except Exception:
        return []


def _save(items: list[dict]) -> None:
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    tmp.replace(FILE)


def _human(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    today = datetime.now().date()
    if d.date() == today:
        day = "hoje"
    elif d.date() == today + timedelta(days=1):
        day = "amanhã"
    else:
        day = f"{_WD[d.weekday()]} {d:%d/%m}"
    return f"{day} às {d:%H:%M}"


def _notify(text: str) -> None:
    safe = text.replace("\\", "\\\\").replace('"', '\\"')
    subprocess.run(["osascript", "-e",
                    f'display notification "{safe}" with title "Jarvis · Lembrete" sound name "Glass"'],
                   capture_output=True, timeout=10)


def _fire(item: dict, late_min: int) -> None:
    text = item["text"]
    board.show("⏰ Lembrete", f"## {text}" + (f"\n\n(era para {late_min} min atrás)" if late_min > 2 else ""),
               kind="reminder")
    try:
        _notify(text)
    except Exception:
        pass
    try:  # também no celular, se o Telegram estiver ligado
        from jarvis import telegram
        telegram.notify(f"⏰ Lembrete: {text}")
    except Exception:
        pass
    eng = runtime.engine
    if eng is not None:
        extra = f" (atrasado {late_min} minutos, o Jarvis estava fechado)" if late_min > 2 else ""
        eng.send_text(f"[LEMBRETE DISPARADO AGORA{extra}] Avise o usuário em voz, curto e natural: {text}")


def _next(item: dict) -> float | None:
    step = {"diario": 1, "semanal": 7}.get(item.get("repeat", ""))
    if not step:
        return None
    nxt = datetime.fromtimestamp(item["at"])
    while nxt.timestamp() <= time.time():
        nxt += timedelta(days=step)
    return nxt.timestamp()


def _loop() -> None:
    while True:
        try:
            now = time.time()
            due = []
            with _lock:
                items = _load()
                keep = []
                for it in items:
                    if it["at"] <= now:
                        late = int((now - it["at"]) // 60)
                        if late <= 12 * 60:
                            due.append((it, late))
                        nxt = _next(it)
                        if nxt:
                            keep.append({**it, "at": nxt})
                    else:
                        keep.append(it)
                if len(keep) != len(items) or due:
                    _save(keep)
            for it, late in due:
                _fire(it, late)
        except Exception as e:
            print(f"[lembretes] erro: {e}")
        time.sleep(10)


def _when(at: str, in_minutes) -> float:
    if in_minutes:
        return time.time() + float(in_minutes) * 60
    if not at:
        raise ValueError("diga quando: 'at' (data/hora) ou 'in_minutes'")
    at = at.strip().replace(" ", "T")
    if "T" not in at and len(at) <= 5:  # só a hora: hoje, ou amanhã se já passou
        h, m = (at.split(":") + ["0"])[:2]
        d = datetime.now().replace(hour=int(h), minute=int(m), second=0, microsecond=0)
        if d.timestamp() <= time.time():
            d += timedelta(days=1)
        return d.timestamp()
    d = datetime.fromisoformat(at)
    if d.tzinfo:
        d = d.astimezone().replace(tzinfo=None)
    return d.timestamp()


@tool(description="Cria um lembrete com hora. O Jarvis avisa por voz, no quadro e com notificação. "
                  "Use 'in_minutes' para 'daqui a X minutos' ou 'at' para uma hora/data.",
      params={"text": "string: do que lembrar (ex.: tomar remédio)",
              "at": "string?: quando: HH:MM (hoje/amanhã) ou AAAA-MM-DDTHH:MM",
              "in_minutes": "number?: daqui a quantos minutos",
              "repeat": "string[nao|diario|semanal]?: repetir (padrão: não)"})
def reminder_create(text, at="", in_minutes=None, repeat="nao"):
    ts = _when(at, in_minutes)
    if ts < time.time() - 30:
        return {"error": f"essa hora já passou ({_human(ts)})"}
    item = {"id": uuid.uuid4().hex[:6], "text": text, "at": ts,
            "repeat": repeat if repeat in ("diario", "semanal") else "", "created": time.time()}
    with _lock:
        items = _load()
        items.append(item)
        _save(items)
    def remove():
        with _lock:
            _save([i for i in _load() if i["id"] != item["id"]])
    undo.push(f"criar lembrete “{text}”", remove)
    when = _human(ts) + (" (todo dia)" if item["repeat"] == "diario" else
                         " (toda semana)" if item["repeat"] == "semanal" else "")
    board.show("Lembrete criado", f"**{text}**  \n⏰ {when}", kind="reminder")
    return {"status": "criado", "id": item["id"], "texto": text, "quando": when}


@tool(description="Lista os lembretes pendentes.", params={})
def reminder_list():
    with _lock:
        items = sorted(_load(), key=lambda i: i["at"])
    out = [{"id": i["id"], "texto": i["text"], "quando": _human(i["at"]), "repete": i.get("repeat") or "não"}
           for i in items]
    rows = "\n".join(f"| {o['quando']} | {o['texto']} | {o['repete']} |" for o in out)
    board.show("Lembretes", f"| quando | o quê | repete |\n|---|---|---|\n{rows}" if out else "Nenhum lembrete.",
               kind="reminder")
    return {"total": len(out), "lembretes": out}


@tool(description="Apaga um lembrete pelo id (veja reminder_list).",
      params={"id": "string: id do lembrete"})
def reminder_delete(id):
    with _lock:
        items = _load()
        gone = [i for i in items if i["id"] == id]
        if not gone:
            return {"error": f"lembrete {id} não encontrado"}
        _save([i for i in items if i["id"] != id])

    def restore():
        with _lock:
            cur = _load()
            cur.append(gone[0])
            _save(cur)
    undo.push(f"apagar lembrete “{gone[0]['text']}”", restore)
    return {"status": "apagado", "texto": gone[0]["text"]}


threading.Thread(target=_loop, name="lembretes", daemon=True).start()
