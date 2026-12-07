"""Peças do HUD: painéis de vidro, barras de métricas, onda de áudio, chips e área de arquivos."""
from __future__ import annotations

import math
import random

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from . import theme


def section(text: str) -> QLabel:
    lab = QLabel(text)
    f = QFont(theme.MONO, 9)
    f.setWeight(QFont.Weight.Bold)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.8)
    lab.setFont(f)
    lab.setStyleSheet(f"color: rgba({theme.ACCENT.red()},{theme.ACCENT.green()},{theme.ACCENT.blue()},0.85);")
    return lab


class GlassPanel(QFrame):
    """Painel de vidro com cantoneiras de HUD."""

    def __init__(self, radius: float = 20, brackets: bool = False, parent=None):
        super().__init__(parent)
        self.radius = radius
        self.brackets = brackets
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(14, 12, 14, 14)
        self.lay.setSpacing(8)

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        theme.paint_glass(p, r, self.radius, tint=QColor(*theme.GLASS, 10), strength=0.9)
        if self.brackets:
            c = QColor(theme.ACCENT); c.setAlpha(150)
            p.setPen(QPen(c, 1.6))
            L, m = 18, 10
            w, h = r.width(), r.height()
            for x, y, dx, dy in ((m, m, 1, 1), (w - m, m, -1, 1), (m, h - m, 1, -1), (w - m, h - m, -1, -1)):
                p.drawLine(QPointF(x, y), QPointF(x + dx * L, y))
                p.drawLine(QPointF(x, y), QPointF(x, y + dy * L))
        p.end()


class MetricBar(QWidget):
    def __init__(self, label: str, color: QColor | None = None, parent=None):
        super().__init__(parent)
        self.label = label
        self.color = color
        self.value = 0.0
        self.shown = 0.0
        self.text = "--"
        self.setFixedHeight(40)

    def set_value(self, pct: float, text: str) -> None:
        self.value = max(0.0, min(100.0, pct))
        self.text = text
        self.update()

    def paintEvent(self, _e):
        self.shown += (self.value - self.shown) * 0.35
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        col = QColor(self.color or theme.ACCENT)
        f = QFont(theme.MONO, 9); f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 150))
        p.drawText(QPointF(2, 13), self.label)
        p.setPen(col)
        tw = p.fontMetrics().horizontalAdvance(self.text)
        p.drawText(QPointF(w - tw - 2, 13), self.text)
        track = QRectF(2, 22, w - 4, 7)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(*theme.GLASS, 22))
        p.drawRoundedRect(track, 3.5, 3.5)
        fill = QRectF(track.left(), track.top(), max(7.0, track.width() * self.shown / 100), track.height())
        g = QLinearGradient(fill.topLeft(), fill.topRight())
        c0 = QColor(col); c0.setAlpha(120)
        g.setColorAt(0, c0); g.setColorAt(1, col)
        p.setBrush(g)
        p.drawRoundedRect(fill, 3.5, 3.5)
        glow = QColor(col); glow.setAlpha(60)
        p.setBrush(glow)
        p.drawEllipse(QPointF(fill.right() - 3.5, fill.center().y()), 6, 6)
        p.end()
        if abs(self.value - self.shown) > 0.3:
            self.update()


class StatusChip(QWidget):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.title = title
        self.value = "--"
        self.color = QColor(theme.ACCENT)
        self.setFixedHeight(46)

    def set(self, value: str, color: QColor | None = None) -> None:
        self.value = value
        if color is not None:
            self.color = QColor(color)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        tint = QColor(self.color); tint.setAlpha(26)
        theme.paint_glass(p, r, 12, tint=tint, strength=0.7)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(self.color)
        p.drawEllipse(QPointF(14, r.center().y()), 3.5, 3.5)
        f = QFont(theme.MONO, 8); f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
        p.setFont(f); p.setPen(QColor(255, 255, 255, 130))
        p.drawText(QPointF(26, 19), self.title)
        f2 = QFont(theme.MONO, 10); f2.setWeight(QFont.Weight.Bold)
        p.setFont(f2); p.setPen(self.color)
        p.drawText(QPointF(26, 35), self.value)
        p.end()


class Waveform(QWidget):
    """Barras de áudio que reagem à voz (sua ou dele)."""

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.state = "online"
        self.n = 56
        self.vals = [0.0] * self.n
        self.setFixedHeight(34)
        self._t = 0.0

    def tick(self) -> None:
        self._t += 0.08
        out = self.engine.out_level if self.engine else 0.0
        inp = self.engine.in_level if self.engine else 0.0
        lvl = min(1.0, max(out * 7, inp * 6))
        for i in range(self.n):
            x = abs(i - self.n / 2) / (self.n / 2)
            target = (0.06 + lvl * (1 - x * 0.7) * (0.4 + 0.6 * random.random())
                      + 0.03 * math.sin(self._t * 2 + i * 0.5))
            self.vals[i] += (target - self.vals[i]) * 0.45
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        col = QColor(theme.STATE_COLOR.get(self.state, theme.ACCENT))
        bw = min(6.0, w / (self.n * 1.6))
        gap = bw * 0.6
        total = self.n * (bw + gap)
        x0 = (w - total) / 2
        p.setPen(Qt.PenStyle.NoPen)
        for i, v in enumerate(self.vals):
            bh = max(2.0, v * h)
            c = QColor(col); c.setAlpha(int(90 + 160 * min(1, v * 1.5)))
            p.setBrush(c)
            p.drawRoundedRect(QRectF(x0 + i * (bw + gap), (h - bh) / 2, bw, bh), bw / 2, bw / 2)
        p.end()


class DropZone(QWidget):
    """Área para soltar ou clicar e escolher arquivos."""
    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(74)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hover = False

    def enterEvent(self, e):
        self.hover = True; self.update()

    def leaveEvent(self, e):
        self.hover = False; self.update()

    def mousePressEvent(self, e):
        self.clicked.emit()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        col = QColor(theme.ACCENT)
        bg = QColor(col); bg.setAlpha(28 if self.hover else 12)
        p.setBrush(bg)
        pen_c = QColor(col); pen_c.setAlpha(200 if self.hover else 110)
        p.setPen(QPen(pen_c, 1.2, Qt.PenStyle.DashLine))
        p.drawRoundedRect(r, 14, 14)
        cx = r.center().x()
        p.setPen(QPen(col, 1.8, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(cx, 14), QPointF(cx, 30))
        p.drawPolyline([QPointF(cx - 6, 20), QPointF(cx, 14), QPointF(cx + 6, 20)])
        p.drawLine(QPointF(cx - 10, 33), QPointF(cx + 10, 33))
        f = QFont(theme.MONO, 9); p.setFont(f)
        p.setPen(QColor(255, 255, 255, 170))
        p.drawText(QRectF(r.left(), 38, r.width(), 16), Qt.AlignmentFlag.AlignCenter,
                   "Solte arquivos ou clique para escolher")
        f2 = QFont(theme.MONO, 8); p.setFont(f2)
        p.setPen(QColor(255, 255, 255, 90))
        p.drawText(QRectF(r.left(), 54, r.width(), 14), Qt.AlignmentFlag.AlignCenter,
                   "pdf · word · excel · imagem · áudio · vídeo")
        p.end()
