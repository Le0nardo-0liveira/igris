"""Monitor de assuntos: o Jarvis vigia notícias de um tema e avisa quando sai algo novo.

Salvo em data/monitors.json. Checa a cada `every_hours` (padrão 3 h) enquanto o Jarvis está aberto.
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
import uuid

from jarvis import board, runtime
from jarvis.paths import DATA
from jarvis.tools import tool

FILE = DATA / "monitors.json"
_lock = threading.Lock()


def _load() -> list[dict]:
    try:
        return json.loads(FILE.read_text())
    except Exception:
        return []


def _save(items: list[dict]) -> None:
    FILE.write_text(json.dumps(items, ensure_ascii=False, indent=1))


def _fetch(topic: str) -> list[dict]:
    from ddgs import DDGS
    return [{"titulo": r.get("title", ""), "fonte": r.get("source", ""), "url": r.get("url", ""),
             "resumo": (r.get("body") or "")[:200]}
            for r in DDGS(timeout=8).news(topic, region="br-pt", timelimit="d", max_results=10) if r.get("url")]


def _check(mon: dict, announce: bool = True) -> list[dict]:
    news = _fetch(mon["topic"])
    seen = set(mon.get("seen", []))
    new = [n for n in news if n["url"] not in seen]
    mon["seen"] = (list(seen) + [n["url"] for n in new])[-300:]
    mon["last"] = time.time()
    if new and announce:
        md = "\n\n".join(f"**[{n['titulo']}]({n['url']})**  \n*{n['fonte']}* · {n['resumo']}" for n in new[:6])
        board.show(f"🔔 Novidades · {mon['topic']}", md, kind="monitor")
        try:
            t = f"{len(new)} novidade(s) sobre {mon['topic']}".replace('"', "")
            subprocess.run(["osascript", "-e", f'display notification "{t}" with title "Jarvis · Monitor"'],
                           capture_output=True, timeout=10)
        except Exception:
            pass
        if runtime.engine is not None:
            runtime.engine.send_text(f"[MONITOR] Saíram {len(new)} notícias novas sobre “{mon['topic']}”. "
                                     f"A principal: {new[0]['titulo']}. Avise o usuário em uma frase curta.")
    return new


def _loop() -> None:
    time.sleep(60)  # deixa o Jarvis terminar de abrir
    while True:
        try:
            with _lock:
                items = _load()
            changed = False
            for mon in items:
                if time.time() - mon.get("last", 0) >= mon.get("every_hours", 3) * 3600:
                    _check(mon)
                    changed = True
            if changed:
                with _lock:
                    current = {m["id"]: m for m in _load()}
                    for m in items:
                        if m["id"] in current:
                            current[m["id"]].update(seen=m["seen"], last=m["last"])
                    _save(list(current.values()))
        except Exception as e:
            print(f"[monitor] erro: {e}")
        time.sleep(300)


@tool(description="Gerencia o monitor de assuntos: o Jarvis vigia notícias de um tema e avisa quando "
                  "sai algo novo. action: add (vigiar tema), list, remove (pelo tema ou id), check (ver agora).",
      params={"action": "string[add|list|remove|check]: o que fazer",
              "topic": "string?: tema (ex.: 'Oruam', 'preço do bitcoin', 'vestibular USP')",
              "every_hours": "number?: de quantas em quantas horas checar (padrão 3)"})
def manage_monitor(action, topic="", every_hours=3):
    with _lock:
        items = _load()
        if action == "add":
            if not topic:
                return {"error": "qual tema devo vigiar?"}
            mon = {"id": uuid.uuid4().hex[:6], "topic": topic, "every_hours": float(every_hours or 3),
                   "seen": [], "last": 0}
            try:
                _check(mon, announce=False)  # marca o que já existe como visto
            except Exception:
                pass
            items.append(mon)
            _save(items)
            return {"status": "vigiando", "tema": topic, "a_cada_horas": mon["every_hours"]}
        if action == "list":
            out = [{"id": m["id"], "tema": m["topic"], "a_cada_horas": m["every_hours"]} for m in items]
            board.show("Monitor de assuntos",
                       "\n".join(f"- **{m['tema']}** · a cada {m['a_cada_horas']:g} h" for m in out)
                       or "Nada sendo vigiado.", kind="monitor")
            return {"total": len(out), "monitores": out}
        if action == "remove":
            key = (topic or "").lower()
            keep = [m for m in items if m["id"] != topic and m["topic"].lower() != key]
            if len(keep) == len(items):
                return {"error": f"não estou vigiando “{topic}”"}
            _save(keep)
            return {"status": "removido", "tema": topic}
        if action == "check":
            targets = [m for m in items if not topic or topic.lower() in m["topic"].lower()]
            if not targets:
                return {"error": "nenhum monitor com esse tema"}
            found = {}
            for m in targets:
                found[m["topic"]] = [n["titulo"] for n in _check(m)]
            _save(items)
            return {"novidades": found}
    return {"error": f"ação desconhecida: {action}"}


threading.Thread(target=_loop, name="monitor", daemon=True).start()
