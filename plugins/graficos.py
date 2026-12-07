"""Gráficos, painéis e tabelas bonitos no quadro (e na ilha), no estilo HUD do Jarvis.

Três ferramentas:
- grafico: linha, área, barras, barras_h (ranking), empilhado, rosca, pizza, dispersão;
- painel: cartões de números grandes (com ▲▼ e minigráfico) + gráfico + destaques;
- tabela: tabela caprichada (números alinhados, ▲ verde / ▼ vermelho, linha em destaque).
Os dados vão como JSON (texto), para funcionar com qualquer cérebro (Gemini, Claude, IA local).
"""
from __future__ import annotations

import ast
import json
import math
import operator
import re

from jarvis import board, charts
from jarvis.tools import tool


def _json(raw, default):
    if raw in (None, ""):
        return default
    if isinstance(raw, (list, dict)):
        return raw
    s = str(raw).strip()
    s = re.sub(r"^```(?:json)?|```$", "", s).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        try:
            return json.loads(s.replace("'", '"'))
        except json.JSONDecodeError:
            return default


def _series(raw) -> list[dict]:
    data = _json(raw, [])
    if isinstance(data, dict):                     # {"2025": [..], "2026": [..]}
        data = [{"name": k, "values": v} for k, v in data.items()]
    if data and all(isinstance(x, (int, float, str)) for x in data):   # só uma lista de números
        data = [{"name": "", "values": data}]
    return [s for s in data if isinstance(s, dict)]


def _summary(labels, series, unit) -> str:
    lines = []
    for s in series[:3]:
        vals = charts._nums(s.get("values"))
        pairs = ", ".join(f"{l}: {charts.fmt(v, unit)}" for l, v in list(zip(labels, vals))[:12])
        lines.append(f"**{s.get('name') or 'valores'}** — {pairs}")
    return "\n\n".join(lines)


def _show(title: str, text: str, png: str, aspect: float, plot: dict | None = None, caption: str = "") -> None:
    """O PNG vai para o Telegram, o painel web e a ilha; o `plot` faz o quadro desenhar o
    gráfico nativo (animado, com curvas suaves) em vez da imagem."""
    data = {"image": png, "aspect": aspect}
    if plot:
        data["plot"] = plot
        if caption:
            data["caption"] = caption
    board.show(title, text, image=png, kind="chart", data=data)


# ── contas ───────────────────────────────────────────────────────────────────
_FUNCS = {k: getattr(math, k) for k in ("sqrt", "log", "log10", "log2", "exp", "sin", "cos", "tan",
                                        "asin", "acos", "atan", "floor", "ceil", "factorial", "radians",
                                        "degrees")}
_FUNCS.update({"abs": abs, "round": round, "min": min, "max": max, "ln": math.log, "raiz": math.sqrt})
_CONST = {"pi": math.pi, "e": math.e}
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def _prep(expr: str) -> str:
    """Aceita o jeito brasileiro: 1.000,50 · 2^3 · 3×4 · 10÷2 · 15%."""
    s = str(expr).strip().replace("×", "*").replace("÷", "/").replace("^", "**").replace("−", "-")
    s = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))", "", s)        # 1.000 → 1000
    s = re.sub(r"(?<=\d),(?=\d)", ".", s)                  # 2,5 → 2.5
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", s)     # 15% → (15/100)
    return s


def calc(expr: str, env: dict | None = None) -> float:
    """Calcula uma expressão com segurança (só números, + − × ÷ ^ %, funções de math e variáveis)."""
    names = {**_CONST, **(env or {})}

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(b) > 1000:
                raise ValueError("expoente grande demais")
            return _OPS[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Name) and n.id in names:
            return names[n.id]
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and not n.keywords:
            args = [ev(a) for a in n.args]
            if n.func.id == "factorial" and (args[0] > 170 or args[0] != int(args[0])):
                raise ValueError("fatorial inválido")
            return _FUNCS[n.func.id](*args)
        raise ValueError(f"não sei calcular: {ast.unparse(n) if hasattr(ast, 'unparse') else n}")

    v = ev(ast.parse(_prep(expr), mode="eval"))
    if isinstance(v, complex) or v != v or v in (float("inf"), float("-inf")):
        raise ValueError("resultado inválido")
    return float(v)


