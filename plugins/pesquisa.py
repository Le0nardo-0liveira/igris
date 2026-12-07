"""Pesquisa na web (normal, notícias, aprofundada, preços) e voos (Google Flights)."""
from __future__ import annotations

import subprocess
import urllib.parse
from datetime import date

from jarvis import ai, board
from jarvis.tools import tool


def _sources_md(sources: list[dict]) -> str:
    if not sources:
        return ""
    return "\n\n**Fontes:** " + " · ".join(f"[{s['titulo'] or 'link'}]({s['url']})" for s in sources[:6])


def _news(query: str, limit: int = 8) -> list[dict]:
    from ddgs import DDGS
    out = []
    for r in DDGS(timeout=8).news(query, region="br-pt", timelimit="w", max_results=limit):
        out.append({"titulo": r.get("title", ""), "fonte": r.get("source", ""),
                    "data": (r.get("date") or "")[:16].replace("T", " "), "resumo": r.get("body", "")[:300],
                    "url": r.get("url", "")})
    return out


_PROMPTS = {
    "normal": "Responda em português, direto e curto (até 6 linhas), com dados atuais: {q}",
    "deep": ("Faça uma pesquisa aprofundada e responda em português com: resumo de 3 linhas, "
             "seções com os pontos principais, números/datas relevantes, divergências entre fontes "
             "e conclusão. Tema: {q}"),
    "prices": ("Pesquise preços atuais no Brasil (em R$) para: {q}. Liste até 8 ofertas em tabela "
               "markdown (loja | produto/versão | preço | observação), do mais barato ao mais caro, "
               "e diga o preço médio. Avise que preços mudam rápido."),
}


@tool(description="Pesquisa na internet. mode: normal (resposta rápida), news (notícias recentes), "
                  "deep (pesquisa aprofundada com seções e fontes), prices (comparar preços no Brasil). "
                  "Mostra o resultado no quadro; fale só um resumo curto.",
      params={"query": "string: o que pesquisar",
              "mode": "string[normal|news|deep|prices]?: tipo de pesquisa (padrão normal)"})
def web_search(query, mode="normal"):
    mode = mode if mode in ("normal", "news", "deep", "prices") else "normal"
    today = date.today().strftime("%d/%m/%Y")
    if mode == "news":
        items = []
        try:
            items = _news(query)
        except Exception:
            pass
        if items:
            md = "\n\n".join(f"**[{n['titulo']}]({n['url']})**  \n*{n['fonte']} · {n['data']}*  \n{n['resumo']}"
                             for n in items)
            board.show(f"Notícias · {query}", md, kind="search")
            return {"total": len(items), "noticias": [{k: n[k] for k in ("titulo", "fonte", "data", "resumo")}
                                                       for n in items]}
        out = ai.ask(f"Hoje é {today}. Quais as notícias mais recentes sobre: {query}? "
                     "Liste 6 em tópicos com data e veículo.", web=True,
                     search_query=f"{query} notícias")
    else:
        sq = {"prices": f"{query} preço", "deep": query, "normal": query}[mode]
        out = ai.ask(f"Hoje é {today}. " + _PROMPTS[mode].format(q=query), web=True,
                     search_query=sq, deep=(mode == "deep"))
    title = {"normal": "Pesquisa", "news": "Notícias", "deep": "Pesquisa aprofundada", "prices": "Preços"}[mode]
    board.show(f"{title} · {query}", out["texto"] + _sources_md(out["fontes"]), kind="search")
    limit = 6000 if mode == "deep" else 2500
    return {"resposta": out["texto"][:limit], "fontes": [s["titulo"] for s in out["fontes"]]}


@tool(description="Procura voos: abre o Google Flights com a busca e mostra um resumo de preços/companhias.",
      params={"origin": "string: cidade ou aeroporto de origem", "destination": "string: destino",
              "date": "string: data de ida AAAA-MM-DD", "return_date": "string?: volta AAAA-MM-DD",
              "passengers": "integer?: número de passageiros (padrão 1)",
              "open_browser": "boolean?: abrir o Google Flights (padrão true)"})
def flights_search(origin, destination, date, return_date="", passengers=1, open_browser=True):
    q = f"Flights from {origin} to {destination} on {date}"
    if return_date:
        q += f" returning {return_date}"
    else:
        q += " one way"
    if int(passengers or 1) > 1:
        q += f" for {int(passengers)} adults"
    url = "https://www.google.com/travel/flights?hl=pt-BR&curr=BRL&q=" + urllib.parse.quote(q)
    if open_browser:
        subprocess.run(["open", url])
    out = ai.ask(f"Pesquise voos de {origin} para {destination} em {date}"
                 + (f" com volta em {return_date}" if return_date else " (só ida)")
                 + f" para {passengers} passageiro(s). Em português: companhias que fazem a rota, "
                   "faixa de preço atual em R$, se tem voo direto e duração típica. Tabela curta. "
                   "Avise que o preço exato está no Google Flights.", web=True,
                 search_query=f"passagem aérea {origin} {destination} preço voo direto")
    board.show(f"✈ {origin} → {destination} · {date}", out["texto"] + f"\n\n[Abrir no Google Flights]({url})",
               kind="search")
    return {"resumo": out["texto"][:2500], "google_flights": url}
