"""Controle do Mac: abrir apps, ajustes do sistema e status."""
from __future__ import annotations

import difflib
import re
import subprocess
import time
from pathlib import Path

from jarvis import board, undo
from jarvis.tools import tool


def _osa(script: str) -> str:
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "osascript falhou")
    return r.stdout.strip()


def _keys(key: str, mods: str = "command down") -> None:
    _osa(f'tell application "System Events" to keystroke "{key}" using {{{mods}}}')


def _keycode(code: int, times: int = 1) -> None:
    for _ in range(times):
        _osa(f'tell application "System Events" to key code {code}')


_APP_DIRS = [Path("/Applications"), Path("/System/Applications"),
             Path("/System/Applications/Utilities"), Path.home() / "Applications"]


def _find_app(name: str) -> str | None:
    apps = {}
    for d in _APP_DIRS:
        if d.exists():
            for p in d.glob("*.app"):
                apps[p.stem.lower()] = str(p)
    key = name.lower().strip()
    if key in apps:
        return apps[key]
    for k, v in apps.items():
        if key in k:
            return v
    match = difflib.get_close_matches(key, apps.keys(), n=1, cutoff=0.6)
    return apps[match[0]] if match else None


@tool(description="Abre um aplicativo do Mac ou um site/URL no navegador.",
      params={"target": "string: nome do app (ex.: Spotify, Safari, Visual Studio Code) ou um site/URL"})
def open_app(target):
    t = target.strip()
    if re.match(r"^(https?://|www\.)", t) or re.match(r"^[\w.-]+\.(com|br|net|org|io|dev|app|ai|gov)(/|$)", t):
        url = t if t.startswith("http") else "https://" + t
        subprocess.run(["open", url])
        return {"status": "aberto", "url": url}
    path = _find_app(t)
    if not path:
        return {"error": f"não encontrei o app “{t}” neste Mac"}
    subprocess.run(["open", path])
    return {"status": "aberto", "app": Path(path).stem}


def _get_volume() -> int:
    return int(_osa("output volume of (get volume settings)"))


def _set_volume(v: int) -> None:
    _osa(f"set volume output volume {max(0, min(100, int(v)))}")


def _dark() -> bool:
    return _osa('tell application "System Events" to tell appearance preferences to get dark mode') == "true"


def _set_dark(on: bool) -> None:
    _osa(f'tell application "System Events" to tell appearance preferences to set dark mode to {str(on).lower()}')


def _wifi_device() -> str:
    out = subprocess.run(["networksetup", "-listallhardwareports"], capture_output=True, text=True).stdout
    m = re.search(r"Hardware Port: Wi-Fi\nDevice: (\w+)", out)
    return m.group(1) if m else "en0"


_SENSITIVE = {
    "restart": "Reiniciar o Mac agora?",
    "shutdown": "Desligar o Mac agora?",
    "wifi_off": "Desligar o Wi-Fi?",
    "sleep": "Colocar o Mac para dormir?",
}

ACTIONS = ("volume|volume_up|volume_down|mute|unmute|brightness_up|brightness_down|"
           "dark_mode|light_mode|lock_screen|sleep|screenshot|restart|shutdown|wifi_on|wifi_off|"
           "minimize_window|fullscreen|new_tab|close_tab|zoom_in|zoom_out")


@tool(description="Ajustes do computador: volume, brilho, modo escuro, Wi-Fi, bloquear tela, "
                  "captura de tela, janelas, abas, zoom, reiniciar e desligar.",
      params={"action": f"string[{ACTIONS}]: o ajuste",
              "value": "integer?: valor de 0 a 100 (para 'volume')"},
      confirm=lambda a: _SENSITIVE.get(a.get("action", "")))
def computer_settings(action, value=None):
    if action in ("volume", "volume_up", "volume_down"):
        before = _get_volume()
        new = int(value) if action == "volume" and value is not None else before + (10 if action == "volume_up" else -10)
        _set_volume(new)
        undo.push(f"volume de volta para {before}", lambda: _set_volume(before))
        return {"status": "ok", "volume": max(0, min(100, new))}
    if action in ("mute", "unmute"):
        _osa(f"set volume output muted {'true' if action == 'mute' else 'false'}")
        return {"status": "ok"}
    if action in ("brightness_up", "brightness_down"):
        _keycode(144 if action == "brightness_up" else 145, 2)
        return {"status": "ok"}
    if action in ("dark_mode", "light_mode"):
        before = _dark()
        _set_dark(action == "dark_mode")
        undo.push("tema anterior", lambda: _set_dark(before))
        return {"status": "ok"}
    if action == "lock_screen":
        _keys("q", "command down, control down")
        return {"status": "tela bloqueada"}
    if action == "sleep":
        subprocess.run(["pmset", "sleepnow"])
        return {"status": "dormindo"}
    if action == "screenshot":
        path = Path.home() / "Desktop" / f"Captura {time.strftime('%Y-%m-%d %H.%M.%S')}.png"
        subprocess.run(["screencapture", "-x", str(path)])
        board.show("Captura de tela", path.name, image=str(path), kind="image")
        return {"status": "salvo", "arquivo": str(path)}
    if action == "restart":
        _osa('tell application "System Events" to restart')
        return {"status": "reiniciando"}
    if action == "shutdown":
        _osa('tell application "System Events" to shut down')
        return {"status": "desligando"}
    if action in ("wifi_on", "wifi_off"):
        state = "on" if action == "wifi_on" else "off"
        subprocess.run(["networksetup", "-setairportpower", _wifi_device(), state])
        return {"status": f"wi-fi {state}"}
    combos = {"minimize_window": ("m", "command down"), "fullscreen": ("f", "command down, control down"),
              "new_tab": ("t", "command down"), "close_tab": ("w", "command down"),
              "zoom_in": ("=", "command down"), "zoom_out": ("-", "command down")}
    if action in combos:
        _keys(*combos[action])
        return {"status": "ok"}
    return {"error": f"ação desconhecida: {action}"}


@tool(description="Status do sistema: uso de CPU, memória, disco e bateria.")
def system_status():
    import psutil
    bat = psutil.sensors_battery()
    disk = psutil.disk_usage("/")
    cpu, mem = psutil.cpu_percent(interval=0.4), psutil.virtual_memory().percent

    def bar(v):
        n = round(v / 10)
        return "█" * n + "░" * (10 - n)
    lines = [f"`CPU     {bar(cpu)}  {cpu:.0f}%`", f"`MEMÓRIA {bar(mem)}  {mem:.0f}%`",
             f"`DISCO   {bar(disk.percent)}  {disk.free / 1e9:.0f} GB livres`"]
    if bat:
        lines.append(f"`BATERIA {bar(bat.percent)}  {bat.percent:.0f}%{' ⚡' if bat.power_plugged else ''}`")
    board.show("Status do sistema", "\n\n".join(lines), kind="status")
    return {
        "cpu_percent": cpu,
        "memoria_percent": mem,
        "disco_livre_gb": round(disk.free / 1e9, 1),
        "bateria_percent": round(bat.percent) if bat else None,
        "carregando": bat.power_plugged if bat else None,
    }
