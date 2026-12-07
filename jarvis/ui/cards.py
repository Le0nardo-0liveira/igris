"""Cartões ricos do quadro, desenhados à mão no estilo HUD do Jarvis.

Usados pela ilha e pelo quadro grande quando o cartão traz `data`:
- kind="weather": WeatherView (temperatura grande, condição, máx/mín, chuva,
  sensação e uma fileira com as próximas horas; clique numa hora para marcar);
- kind="news": NewsView (foto, editoria · fonte, manchete, resumo, botões
  "Próxima notícia" / "Pular notícias", miniaturas das outras e avanço automático).
"""
from __future__ import annotations

import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (QColor, QDesktopServices, QFont, QFontDatabase, QFontMetricsF,
                         QPainter, QPainterPath, QPen, QPixmap, QTextLayout)
from PyQt6.QtWidgets import QWidget

from . import theme

WHITE = QColor(244, 246, 250)
GRAY = QColor(255, 255, 255, 150)
DIM = QColor(255, 255, 255, 95)
RAIN = QColor(90, 170, 255)
NOW = QColor(80, 220, 140)

_ROUNDED: str | None = None


def rounded_font(px: float, weight=QFont.Weight.Black) -> QFont:
    """Fonte arredondada e grossa para os números (SF Pro Rounded > Nunito > sistema)."""
    global _ROUNDED
    if _ROUNDED is None:
        fams = set(QFontDatabase.families())
        _ROUNDED = next((f for f in ("SF Pro Rounded", "Nunito", "Arial Rounded MT Bold") if f in fams), "")
    f = QFont(_ROUNDED) if _ROUNDED else QFont()
    f.setPixelSize(int(px)); f.setWeight(weight)
    return f


def ui_font(px: float, weight=QFont.Weight.Normal) -> QFont:
    f = QFont(); f.setPixelSize(int(px)); f.setWeight(weight)
    return f


def mono_font(px: float, spacing: float = 2.0) -> QFont:
    f = QFont(theme.MONO); f.setPixelSize(int(px))
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f


def emoji_font(px: float) -> QFont:
    f = QFont("Apple Color Emoji"); f.setPixelSize(int(px))
    return f


_pix: dict = {}