def _plot_kind(kind: str) -> str | None:
    return kind if kind in ("linha", "area", "barras") else None


@tool(description="Faz uma CONTA de verdade (calculada pelo código, nunca de cabeça) e mostra no quadro "
                  "o resultado grande, os passos e, se fizer sentido, um gráfico suave de como o valor "
                  "evolui. Use para: juros, investimento, parcelas, financiamento, porcentagem, conversões, "
                  "projeções, crescimento, qualquer cálculo que o usuário pedir. "
                  "Para o gráfico, escreva `formula` em função de x (ex.: juros compostos mês a mês: "
                  "\"500*((1+0.01)**x-1)/0.01\", com x_from=0 e x_to=24). Aceita + - * / ** % e sqrt, log, "
                  "exp, round, min, max, pi. Depois fale o resultado em uma frase.",
      params={"title": "string: título curto, ex.: \"Investindo R$ 500 por mês\"",
              "expression": "string?: a conta do resultado final, ex.: \"1500*0.15\". Se vazio, usa formula em x_to",
              "formula": "string?: fórmula em função de x para o gráfico, ex.: \"1000*1.01**x\"",
              "x_from": "number?: início de x (padrão 0)",
              "x_to": "number?: fim de x (padrão 12)",
              "x_step": "number?: passo de x (padrão 1)",
              "x_label": "string?: nome de cada ponto de x, ex.: \"mês\", \"ano\" (vira \"mês 6\")",
              "series_name": "string?: nome da curva principal, ex.: \"Com juros\"",
              "compare": "string?: segunda fórmula em x para comparar, ex.: \"500*x\" (vira linha pontilhada)",
              "compare_name": "string?: nome da comparação, ex.: \"Só o que depositei\"",
              "unit": "string?: unidade (R$, %, kg, km...)",
              "result_label": "string?: texto acima do número grande, ex.: \"Você terá\"",
              "metrics": "string?: JSON com até 3 números extras, ex.: [{\"label\":\"Juros\",\"expression\":\"13486-12000\"}]",
              "steps": "string?: JSON com até 4 passos curtos da conta, ex.: [\"24 depósitos de R$ 500\",\"taxa de 1% ao mês\"]",
              "kind": "string[linha|area|barras]?: tipo do gráfico (padrão area)"})
