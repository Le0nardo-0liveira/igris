"""Peças da interface: botões com ícone, bolhas de chat, controle segmentado."""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel,
                             QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from . import theme


class IconButton(QAbstractButton):
    """Botão redondo de vidro com ícone desenhado (mic, stop, lock, send, mini, close)."""

    def __init__(self, kind: str, size: int = 36, tooltip: str = "", checkable=False, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setCheckable(checkable)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self._hover = False
        self.accent = False
        self.active = False   # aba selecionada
        self.flat = False     # sem fundo (ícones da barra de título)

    def enterEvent(self, e):
        self._hover = True; self.update()

    def leaveEvent(self, e):
        self._hover = False; self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on = self.isChecked()
        if self.accent:
            tint = QColor(theme.ACCENT); tint.setAlpha(220 if self._hover else 190)
        elif self.active:
            tint = QColor(theme.ACCENT); tint.setAlpha(110)
        elif self.flat:
            tint = QColor(*theme.GLASS, 30 if self._hover else 0)
        elif on and self.kind in ("mic", "lock", "hand"):
            tint = QColor(255, 95, 87, 150) if self.kind == "mic" else QColor(255, 190, 40, 120)
        else:
            tint = QColor(*theme.GLASS, 46 if self._hover else 22)
        if self.flat and not self.active and not self._hover:
            pass
        else:
            theme.paint_glass(p, r, r.width() / 2, tint=tint, strength=0.9, ellipse=True)

        p.translate(r.center())
        s = r.width() / 26
        p.scale(s, s)
        ink = QColor(20, 10, 36) if self.accent else QColor(255, 255, 255, 235)
        pen = QPen(ink, 1.7, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
        k = self.kind
        if k == "mic":
            p.drawRoundedRect(QRectF(-3, -8, 6, 11), 3, 3)
            p.drawArc(QRectF(-6.5, -6, 13, 12), 180 * 16, 180 * 16)
            p.drawLine(QPointF(0, 6), QPointF(0, 9)); p.drawLine(QPointF(-3, 9), QPointF(3, 9))
            if on:
                p.drawLine(QPointF(-8, -8), QPointF(8, 8))
        elif k == "stop":
            p.setBrush(ink); p.drawRoundedRect(QRectF(-4.5, -4.5, 9, 9), 2.2, 2.2)
        elif k == "lock":
            p.drawRoundedRect(QRectF(-6, -1, 12, 9), 2, 2)
            if on:
                p.drawArc(QRectF(-3.8, -8, 7.6, 7.6), 0, 180 * 16)
                p.drawLine(QPointF(-3.8, -4.2), QPointF(-3.8, -1)); p.drawLine(QPointF(3.8, -4.2), QPointF(3.8, -1))
            else:
                p.drawArc(QRectF(-0.5, -10, 7.6, 7.6), 0, 180 * 16)
                p.drawLine(QPointF(7.1, -6.2), QPointF(7.1, -3))
                p.drawLine(QPointF(-0.5, -6.2), QPointF(-0.5, -1))
        elif k == "send":
            p.drawLine(QPointF(0, 7), QPointF(0, -7))
            p.drawPolyline([QPointF(-5, -2), QPointF(0, -7), QPointF(5, -2)])
        elif k == "mini":
            p.drawRoundedRect(QRectF(-8, -6, 16, 12), 2.5, 2.5)
            p.setBrush(ink); p.drawEllipse(QPointF(4, 2.5), 2.3, 2.3)
        elif k == "plus":
            p.drawLine(QPointF(0, -7), QPointF(0, 7)); p.drawLine(QPointF(-7, 0), QPointF(7, 0))
        elif k == "attach":
            # clipe de papel clássico, inclinado
            path = QPainterPath(QPointF(1.5, -3))
            path.lineTo(1.5, 4.5); path.arcTo(QRectF(-1.5, 3, 3, 3), 0, -180)
            path.lineTo(-1.5, -5.5); path.arcTo(QRectF(-1.5, -8, 5, 5), 180, -180)
            path.lineTo(3.5, 5); path.arcTo(QRectF(-3.5, 1.5, 7, 7), 0, -180)
            path.lineTo(-3.5, -3)
            p.save(); p.rotate(40); p.drawPath(path); p.restore()
        elif k == "chat":
            p.drawRoundedRect(QRectF(-8, -7, 16, 11.5), 4.5, 4.5)
            p.drawPolyline([QPointF(-4, 4.5), QPointF(-6, 8.5), QPointF(0, 4.5)])
        elif k == "spark":
            path = QPainterPath(QPointF(0, -8))
            path.quadTo(0.8, -0.8, 8, 0); path.quadTo(0.8, 0.8, 0, 8)
            path.quadTo(-0.8, 0.8, -8, 0); path.quadTo(-0.8, -0.8, 0, -8)
            p.drawPath(path)
        elif k == "gear":
            import math
            p.drawEllipse(QPointF(0, 0), 3.2, 3.2)
            for i in range(8):
                a = i * math.pi / 4
                p.drawLine(QPointF(math.cos(a) * 5.6, math.sin(a) * 5.6), QPointF(math.cos(a) * 8, math.sin(a) * 8))
            p.drawEllipse(QPointF(0, 0), 5.6, 5.6)
        elif k == "board":
            p.drawRoundedRect(QRectF(-8, -6.5, 16, 13), 2.5, 2.5)
            p.drawPolyline([QPointF(-6, 4), QPointF(-2, 0), QPointF(1, 3), QPointF(3.5, 0.5), QPointF(7, 4)])
            p.drawEllipse(QPointF(3, -2.5), 1.3, 1.3)
        elif k in ("left", "right"):
            d = -1 if k == "left" else 1
            p.drawPolyline([QPointF(-2.5 * d, -6), QPointF(3 * d, 0), QPointF(-2.5 * d, 6)])
        elif k == "close":
            p.drawLine(QPointF(-5, -5), QPointF(5, 5)); p.drawLine(QPointF(5, -5), QPointF(-5, 5))
        elif k == "hand":   # gestos pela webcam (marcado = desligado)
            p.drawRoundedRect(QRectF(-5.5, -1, 10, 9), 3.5, 3.5)
            for fx, top in ((-4, -6.5), (-1.3, -8.5), (1.4, -8), (4.0, -5.5)):
                p.drawLine(QPointF(fx, top), QPointF(fx, -1))
            p.drawLine(QPointF(-5.5, 3), QPointF(-8, 0))
            if on:
                p.drawLine(QPointF(-8, -8), QPointF(8, 8))
        elif k == "keyboard":   # escrever em vez de falar
            p.drawRoundedRect(QRectF(-8.5, -5.5, 17, 11), 2.5, 2.5)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(ink)
            for row, y in ((5, -2.6), (5, 0.2)):
                for i in range(row):
                    p.drawRoundedRect(QRectF(-6.2 + i * 2.6, y - 0.7, 1.6, 1.4), 0.4, 0.4)
            p.drawRoundedRect(QRectF(-3.5, 2.4, 7, 1.4), 0.6, 0.6)
        elif k == "open":
            p.drawPolyline([QPointF(1, -7), QPointF(7, -7), QPointF(7, -1)])
            p.drawLine(QPointF(7, -7), QPointF(-1, 1))
            p.drawPolyline([QPointF(-2, -6), QPointF(-7, -6), QPointF(-7, 7), QPointF(6, 7), QPointF(6, 2)])
        p.end()


class TrafficLight(QAbstractButton):
    COLORS = {"close": QColor(255, 95, 87), "min": QColor(254, 188, 46), "zoom": QColor(40, 200, 64)}

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(14, 14)
        self.hovering = False

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.COLORS[self.kind]
        p.setPen(QPen(c.darker(130), 0.6)); p.setBrush(c)
        p.drawEllipse(QRectF(1, 1, 12, 12))
        if self.hovering:
            p.setPen(QPen(QColor(60, 20, 10, 200), 1.3, cap=Qt.PenCapStyle.RoundCap))
            if self.kind == "close":
                p.drawLine(QPointF(4.5, 4.5), QPointF(9.5, 9.5)); p.drawLine(QPointF(9.5, 4.5), QPointF(4.5, 9.5))
            elif self.kind == "min":
                p.drawLine(QPointF(4, 7), QPointF(10, 7))
            else:
                p.drawLine(QPointF(7, 4), QPointF(7, 10)); p.drawLine(QPointF(4, 7), QPointF(10, 7))
        p.end()


class Bubble(QFrame):
    def __init__(self, role: str, text: str, parent=None, maxw: int = 460):
        super().__init__(parent)
        self.role = role
        self.maxw = maxw
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 9, 14, 10)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if role == "system":
            self.label.setStyleSheet(f"color: rgba(255,255,255,150); font-family: {theme.MONO}; font-size: 11px;")
            lay.setContentsMargins(12, 5, 12, 6)
        lay.addWidget(self.label)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Minimum)
        self.setMaximumWidth(maxw)
        self._fit(text)

    def _fit(self, text: str) -> None:
        # QLabel com quebra de linha encolhe demais; dá a largura natural do texto (até o limite)
        longest = max((self.label.fontMetrics().horizontalAdvance(line) for line in text.split("\n")), default=0)
        self.label.setMinimumWidth(min(longest + 4, self.maxw - 30))

    def set_text(self, text: str) -> None:
        self.label.setText(text)
        self._fit(text)

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.role == "user":
            tint = QColor(100, 210, 255, 70)
        elif self.role == "system":
            tint = QColor(*theme.GLASS, 8)
        else:
            tint = QColor(*theme.GLASS, 20)
        theme.paint_glass(p, r, 16 if self.role != "system" else 11, tint=tint, strength=0.8)
        p.end()