def rounded_pixmap(path: str | None, w: int, h: int, r: float) -> QPixmap | None:
    """Imagem cortada para preencher w×h com cantos arredondados (nítida em tela Retina)."""
    if not path:
        return None
    key = (path, w, h, r)
    if key in _pix:
        return _pix[key]
    pm = QPixmap(path)
    if pm.isNull():
        return None
    dpr = 2
    W, H = w * dpr, h * dpr
    pm = pm.scaled(W, H, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    pm = pm.copy((pm.width() - W) // 2, (pm.height() - H) // 2, W, H)
    out = QPixmap(W, H); out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out); p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setClipPath(theme.squircle(QRectF(0, 0, W, H), r * dpr)); p.drawPixmap(0, 0, pm); p.end()
    out.setDevicePixelRatio(dpr)
    if len(_pix) > 80:
        _pix.clear()
    _pix[key] = out
    return out


def draw_wrapped(p: QPainter, x: float, y: float, w: float, text: str, font: QFont,
                 color: QColor, max_lines: int) -> float:
    """Texto com quebra de linha, no máximo `max_lines` linhas (a última com reticências).
    Devolve o y logo abaixo do texto."""
    text = " ".join((text or "").split())
    fm = QFontMetricsF(font)
    lay = QTextLayout(text, font)
    lay.beginLayout()
    lines = []
    while True:
        ln = lay.createLine()
        if not ln.isValid():
            break
        ln.setLineWidth(w)
        lines.append((ln.textStart(), ln.textLength()))
    lay.endLayout()
    p.setFont(font); p.setPen(color)
    for i, (s, n) in enumerate(lines[:max_lines]):
        seg = text[s:s + n].rstrip()
        if i == max_lines - 1 and len(lines) > max_lines:
            seg = fm.elidedText(text[s:], Qt.TextElideMode.ElideRight, w)
        p.drawText(QPointF(x, y + fm.ascent()), seg)
        y += fm.lineSpacing()
    return y


def _accent(alpha: int = 255) -> QColor:
    c = QColor(theme.ACCENT); c.setAlpha(alpha)
    return c


# ─────────────────────────────────────────────────────────────── clima
class WeatherView(QWidget):
    HEIGHT = 168

    def __init__(self, parent=None):
        super().__init__(parent)
        self.d: dict = {}
        self.sel: int | None = None
        self._cols: list[QRectF] = []
        self.setMinimumHeight(self.HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_data(self, d: dict) -> None:
        self.d = d or {}
        self.sel = None
        self.update()

    def paintEvent(self, _e):
        d = self.d
        if not d:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        w = self.width()

        # ── linha de cima: ícone, temperatura, condição e detalhes
        p.setFont(emoji_font(40))
        p.drawText(QRectF(0, 0, 52, 62), Qt.AlignmentFlag.AlignCenter, d.get("icon", "🌡️"))
        tf = rounded_font(50)
        temp = f"{d.get('temp', 0):.0f}°"
        p.setFont(tf); p.setPen(WHITE)
        tfm = QFontMetricsF(tf)
        p.drawText(QPointF(60, 50), temp)
        x = 60 + tfm.horizontalAdvance(temp) + 14
        p.setFont(ui_font(16, QFont.Weight.DemiBold)); p.setPen(WHITE)
        p.drawText(QPointF(x, 20), (d.get("cond") or "").capitalize())
        p.setFont(ui_font(12)); p.setPen(GRAY)
        p.drawText(QPointF(x, 38), f"Máx {d.get('max', 0):.0f}°  ·  Mín {d.get('min', 0):.0f}°")
        p.drawText(QPointF(x, 54), f"Chuva {d.get('rain', 0)}%  ·  Sensação {d.get('feels', 0):.0f}°")
        p.setFont(ui_font(12)); p.setPen(DIM)   # umidade e vento, à direita (a cidade já está no título)
        p.drawText(QRectF(x, 2, w - x - 2, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                   f"💧 {d.get('humidity', 0)}%   💨 {d.get('wind', 0):.0f} km/h")

        # ── fileira das próximas horas
        hours = (d.get("hours") or [])[:5]
        self._cols = []
        if hours:
            top, ch = 74, self.height() - 78
            cw = w / len(hours)
            for i, hr in enumerate(hours):
                r = QRectF(i * cw + 3, top, cw - 6, ch)
                self._cols.append(r)
                if i == self.sel:
                    p.setPen(QPen(QColor(255, 255, 255, 70), 1)); p.setBrush(QColor(255, 255, 255, 22))
                    p.drawRoundedRect(r, 14, 14)
                cx = r.center().x()
                label = "Agora" if i == 0 else hr.get("h", "")
                p.setFont(mono_font(10, 0.5))
                if i == 0:   # hora atual: círculo verde
                    lw = QFontMetricsF(p.font()).horizontalAdvance(label) + 14
                    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(NOW.red(), NOW.green(), NOW.blue(), 60))
                    p.drawRoundedRect(QRectF(cx - lw / 2, r.top() + 5, lw, 18), 9, 9)
                    p.setPen(QPen(NOW, 1)); p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(QRectF(cx - lw / 2, r.top() + 5, lw, 18), 9, 9)
                    p.setPen(NOW)
                else:
                    p.setPen(GRAY)
                p.drawText(QRectF(r.left(), r.top() + 5, r.width(), 18), Qt.AlignmentFlag.AlignCenter, label)
                p.setFont(emoji_font(20))
                p.drawText(QRectF(r.left(), r.top() + 26, r.width(), 26), Qt.AlignmentFlag.AlignCenter, hr.get("icon", ""))
                p.setFont(rounded_font(16, QFont.Weight.Bold)); p.setPen(WHITE)
                p.drawText(QRectF(r.left(), r.top() + 54, r.width(), 20), Qt.AlignmentFlag.AlignCenter,
                           f"{hr.get('temp', 0):.0f}°")
                p.setFont(ui_font(11, QFont.Weight.DemiBold)); p.setPen(RAIN)
                p.drawText(QRectF(r.left(), r.top() + 74, r.width(), 14), Qt.AlignmentFlag.AlignCenter,
                           f"{hr.get('rain', 0)}%")
        p.end()

    def mousePressEvent(self, e):
        for i, r in enumerate(self._cols):
            if r.contains(e.position()):
                self.sel = None if self.sel == i else i
                self.update()
                return


# ─────────────────────────────────────────────────────────────── notícias
class NewsView(QWidget):
    HEIGHT = 196
    AUTO_S = 9.0          # troca de notícia sozinha a cada X s (pausa com o mouse em cima)
    skip = pyqtSignal()   # "Pular notícias"

    def __init__(self, parent=None, thumbs: bool = True):
        super().__init__(parent)
        self.items: list[dict] = []
        self.i = 0
        self.thumbs = thumbs
        self._t0 = time.time()
        self._hover = False
        self._hits: dict[str, QRectF] = {}
        self._thumb_rects: list[tuple[int, QRectF]] = []
        self.setMinimumHeight(self.HEIGHT)
        self.setMouseTracking(True)
        self._timer = QTimer(self, interval=60, timeout=self._tick)

    def set_data(self, d: dict) -> None:
        self.items = list((d or {}).get("items") or [])
        self.i = 0
        self._t0 = time.time()
        self.update()

    def showEvent(self, e):
        self._timer.start(); self._t0 = time.time()

    def hideEvent(self, e):
        self._timer.stop()

    def enterEvent(self, e):
        self._hover = True

    def leaveEvent(self, e):
        self._hover = False
        self.unsetCursor()

    def _tick(self):
        if self._hover:
            self._t0 += 0.06   # pausa: empurra o relógio junto
        elif len(self.items) > 1 and time.time() - self._t0 > self.AUTO_S:
            self.go(self.i + 1)
        self.update()

    def go(self, i: int) -> None:
        if self.items:
            self.i = i % len(self.items)
            self._t0 = time.time()
            self.update()

    def paintEvent(self, _e):
        if not self.items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        it = self.items[self.i]
        w, h = self.width(), self.height()
        strip = 40 if self.thumbs and len(self.items) > 1 else 0
        main_h = h - strip
        side = int(min(main_h - 6, 150))
        self._hits = {}

        # foto
        pm = rounded_pixmap(it.get("image"), side, side, 12)
        img = QRectF(0, 0, side, side)
        if pm:
            p.drawPixmap(img.topLeft(), pm)
        else:
            p.setPen(QPen(_accent(80), 1)); p.setBrush(_accent(25)); p.drawRoundedRect(img, 12, 12)
            p.setFont(emoji_font(34)); p.drawText(img, Qt.AlignmentFlag.AlignCenter, "📰")
        # progresso do avanço automático, embaixo da foto
        if len(self.items) > 1:
            frac = min(1.0, (time.time() - self._t0) / self.AUTO_S)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(255, 255, 255, 25))
            p.drawRoundedRect(QRectF(4, side + 3, side - 8, 2.5), 1.2, 1.2)
            p.setBrush(_accent(200)); p.drawRoundedRect(QRectF(4, side + 3, (side - 8) * frac, 2.5), 1.2, 1.2)

        # texto
        x = side + 14
        tw = w - x - 2
        kicker = " · ".join(s for s in (it.get("category"), it.get("source")) if s).upper()
        p.setFont(mono_font(10, 1.6)); p.setPen(_accent(230))
        p.drawText(QPointF(x, 11), QFontMetricsF(p.font()).elidedText(kicker, Qt.TextElideMode.ElideRight, tw))
        y = draw_wrapped(p, x, 18, tw, it.get("title", ""), ui_font(15, QFont.Weight.Bold), WHITE, 2)
        self._hits["link"] = QRectF(x, 18, tw, y - 18)
        y = draw_wrapped(p, x, y + 4, tw, it.get("summary", ""), ui_font(12), GRAY, 3)

        # botões
        by = side - 26
        bx = x
        for key, label, strong in (("next", "Próxima notícia", True), ("skip", "Pular notícias", False)):
            f = ui_font(12, QFont.Weight.DemiBold)
            bw = QFontMetricsF(f).horizontalAdvance(label) + 24
            r = QRectF(bx, by, bw, 26)
            if strong:
                p.setPen(Qt.PenStyle.NoPen); p.setBrush(_accent(210))
            else:
                p.setPen(QPen(QColor(255, 255, 255, 60), 1)); p.setBrush(QColor(255, 255, 255, 14))
            p.drawRoundedRect(r, 13, 13)
            p.setFont(f); p.setPen(QColor(20, 10, 36) if strong else WHITE)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, label)
            self._hits[key] = r
            bx += bw + 8
        if len(self.items) > 1:
            p.setFont(mono_font(10, 0.5)); p.setPen(DIM)
            p.drawText(QRectF(bx, by, w - bx, 26), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       f"{self.i + 1}/{len(self.items)}")

        # miniaturas das outras notícias
        self._thumb_rects = []
        if strip:
            tx, ty, th = 0.0, main_h + 6, strip - 8
            tw_ = th * 1.5
            for k, other in enumerate(self.items):
                if tx + tw_ > w:
                    break
                r = QRectF(tx, ty, tw_, th)
                tp = rounded_pixmap(other.get("image"), int(tw_), int(th), 7)
                p.setOpacity(1.0 if k == self.i else 0.55)
                if tp:
                    p.drawPixmap(r.topLeft(), tp)
                else:
                    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(255, 255, 255, 30)); p.drawRoundedRect(r, 7, 7)
                p.setOpacity(1.0)
                if k == self.i:
                    p.setPen(QPen(_accent(), 1.6)); p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 8, 8)
                self._thumb_rects.append((k, r))
                tx += tw_ + 7
        p.end()

    def _hit(self, pos) -> str | int | None:
        for k, r in self._hits.items():
            if r.contains(pos):
                return k
        for k, r in self._thumb_rects:
            if r.contains(pos):
                return k
        return None

    def mouseMoveEvent(self, e):
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._hit(e.position()) is not None
                       else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, e):
        h = self._hit(e.position())
        if h == "next":
            self.go(self.i + 1)
        elif h == "skip":
            self.skip.emit()
        elif h == "link" and self.items[self.i].get("link"):
            QDesktopServices.openUrl(QUrl(self.items[self.i]["link"]))
        elif isinstance(h, int):
            self.go(h)


