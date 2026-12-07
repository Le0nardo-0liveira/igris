"""Gráficos e painéis no estilo HUD do Jarvis (matplotlib, sem janela).

Tudo vira PNG nítido (Retina) em data/cache/graficos/, que o quadro, a ilha,
o Telegram e o painel web já sabem mostrar. Usado por plugins/graficos.py,
mas qualquer plugin pode chamar:

    from jarvis import charts
    png = charts.chart("Vendas", "linha", ["jan", "fev"], [{"name": "2026", "values": [10, 14]}], unit="R$")
"""
from __future__ import annotations

import time
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import numpy as np
from matplotlib import font_manager
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch, Rectangle

from . import settings
from .paths import DATA

OUT = DATA / "cache" / "graficos"
BG0, BG1 = "#060a11", "#0d1624"
INK, MUTED, FAINT = "#eef2f7", "#8c98aa", "#1c2737"
UP, DOWN = "#4ee08f", "#ff6b6b"
EXTRA = ["#af82ff", "#5ef2c2", "#ffbe28", "#ff7ac6", "#ff8a4c", "#7aa2ff", "#c6f36b"]
DPI = 180


def _font(*names: str) -> str:
    have = {f.name for f in font_manager.fontManager.ttflist}
    return next((n for n in names if n in have), "DejaVu Sans")


SANS = _font("Avenir Next", "Helvetica Neue", "Inter", "Helvetica")
ROUND = _font("Arial Rounded MT Bold", "Nunito", "Avenir Next")
MONO = _font("Menlo", "SF Mono", "DejaVu Sans Mono")


def palette() -> list[str]:
    acc = (settings.get("accent") or "#64D2FF").lower()
    return [acc] + [c for c in EXTRA if c.lower() != acc]


# ── números em português ─────────────────────────────────────────────────────
def fmt(v: float, unit: str = "", short: bool = True) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    a, suf = abs(v), ""
    if short and a >= 1e9:
        v, suf = v / 1e9, " bi"
    elif short and a >= 1e6:
        v, suf = v / 1e6, " mi"
    elif short and a >= 1e4:
        v, suf = v / 1e3, " mil"
    dec = 0 if (suf == "" and float(v).is_integer()) else (1 if abs(v) >= 10 or suf else 2)
    u = (unit or "").strip()
    if not short and dec and not suf and u in ("R$", "US$", "$", "€"):   # valor exato em dinheiro: centavos
        dec = 2
    s = f"{v:,.{dec}f}"
    if dec and u not in ("R$", "US$", "$", "€"):   # 9.10 → 9.1 (dinheiro fica com 2 casas)
        s = s.rstrip("0").rstrip(".")
    s = s.replace(",", "§").replace(".", ",").replace("§", ".") + suf
    if not u:
        return s
    if u in ("R$", "US$", "$", "€"):
        return f"{u} {s}"
    if u in ("%", "°", "°C", "pp"):
        return s + u
    return f"{s} {u}"


def _nums(values) -> list[float]:
    out = []
    for x in values or []:
        try:
            out.append(float(str(x).replace("%", "").replace("R$", "").replace(" ", "")
                             .replace(".", "").replace(",", ".")) if isinstance(x, str) else float(x))
        except ValueError:
            out.append(0.0)
    return out


# ── moldura comum ────────────────────────────────────────────────────────────
def _figure(w: float, h: float) -> Figure:
    fig = Figure(figsize=(w, h), dpi=DPI)
    bg = fig.add_axes((0, 0, 1, 1), zorder=-10)
    grad = np.linspace(0, 1, 256).reshape(-1, 1)
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("bg", [BG1, BG0])
    bg.imshow(grad, aspect="auto", cmap=cmap, extent=(0, 1, 0, 1))
    acc = palette()[0]
    yy, xx = np.mgrid[0:1:200j, 0:1:300j]
    glow = np.exp(-(((xx - 0.18) / 0.35) ** 2 + ((yy - 1.05) / 0.45) ** 2))
    bg.imshow(glow, extent=(0, 1, 0, 1), origin="lower", cmap=LinearSegmentedColormap.from_list(
        "g", [(0, 0, 0, 0), matplotlib.colors.to_rgba(acc, 0.16)]), aspect="auto")
    bg.add_patch(Rectangle((0.004, 0.006), 0.992, 0.988, transform=bg.transAxes, fill=False,
                           ec=matplotlib.colors.to_rgba(acc, 0.35), lw=1.2))
    bg.set_xlim(0, 1); bg.set_ylim(0, 1); bg.axis("off")
    return fig


