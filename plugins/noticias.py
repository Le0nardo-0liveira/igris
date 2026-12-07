"""Notícias de hoje (RSS do g1) com foto, mostradas em cartões no quadro e na ilha.

"Jarvis, quais são as notícias de hoje?" → manchetes com foto, editoria, resumo,
botões "Próxima notícia" / "Pular notícias" e miniaturas. Cache de 10 min.
"""
from __future__ import annotations

import hashlib
import html
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests

from jarvis import board
from jarvis.paths import DATA
from jarvis.tools import tool

FEEDS = {
    "geral": "https://g1.globo.com/rss/g1/",
    "economia": "https://g1.globo.com/rss/g1/economia/",
    "politica": "https://g1.globo.com/rss/g1/politica/",
    "mundo": "https://g1.globo.com/rss/g1/mundo/",
    "tecnologia": "https://g1.globo.com/rss/g1/tecnologia/",
    "ciencia": "https://g1.globo.com/rss/g1/ciencia-e-saude/",
    "pop": "https://g1.globo.com/rss/g1/pop-arte/",
}
_NAMES = {"economia": "Economia", "politica": "Política", "mundo": "Mundo", "tecnologia": "Tecnologia",
          "ciencia-e-saude": "Ciência e saúde", "pop-arte": "Pop & Arte", "educacao": "Educação",
          "saude": "Saúde", "meio-ambiente": "Meio ambiente", "carros": "Carros", "turismo-e-viagem": "Turismo"}
UA = {"User-Agent": "Mozilla/5.0 (Macintosh) Jarvis"}
CACHE = DATA / "cache" / "noticias"
CACHE_S = 10 * 60
_cache: dict = {}
_NS = {"atom": "http://www.w3.org/2005/Atom", "media": "http://search.yahoo.com/mrss/"}


def _category(link: str) -> str:
    parts = [x for x in urlparse(link).path.split("/") if x]
    if not parts:
        return ""
    seg = parts[0]
    if len(seg) == 2:                     # /sp/sao-paulo/... → "SP"
        return seg.upper()
    return _NAMES.get(seg, seg.replace("-", " ").capitalize())


def _clean(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw or "")
    txt = html.unescape(txt)
    return " ".join(txt.split())


def _image(url: str) -> str | None:
    if not url:
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (hashlib.md5(url.encode()).hexdigest() + ".jpg")
    if not path.exists():
        try:
            r = requests.get(url, headers=UA, timeout=8)
            r.raise_for_status()
            path.write_bytes(r.content)
        except Exception:
            return None
    return str(path)


def _cleanup() -> None:
    try:
        old = time.time() - 2 * 86400
        for f in CACHE.glob("*.jpg"):
            if f.stat().st_mtime < old:
                f.unlink()
    except Exception:
        pass


def fetch(section: str = "geral", count: int = 6) -> list[dict]:
    key = (section, count)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    xml = requests.get(FEEDS.get(section, FEEDS["geral"]), headers=UA, timeout=10).content
    root = ET.fromstring(xml)
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        desc = it.findtext("description") or ""
        sub = it.findtext("atom:subtitle", namespaces=_NS) or ""
        img = None
        m = it.find("media:content", _NS)
        if m is not None:
            img = m.get("url")
        if not img:
            mm = re.search(r'<img[^>]+src="([^"]+)"', desc)
            img = mm.group(1) if mm else None
        summary = _clean(sub) or _clean(desc)[:320]
        if title:
            items.append({"title": title, "summary": summary, "link": link, "image_url": img,
                          "category": _category(link), "source": "g1"})
        if len(items) >= count:
            break
    with ThreadPoolExecutor(6) as ex:
        for item, path in zip(items, ex.map(lambda i: _image(i["image_url"]), items)):
            item["image"] = path
    _cleanup()
    _cache[key] = (time.time(), items)
    return items


@tool(description="Notícias de hoje: manchetes do g1 com foto, mostradas em cartões no quadro e na ilha "
                  "(foto, editoria, manchete, resumo, botões de próxima e miniaturas). Use quando perguntarem "
                  "'quais são as notícias de hoje', 'o que está acontecendo', 'me atualiza'. Fale só as 3 "
                  "primeiras manchetes, uma frase cada. Para um assunto específico, use web_search com mode=news.",
      params={"section": "string[geral|economia|politica|mundo|tecnologia|ciencia|pop]?: editoria (padrão geral)",
              "count": "integer?: quantas notícias, 3 a 10 (padrão 6)"})
def news_today(section="geral", count=6):
    section = section if section in FEEDS else "geral"
    count = max(3, min(10, int(count or 6)))
    try:
        items = fetch(section, count)
    except Exception as e:
        return {"error": f"não consegui ler as notícias do g1: {e}"}
    if not items:
        return {"error": "o g1 não devolveu notícias agora"}
    md = "\n\n".join(f"**[{n['title']}]({n['link']})**  \n*{n['category']} · g1*  \n{n['summary'][:220]}"
                     for n in items)
    title = "Notícias de hoje" if section == "geral" else f"Notícias · {section.capitalize()}"
    board.show(title, md, image=items[0].get("image"), kind="news",
               data={"items": [{k: n.get(k) for k in ("title", "summary", "link", "image", "category", "source")}
                               for n in items]})
    return {"total": len(items),
            "manchetes": [{"titulo": n["title"], "editoria": n["category"], "resumo": n["summary"][:200]}
                          for n in items],
            "obs": "os cartões com foto estão no quadro"}