class ChatView(QScrollArea):
    def __init__(self, parent=None, max_bubble: int = 460):
        super().__init__(parent)
        self.max_bubble = max_bubble
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box = QWidget()
        self.lay = QVBoxLayout(box)
        self.lay.setContentsMargins(4, 4, 10, 4)
        self.lay.setSpacing(8)
        self.lay.addStretch(1)
        self.setWidget(box)
        self._partial: dict[str, Bubble] = {}
        self.verticalScrollBar().rangeChanged.connect(
            lambda _a, b: self.verticalScrollBar().setValue(b))

    def _add(self, role: str, text: str) -> Bubble:
        b = Bubble(role, text, maxw=self.max_bubble)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if role == "user":
            row.addStretch(1); row.addWidget(b)
        elif role == "system":
            row.addStretch(1); row.addWidget(b); row.addStretch(1)
        else:
            row.addWidget(b); row.addStretch(1)
        self.lay.insertLayout(self.lay.count(), row)
        return b

    def add(self, role: str, text: str) -> None:
        self._add(role, text)

    def partial(self, role: str, text: str) -> None:
        b = self._partial.get(role)
        if b is None:
            self._partial[role] = self._add(role, text)
        else:
            b.set_text(text)

    def final(self, role: str, text: str) -> None:
        b = self._partial.pop(role, None)
        if b is None:
            self._add(role, text)
        else:
            b.set_text(text)


