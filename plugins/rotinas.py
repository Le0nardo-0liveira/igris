"""Rotinas por frase: "modo aura coder", "modo trabalho", "modo descanso"…

Ficam em data/routines.json. Cada rotina é uma lista de passos:
  {"abrir": "Visual Studio Code"}   abre app ou site
  {"fechar": "Google Chrome"}       fecha app
  {"musica": "tocar"}               dá play no Spotify
  {"musica": "Oruam"}               busca e toca no Spotify (artista, música, playlist…)
  {"volume": 40}                    volume do Mac
  {"dizer": "Bora codar!"}          frase que o Jarvis fala no fim
"""
from __future__ import annotations

import json
import subprocess
import time
import unicodedata

from jarvis import board
from jarvis.paths import DATA
from jarvis.tools import tool

FILE = DATA / "routines.json"
DEFAULT = {
    "modo aura coder": [{"abrir": "Visual Studio Code"}, {"abrir": "Claude"}, {"abrir": "Spotify"},
                        {"musica": "tocar"}],
    "modo trabalho": [{"abrir": "Visual Studio Code"}, {"abrir": "Google Chrome"}],
    "modo descanso": [{"fechar": "Visual Studio Code"}, {"abrir": "Spotify"}, {"musica": "tocar"},
                      {"volume": 40}],
}
_last: dict = {}


def _plain(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower().strip())
                   if unicodedata.category(c) != "Mn")


def _load() -> dict:
    if not FILE.exists():
        FILE.write_text(json.dumps(DEFAULT, ensure_ascii=False, indent=1))
    return json.loads(FILE.read_text())


def _find(name: str, routines: dict) -> str | None:
    n = _plain(name).removeprefix("modo ").strip()
    for k in routines:
        kn = _plain(k).removeprefix("modo ").strip()
        if n == kn:
            return k
    for k in routines:
        kn = _plain(k).removeprefix("modo ").strip()
        if n and (n in kn or kn in n):
            return k
    return None


def _osa(script: str) -> str:
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()


def _running(app: str) -> bool:
    try:
        return _osa(f'application "{app}" is running') == "true"
    except Exception:
        return False


def _step(kind: str, value, state: dict) -> str:
    if kind == "abrir":
        from jarvis.skills.mac import open_app
        r = open_app(str(value))
        if r.get("error"):
            raise RuntimeError(r["error"])
        return f"abri {value}"
    if kind == "fechar":
        if _running(str(value)):
            _osa(f'tell application "{value}" to quit')
            state.setdefault("closed", []).append(str(value))
            return f"fechei {value}"
        return f"{value} já estava fechado"
    if kind == "musica":
        v = str(value).strip()
        if _plain(v) in ("tocar", "play", ""):
            subprocess.run(["open", "-g", "-a", "Spotify"], capture_output=True)
            for _ in range(16):
                try:
                    _osa('tell application "Spotify" to play')
                    if _osa('tell application "Spotify" to player state') == "playing":
                        break
                except Exception:
                    pass
                time.sleep(0.5)
            state["music"] = True
            return "dei play no Spotify"
        from plugins.spotify import play_query
        r = play_query(v)
        if r.get("error"):
            raise RuntimeError(r["error"])
        state["music"] = True
        return f"tocando {r['o_que']}"
    if kind == "volume":
        state.setdefault("volume_before", int(_osa("output volume of (get volume settings)")))
        _osa(f"set volume output volume {max(0, min(100, int(value)))}")
        return f"volume {value}"
    if kind == "dizer":
        state["say"] = str(value)
        return "ok"
    raise RuntimeError(f"passo desconhecido: {kind}")


@tool(description="Rotinas por frase. Use quando o usuário disser 'modo <algo>' (ex.: 'ativa o modo aura coder', "
                  "'modo trabalho', 'modo descanso'). action: run (ativar), exit ('sair do modo X': pausa a "
                  "música, reabre o que foi fechado e volta o volume), list (quais existem).",
      params={"name": "string?: nome da rotina como o usuário falou",
              "action": "string[run|exit|list]?: padrão run"})
def routine_run(name="", action="run"):
    routines = _load()
    if action == "list" or not name:
        board.show("Rotinas", "\n".join(f"- **{k}**: " + ", ".join(f"{list(s)[0]} {list(s.values())[0]}"
                                                               for s in v) for k, v in routines.items()),
                   kind="routine")
        return {"rotinas": list(routines)}
    key = _find(name, routines)
    if not key:
        return {"error": f"não existe a rotina “{name}”", "rotinas": list(routines)}
    if action == "exit":
        st = _last.pop(key, {})
        done = []
        if st.get("music"):
            try:
                _osa('tell application "Spotify" to pause')
                done.append("pausei a música")
            except Exception:
                pass
        for app in st.get("closed", []):
            subprocess.run(["open", "-a", app])
            done.append(f"reabri {app}")
        if "volume_before" in st:
            _osa(f"set volume output volume {st['volume_before']}")
            done.append("volume de volta")
        return {"status": "saiu", "rotina": key, "feito": done}
    state: dict = {}
    done, errors = [], []
    for step in routines[key]:
        for kind, value in step.items():
            try:
                done.append(_step(kind, value, state))
            except Exception as e:
                errors.append(f"{kind} {value}: {e}")
            time.sleep(0.3)
    _last[key] = state
    out = {"status": "ativada", "rotina": key, "feito": done}
    if errors:
        out["erros"] = errors
    if state.get("say"):
        out["diga"] = state["say"]
    return out


@tool(description="Cria ou altera uma rotina por frase. Passos em ordem, cada um um objeto: "
                  "{'abrir': app ou site}, {'fechar': app}, {'musica': 'tocar' ou o que tocar}, "
                  "{'volume': 0-100}, {'dizer': frase}. Pede confirmação.",
      params={"name": "string: nome (ex.: 'modo estudo')",
              "steps_json": "string: lista JSON de passos, ex.: [{\"abrir\":\"Notion\"},{\"musica\":\"lofi\"}]"},
      confirm="Salvar a rotina “{name}”?\n{steps_json}")
def routine_save(name, steps_json):
    steps = json.loads(steps_json)
    if not isinstance(steps, list) or not all(isinstance(s, dict) and len(s) == 1 for s in steps):
        return {"error": "steps_json precisa ser uma lista de objetos com um passo cada"}
    allowed = {"abrir", "fechar", "musica", "volume", "dizer"}
    bad = [list(s)[0] for s in steps if list(s)[0] not in allowed]
    if bad:
        return {"error": f"passos inválidos: {bad}. Use: {sorted(allowed)}"}
    routines = _load()
    key = _find(name, routines) or (name if _plain(name).startswith("modo ") else f"modo {name}")
    routines[key] = steps
    FILE.write_text(json.dumps(routines, ensure_ascii=False, indent=1))
    return {"status": "salva", "rotina": key, "passos": len(steps)}