def conta(title, expression="", formula="", x_from=0, x_to=12, x_step=1, x_label="", series_name="",
          compare="", compare_name="", unit="", result_label="", metrics="", steps="", kind="area"):
    try:
        x0, x1 = float(x_from or 0), float(x_to if x_to not in (None, "") else 12)
        st = abs(float(x_step or 1)) or 1
        if x1 < x0:
            x0, x1 = x1, x0
        if (x1 - x0) / st > 400:
            st = (x1 - x0) / 400
        xs, x = [], x0
        while x <= x1 + st * 1e-9 and formula:
            xs.append(round(x, 9)); x += st
        main = [calc(formula, {"x": v}) for v in xs] if formula else []
        comp = [calc(compare, {"x": v}) for v in xs] if (formula and compare) else []
        result = calc(expression) if expression else (main[-1] if main else None)
        if result is None:
            return {"error": "mande `expression` ou `formula`"}
        mets = []
        for m in _json(metrics, []) if metrics else []:
            if isinstance(m, dict) and (m.get("expression") or m.get("value") is not None):
                val = calc(str(m.get("expression") or m.get("value")), {"x": xs[-1]} if xs else None)
                mets.append({"label": str(m.get("label", "")), "value": val, "unit": m.get("unit", unit)})
    except Exception as e:
        return {"error": f"não consegui calcular: {e}"}
    stp = _json(steps, []) if steps else []
    if isinstance(stp, str):
        stp = [stp]
    fmt_x = lambda v: f"{x_label} {charts.fmt(v, short=False)}".strip() if x_label else charts.fmt(v, short=False)
    labels = [fmt_x(v) for v in xs]
    series = []
    if main:
        series.append({"name": series_name or "Resultado", "values": main})
    if comp:
        series.append({"name": compare_name or "Comparação", "values": comp, "dashed": True})
    plot = {"kind": _plot_kind(kind) or "area", "labels": labels, "series": series, "unit": unit,
            "result": {"label": result_label or "Resultado", "value": result, "unit": unit},
            "metrics": mets, "steps": [str(s) for s in stp][:4]}
    text = f"## {charts.fmt(result, unit, short=False)}\n\n" + "\n".join(f"- **{m['label']}:** "
                                                                         f"{charts.fmt(m['value'], m['unit'], short=False)}" for m in mets)
    if stp:
        text += "\n\n" + "\n".join(f"› {s}" for s in stp)
    png = ""
    if series and len(xs) > 1:
        try:
            png = charts.chart(title, "area" if plot["kind"] == "area" else plot["kind"], labels,
                               [{"name": s["name"], "values": s["values"]} for s in series], unit=unit,
                               subtitle=f"{result_label or 'Resultado'}: {charts.fmt(result, unit, short=False)}")
        except Exception:
            png = ""
    board.show(title, text, image=png or None, kind="chart",
               data={"image": png, "aspect": 6.2 / 11, "plot": plot} if series else {"plot": plot})
    out = {"ok": True, "resultado": round(result, 6), "obs": "conta no quadro; fale o resultado em uma frase"}
    if mets:
        out["extras"] = {m["label"]: round(m["value"], 6) for m in mets}
    if main:
        out["inicio"], out["fim"] = round(main[0], 6), round(main[-1], 6)
    return out


@tool(description="Desenha um GRÁFICO bonito no quadro (estilo HUD, com destaques e valores). Use sempre que "
                  "houver números para comparar, ranking, evolução no tempo ou partes de um todo: cotações, "
                  "gastos, notas, temperatura da semana, resultado de pesquisa... Escolha o tipo: linha/area "
                  "(evolução), barras (comparar categorias), barras_h (ranking, nomes longos), empilhado "
                  "(composição ao longo do tempo), rosca/pizza (partes de um todo), dispersao (relação x×y). "
                  "Depois fale só a conclusão em uma frase.",
      params={"title": "string: título curto",
              "kind": "string[linha|area|barras|barras_h|empilhado|rosca|pizza|dispersao]: tipo do gráfico",
              "labels": "string: JSON com os rótulos do eixo x / fatias, ex.: [\"jan\",\"fev\",\"mar\"]",
              "series": "string: JSON com as séries, ex.: [{\"name\":\"2026\",\"values\":[10,12,9]}]",
              "unit": "string?: unidade dos valores (R$, %, °C, kg, US$...)",
              "subtitle": "string?: uma linha explicando o que o gráfico mostra (ou a conclusão)",
              "note": "string?: fonte ou observação no rodapé",
              "highlight": "string?: rótulo para destacar (barras)"})
def grafico(title, kind, labels, series, unit="", subtitle="", note="", highlight=""):
    labs = _json(labels, [])
    ser = _series(series)
    if not ser:
        return {"error": "series vazio ou JSON inválido. Formato: [{\"name\":\"A\",\"values\":[1,2,3]}]"}
    try:
        png = charts.chart(title, kind, labs, ser, unit=unit, subtitle=subtitle, note=note, highlight=highlight)
    except Exception as e:
        return {"error": f"não consegui desenhar: {e}"}
    plot = None
    if _plot_kind(kind):
        plot = {"kind": kind, "labels": [str(l) for l in labs], "series": ser, "unit": unit}
    _show(title, _summary(labs, ser, unit), png, 6.2 / 11, plot, caption=subtitle)
    return {"ok": True, "obs": "gráfico no quadro; fale só a conclusão"}


