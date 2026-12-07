"""Gráfico nativo do quadro: desenhado na hora com QPainter, animado e com curvas suaves.

Recebe o dicionário `data["plot"]` de um cartão:
    {"kind": "linha" | "area" | "barras",
     "labels": ["jan", "fev", ...],
     "series": [{"name": "Com juros", "values": [...]},
                {"name": "Só depositado", "values": [...], "dashed": true}],
     "unit": "R$",
     "result": {"label": "Você terá", "value": 13486.73},      # número grande (opcional)
     "metrics": [{"label": "Juros", "value": 1486.73}],         # chips (opcional, até 3)
     "steps": ["500 × ((1,01^24 − 1) ÷ 0,01)", ...]}             # passos da conta (opcional)

As linhas usam interpolação monotônica (Fritsch–Carlson): passam exatamente pelos pontos
e nunca criam picos ou vales que não existem nos dados.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from . import theme
from .cards import draw_wrapped, mono_font, rounded_font, ui_font

WHITE = QColor(244, 246, 250)
GRAY = QColor(200, 225, 255, 150)
DIM = QColor(200, 225, 255, 90)
GRID = QColor(170, 215, 255, 26)


def fmt(v: float, unit: str = "", short: bool = False) -> str:
    try:
        from jarvis.charts import fmt as _f
        return _f(v, unit, short=short)
    except Exception:
        return f"{v:,.2f}"


def palette() -> list[QColor]:
    return [QColor(theme.ACCENT), QColor(theme.ACCENT2), QColor(255, 190, 90), QColor(90, 220, 150),
            QColor(255, 120, 160)]


def monotone_path(pts: list[QPointF]) -> QPainterPath:
    """Curva suave que passa por todos os pontos sem inventar extremos (Fritsch–Carlson)."""
    path = QPainterPath()
    n = len(pts)
    if n == 0:
        return path
    path.moveTo(pts[0])
    if n == 1:
        return path
    if n == 2:
        path.lineTo(pts[1])
        return path
    dx = [pts[i + 1].x() - pts[i].x() for i in range(n - 1)]
    sl = [(pts[i + 1].y() - pts[i].y()) / dx[i] if dx[i] else 0.0 for i in range(n - 1)]
    m = [sl[0]] + [0.0 if sl[i - 1] * sl[i] <= 0 else (sl[i - 1] + sl[i]) / 2 for i in range(1, n - 1)] + [sl[-1]]
    for i in range(n - 1):
        if sl[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / sl[i], m[i + 1] / sl[i]
        h = a * a + b * b
        if h > 9:
            t = 3 / math.sqrt(h)
            m[i], m[i + 1] = t * a * sl[i], t * b * sl[i]
    for i in range(n - 1):
        d = dx[i] / 3
        path.cubicTo(QPointF(pts[i].x() + d, pts[i].y() + m[i] * d),
                     QPointF(pts[i + 1].x() - d, pts[i + 1].y() - m[i + 1] * d), pts[i + 1])
    return path


def nice_ticks(lo: float, hi: float, n: int = 4) -> list[float]:
    span = hi - lo or abs(hi) or 1
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(s * mag for s in (1, 2, 2.5, 5, 10) if s * mag >= raw)
    start = math.ceil(lo / step) * step
    out = []
    v = start
    while v <= hi + step * 1e-6:
        out.append(round(v, 10))
        v += step
    return out


class PlotView(QWidget):
    def __init__(self, parent=None, compact: bool = False):
        super().__init__(parent)
        self.d: dict = {}
        self.compact = compact
        self.t = 1.0
        self.anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=1100)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.valueChanged.connect(self._step)
        self.setMinimumHeight(140 if compact else 280)
        self.setMouseTracking(True)
        self._hover: int | None = None
        self._xs: list[float] = []

    def set_data(self, d: dict, animate: bool = True) -> None:
        self.d = d or {}
        self._hover = None
        if animate and not self.compact:
            self.anim.stop(); self.t = 0.0; self.anim.start()
        else:
            self.t = 1.0
        self.update()

    def _step(self, v) -> None:
        self.t = float(v)
        self.update()

    # ── dados
    def _series(self) -> list[dict]:
        out = []
        for s in self.d.get("series") or []:
            vals = []
            for v in s.get("values") or []:
                try:
                    vals.append(float(v))
                except (TypeError, ValueError):
                    vals.append(0.0)
            if vals:
                out.append({**s, "values": vals})
        return out

    # ── desenho
    def paintEvent(self, _e):
        series = self._series()
        if not series and not self.d.get("result"):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        w, h = float(self.width()), float(self.height())
        unit = self.d.get("unit", "")
        pal = palette()
        y = 0.0

        # número grande (conta) + chips
        res = self.d.get("result")
        if res and not self.compact:
            p.setFont(ui_font(12)); p.setPen(GRAY)
            p.drawText(QPointF(0, 13), res.get("label") or "Resultado")
            if res.get("text") is not None:   # resposta em texto (ex.: "x = 1 ou x = 3"): sem contagem
                big_txt = str(res["text"])
            else:
                big_txt = fmt(float(res.get("value") or 0) * self.t, res.get("unit", unit))
            room = w * (0.55 if self.d.get("metrics") else 1.0)
            size = 34
            while size > 16 and QFontMetricsF(rounded_font(size)).horizontalAdvance(big_txt) > room:
                size -= 2
            big = rounded_font(size)
            p.setFont(big); p.setPen(WHITE)
            p.drawText(QPointF(0, 52), QFontMetricsF(big).elidedText(big_txt, Qt.TextElideMode.ElideRight, room))
            x = w
            mets = (self.d.get("metrics") or [])[:3]
            for i, m in reversed(list(enumerate(mets))):
                lab = str(m.get("label", ""))
                txt = fmt(float(m.get("value") or 0) * self.t, m.get("unit", unit))
                fv, fl = rounded_font(15, QFont.Weight.Bold), ui_font(11)
                cw = max(QFontMetricsF(fv).horizontalAdvance(txt), QFontMetricsF(fl).horizontalAdvance(lab)) + 26
                x -= cw
                if x < QFontMetricsF(big).horizontalAdvance(big_txt) + 16:
                    break
                r = QRectF(x, 6, cw, 50)
                theme.paint_glass(p, r, 14, tint=QColor(*theme.GLASS, 16), strength=0.7)
                p.setFont(fl); p.setPen(GRAY); p.drawText(QPointF(x + 13, 25), lab)
                col = QColor(m["color"]) if m.get("color") else pal[(i + 1) % len(pal)]
                p.setFont(fv); p.setPen(col); p.drawText(QPointF(x + 13, 46), txt)
                x -= 8
            y = 72

        # legenda
        if len(series) > 1 and not self.compact:
            lx = 0.0
            p.setFont(ui_font(11))
            for k, s in enumerate(series):
                c = QColor(s["color"]) if s.get("color") else pal[k % len(pal)]
                p.setPen(Qt.PenStyle.NoPen); p.setBrush(c)
                p.drawPath(theme.squircle(QRectF(lx, y + 4, 10, 10), 3))
                p.setPen(GRAY)
                name = s.get("name") or f"Série {k + 1}"
                p.drawText(QPointF(lx + 15, y + 13), name)
                lx += 15 + QFontMetricsF(p.font()).horizontalAdvance(name) + 16
            y += 22

        steps = [str(s) for s in (self.d.get("steps") or [])][:6] if not self.compact else []
        steps_h = (len(steps) * 17 + 10) if steps else 0
        if not series:   # conta sem gráfico: número grande + passos logo abaixo
            self._steps(p, steps, y + 6, w)
            p.end(); return
        kind = self.d.get("kind", "linha")
        allv = [v for s in series for v in s["values"]]
        lo, hi = min(allv), max(allv)
        if kind in ("barras", "area") or lo >= 0 and lo < 0.35 * hi:
            lo = min(0.0, lo)
        if hi == lo:
            hi = hi + (abs(hi) * 0.1 or 1)
        pad = (hi - lo) * 0.08
        ticks = nice_ticks(lo, hi + pad, 3 if self.compact else 4)
        lo, hi = min(lo, ticks[0]), max(hi + pad, ticks[-1])

        fl = mono_font(10, 0.3)
        left = 0.0 if self.compact else max(QFontMetricsF(fl).horizontalAdvance(fmt(t, unit, True)) for t in ticks) + 10
        bottom = 0.0 if self.compact else 22.0
        plot = QRectF(left, y + 8, w - left - (4 if self.compact else 14), h - y - 8 - bottom - steps_h)
        if plot.height() < 40:
            p.end(); return
        Y = lambda v: plot.bottom() - (v - lo) / (hi - lo) * plot.height()

        if not self.compact:
            p.setFont(fl)
            for t in ticks:
                yy = Y(t)
                p.setPen(QPen(GRID, 1)); p.drawLine(QPointF(plot.left(), yy), QPointF(plot.right(), yy))
                p.setPen(DIM)
                p.drawText(QRectF(0, yy - 8, left - 8, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                           fmt(t, unit, True))

        n = max(len(s["values"]) for s in series)
        labels = [str(l) for l in (self.d.get("labels") or [])]
        labels = (labels + [""] * n)[:n]

        if kind == "barras":
            self._bars(p, plot, series, n, Y, lo, pal)
            self._xs = [plot.left() + (i + 0.5) * plot.width() / n for i in range(n)]
        else:
            self._xs = [plot.left() + (i * plot.width() / (n - 1) if n > 1 else plot.width() / 2) for i in range(n)]
            if self.d.get("function") and lo < 0 < hi:   # eixo y = 0 mais visível
                p.setPen(QPen(QColor(*theme.GLASS, 90), 1.2))
                p.drawLine(QPointF(plot.left(), Y(0)), QPointF(plot.right(), Y(0)))
            self._lines(p, plot, series, Y, pal, kind)
            if self.t >= 1 and not self.compact:
                self._marks(p, plot, n, Y)

        # rótulos do eixo x (no máximo ~7)
        if not self.compact and n:
            p.setFont(ui_font(11)); p.setPen(GRAY)
            every = max(1, math.ceil(n / 7))
            if sum(1 for l in labels if l) <= 9:   # rótulos já escolhidos (ex.: eixo x de uma função)
                every = 1
            for i, x in enumerate(self._xs):
                last = i == n - 1
                if not labels[i] or not (i % every == 0 or last):
                    continue
                if not last and (n - 1 - i) < every * 0.6:   # não encosta no último rótulo
                    continue
                align = Qt.AlignmentFlag.AlignHCenter
                r = QRectF(x - 40, plot.bottom() + 5, 80, 16)
                if i == 0 and kind != "barras":
                    r = QRectF(x, plot.bottom() + 5, 80, 16); align = Qt.AlignmentFlag.AlignLeft
                elif last and kind != "barras":
                    r = QRectF(x - 80, plot.bottom() + 5, 80, 16); align = Qt.AlignmentFlag.AlignRight
                p.drawText(r, align | Qt.AlignmentFlag.AlignTop, labels[i])

        # dica ao passar o mouse
        if self._hover is not None and self.t >= 1 and not self.compact and self._hover < n:
            x = self._xs[self._hover]
            p.setPen(QPen(QColor(*theme.GLASS, 70), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            rows = [(labels[self._hover] or f"#{self._hover + 1}", None)]
            for k, s in enumerate(series):
                if self._hover < len(s["values"]):
                    rows.append((f"{s.get('name') or 'valor'}: {fmt(s['values'][self._hover], unit)}",
                                 QColor(s["color"]) if s.get("color") else pal[k % len(pal)]))
            f = ui_font(12)
            tw = max(QFontMetricsF(f).horizontalAdvance(t) for t, _ in rows) + 24
            th = len(rows) * 18 + 12
            tx = x + 12 if x + 12 + tw < w else x - 12 - tw
            r = QRectF(tx, plot.top() + 4, tw, th)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(22, 13, 40, 235)); p.drawPath(theme.squircle(r, 12))
            p.setFont(f)
            for i, (t, c) in enumerate(rows):
                p.setPen(c or GRAY)
                p.drawText(QPointF(r.left() + 12, r.top() + 20 + i * 18), t)

        # passos da conta
        self._steps(p, steps, h - steps_h + 8, w)
        p.end()

    def _steps(self, p: QPainter, steps: list[str], sy: float, w: float) -> None:
        for s in steps:
            top = sy
            sy = draw_wrapped(p, 14, sy, w - 14, s, ui_font(12), GRAY, 1)
            p.setPen(QColor(theme.ACCENT)); p.setFont(ui_font(12, QFont.Weight.Bold))
            p.drawText(QRectF(0, top, 12, sy - top), Qt.AlignmentFlag.AlignVCenter, "›")

    def _lines(self, p: QPainter, plot: QRectF, series, Y, pal, kind) -> None:
        p.save()
        p.setBrush(Qt.BrushStyle.NoBrush)   # curva aberta: sem pincel, senão a "corda" é preenchida
        p.setClipRect(QRectF(plot.left() - 8, plot.top() - 20, (plot.width() + 16) * self.t, plot.height() + 40))
        for k, s in enumerate(series):
            c = QColor(s["color"]) if s.get("color") else pal[k % len(pal)]
            pts = [QPointF(self._xs[i], Y(v)) for i, v in enumerate(s["values"])]
            curve = monotone_path(pts)
            if (kind == "area" or k == 0) and not s.get("dashed") and not self.d.get("function"):
                fill = QPainterPath(curve)
                fill.lineTo(pts[-1].x(), plot.bottom()); fill.lineTo(pts[0].x(), plot.bottom()); fill.closeSubpath()
                g = QLinearGradient(0, plot.top(), 0, plot.bottom())
                g.setColorAt(0, QColor(c.red(), c.green(), c.blue(), 70 if not self.compact else 50))
                g.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 0))
                p.fillPath(fill, g)
            if s.get("dashed"):
                pen = QPen(c, 2, Qt.PenStyle.CustomDashLine); pen.setDashPattern([1.5, 3.5])
            else:
                for wdt, al in ((9, 18), (5, 34)):   # brilho suave
                    glow = QColor(c); glow.setAlpha(al)
                    p.setPen(QPen(glow, wdt, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
                    p.drawPath(curve)
                pen = QPen(c, 2.2 if self.compact else 3)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap); pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush); p.drawPath(curve)
        p.restore()
        if self.t >= 1 and not self.compact and not self.d.get("function"):   # ponto final
            for k, s in enumerate(series):
                if s.get("dashed"):
                    continue
                c = QColor(s["color"]) if s.get("color") else pal[k % len(pal)]
                last = QPointF(self._xs[len(s["values"]) - 1], Y(s["values"][-1]))
                p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(c.red(), c.green(), c.blue(), 50))
                p.drawEllipse(last, 11, 11)
                p.setBrush(c); p.setPen(QPen(WHITE, 2)); p.drawEllipse(last, 5, 5)

    def _marks(self, p: QPainter, plot: QRectF, n: int, Y) -> None:
        """Pontos marcados na curva (raízes, mínimo, máximo) com etiqueta em pílula."""
        f = ui_font(11, QFont.Weight.DemiBold)
        fm = QFontMetricsF(f)
        used: list[QRectF] = []
        for m in self.d.get("marks") or []:
            try:
                fi, yv = float(m["i"]), float(m["y"])
            except (KeyError, TypeError, ValueError):
                continue
            x = plot.left() + (fi * plot.width() / (n - 1) if n > 1 else plot.width() / 2)
            pt = QPointF(x, Y(yv))
            c = QColor(theme.ACCENT2) if yv == 0 else QColor(255, 190, 90)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(c.red(), c.green(), c.blue(), 60))
            p.drawEllipse(pt, 10, 10)
            p.setBrush(c); p.setPen(QPen(WHITE, 2)); p.drawEllipse(pt, 4.5, 4.5)
            label = str(m.get("label") or "")
            if not label:
                continue
            tw, th = fm.horizontalAdvance(label) + 16, 20.0
            r = QRectF(pt.x() - tw / 2, pt.y() - 32, tw, th)
            if r.top() < plot.top() or any(r.intersects(u) for u in used):
                r.moveTop(pt.y() + 12)
            r.moveLeft(max(plot.left(), min(plot.right() - tw, r.left())))
            used.append(r)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(22, 13, 40, 225)); p.drawPath(theme.squircle(r, 10))
            p.setFont(f); p.setPen(c); p.drawText(r, Qt.AlignmentFlag.AlignCenter, label)

    def _bars(self, p: QPainter, plot: QRectF, series, n, Y, lo, pal) -> None:
        k = len(series)
        slot = plot.width() / n
        bw = min(46.0, slot * 0.66 / k)
        base = Y(max(lo, 0.0))
        for j, s in enumerate(series):
            c = QColor(s["color"]) if s.get("color") else pal[j % len(pal)]
            for i, v in enumerate(s["values"]):
                x = plot.left() + i * slot + (slot - bw * k) / 2 + j * bw + 1
                top = base + (Y(v) - base) * self.t
                r = QRectF(x, min(top, base), bw - 2, abs(base - top))
                if r.height() < 0.5:
                    continue
                g = QLinearGradient(0, r.top(), 0, r.bottom())
                g.setColorAt(0, c); g.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 90))
                p.setPen(Qt.PenStyle.NoPen); p.setBrush(g)
                p.drawPath(theme.squircle(r, min(8.0, (bw - 2) / 2.6, r.height() / 2.2)))
                if self.t >= 1 and not self.compact and n <= 12 and k == 1:
                    p.setFont(rounded_font(11, QFont.Weight.Bold)); p.setPen(WHITE)
                    p.drawText(QRectF(r.center().x() - 50, r.top() - 18, 100, 16), Qt.AlignmentFlag.AlignCenter,
                               fmt(v, self.d.get("unit", ""), True))

    def mouseMoveEvent(self, e):
        if not self._xs or self.compact:
            return
        x = e.position().x()
        i = min(range(len(self._xs)), key=lambda k: abs(self._xs[k] - x))
        if i != self._hover:
            self._hover = i
            self.update()

    def leaveEvent(self, e):
        self._hover = None
        self.update()
