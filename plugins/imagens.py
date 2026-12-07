"""Mostrar imagens da internet no quadro: "Jarvis, me mostra uma foto dos Alpes".

Busca no DuckDuckGo Imagens (pacote ddgs, já usado na pesquisa), baixa as melhores em
data/cache/imagens/ e mostra a primeira grande no quadro; as outras ficam nas miniaturas.
"""
from __future__ import annotations

import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests

from jarvis import board
from jarvis.paths import DATA
from jarvis.tools import tool

CACHE = DATA / "cache" / "imagens"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/605.1.15 "
                    "(KHTML, like Gecko) Version/17.0 Safari/605.1.15"}
MAX_BYTES = 12 * 1024 * 1024


def _ext(ctype: str) -> str | None:
    return {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}.get(
        (ctype or "").split(";")[0].strip().lower())


def _download(url: str) -> str | None:
    if not url or not url.startswith(("http://", "https://")):
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.md5(url.encode()).hexdigest()
    for f in CACHE.glob(key + ".*"):
        return str(f)
    try:
        with requests.get(url, headers=UA, timeout=8, stream=True) as r:
            r.raise_for_status()
            ext = _ext(r.headers.get("Content-Type", ""))
            if not ext:
                return None
            data = b""
            for chunk in r.iter_content(64 * 1024):
                data += chunk
                if len(data) > MAX_BYTES:
                    return None
    except Exception:
        return None
    from PyQt6.QtGui import QImage
    if QImage.fromData(data).isNull():   # não é imagem de verdade
        return None
    path = CACHE / (key + ext)
    path.write_bytes(data)
    return str(path)


def _cleanup() -> None:
    try:
        old = time.time() - 3 * 86400
        for f in CACHE.glob("*"):
            if f.stat().st_mtime < old:
                f.unlink()
    except Exception:
        pass


@tool(description="Procura FOTOS/IMAGENS na internet e mostra no quadro (a primeira grande, as outras nas "
                  "miniaturas ao lado). Use quando o usuário pedir para ver, mostrar ou pesquisar uma imagem, "
                  "foto, lugar, animal, produto, pessoa pública, obra de arte, logotipo, mapa etc. "
                  "Depois fale só uma frase curta sobre o que está no quadro.",
      params={"query": "string: o que procurar, ex.: \"Alpes suíços no inverno\"",
              "count": "integer?: quantas imagens mostrar (1 a 6, padrão 3)"})
def mostrar_imagem(query, count=3):
    from ddgs import DDGS
    try:
        n = max(1, min(6, int(count or 3)))
    except (TypeError, ValueError):
        n = 3
    try:
        results = list(DDGS(timeout=8).images(query, region="br-pt", safesearch="moderate", max_results=n * 4))
    except Exception as e:
        return {"error": f"a busca de imagens falhou: {e}"}
    if not results:
        return {"error": "nenhuma imagem encontrada"}
    _cleanup()
    with ThreadPoolExecutor(6) as ex:
        paths = list(ex.map(lambda r: _download(r.get("image", "")), results))
    picked = [(r, p) for r, p in zip(results, paths) if p][:n]
    if not picked:
        return {"error": "achei imagens, mas não consegui baixar nenhuma"}
    # mostra da última para a primeira: a melhor fica no palco e as outras viram miniaturas
    for k, (r, p) in reversed(list(enumerate(picked))):
        site = urlparse(r.get("url") or r.get("image") or "").netloc.replace("www.", "")
        title = (r.get("title") or query).strip()
        caption = f"**{title}**" + (f"  \n[{site}]({r.get('url')})" if site and r.get("url") else "")
        board.show(query if k == 0 else f"{query} · {k + 1}", caption, image=p, kind="image")
    return {"ok": True, "mostradas": len(picked),
            "obs": "imagens no quadro; fale só uma frase curta",
            "fontes": [urlparse(r.get("url", "")).netloc for r, _ in picked]}
