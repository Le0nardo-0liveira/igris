"""Alertas do sistema por voz: bateria baixa, disco cheio, CPU ou memória altas por muito tempo.

Uma thread de fundo checa a cada 20 s. Os limites ficam em data/alerts.json
(e dá para mudar por voz com a tool system_alerts).
"""
from __future__ import annotations

import json
import subprocess
import threading
import time

import psutil

from jarvis import board, runtime
from jarvis.paths import DATA
from jarvis.tools import tool

FILE = DATA / "alerts.json"
DEFAULTS = {"enabled": True, "battery": 20, "disk_gb": 10, "cpu": 90, "ram": 92}
INTERVAL = 20
SUSTAIN = 3            # leituras seguidas acima do limite (≈1 min) antes de avisar CPU/RAM
COOLDOWN = {"disk": 6 * 3600, "cpu": 30 * 60, "ram": 30 * 60}


def load_cfg() -> dict:
    try:
        return {**DEFAULTS, **json.loads(FILE.read_text())}
    except Exception:
        return dict(DEFAULTS)


def _save_cfg(cfg: dict) -> None:
    FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=1))


def new_state() -> dict:
    return {"bat_fired": set(), "high": {"cpu": 0, "ram": 0}, "last": {}}


def check(state: dict, m: dict, cfg: dict, now: float) -> list[str]:
    """Regras puras (testáveis): recebe as leituras `m` e devolve as mensagens a falar."""
    out: list[str] = []
    if not cfg.get("enabled", True):
        return out
    bat, plugged = m.get("battery"), m.get("plugged")
    if bat is not None:
        if plugged:
            state["bat_fired"].clear()
        else:
            levels = sorted({int(cfg["battery"]), 10, 5}, reverse=True)
            hit = [lv for lv in levels if bat <= lv and lv not in state["bat_fired"]]
            if hit:
                state["bat_fired"].update(lv for lv in levels if lv >= min(hit))
                urg = "Bateria muito baixa" if bat <= 10 else "Bateria baixa"
                out.append(f"{urg}: {bat:.0f}%. Coloque o carregador.")
    if m.get("disk_free_gb") is not None and m["disk_free_gb"] < cfg["disk_gb"]:
        if now - state["last"].get("disk", float("-inf")) > COOLDOWN["disk"]:
            state["last"]["disk"] = now
            out.append(f"Disco quase cheio: só {m['disk_free_gb']:.1f} GB livres.")
    for key, label in (("cpu", "Processador"), ("ram", "Memória")):
        val = m.get(key)
        if val is None:
            continue
        state["high"][key] = state["high"][key] + 1 if val >= cfg[key] else 0
        if state["high"][key] >= SUSTAIN and now - state["last"].get(key, float("-inf")) > COOLDOWN[key]:
            state["last"][key] = now
            top = f" O que mais pesa é o {m['top_' + key]}." if m.get("top_" + key) else ""
            out.append(f"{label} em {val:.0f}% há mais de um minuto.{top}")
    return out


def _top(attr: str) -> str:
    best, name = 0.0, ""
    for p in psutil.process_iter(["name", attr]):
        v = p.info.get(attr) or 0
        if v > best:
            best, name = v, p.info.get("name") or ""
    return name


def read_metrics() -> dict:
    bat = psutil.sensors_battery()
    m = {"battery": bat.percent if bat else None, "plugged": bat.power_plugged if bat else None,
         "disk_free_gb": psutil.disk_usage("/").free / 1e9,
         "cpu": psutil.cpu_percent(interval=None), "ram": psutil.virtual_memory().percent}
    return m


def _speak(msg: str) -> None:
    board.show("⚠️ Alerta do sistema", f"## {msg}", kind="status")
    try:
        safe = msg.replace("\\", "\\\\").replace('"', '\\"')
        subprocess.run(["osascript", "-e", f'display notification "{safe}" with title "Jarvis · Sistema" sound name "Funk"'],
                       capture_output=True, timeout=10)
    except Exception:
        pass
    eng = runtime.engine
    if eng is not None:
        eng.send_text(f"[ALERTA DO SISTEMA AGORA] Avise o usuário em voz, curto e natural: {msg}")


def _loop() -> None:
    state = new_state()
    psutil.cpu_percent(interval=None)  # primeira leitura de CPU é sempre 0
    time.sleep(60)  # deixa o Jarvis terminar de abrir
    while True:
        try:
            cfg = load_cfg()
            m = read_metrics()
            if cfg.get("enabled", True):
                if m["cpu"] >= cfg["cpu"] and state["high"]["cpu"] + 1 >= SUSTAIN:
                    m["top_cpu"] = _top("cpu_percent")
                if m["ram"] >= cfg["ram"] and state["high"]["ram"] + 1 >= SUSTAIN:
                    m["top_ram"] = _top("memory_percent")
            for msg in check(state, m, cfg, time.time()):
                _speak(msg)
        except Exception as e:
            print(f"[alertas] erro: {e}")
        time.sleep(INTERVAL)


@tool(description="Alertas do sistema por voz (bateria baixa, disco cheio, CPU/memória altas): ver como estão, "
                  "ligar, desligar ou mudar os limites.",
      params={"action": "string[status|on|off|set]: o que fazer",
              "battery": "integer?: avisar quando a bateria ficar abaixo de X%",
              "disk_gb": "integer?: avisar quando o disco tiver menos de X GB livres",
              "cpu": "integer?: avisar com CPU acima de X% por mais de 1 minuto",
              "ram": "integer?: avisar com memória acima de X% por mais de 1 minuto"})
def system_alerts(action="status", battery=None, disk_gb=None, cpu=None, ram=None):
    cfg = load_cfg()
    if action in ("on", "off"):
        cfg["enabled"] = action == "on"
    elif action == "set":
        for k, v in (("battery", battery), ("disk_gb", disk_gb), ("cpu", cpu), ("ram", ram)):
            if v is not None:
                cfg[k] = int(v)
    if action != "status":
        _save_cfg(cfg)
    txt = (f"**{'Ligados' if cfg['enabled'] else 'Desligados'}**  \nbateria < {cfg['battery']}% · "
           f"disco < {cfg['disk_gb']} GB · CPU > {cfg['cpu']}% · memória > {cfg['ram']}%")
    board.show("⚠️ Alertas do sistema", txt, kind="status")
    return {"ligados": cfg["enabled"], "limites": {k: cfg[k] for k in ("battery", "disk_gb", "cpu", "ram")}}


threading.Thread(target=_loop, name="alertas", daemon=True).start()