class Segmented(QWidget):
    changed = pyqtSignal(int)

    def __init__(self, items: list[str], parent=None):
        super().__init__(parent)
        self.items = items
        self.index = 0
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, e):
        i = int(e.position().x() / (self.width() / len(self.items)))
        if 0 <= i < len(self.items) and i != self.index:
            self.index = i
            self.update()
            self.changed.emit(i)

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        theme.paint_glass(p, r, r.height() / 2, tint=QColor(0, 0, 0, 60), strength=0.7)
        w = r.width() / len(self.items)
        sel = QRectF(r.left() + self.index * w + 3, r.top() + 3, w - 6, r.height() - 6)
        theme.paint_glass(p, sel, sel.height() / 2, tint=QColor(*theme.GLASS, 40), strength=1.1)
        for i, text in enumerate(self.items):
            p.setPen(QColor(255, 255, 255, 240 if i == self.index else 150))
            p.drawText(QRectF(r.left() + i * w, r.top(), w, r.height()), Qt.AlignmentFlag.AlignCenter, text)
        p.end()


class AttachChip(QFrame):
    """Arquivo esperando para ser enviado (aparece acima do campo de texto)."""
    removed = pyqtSignal(str)

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        from pathlib import Path
        from PyQt6.QtGui import QPixmap
        self.path = path
        lay = QHBoxLayout(self); lay.setContentsMargins(6, 4, 4, 4); lay.setSpacing(6)
        thumb = QLabel(); thumb.setFixedSize(28, 28)
        pm = QPixmap(path)
        if not pm.isNull():
            thumb.setPixmap(pm.scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                      Qt.TransformationMode.SmoothTransformation))
        else:
            ext = (Path(path).suffix[1:] or "DIR")[:4].upper()
            thumb.setText(ext); thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            thumb.setStyleSheet(f"font-family: {theme.MONO}; font-size: 9px; background: rgba(170,215,255,0.1); border-radius: 6px;")
        name = QLabel(Path(path).name); name.setMaximumWidth(170)
        name.setStyleSheet("font-size: 12px;")
        x = IconButton("close", 22, "Remover"); x.flat = True
        x.clicked.connect(lambda: self.removed.emit(self.path))
        lay.addWidget(thumb); lay.addWidget(name); lay.addWidget(x)

    def paintEvent(self, _e):
        p = QPainter(self)
        theme.paint_glass(p, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12,
                          tint=QColor(*theme.GLASS, 18), strength=0.8)
        p.end()


