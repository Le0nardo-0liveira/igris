"""Spotify (app do Mac): toca música, artista, álbum ou playlist específica, e controla o player. Sem mouse.

A busca usa a API oficial só com as chaves do app (spotify_client_id/secret em data/settings.json,
pegue em developer.spotify.com/dashboard). Quem toca é o app do Spotify via AppleScript.
"""
from __future__ import annotations

import base64
import subprocess
import time
import unicodedata

import requests

from jarvis import settings
from jarvis.tools import tool

_token = {"value": "", "exp": 0.0}


def _osa(script: str) -> str:
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()


def _plain(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower().strip())
                   if unicodedata.category(c) != "Mn")


def _auth() -> str:
    if _token["value"] and time.time() < _token["exp"]:
        return _token["value"]
    s = settings.load()
    cid, sec = s.get("spotify_client_id"), s.get("spotify_client_secret")
    if not cid or not sec:
        raise RuntimeError("faltam spotify_client_id/secret em data/settings.json")
    r = requests.post("https://accounts.spotify.com/api/token", data={"grant_type": "client_credentials"},
                      headers={"Authorization": "Basic " + base64.b64encode(f"{cid}:{sec}".encode()).decode()},
                      timeout=10)
    r.raise_for_status()
    d = r.json()
    _token.update(value=d["access_token"], exp=time.time() + d["expires_in"] - 60)
    return _token["value"]


def _search(query: str, kinds: str) -> dict:
    r = requests.get("https://api.spotify.com/v1/search",
                     params={"q": query, "type": kinds, "limit": 5, "market": "BR"},
                     headers={"Authorization": f"Bearer {_auth()}"}, timeout=10)
    r.raise_for_status()
    return {k[:-1]: [i for i in v.get("items", []) if i] for k, v in r.json().items()}


def _label(item: dict, kind: str) -> str:
    name = item["name"]
    if kind in ("track", "album") and item.get("artists"):
        name += " — " + ", ".join(a["name"] for a in item["artists"][:2])
    if kind == "playlist" and item.get("owner"):
        name += f" (playlist de {item['owner'].get('display_name', '')})"
    return name


def _pick(query: str, kind: str) -> tuple[str, str, str] | None:
    """Escolhe o melhor resultado. kind='auto' decide entre artista e música."""
    if kind == "auto":
        res = _search(query, "artist,track")
        q = _plain(query)
        artists, tracks = res.get("artist", []), res.get("track", [])
        # "toca Oruam" → o artista é o 1º resultado; em "Blinding Lights" o 1º é The Weeknd → é música
        if artists and _plain(artists[0]["name"]) == q:
            return artists[0]["uri"], _label(artists[0], "artist"), "artist"
        exact = [t for t in tracks if _plain(t["name"]) == q]
        if exact:
            return exact[0]["uri"], _label(exact[0], "track"), "track"
        for a in artists:
            if _plain(a["name"]) == q:
                return a["uri"], _label(a, "artist"), "artist"
        if res.get("track"):
            t = res["track"][0]
            return t["uri"], _label(t, "track"), "track"
        if res.get("artist"):
            a = res["artist"][0]
            return a["uri"], _label(a, "artist"), "artist"
        return None
    items = _search(query, kind).get(kind, [])
    if not items:
        return None
    if kind == "artist":  # prefere o nome exato, senão a ordem de relevância do Spotify
        q = _plain(query)
        items = [a for a in items if _plain(a["name"]) == q] or items
    return items[0]["uri"], _label(items[0], kind), kind


def _play_uri(uri: str) -> bool:
    subprocess.run(["open", "-g", "-a", "Spotify"], capture_output=True)
    for _ in range(20):  # espera o app ficar pronto (~10 s)
        try:
            _osa(f'tell application "Spotify" to play track "{uri}"')
            time.sleep(0.5)
            if _osa('tell application "Spotify" to player state') == "playing":
                return True
        except RuntimeError:
            time.sleep(0.5)
    return False


def play_query(query: str, kind: str = "auto") -> dict:
    """Usado também pelas rotinas."""
    found = _pick(query, kind if kind in ("track", "artist", "album", "playlist") else "auto")
    if not found:
        return {"error": f"não achei “{query}” no Spotify"}
    uri, name, k = found
    if _play_uri(uri):
        return {"status": "tocando", "o_que": name, "tipo": k}
    return {"error": f"achei {name}, mas o Spotify não começou a tocar"}


@tool(description="Toca no Spotify uma música, artista, álbum ou playlist específica. Ex.: 'toca Oruam' "
                  "(type auto → artista), 'toca Blinding Lights', 'toca o álbum Nectar', 'playlist de lofi'. "
                  "Use para QUALQUER pedido de música; nunca use cliques.",
      params={"query": "string: o que tocar (inclua o artista se o usuário disser)",
              "type": "string[auto|track|artist|album|playlist]?: tipo (padrão auto)"})
def spotify_play(query, type="auto"):
    return play_query(query, type or "auto")


@tool(description="Controla o Spotify: pausar, continuar, próxima, anterior, volume, aleatório, "
                  "ou dizer o que está tocando.",
      params={"action": "string[pause|play|next|previous|volume|shuffle_on|shuffle_off|now_playing]: ação",
              "volume": "integer?: 0 a 100, para action=volume"})
def spotify_control(action, volume=None):
    cmds = {"pause": "pause", "play": "play", "next": "next track", "previous": "previous track",
            "shuffle_on": "set shuffling to true", "shuffle_off": "set shuffling to false"}
    if action == "volume":
        if volume is None:
            return {"error": "diga o volume (0 a 100)"}
        _osa(f'tell application "Spotify" to set sound volume to {max(0, min(100, int(volume)))}')
        return {"status": "ok", "volume": int(volume)}
    if action == "now_playing":
        out = _osa('tell application "Spotify" to return (name of current track) & "|" & '
                   '(artist of current track) & "|" & (album of current track) & "|" & (player state as text)')
        name, artist, album, state = (out.split("|") + ["", "", "", ""])[:4]
        return {"musica": name, "artista": artist, "album": album, "estado": state}
    if action not in cmds:
        return {"error": f"ação desconhecida: {action}"}
    _osa(f'tell application "Spotify" to {cmds[action]}')
    return {"status": "ok", "acao": action}