def make_view(kind: str, parent=None, thumbs: bool = True):
    if kind == "weather":
        return WeatherView(parent)
    if kind == "news":
        return NewsView(parent, thumbs=thumbs)
    return None


# ─────────────────────────────────────────────────────────────── gráfico / painel / tabela
class ChartView(QWidget):
    """Imagem de gráfico inteira (sem cortar), cantos arredondados; clique abre em tamanho real."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = ""
        self._pm: QPixmap | None = None
        self._scaled: tuple | None = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Clique para abrir em tamanho real")

    def set_data(self, d: dict) -> None:
        self.path = (d or {}).get("image") or ""
        self._pm = QPixmap(self.path) if self.path else None
        self._scaled = None
        self.update()

    def paintEvent(self, _e):
        if not self._pm or self._pm.isNull():
            return
        r = QRectF(self.rect())
        iw, ih = self._pm.width(), self._pm.height()
        s = min(r.width() / iw, r.height() / ih)
        w, h = int(iw * s), int(ih * s)
        if not self._scaled or self._scaled[0] != (w, h):
            self._scaled = ((w, h), rounded_pixmap(self.path, w, h, 12))
        pm = self._scaled[1]
        if pm:
            p = QPainter(self)
            p.drawPixmap(QPointF(r.left() + (r.width() - w) / 2, r.top()), pm)
            p.end()

    def mousePressEvent(self, e):
        if self.path:
            from PyQt6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.path))