def _header(fig: Figure, title: str, subtitle: str = "", top: float = 0.93) -> None:
    acc = palette()[0]
    fig.text(0.045, top + 0.004, "●", color=acc, fontsize=9, va="center")
    fig.text(0.062, top, (title or "").upper(), color=acc, fontsize=11.5, family=MONO, va="center",
             fontweight="bold")
    if subtitle:
        fig.text(0.045, top - 0.058, subtitle, color=MUTED, fontsize=11, family=SANS, va="center")


def _footer(fig: Figure, note: str = "") -> None:
    fig.text(0.955, 0.035, f"JARVIS · {datetime.now():%d/%m %H:%M}", color=MUTED, fontsize=7.5,
             family=MONO, ha="right", alpha=0.8)
    if note:
        fig.text(0.045, 0.035, note, color=MUTED, fontsize=8.5, family=SANS, alpha=0.9)


def _style_axes(ax, grid_axis: str = "y") -> None:
    ax.set_facecolor("none")
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(colors=MUTED, labelsize=9.5, length=0, pad=7)
    for lab in ax.get_xticklabels() + ax.get_yticklabels():
        lab.set_family(SANS)
    if grid_axis:
        ax.grid(axis=grid_axis, color="#ffffff", alpha=0.07, lw=0.9, ls=(0, (4, 4)))
    ax.set_axisbelow(True)


def _save(fig: Figure, name: str) -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    try:   # limpa gráficos com mais de 3 dias
        old = time.time() - 3 * 86400
        for f in OUT.glob("*.png"):
            if f.stat().st_mtime < old:
                f.unlink()
    except Exception:
        pass
    import unicodedata
    ascii_ = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
    safe = "".join(c if c.isalnum() else "_" for c in ascii_)[:40] or "grafico"
    path = OUT / f"{safe}_{int(time.time() * 1000)}.png"
    fig.savefig(path, dpi=DPI, facecolor=BG0)
    return str(path)


def _legend(ax, n: int) -> None:
    if n > 1:
        leg = ax.legend(loc="upper left", bbox_to_anchor=(0, 1.13), ncol=min(n, 5), frameon=False,
                        fontsize=9.5, handlelength=1.2, handleheight=0.8, columnspacing=1.6)
        for t in leg.get_texts():
            t.set_color(INK); t.set_family(SANS)


def _rounded_bars(ax, bars, color, horizontal=False, alpha=1.0) -> None:
    """Troca as barras retas por barras com cantos arredondados (mesmo tamanho em pixels)."""
    fig = ax.figure
    fig.canvas.draw()   # precisa do tamanho real do eixo
    bb = ax.get_window_extent()
    x0, x1 = ax.get_xlim(); y0, y1 = ax.get_ylim()
    xs, ys = (x1 - x0) / bb.width, (y1 - y0) / bb.height   # unidades por pixel
    r_px = 7
    for b, c in zip(bars, color if isinstance(color, list) else [color] * len(bars)):
        x, y, w, h = b.get_x(), b.get_y(), b.get_width(), b.get_height()
        if w < 0:
            x, w = x + w, -w
        if h < 0:
            y, h = y + h, -h
        if horizontal:
            r = min(r_px * ys, h / 2); asp = xs / ys
            p = FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                               mutation_aspect=1 / asp, fc=c, ec="none", alpha=alpha, zorder=3)
        else:
            r = min(r_px * xs, w / 2); asp = ys / xs
            p = FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                               mutation_aspect=asp, fc=c, ec="none", alpha=alpha, zorder=3)
        b.set_visible(False)
        ax.add_patch(p)