class BoardRail(QWidget):
    """Coluna de miniaturas do quadro: os cartões anteriores, do mais novo ao mais velho.
    Clique numa miniatura para trazê-la de volta ao palco."""
    picked = pyqtSignal(int)
    W, TH, LABEL, GAP = 92, 62, 16, 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cards: list[dict] = []
        self.current = -1
        self._hits: list[tuple[int, QRectF]] = []
        self._hover = -1
        self.setFixedWidth(self.W)
        self.setMouseTracking(True)

    def set_cards(self, cards: list[dict], current: int) -> None:
        self.cards, self.current = cards, current
        self.update()

    def paintEvent(self, _e):
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QFontMetricsF, QLinearGradient
        from .cards import emoji_font, rounded_pixmap, ui_font
        from .plot import monotone_path
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._hits = []
        y, w = 2.0, self.W - 4
        for i in range(len(self.cards) - 1, -1, -1):
            if i == self.current:
                continue
            if y + self.TH + self.LABEL > self.height():
                break
            c = self.cards[i]
            r = QRectF(2, y, w, self.TH)
            data = c.get("data") or {}
            img = c.get("image") if not data.get("plot") else None
            pm = rounded_pixmap(img, int(w), self.TH, 14) if img else None
            p.setOpacity(1.0 if i == self._hover else 0.82)
            if pm:
                p.drawPixmap(r.topLeft(), pm)
            else:
                theme.paint_glass(p, r, 14, tint=QColor(*theme.GLASS, 14), strength=0.7)
                vals = []
                for s in (data.get("plot") or {}).get("series") or []:
                    try:
                        vals = [float(v) for v in s.get("values") or []]
                    except (TypeError, ValueError):
                        vals = []
                    break
                if len(vals) > 1:
                    lo, hi = min(vals), max(vals)
                    span = (hi - lo) or 1
                    inner = r.adjusted(10, 12, -10, -12)
                    if data["plot"].get("kind") == "barras":
                        bw = inner.width() / len(vals)
                        for k, v in enumerate(vals[:12]):
                            bh = max(3.0, (v - min(lo, 0)) / ((hi - min(lo, 0)) or 1) * inner.height())
                            br = QRectF(inner.left() + k * bw + bw * 0.18, inner.bottom() - bh, bw * 0.64, bh)
                            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(theme.ACCENT))
                            p.drawPath(theme.squircle(br, min(3.0, br.width() / 2.5)))
                    else:
                        pts = [QPointF(inner.left() + k * inner.width() / (len(vals) - 1),
                                       inner.bottom() - (v - lo) / span * inner.height()) for k, v in enumerate(vals)]
                        p.setPen(QPen(QColor(theme.ACCENT), 2.2, cap=Qt.PenCapStyle.RoundCap))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawPath(monotone_path(pts))
                else:
                    title = (c.get("title") or "·").strip()
                    p.setFont(emoji_font(22) if not title[:1].isalnum() else ui_font(22, QFont.Weight.Bold))
                    p.setPen(QColor(theme.ACCENT))
                    p.drawText(r, Qt.AlignmentFlag.AlignCenter, title[:1] if not title[:1].isalnum() else title[:1].upper())
            if i == self._hover:
                p.setPen(QPen(QColor(theme.ACCENT), 1.4)); p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(theme.squircle(r.adjusted(-1, -1, 1, 1), 15))
            p.setOpacity(1.0)
            f = ui_font(10)
            p.setFont(f); p.setPen(QColor(200, 225, 255, 160))
            import re
            label = QFontMetricsF(f).elidedText(re.sub(r"^[^\w“\"(]+", "", c.get("title") or ""),
                                                 Qt.TextElideMode.ElideRight, w)
            p.drawText(QRectF(2, y + self.TH + 2, w, self.LABEL - 2), Qt.AlignmentFlag.AlignCenter, label)
            self._hits.append((i, QRectF(2, y, w, self.TH + self.LABEL)))
            y += self.TH + self.LABEL + self.GAP
        p.end()

    def _at(self, pos) -> int:
        return next((i for i, r in self._hits if r.contains(pos)), -1)

    def mouseMoveEvent(self, e):
        i = self._at(e.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)
        if i != self._hover:
            self._hover = i; self.update()

    def leaveEvent(self, e):
        self._hover = -1; self.update()

    def mousePressEvent(self, e):
        i = self._at(e.position())
        if i >= 0:
            self.picked.emit(i)


