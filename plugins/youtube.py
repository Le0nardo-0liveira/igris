"""YouTube: tocar, resumir, informações e vídeos em alta. Sem chave de API."""
from __future__ import annotations

import re
import subprocess
import urllib.parse

import requests

from jarvis import ai, board
from jarvis.tools import tool

_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/124.0 Safari/537.36", "Accept-Language": "pt-BR,pt;q=0.9"}


def _video_id(text: str) -> str | None:
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([\w-]{11})", text or "")
    if m:
        return m.group(1)
    return text if re.fullmatch(r"[\w-]{11}", text or "") else None


def _search(query: str, limit: int = 5) -> list[dict]:
    from ddgs import DDGS
    out = []
    for r in DDGS(timeout=8).videos(query, region="br-pt", max_results=limit * 2):
        vid = _video_id(r.get("content", ""))
        if vid and "youtube" in r.get("content", ""):
            out.append({"id": vid, "titulo": r.get("title", ""), "canal": r.get("uploader") or r.get("publisher", ""),
                        "duracao": r.get("duration", ""), "publicado": (r.get("published") or "")[:10],
                        "views": (r.get("statistics") or {}).get("viewCount"),
                        "url": f"https://www.youtube.com/watch?v={vid}"})
        if len(out) >= limit:
            break
    if not out:  # plano B: página de resultados do próprio YouTube
        html = requests.get("https://www.youtube.com/results", params={"search_query": query},
                            headers=_UA, timeout=10).text
        for vid in dict.fromkeys(re.findall(r'"videoId":"([\w-]{11})"', html)):
            out.append({"id": vid, "url": f"https://www.youtube.com/watch?v={vid}"})
            if len(out) >= limit:
                break
    return out


def _oembed(url: str) -> dict:
    try:
        return requests.get("https://www.youtube.com/oembed", params={"url": url, "format": "json"},
                            timeout=8).json()
    except Exception:
        return {}


@tool(description="Toca um vídeo/música no YouTube (abre no navegador). Aceita busca ou link.",
      params={"query": "string: o que procurar, ou o link do vídeo"})
def youtube_play(query):
    vid = _video_id(query)
    if vid:
        url, title = f"https://www.youtube.com/watch?v={vid}", _oembed(f"https://youtu.be/{vid}").get("title", "")
    else:
        res = _search(query, 1)
        if not res:
            return {"error": f"não achei “{query}” no YouTube"}
        url = res[0]["url"]
        title = _oembed(url).get("title") or res[0].get("titulo", "")
    subprocess.run(["open", url + "&autoplay=1"])
    return {"status": "tocando", "titulo": title, "url": url}


@tool(description="Procura vídeos no YouTube e lista no quadro (título, canal, duração, views).",
      params={"query": "string: o que procurar", "max_results": "integer?: quantos (padrão 5)"})
def youtube_search(query, max_results=5):
    res = _search(query, max(1, min(10, int(max_results or 5))))
    rows = "\n".join(f"| [{r.get('titulo', r['id'])[:60]}]({r['url']}) | {r.get('canal', '')} | {r.get('duracao', '')} |"
                     for r in res)
    board.show(f"YouTube · {query}", f"| vídeo | canal | duração |\n|---|---|---|\n{rows}", kind="youtube")
    return {"total": len(res), "videos": res}


def _transcript(vid: str) -> str:
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        t = YouTubeTranscriptApi().fetch(vid, languages=["pt", "pt-BR", "en", "es"])
        return " ".join(s.text for s in t)
    except Exception:
        return ""


@tool(description="Resume um vídeo do YouTube (pelo link ou por busca) ou responde uma pergunta sobre ele. "
                  "Mostra o resumo no quadro.",
      params={"video": "string: link do vídeo ou o que procurar",
              "question": "string?: pergunta específica sobre o vídeo (padrão: resumo)"})
def youtube_summary(video, question=""):
    vid = _video_id(video)
    if not vid:
        res = _search(video, 1)
        if not res:
            return {"error": f"não achei “{video}” no YouTube"}
        vid = res[0]["id"]
    url = f"https://www.youtube.com/watch?v={vid}"
    meta = _oembed(url)
    task = question or ("Resuma em português, em tópicos curtos: ideia principal, pontos-chave "
                        "(com minutagem quando der) e conclusão.")
    text = _transcript(vid)
    if text:
        out = ai.ask(f"Transcrição do vídeo “{meta.get('title', '')}”:\n{text[:120000]}\n\n{task}")
    else:  # sem legenda: o Gemini assiste ao vídeo
        out = ai.ask(task, youtube_url=url)
    board.show(f"▶ {meta.get('title', 'Vídeo')}", f"*{meta.get('author_name', '')}* · {url}\n\n{out['texto']}",
               kind="youtube")
    return {"titulo": meta.get("title", ""), "canal": meta.get("author_name", ""), "url": url,
            "resumo": out["texto"][:4000]}


@tool(description="Informações de um vídeo do YouTube: título, canal, views, duração, data.",
      params={"video": "string: link do vídeo ou o que procurar"})
def youtube_info(video):
    vid = _video_id(video)
    res = None if vid else (_search(video, 1) or [None])[0]
    if res:
        vid = res["id"]
    if not vid:
        return {"error": "vídeo não encontrado"}
    url = f"https://www.youtube.com/watch?v={vid}"
    html = requests.get(url, headers=_UA, timeout=10).text

    def grab(pat):
        m = re.search(pat, html)
        return m.group(1) if m else ""
    info = {"titulo": _oembed(url).get("title", ""), "canal": grab(r'"ownerChannelName":"([^"]+)"'),
            "views": grab(r'"viewCount":"(\d+)"'), "duracao_seg": grab(r'"lengthSeconds":"(\d+)"'),
            "publicado": grab(r'"publishDate":"([^"]+)"'), "url": url}
    if info["views"]:
        info["views"] = f"{int(info['views']):,}".replace(",", ".")
    return info


@tool(description="Vídeos em alta no YouTube no Brasil agora (opcional: de um tema, ex.: música, games).",
      params={"topic": "string?: tema (padrão: geral)"})
def youtube_trending(topic=""):
    q = f"youtube vídeos em alta hoje {topic}".strip()
    out = ai.ask(f"Liste os 8 vídeos em alta no YouTube Brasil hoje{(' sobre ' + topic) if topic else ''}: "
                 "título, canal e um motivo em uma linha. Formato de lista curta.", web=True,
                 search_query=f"vídeos em alta YouTube Brasil {topic}".strip())
    board.show("YouTube · em alta" + (f" · {topic}" if topic else ""), out["texto"], kind="youtube")
    return {"busca": q, "em_alta": out["texto"][:3000], "fontes": out["fontes"]}