@tool(description="Monta um PAINEL (infográfico) caprichado no quadro: até 4 cartões de números grandes com "
                  "variação (▲ verde / ▼ vermelho) e minigráfico, mais um gráfico e uma lista de destaques. "
                  "Ideal para resumos: finanças do mês, desempenho, saúde, clima da semana, comparação de "
                  "produtos, relatório de um assunto pesquisado.",
      params={"title": "string: título do painel",
              "metrics": "string: JSON, ex.: [{\"label\":\"Receita\",\"value\":12500,\"unit\":\"R$\","
                         "\"delta\":8.2,\"delta_label\":\"vs. mês passado\",\"spark\":[9,10,11,12.5]}] "
                         "(delta em %, use \"inverse\":true quando subir for ruim, ex.: gastos)",
              "subtitle": "string?: uma linha de contexto ou conclusão",
              "chart": "string?: JSON opcional do gráfico: {\"title\":\"...\",\"kind\":\"linha|barras\","
                       "\"labels\":[...],\"series\":[{\"name\":\"...\",\"values\":[...]}],\"unit\":\"R$\"}",
              "bullets": "string?: JSON com até 5 destaques curtos, ex.: [\"Gasto com mercado caiu 12%\"]",
              "note": "string?: fonte ou observação no rodapé"})
def painel(title, metrics, subtitle="", chart="", bullets="", note=""):
    mets = _json(metrics, [])
    if isinstance(mets, dict):
        mets = [{"label": k, "value": v} for k, v in mets.items()]
    spec = _json(chart, None) if chart else None
    if spec:
        spec["series"] = _series(spec.get("series"))
    buls = _json(bullets, [])
    if isinstance(buls, str):
        buls = [buls]
    try:
        png = charts.dashboard(title, mets, subtitle=subtitle, chart_spec=spec, bullets=buls, note=note)
    except Exception as e:
        return {"error": f"não consegui montar o painel: {e}"}
    h = 4.2 + (3.6 if (spec and spec.get("series")) else (0.9 + 0.62 * len(buls[:5]) if buls else 0))
    text = "\n".join(f"- **{m.get('label')}:** {m.get('value')} {m.get('unit', '')}".strip() for m in mets if isinstance(m, dict))
    if buls:
        text += "\n\n" + "\n".join(f"› {b}" for b in buls)
    _show(title, text, png, h / 11)
    return {"ok": True, "obs": "painel no quadro; fale um resumo de uma ou duas frases"}


@tool(description="Mostra uma TABELA caprichada no quadro (números alinhados, ▲/+ verde e ▼/- vermelho, linha "
                  "em destaque). Use para comparar itens com vários atributos: preços, especificações, "
                  "placar, horários, ranking com várias colunas. Até 16 linhas.",
      params={"title": "string: título",
              "columns": "string: JSON com os nomes das colunas, ex.: [\"Produto\",\"Preço\",\"Nota\"]",
              "rows": "string: JSON com as linhas, ex.: [[\"iPhone\",\"R$ 7.999\",9.1],[\"Galaxy\",\"R$ 6.499\",8.8]]",
              "subtitle": "string?: uma linha de contexto",
              "highlight_row": "integer?: índice (0 = primeira) da linha para destacar, ex.: a melhor opção",
              "note": "string?: fonte ou observação no rodapé"})
def tabela(title, columns, rows, subtitle="", highlight_row=-1, note=""):
    cols = _json(columns, [])
    rws = _json(rows, [])
    if not rws:
        return {"error": "rows vazio ou JSON inválido"}
    try:
        png = charts.table(title, cols, rws, subtitle=subtitle,
                           highlight_row=int(highlight_row if highlight_row not in (None, "") else -1), note=note)
    except Exception as e:
        return {"error": f"não consegui montar a tabela: {e}"}
    md = "| " + " | ".join(map(str, cols)) + " |\n|" + "---|" * len(cols) + "\n" + \
         "\n".join("| " + " | ".join(map(str, r)) + " |" for r in rws)
    h = 1.6 + (0.4 if subtitle else 0) + 0.42 * (min(len(rws), 16) + 1)
    _show(title, md, png, h / 11)
    return {"ok": True, "obs": "tabela no quadro"}