class Board(QFrame):
    """O quadro: um palco com o cartão atual em destaque (imagem, gráfico animado, conta,
    texto, clima, notícias) e, ao lado, miniaturas dos anteriores para voltar com um clique."""
    closed = pyqtSignal()
    RAIL_MIN_W = 460   # abaixo disso a coluna de miniaturas some (setas continuam)

    def __init__(self, parent=None):
        super().__init__(parent)
        from PyQt6.QtWidgets import QPushButton
        self.cards: list[dict] = []
        self.index = -1
        lay = QVBoxLayout(self); lay.setContentsMargins(16, 12, 12, 14); lay.setSpacing(8)
        head = QHBoxLayout(); head.setSpacing(4)
        self.title = QLabel("QUADRO"); self.title.setObjectName("section")
        self.counter = QLabel(); self.counter.setObjectName("sub")
        self.counter.setStyleSheet(f"font-family: {theme.MONO}; font-size: 10px;")
        self.prev = IconButton("left", 24, "Anterior"); self.prev.flat = True
        self.next = IconButton("right", 24, "Próximo"); self.next.flat = True
        self.open_btn = IconButton("open", 24, "Abrir imagem"); self.open_btn.flat = True
        self.close_btn = IconButton("close", 24, "Fechar quadro"); self.close_btn.flat = True
        head.addWidget(self.title, 1); head.addWidget(self.counter)
        for b in (self.prev, self.next, self.open_btn, self.close_btn):
            head.addWidget(b)
        lay.addLayout(head)
        self.area = QScrollArea(); self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget(); il = QVBoxLayout(inner); il.setContentsMargins(0, 0, 6, 0); il.setSpacing(10)
        self.image = QLabel(); self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setCursor(Qt.CursorShape.PointingHandCursor)
        self.image.mousePressEvent = lambda e: self.open_current()
        self.text = QLabel(); self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.MarkdownText)
        self.text.setOpenExternalLinks(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.text.setStyleSheet("font-size: 13px;")
        self.empty = QLabel("Imagens, arquivos e informações que o Jarvis mostrar aparecem aqui.")
        self.empty.setObjectName("sub"); self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        from .cards import NewsView, WeatherView
        from .plot import PlotView
        self.weather = WeatherView(); self.news = NewsView(); self.plot = PlotView()
        self.weather.hide(); self.news.hide(); self.plot.hide()
        self.news.skip.connect(lambda: self.go(self.index - 1))
        il.addWidget(self.empty); il.addWidget(self.weather); il.addWidget(self.news); il.addWidget(self.plot)
        il.addWidget(self.image); il.addWidget(self.text); il.addStretch(1)
        self.area.setWidget(inner)
        body = QHBoxLayout(); body.setSpacing(12)
        self.rail = BoardRail(); self.rail.picked.connect(self.go)
        body.addWidget(self.area, 1); body.addWidget(self.rail)
        lay.addLayout(body, 1)
        self.prev.clicked.connect(lambda: self.go(self.index - 1))
        self.next.clicked.connect(lambda: self.go(self.index + 1))
        self.open_btn.clicked.connect(self.open_current)
        self.close_btn.clicked.connect(self.closed.emit)
        self._render()

    def add(self, card: dict) -> None:
        self.cards.append(card)
        del self.cards[:-40]
        self.go(len(self.cards) - 1)

    def go(self, i: int) -> None:
        if self.cards:
            self.index = max(0, min(len(self.cards) - 1, i))
        self._render()

    def open_current(self) -> None:
        if 0 <= self.index < len(self.cards) and self.cards[self.index].get("image"):
            from PyQt6.QtCore import QUrl
            from PyQt6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.cards[self.index]["image"]))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.rail.setVisible(len(self.cards) > 1 and self.width() >= self.RAIL_MIN_W)
        self._fit_plot()
        self._render_image()

    def _fit_plot(self) -> None:
        """O gráfico ocupa quase todo o palco (menos o texto, quando houver)."""
        vh = self.area.viewport().height()
        extra = self.text.sizeHint().height() + 10 if self.text.isVisible() else 0
        if not (self.plot.d.get("series")):   # conta sem gráfico: só número + passos
            self.plot.setMinimumHeight(84 + 20 * len((self.plot.d.get("steps") or [])[:6]))
            return
        self.plot.setMinimumHeight(max(280, vh - extra - 4))

    def _render(self) -> None:
        has = 0 <= self.index < len(self.cards)
        self.empty.setVisible(not has)
        self.prev.setVisible(len(self.cards) > 1); self.next.setVisible(len(self.cards) > 1)
        self.counter.setText(f"{self.index + 1}/{len(self.cards)}" if len(self.cards) > 1 else "")
        self.rail.set_cards(self.cards, self.index)
        self.rail.setVisible(len(self.cards) > 1 and self.width() >= self.RAIL_MIN_W)
        self.weather.hide(); self.news.hide(); self.plot.hide()
        if not has:
            self.title.setText("QUADRO"); self.image.hide(); self.text.hide(); self.open_btn.hide()
            return
        c = self.cards[self.index]
        self.title.setText((c.get("title") or "QUADRO").upper())
        data = c.get("data") or {}
        if data.get("plot"):   # gráfico nativo / conta: desenhado e animado na hora
            self.plot.set_data(data["plot"]); self.plot.show()
            self.image.hide(); self.open_btn.setVisible(bool(c.get("image")))
            note = data.get("caption") or ""
            self.text.setText(note); self.text.setVisible(bool(note))
            self._fit_plot()
            return
        view = {"weather": self.weather, "news": self.news}.get(c.get("kind")) if data else None
        if view is not None:   # cartão rico: clima / notícias
            view.set_data(data); view.show()
            self.image.hide(); self.text.hide(); self.open_btn.hide()
            return
        self.text.setText(c.get("text") or ""); self.text.setVisible(bool(c.get("text")))
        self.open_btn.setVisible(bool(c.get("image")))
        self._render_image()

    def _render_image(self) -> None:
        from PyQt6.QtGui import QPixmap
        if not (0 <= self.index < len(self.cards)) or not self.cards[self.index].get("image"):
            self.image.hide(); return
        c = self.cards[self.index]
        if c.get("data") and (c.get("kind") in ("weather", "news") or c["data"].get("plot")):
            return
        pm = QPixmap(self.cards[self.index]["image"])
        if pm.isNull():
            self.image.hide(); return
        maxw = max(120, self.area.viewport().width() - 8)
        maxh = max(120, int(self.height() * (0.72 if c.get("kind") == "image" else 0.62)))
        dpr = self.devicePixelRatioF() or 1
        pm = pm.scaled(int(maxw * dpr), int(maxh * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
        out = QPixmap(pm.size()); out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setClipPath(theme.squircle(QRectF(out.rect()), 22 * dpr)); p.drawPixmap(0, 0, pm); p.end()
        out.setDevicePixelRatio(dpr)
        self.image.setPixmap(out); self.image.show()

    def paintEvent(self, _e):
        p = QPainter(self)
        theme.paint_glass(p, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 26,
                          tint=QColor(*theme.GLASS, 14), strength=1.0)
        p.end()


def make_controls(engine, size: int = 24, flat: bool = False) -> list:
    """Mutar · parar de falar · gestos: os mesmos botões no avatar flutuante e na ilha,
    sempre em sincronia com a janela principal (mudo pelo F4, gestos pelos ajustes...)."""
    from .. import gestures
    from ..bus import bus
    mute = IconButton("mic", size, "Mutar o microfone", checkable=True)
    stop = IconButton("stop", size, "Parar de falar")
    gest = IconButton("hand", size, "Gestos pela webcam", checkable=True)
    for b in (mute, stop, gest):
        b.flat = flat
    mute.setChecked(bool(getattr(engine, "muted", False)))
    gest.setChecked(not gestures.enabled())

    def _gest_tip():
        gest.setToolTip("Gestos desligados: clique para ligar" if gest.isChecked()
                        else "Gestos ligados: clique para desligar a webcam")
    _gest_tip()

    def _quiet(btn, on):
        btn.blockSignals(True); btn.setChecked(on); btn.blockSignals(False); btn.update()

    if engine is not None:
        mute.toggled.connect(engine.set_muted)
        stop.clicked.connect(engine.stop_speaking)
    gest.toggled.connect(lambda off: (gestures.set_enabled(not off), _gest_tip()))
    bus.muted_changed.connect(lambda m: _quiet(mute, m))
    bus.gestures_changed.connect(lambda on: (_quiet(gest, not on), _gest_tip()))
    return [mute, stop, gest]