def _gradient_fill(ax, x, y, color, base=None) -> None:
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.patches import Polygon
    y0 = min(y) if base is None else base
    ymin, ymax = ax.get_ylim()
    poly = Polygon(np.column_stack([np.r_[x[0], x, x[-1]], np.r_[y0, y, y0]]), closed=True,
                   fc="none", ec="none")
    ax.add_patch(poly)
    cmap = LinearSegmentedColormap.from_list("f", [matplotlib.colors.to_rgba(color, 0.0),
                                                   matplotlib.colors.to_rgba(color, 0.38)])
    im = ax.imshow(np.linspace(0, 1, 256).reshape(-1, 1), aspect="auto", cmap=cmap, origin="lower",
                   extent=(min(x), max(x), min(y0, ymin), max(y)), zorder=1)
    im.set_clip_path(poly)


def _smooth(x, y, per: int = 16):
    """Curva suave que passa pelos pontos sem criar picos falsos (Hermite monotônico,
    Fritsch–Carlson). Devolve (xs, ys) densos para plotar."""
    x = np.asarray(x, float); y = np.asarray(y, float)
    n = len(x)
    if n < 3 or np.isnan(y).any():
        return x, y
    dx = np.diff(x); sl = np.diff(y) / dx
    m = np.empty(n)
    m[0], m[-1] = sl[0], sl[-1]
    m[1:-1] = np.where(sl[:-1] * sl[1:] <= 0, 0.0, (sl[:-1] + sl[1:]) / 2)
    for i in range(n - 1):
        if sl[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / sl[i], m[i + 1] / sl[i]
        h = a * a + b * b
        if h > 9:
            t = 3 / np.sqrt(h)
            m[i], m[i + 1] = t * a * sl[i], t * b * sl[i]
    xs, ys = [], []
    for i in range(n - 1):
        t = np.linspace(0, 1, per, endpoint=False)
        h00, h10 = 2 * t**3 - 3 * t**2 + 1, t**3 - 2 * t**2 + t
        h01, h11 = -2 * t**3 + 3 * t**2, t**3 - t**2
        xs.append(x[i] + t * dx[i])
        ys.append(h00 * y[i] + h10 * dx[i] * m[i] + h01 * y[i + 1] + h11 * dx[i] * m[i + 1])
    return np.r_[np.concatenate(xs), x[-1]], np.r_[np.concatenate(ys), y[-1]]


# ── gráfico ──────────────────────────────────────────────────────────────────
KINDS = ("linha", "area", "barras", "barras_h", "empilhado", "rosca", "pizza", "dispersao")


def chart(title: str, kind: str, labels: list, series: list[dict], unit: str = "",
          subtitle: str = "", note: str = "", highlight: str = "") -> str:
    kind = kind if kind in KINDS else "barras"
    labels = [str(l) for l in (labels or [])]
    series = [{"name": str(s.get("name", "")), "values": _nums(s.get("values"))} for s in (series or [])
              if s.get("values")]
    if not series:
        raise ValueError("sem dados para o gráfico")
    n = max(len(s["values"]) for s in series)
    labels = (labels + [""] * n)[:n]
    pal = palette()
    fig = _figure(11, 6.2)
    _header(fig, title, subtitle)
    has_sub = bool(subtitle)

    if kind in ("rosca", "pizza"):
        vals = series[0]["values"]
        total = sum(vals) or 1
        ax = fig.add_axes((0.04, 0.09, 0.5, 0.72 if has_sub else 0.76))
        ax.set_aspect("equal"); ax.axis("off")
        cols = [pal[i % len(pal)] for i in range(len(vals))]
        wedges, _ = ax.pie(vals, colors=cols, startangle=90, counterclock=False,
                           wedgeprops=dict(width=0.36 if kind == "rosca" else 1, edgecolor=BG0, linewidth=2.5))
        if kind == "rosca":
            ax.text(0, 0.08, fmt(total, unit), ha="center", va="center", color=INK, fontsize=24,
                    family=ROUND)
            ax.text(0, -0.17, "TOTAL", ha="center", va="center", color=MUTED, fontsize=8.5, family=MONO)
        order = sorted(range(len(vals)), key=lambda i: -vals[i])
        y = 0.74 if has_sub else 0.78
        step = min(0.085, 0.62 / max(1, len(vals)))
        for i in order[:9]:
            pct = vals[i] / total * 100
            fig.patches.append(FancyBboxPatch((0.585, y - 0.012), 0.016, 0.026, boxstyle="round,pad=0,rounding_size=0.006",
                                              transform=fig.transFigure, fc=cols[i], ec="none"))
            fig.text(0.615, y, labels[i], color=INK, fontsize=11, family=SANS, va="center")
            fig.text(0.86, y, f"{pct:.0f}%".replace(".", ","), color=INK, fontsize=12.5, family=ROUND,
                     va="center", ha="right")
            fig.text(0.955, y, fmt(vals[i], unit), color=MUTED, fontsize=9.5, family=SANS, va="center", ha="right")
            bar_y = y - 0.03
            fig.patches.append(Rectangle((0.615, bar_y), 0.34, 0.006, transform=fig.transFigure, fc=FAINT, ec="none"))
            fig.patches.append(Rectangle((0.615, bar_y), 0.34 * pct / 100, 0.006, transform=fig.transFigure,
                                         fc=cols[i], ec="none"))
            y -= step
        _footer(fig, note)
        return _save(fig, title)

    top = 0.74 if has_sub else 0.79
    left = 0.2 if kind == "barras_h" else 0.075
    ax = fig.add_axes((left, 0.12, 0.955 - left, top - 0.12 - (0.05 if len(series) > 1 else 0)))
    _style_axes(ax, "x" if kind == "barras_h" else "y")
    x = np.arange(n)

    if kind in ("linha", "area"):
        allv = [v for s in series for v in s["values"]]
        lo, hi = min(allv), max(allv)
        pad = (hi - lo) * 0.18 or abs(hi) * 0.1 or 1
        near_zero = lo <= 0 or lo < 0.35 * hi   # área começa do zero só quando faz sentido
        ax.set_ylim(min(0, lo) if (kind == "area" and near_zero) else lo - pad, hi + pad)
        ax.set_xlim(-0.3, n - 0.7)
        for k, s in enumerate(series):
            c = pal[k % len(pal)]
            v = np.array(s["values"] + [np.nan] * (n - len(s["values"])))
            xs = x[: len(s["values"])]
            vv = v[: len(s["values"])]
            sx, sy = _smooth(xs, vv)   # curva suave, sem quinas
            for lw, al in ((9, 0.06), (5, 0.12)):   # brilho
                ax.plot(sx, sy, color=c, lw=lw, alpha=al, solid_capstyle="round", zorder=2)
            ax.plot(sx, sy, color=c, lw=2.6, solid_capstyle="round", solid_joinstyle="round",
                    label=s["name"], zorder=4)
            if kind == "area" or len(series) == 1:
                _gradient_fill(ax, sx, sy, c, base=ax.get_ylim()[0])
            ax.scatter(xs, vv, s=16, color=BG0, edgecolor=c, lw=1.6, zorder=5)
            ax.scatter([xs[-1]], [vv[-1]], s=70, color=c, zorder=6)
            ax.scatter([xs[-1]], [vv[-1]], s=260, color=c, alpha=0.18, zorder=5)
            ax.annotate(fmt(vv[-1], unit), (xs[-1], vv[-1]), xytext=(0, 13), textcoords="offset points",
                        ha="center", color=INK, fontsize=10.5, family=ROUND, zorder=7)
            if len(series) == 1 and len(vv) > 3:   # marca máximo e mínimo
                for idx, lab in ((int(np.nanargmax(vv)), "máx"), (int(np.nanargmin(vv)), "mín")):
                    if idx != len(vv) - 1:
                        ax.annotate(f"{lab} {fmt(vv[idx], unit)}", (xs[idx], vv[idx]),
                                    xytext=(0, 12 if lab == "máx" else -18), textcoords="offset points",
                                    ha="center", color=MUTED, fontsize=8.5, family=SANS)
        ax.set_xticks(x, labels)
        ax.yaxis.set_major_formatter(lambda v, _p: fmt(v, unit))
        if n > 14:
            for i, t in enumerate(ax.get_xticklabels()):
                t.set_visible(i % max(1, n // 10) == 0)

    elif kind in ("barras", "empilhado"):
        k = len(series)
        width = 0.68 / (1 if kind == "empilhado" else k)
        bottoms = np.zeros(n)
        allbars = []
        tops = []
        for j, s in enumerate(series):
            v = np.array(s["values"] + [0] * (n - len(s["values"])))
            c = pal[j % len(pal)]
            if kind == "empilhado":
                bars = ax.bar(x, v, width, bottom=bottoms, color=c, label=s["name"])
                bottoms = bottoms + v
            else:
                off = (j - (k - 1) / 2) * width
                bars = ax.bar(x + off, v, width * 0.86, color=c, label=s["name"])
            allbars.append((bars, c, v))
        hi = max(bottoms) if kind == "empilhado" else max(max(v) for _, _, v in allbars)
        lo = min(0, min(min(v) for _, _, v in allbars))
        ax.set_ylim(lo * 1.15, hi * 1.18 or 1)
        ax.set_xlim(-0.6, n - 0.4)
        ax.set_xticks(x, labels)
        ax.yaxis.set_major_formatter(lambda v, _p: fmt(v, unit))
        if k == 1 and kind == "barras":   # uma série: destaca o maior (ou o pedido)
            bars, c, v = allbars[0]
            hl = labels.index(highlight) if highlight in labels else int(np.argmax(v))
            cols = [c if i == hl else matplotlib.colors.to_hex(np.array(matplotlib.colors.to_rgb(c)) * 0.55 + 0.05)
                    for i in range(n)]
            _rounded_bars(ax, bars, cols)
            for i, (b, val) in enumerate(zip(bars, v)):
                ax.annotate(fmt(val, unit), (b.get_x() + b.get_width() / 2, max(val, 0)), xytext=(0, 6),
                            textcoords="offset points", ha="center", va="bottom", fontsize=10 if i == hl else 9,
                            family=ROUND if i == hl else SANS, color=INK if i == hl else MUTED)
        else:
            for bars, c, v in allbars:
                _rounded_bars(ax, bars, c)
            if kind == "empilhado":
                for i in range(n):
                    ax.annotate(fmt(bottoms[i], unit), (x[i], bottoms[i]), xytext=(0, 6), textcoords="offset points",
                                ha="center", fontsize=9, family=ROUND, color=INK)

    elif kind == "barras_h":
        v = np.array(series[0]["values"])
        order = np.argsort(v)
        v, labs = v[order], [labels[i] for i in order]
        c = pal[0]
        y = np.arange(len(v))
        ax.barh(y, [max(v) * 1.0] * len(v), 0.62, color=FAINT, zorder=1)   # trilho
        bars = ax.barh(y, v, 0.62, color=c)
        ax.set_xlim(0, max(v) * 1.16 or 1); ax.set_ylim(-0.6, len(v) - 0.4)
        ax.set_yticks(y, labs); ax.set_xticks([])
        ax.grid(False)
        cols = [c if i == len(v) - 1 else matplotlib.colors.to_hex(np.array(matplotlib.colors.to_rgb(c)) * 0.6)
                for i in range(len(v))]
        _rounded_bars(ax, bars, cols, horizontal=True)
        for yi, val in zip(y, v):
            ax.annotate(fmt(val, unit), (val, yi), xytext=(8, 0), textcoords="offset points", va="center",
                        color=INK, fontsize=10, family=ROUND)
        for t in ax.get_yticklabels():
            t.set_color(INK); t.set_fontsize(10.5)

    elif kind == "dispersao":
        xs = _nums(labels) if all(_nums([l])[0] or l in ("0", "0,0") for l in labels) else list(range(n))
        for k2, s in enumerate(series):
            c = pal[k2 % len(pal)]
            ax.scatter(xs[: len(s["values"])], s["values"], s=60, color=c, alpha=0.85, edgecolor=BG0,
                       lw=1, label=s["name"], zorder=3)
            if len(s["values"]) > 2:
                m, b = np.polyfit(xs[: len(s["values"])], s["values"], 1)
                xx = np.linspace(min(xs), max(xs), 50)
                ax.plot(xx, m * xx + b, color=c, lw=1.4, ls="--", alpha=0.7)
        ax.grid(axis="both", color="#ffffff", alpha=0.07, lw=0.9, ls=(0, (4, 4)))
        ax.yaxis.set_major_formatter(lambda v, _p: fmt(v, unit))

    _legend(ax, len(series))
    for t in ax.get_xticklabels():
        t.set_color(MUTED)
    _footer(fig, note)
    return _save(fig, title)


# ── painel (infográfico) ─────────────────────────────────────────────────────
def dashboard(title: str, metrics: list[dict], subtitle: str = "", chart_spec: dict | None = None,
              bullets: list[str] | None = None, note: str = "") -> str:
    """Cartões de números grandes (com variação ▲▼ e minigráfico), um gráfico e destaques."""
    metrics = (metrics or [])[:4]
    bullets = [b for b in (bullets or []) if b][:5]
    has_chart = bool(chart_spec and chart_spec.get("series"))
    h = 4.2 + (3.6 if has_chart else (0.9 + 0.62 * len(bullets) if bullets else 0))
    fig = _figure(11, h)
    pal = palette()
    H = h  # alturas em polegadas → frações
    top_in = 0.55 + (0.35 if subtitle else 0)
    _header(fig, title, subtitle, top=1 - 0.42 / H)
    if subtitle:
        fig.texts[-1].set_y(1 - 0.78 / H)

    # cartões
    n = max(1, len(metrics))
    gap, x0, w_all = 0.018, 0.045, 0.91
    w = (w_all - gap * (n - 1)) / n
    tile_h = 2.35 / H
    ty = 1 - (top_in + 0.55) / H - tile_h
    for i, m in enumerate(metrics):
        x = x0 + i * (w + gap)
        c = pal[i % len(pal)]
        fig.patches.append(FancyBboxPatch((x, ty), w, tile_h, boxstyle="round,pad=0,rounding_size=0.018",
                                          transform=fig.transFigure, fc="#ffffff", alpha=0.045,
                                          ec=matplotlib.colors.to_rgba(c, 0.45), lw=1.1,
                                          mutation_aspect=11 / H))
        fig.text(x + 0.018, ty + tile_h - 0.32 / H, str(m.get("label", "")).upper(), color=MUTED,
                 fontsize=8.5, family=MONO)
        val = m.get("value", "")
        val_s = fmt(val, m.get("unit", "")) if isinstance(val, (int, float)) else str(val)
        fig.text(x + 0.018, ty + tile_h - 1.02 / H, val_s, color=INK, fontsize=25 if n <= 3 else 21,
                 family=ROUND)
        delta = m.get("delta")
        if delta not in (None, ""):
            try:
                d = float(str(delta).replace("%", "").replace(",", "."))
            except ValueError:
                d = 0.0
            good = d >= 0
            if m.get("inverse"):
                good = not good
            arrow = "▲" if d >= 0 else "▼"
            ds = str(delta) if isinstance(delta, str) else f"{d:+.1f}%".replace(".", ",")
            fig.text(x + 0.018, ty + tile_h - 1.42 / H, f"{arrow} {ds.lstrip('+-') if isinstance(delta, str) else ds}",
                     color=UP if good else DOWN, fontsize=10, family=[SANS, "DejaVu Sans"], fontweight="bold")
            if m.get("delta_label"):
                fig.text(x + 0.018 + 0.075, ty + tile_h - 1.42 / H, str(m["delta_label"]), color=MUTED,
                         fontsize=8.5, family=SANS)
        spark = _nums(m.get("spark"))
        if len(spark) > 1:
            sx = fig.add_axes((x + 0.018, ty + 0.18 / H, w - 0.036, 0.5 / H))
            sx.axis("off")
            xs = np.arange(len(spark))
            sx.plot(xs, spark, color=c, lw=1.8, solid_capstyle="round")
            sx.fill_between(xs, spark, min(spark), color=c, alpha=0.15, lw=0)
            sx.scatter([xs[-1]], [spark[-1]], s=14, color=c)
            sx.set_xlim(0, len(spark) - 1)

    # gráfico + destaques
    if has_chart or bullets:
        area_top = ty - 0.45 / H
        area_bot = 0.5 / H
        cw = 0.6 if (has_chart and bullets) else 0.91
        if has_chart:
            spec = chart_spec
            ax = fig.add_axes((0.075, area_bot + 0.25 / H, cw - 0.04, area_top - area_bot - 0.55 / H))
            _style_axes(ax)
            labels = [str(l) for l in spec.get("labels") or []]
            k = spec.get("kind", "linha")
            fig.text(0.045, area_top - 0.05 / H, (spec.get("title") or "").upper(), color=MUTED, fontsize=8.5,
                     family=MONO)
            for j, s in enumerate(spec["series"][:4]):
                v = _nums(s.get("values"))
                c = pal[j % len(pal)]
                xs = np.arange(len(v))
                if k in ("barras", "empilhado", "barras_h"):
                    wdt = 0.7 / len(spec["series"][:4])
                    bars = ax.bar(xs + (j - (len(spec["series"][:4]) - 1) / 2) * wdt, v, wdt * 0.85, color=c,
                                  label=s.get("name", ""))
                    ax.set_xlim(-0.6, len(v) - 0.4)
                    ax.set_ylim(min(0, min(v)) * 1.1, max(v) * 1.15 or 1)
                    _rounded_bars(ax, bars, c)
                else:
                    ax.plot(xs, v, color=c, lw=2.4, label=s.get("name", ""), solid_capstyle="round", zorder=3)
                    ax.plot(xs, v, color=c, lw=7, alpha=0.08)
                    ax.scatter([xs[-1]], [v[-1]], s=40, color=c, zorder=4)
                    if len(spec["series"]) == 1:
                        lo, hi = min(v), max(v)
                        ax.set_ylim(lo - (hi - lo) * 0.15, hi + (hi - lo) * 0.2 or 1)
                        ax.set_xlim(-0.2, len(v) - 0.8)
                        _gradient_fill(ax, xs, np.array(v), c, base=ax.get_ylim()[0])
            ax.set_xticks(np.arange(len(labels)), labels)
            ax.yaxis.set_major_formatter(lambda vv, _p: fmt(vv, spec.get("unit", "")))
            _legend(ax, len(spec["series"][:4]))
        if bullets:
            bx = 0.045 + (cw + 0.02 if has_chart else 0)
            bw = 0.955 - bx
            fig.patches.append(FancyBboxPatch((bx, area_bot), bw, area_top - area_bot,
                                              boxstyle="round,pad=0,rounding_size=0.018", transform=fig.transFigure,
                                              fc="#ffffff", alpha=0.035, ec="#ffffff", lw=0.6,
                                              mutation_aspect=11 / H))
            fig.text(bx + 0.02, area_top - 0.32 / H, "DESTAQUES", color=pal[0], fontsize=8.5, family=MONO)
            import textwrap
            y = area_top - 0.72 / H
            width_chars = int(bw * 11 * 9.5)
            for b in bullets:
                lines = textwrap.wrap(b, width_chars)[:3]
                fig.text(bx + 0.02, y, "›", color=pal[0], fontsize=13, family=SANS, va="top", fontweight="bold")
                fig.text(bx + 0.04, y, "\n".join(lines), color=INK, fontsize=10.5, family=SANS, va="top",
                         linespacing=1.35)
                y -= (0.36 + 0.24 * len(lines)) / H
    _footer(fig, note)
    return _save(fig, title)


# ── tabela ───────────────────────────────────────────────────────────────────
def table(title: str, columns: list[str], rows: list[list], subtitle: str = "", highlight_row: int = -1,
          note: str = "") -> str:
    columns = [str(c) for c in columns or []]
    rows = [[("" if c is None else c) for c in r] for r in (rows or [])][:16]
    nc = max(len(columns), max((len(r) for r in rows), default=0))
    columns = (columns + [""] * nc)[:nc]
    rows = [(r + [""] * nc)[:nc] for r in rows]
    row_in = 0.42
    h = 1.6 + (0.4 if subtitle else 0) + row_in * (len(rows) + 1)
    fig = _figure(11, h)
    pal = palette()
    _header(fig, title, subtitle, top=1 - 0.42 / h)
    if subtitle:
        fig.texts[-1].set_y(1 - 0.78 / h)

    def is_num(v):
        return isinstance(v, (int, float)) or (isinstance(v, str) and any(ch.isdigit() for ch in v)
                                                and len(v) < 18 and not any(ch.isalpha() for ch in v.replace("R$", "")
                                                                             .replace("mil", "").replace("mi", "")))
    numeric = [all(is_num(r[j]) for r in rows if r[j] != "") and any(r[j] != "" for r in rows) for j in range(nc)]
    lens = [max([len(str(columns[j]))] + [len(str(r[j])) for r in rows]) for j in range(nc)]
    tot = sum(max(4, l) for l in lens)
    xs, x = [], 0.045
    for j in range(nc):
        w = 0.91 * max(4, lens[j]) / tot
        xs.append((x, w)); x += w
    y = 1 - ((1.25 if subtitle else 0.95) / h)
    fig.patches.append(Rectangle((0.045, y - row_in / h * 0.72), 0.91, row_in / h, transform=fig.transFigure,
                                 fc=matplotlib.colors.to_rgba(pal[0], 0.13), ec="none"))
    for j, c in enumerate(columns):
        x0, w = xs[j]
        fig.text(x0 + (w - 0.012 if numeric[j] else 0.012), y - row_in / h * 0.22, c.upper(), color=pal[0],
                 fontsize=8.5, family=MONO, ha="right" if numeric[j] else "left", va="center")
    y -= row_in / h
    for i, r in enumerate(rows):
        hl = i == highlight_row
        if hl:
            fig.patches.append(Rectangle((0.045, y - row_in / h * 0.72), 0.91, row_in / h, transform=fig.transFigure,
                                         fc=matplotlib.colors.to_rgba(pal[0], 0.2), ec="none"))
        elif i % 2:
            fig.patches.append(Rectangle((0.045, y - row_in / h * 0.72), 0.91, row_in / h, transform=fig.transFigure,
                                         fc="#ffffff", alpha=0.03, ec="none"))
        for j, v in enumerate(r):
            x0, w = xs[j]
            s = fmt(v, "", short=False) if isinstance(v, (int, float)) else str(v)
            col = INK
            if isinstance(v, str) and v.strip()[:1] in "+▲":
                col = UP
            elif isinstance(v, str) and (v.strip()[:1] in "▼" or (v.strip()[:1] == "-" and numeric[j])):
                col = DOWN
            fig.text(x0 + (w - 0.012 if numeric[j] else 0.012), y - row_in / h * 0.22, s, color=col,
                     fontsize=10.5, family=[ROUND if (numeric[j] and hl) else SANS, "DejaVu Sans"],
                     fontweight="bold" if ((j == 0 or hl) and not (numeric[j] and hl)) else "normal",
                     ha="right" if numeric[j] else "left", va="center")
        y -= row_in / h
    _footer(fig, note)
    return _save(fig, title)
