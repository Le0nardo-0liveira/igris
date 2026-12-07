"""Aprender com um link: vídeo do YouTube, página da web ou PDF.

learn_from_link  lê o conteúdo, resume, tira os pontos mais importantes e, se for
                 tutorial, monta os passos. Guarda tudo em data/aprendizado/ e um
                 fato curto na memória, para o Jarvis lembrar depois.
                 goal: resumo (padrão) | aprender | ensinar (passo a passo, esperando
                 você) | fazer (o Jarvis executa os passos com as ferramentas dele).
learned_notes    consulta o que já foi aprendido (lista, busca ou um passo específico).

Sem link na fala: usa o link copiado (área de transferência) ou a aba aberta no
Chrome/Safari.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import unicodedata
from pathlib import Path

import requests

from jarvis import ai, board, memory
from jarvis.paths import DATA
from jarvis.tools import tool

NOTES = DATA / "aprendizado"
NOTES.mkdir(exist_ok=True)
INDEX = NOTES / "index.json"

_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/124.0 Safari/537.36", "Accept-Language": "pt-BR,pt;q=0.9"}
_URL_RE = re.compile(r"https?://[^\s<>\"']+")

_ANALYZE = """Você é o Jarvis estudando um conteúdo para o usuário (fala português do Brasil).
{extra}
Responda SÓ com um JSON neste formato:
{{
  "titulo": "título curto do conteúdo",
  "tipo": "tutorial | aula | noticia | review | opiniao | entretenimento | outro",
  "resumo": "3 a 5 frases com a ideia central",
  "pontos_principais": ["os 3 a 7 pontos MAIS importantes, cada um em 1 frase, do mais para o menos importante"],
  "requisitos": ["o que precisa ter/instalar/saber antes (vazio se nada)"],
  "passos": ["SE for tutorial/passo a passo: cada passo concreto e completo, na ordem, com comandos, valores, menus e cliques exatos que aparecem no conteúdo (vazio se não for tutorial)"],
  "comandos": ["comandos de terminal ou código exatos citados, se houver"],
  "conceitos": ["termos/ideias para memorizar, cada um 'termo: explicação curta'"],
  "dicas_e_erros": ["armadilhas, erros comuns e dicas citadas"],
  "da_para_fazer_no_mac": true ou false (se os passos podem ser executados num Mac),
  "minutagem": ["mm:ss — momento importante (só vídeo, se souber)"]
}}
Não invente nada que não esteja no conteúdo. Se algo não se aplica, use lista vazia."""


# ── de onde vem o link ───────────────────────────────────────────────────────
def _clipboard() -> str:
    try:
        return subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return ""


def _browser_url() -> str:
    for app, prop in (("Google Chrome", "URL of active tab of front window"),
                      ("Safari", "URL of current tab of front window")):
        script = (f'if application "{app}" is running then\ntell application "{app}" to return {prop}\n'
                  f'end if\nreturn ""')
        try:
            out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=4).stdout.strip()
            if out.startswith("http"):
                return out
        except Exception:
            pass
    return ""


def _find_url(url: str) -> tuple[str, str]:
    """Devolve (url, de_onde)."""
    m = _URL_RE.search(url or "")
    if m:
        return m.group(0).rstrip(").,;"), "pedido"
    m = _URL_RE.search(_clipboard())
    if m:
        return m.group(0).rstrip(").,;"), "link copiado"
    b = _browser_url()
    if b:
        return b, "aba aberta no navegador"
    return "", ""


# ── conteúdo ─────────────────────────────────────────────────────────────────
def _youtube(url: str, vid: str, extra: str) -> tuple[dict, dict]:
    from plugins import youtube as yt   # já carregado pelo Jarvis
    full = f"https://www.youtube.com/watch?v={vid}"
    meta = yt._oembed(full)
    text = yt._transcript(vid)
    prompt = _ANALYZE.format(extra=extra)
    if text:
        out = ai.ask(f"Transcrição do vídeo “{meta.get('title', '')}” de {meta.get('author_name', '')}:\n"
                     f"{text[:150000]}\n\n---\n{prompt}", json_mode=True)
        fonte = "transcrição"
    else:  # sem legenda: o Gemini assiste ao vídeo
        out = ai.ask(prompt, youtube_url=full, json_mode=True)
        fonte = "vídeo assistido pela IA"
    return _json(out["texto"]), {"url": full, "titulo": meta.get("title", ""),
                                  "autor": meta.get("author_name", ""), "fonte": fonte}


def _page(url: str, extra: str) -> tuple[dict, dict]:
    r = requests.get(url, headers=_UA, timeout=20)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    if "pdf" in ctype or url.lower().split("?")[0].endswith(".pdf"):
        from jarvis import files
        tmp = NOTES / f"_dl_{int(time.time())}.pdf"
        tmp.write_bytes(r.content)
        try:
            text = files.analyze(tmp).text or ""
        finally:
            tmp.unlink(missing_ok=True)
        title, fonte = Path(url.split("?")[0]).name, "PDF"
    else:
        html = r.text
        m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
        title = re.sub(r"\s+", " ", m.group(1)).strip() if m else url
        body = re.sub(r"(?is)<(script|style|nav|footer|header|aside|noscript|svg).*?</\1>", " ", html)
        body = re.sub(r"(?is)<(br|p|li|h\d|pre|div)[^>]*>", "\n", body)
        text = re.sub(r"<[^>]+>", " ", body)
        import html as _h
        text = re.sub(r"[ \t]+", " ", _h.unescape(text))
        text = re.sub(r"\n\s*\n+", "\n", text).strip()
        fonte = "página"
    if len(text) < 200:
        raise RuntimeError("a página quase não tem texto legível (pode precisar de login ou ser só JavaScript)")
    out = ai.ask(f"Conteúdo de “{title}” ({url}):\n{text[:150000]}\n\n---\n{_ANALYZE.format(extra=extra)}",
                 json_mode=True)
    return _json(out["texto"]), {"url": url, "titulo": title, "autor": "", "fonte": fonte}


def _json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```\w*|```$", "", text).strip()
    try:
        data = json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.S)
        data = json.loads(m.group(0)) if m else {"resumo": text}
    if isinstance(data, list):
        data = data[0] if data else {}
    for k in ("pontos_principais", "requisitos", "passos", "comandos", "conceitos", "dicas_e_erros", "minutagem"):
        v = data.get(k)
        data[k] = [str(x) for x in v] if isinstance(v, list) else ([str(v)] if v else [])
    return data


# ── guardar e mostrar ────────────────────────────────────────────────────────
def _slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:50] or "conteudo"


def _index() -> list[dict]:
    try:
        return json.loads(INDEX.read_text(encoding="utf-8"))
    except Exception:
        return []


def _markdown(d: dict, meta: dict) -> str:
    def sec(title, items, numbered=False):
        if not items:
            return ""
        lines = "\n".join(f"{i + 1}. {x}" if numbered else f"- {x}" for i, x in enumerate(items))
        return f"\n**{title}**\n{lines}\n"
    head = f"*{meta.get('autor') or meta['fonte']}* · {meta['url']}\n\n{d.get('resumo', '')}\n"
    return (head + sec("Pontos mais importantes", d["pontos_principais"])
            + sec("Antes de começar", d["requisitos"]) + sec("Passo a passo", d["passos"], True)
            + ("\n**Comandos**\n```\n" + "\n".join(d["comandos"]) + "\n```\n" if d["comandos"] else "")
            + sec("Conceitos", d["conceitos"]) + sec("Dicas e erros comuns", d["dicas_e_erros"])
            + sec("Momentos do vídeo", d["minutagem"]))


def _save(d: dict, meta: dict) -> dict:
    title = d.get("titulo") or meta.get("titulo") or meta["url"]
    entry = {"id": f"{time.strftime('%Y%m%d_%H%M%S')}_{_slug(title)}", "titulo": title, "url": meta["url"],
             "tipo": d.get("tipo", "outro"), "data": time.strftime("%Y-%m-%d %H:%M")}
    (NOTES / f"{entry['id']}.json").write_text(json.dumps({**entry, "meta": meta, "notas": d},
                                                          ensure_ascii=False, indent=2), encoding="utf-8")
    (NOTES / f"{entry['id']}.md").write_text(f"# {title}\n\n{_markdown(d, meta)}", encoding="utf-8")
    idx = [e for e in _index() if e.get("url") != meta["url"]]
    idx.insert(0, entry)
    INDEX.write_text(json.dumps(idx[:300], ensure_ascii=False, indent=2), encoding="utf-8")
    first = (d.get("resumo") or "").split(". ")[0][:220]
    memory.save(f"Aprendeu com “{title}” ({meta['url']}): {first}. Notas completas: learned_notes.", "aprendizado")
    return entry


_GOAL_HINT = {
    "resumo": "Fale em 2-3 frases o resumo e os 2 ou 3 pontos mais importantes. O resto já está no quadro.",
    "aprender": "Fale o resumo e os pontos principais de forma didática. Diga que guardou as notas e que "
                "pode ensinar passo a passo ou tirar dúvidas.",
    "ensinar": "MODO PROFESSOR: diga em 1 frase o que ele vai aprender e o que precisa antes; depois explique "
               "SÓ o passo 1, de forma simples, e PARE esperando ele dizer 'pronto'/'próximo' ou tirar dúvida. "
               "Um passo por vez. Se perder o fio, use learned_notes(step=n). Se não for tutorial, ensine os "
               "pontos principais um por vez, fazendo uma pergunta rápida para ver se ele entendeu.",
    "fazer": "MODO EXECUTAR: diga em 1 frase o plano e comece a executar os passos VOCÊ MESMO com as "
             "ferramentas (open_app, browser_control, file_controller, terminal_run, computer_settings, "
             "computer_control como último recurso), um passo por vez, conferindo o resultado de cada um. "
             "Ações com risco já pedem confirmação na tela. Se um passo não der para fazer com as "
             "ferramentas (precisa de senha, conta, compra, hardware), pare e ensine esse passo para ele "
             "fazer. No fim, diga o que foi feito e o que faltou.",
}


@tool(description="Recebe um LINK (vídeo do YouTube, site, artigo, documentação ou PDF), estuda o conteúdo e "
                  "devolve resumo, pontos mais importantes e, se for tutorial, os passos exatos. Guarda o que "
                  "aprendeu para lembrar depois. Use quando o usuário mandar/colar um link ou disser 'resume "
                  "esse vídeo', 'aprende isso', 'me ensina o que tem nesse link', 'faz o que esse tutorial "
                  "manda'. Sem link na fala, usa o link copiado ou a aba aberta no navegador.",
      params={"url": "string?: o link (vazio = link copiado ou aba aberta no navegador)",
              "goal": "string[resumo|aprender|ensinar|fazer]?: resumo (padrão); aprender = guardar e "
                      "explicar; ensinar = aula passo a passo esperando o usuário; fazer = você executa o "
                      "tutorial com as ferramentas (só se ele pedir para fazer)",
              "question": "string?: foco ou pergunta específica sobre o conteúdo"})
def learn_from_link(url="", goal="resumo", question=""):
    goal = goal if goal in _GOAL_HINT else "resumo"
    link, origem = _find_url(url)
    if not link:
        return {"error": "não achei nenhum link: cole o link no chat, copie ele ou deixe a página aberta no navegador"}
    extra = f"Foco pedido pelo usuário: {question}" if question else ""
    from plugins import youtube as yt
    vid = yt._video_id(link) if re.search(r"youtu\.?be", link) else None
    board.show("Estudando…", f"{link}\n\n_lendo o conteúdo ({origem})_", kind="aprender")
    d, meta = _youtube(link, vid, extra) if vid else _page(link, extra)
    entry = _save(d, meta)
    board.show(("▶ " if vid else "📖 ") + entry["titulo"], _markdown(d, meta), kind="aprender")
    return {
        "titulo": entry["titulo"], "tipo": entry["tipo"], "url": meta["url"], "link_veio_de": origem,
        "resumo": d.get("resumo", ""), "pontos_principais": d["pontos_principais"],
        "requisitos": d["requisitos"], "passos": d["passos"], "comandos": d["comandos"],
        "dicas_e_erros": d["dicas_e_erros"], "da_para_fazer_no_mac": d.get("da_para_fazer_no_mac"),
        "notas_id": entry["id"], "como_responder": _GOAL_HINT[goal],
    }


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


@tool(description="Consulta o que você já aprendeu com links/vídeos (learn_from_link): sem nada lista os "
                  "últimos; com query acha o conteúdo (ex.: 'aquele vídeo de docker'); com step devolve um "
                  "passo específico do tutorial (útil no modo professor ou executando).",
      params={"query": "string?: assunto, título ou link (vazio = o mais recente)",
              "step": "integer?: número do passo (1 = primeiro)",
              "listar": "boolean?: true = só listar os últimos conteúdos aprendidos"})
def learned_notes(query="", step=None, listar=False):
    idx = _index()
    if not idx:
        return {"info": "ainda não aprendi nada com links"}
    if listar:
        return {"aprendidos": [{k: e[k] for k in ("titulo", "tipo", "data", "url")} for e in idx[:15]]}
    pick = idx[0]
    if query:
        words = [w for w in re.findall(r"\w+", _norm(query)) if len(w) > 2]
        best = 0
        for e in idx:
            try:
                blob = _norm((NOTES / f"{e['id']}.json").read_text(encoding="utf-8"))
            except Exception:
                continue
            score = sum(3 if w in _norm(e["titulo"]) else (1 if w in blob else 0) for w in words)
            if query in e.get("url", ""):
                score += 10
            if score > best:
                best, pick = score, e
        if best == 0:
            return {"info": f"não achei nada aprendido sobre “{query}”",
                    "ultimos": [e["titulo"] for e in idx[:8]]}
    data = json.loads((NOTES / f"{pick['id']}.json").read_text(encoding="utf-8"))
    notas = data["notas"]
    if step:
        passos = notas.get("passos") or notas.get("pontos_principais") or []
        n = int(step)
        if not 1 <= n <= len(passos):
            return {"titulo": pick["titulo"], "total_passos": len(passos), "error": f"não existe o passo {n}"}
        return {"titulo": pick["titulo"], "passo": n, "total_passos": len(passos), "texto": passos[n - 1],
                "proximo": passos[n] if n < len(passos) else None}
    board.show("📚 " + pick["titulo"], _markdown(notas, data["meta"]), kind="aprender")
    return {"titulo": pick["titulo"], "url": pick["url"], "aprendido_em": pick["data"], **notas}
