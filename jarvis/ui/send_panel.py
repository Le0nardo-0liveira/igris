"""Painel que aparece depois do recorte (⌘1): miniatura do que foi recortado, um campo opcional
para perguntar algo e os botões Cancelar / Enviar. Enter envia, Esc cancela."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from . import theme

THUMB_W, THUMB_H = 132, 84


def _thumb(path: str) -> QPixmap | None:
    pm = QPixmap(path)
    if pm.isNull():
        return None
    dpr = 2
    pm = pm.scaled(THUMB_W * dpr, THUMB_H * dpr, Qt.AspectRatioMode.KeepAspectRatio,
                   Qt.TransformationMode.SmoothTransformation)
    out = QPixmap(pm.size()); out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out); p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setClipPath(theme.squircle(QRectF(out.rect()), 12 * dpr)); p.drawPixmap(0, 0, pm); p.end()
    out.setDevicePixelRatio(dpr)
    return out


class SendPanel(QWidget):
    sent = pyqtSignal(str)       # pergunta (pode ser "")
    cancelled = pyqtSignal()

    def __init__(self, path: str):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._done = False
        lay = QHBoxLayout(self); lay.setContentsMargins(16, 16, 16, 16); lay.setSpacing(14)
        thumb = QLabel(); thumb.setFixedSize(THUMB_W, THUMB_H)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pm = _thumb(path)
        if pm:
            thumb.setPixmap(pm)
        lay.addWidget(thumb)
        right = QVBoxLayout(); right.setSpacing(10)
        title = QLabel("RECORTE PRONTO"); title.setObjectName("section")
        self.field = QLineEdit()
        self.field.setPlaceholderText("Pergunte algo (opcional) — ex.: explica o passo 2")
        self.field.returnPressed.connect(self._send)
        row = QHBoxLayout(); row.setSpacing(8); row.addStretch(1)
        cancel = QPushButton("Cancelar"); cancel.clicked.connect(self._cancel)
        send = QPushButton("Enviar"); send.setObjectName("primary"); send.setDefault(True)
        send.clicked.connect(self._send)
        for b in (cancel, send):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(b)
        right.addWidget(title); right.addWidget(self.field); right.addLayout(row)
        lay.addLayout(right, 1)
        self.setFixedWidth(560)
        self.adjustSize()

    def popup(self) -> None:
        """Mostra perto do mouse (onde o recorte terminou) e pega o teclado."""
        pos = QCursor.pos()
        scr = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        g = scr.availableGeometry()
        x = min(max(g.left() + 12, pos.x() - self.width() // 2), g.right() - self.width() - 12)
        y = pos.y() + 18
        if y + self.height() > g.bottom() - 12:
            y = pos.y() - self.height() - 18
        self.move(x, max(g.top() + 12, y))
        self.show(); self.raise_()
        try:   # traz o Jarvis para frente para o campo receber o teclado
            from AppKit import NSApplication
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        except Exception:
            pass
        self.activateWindow(); self.field.setFocus()

    def _send(self) -> None:
        if not self._done:
            self._done = True
            self.sent.emit(self.field.text().strip())
            self.close()

    def _cancel(self) -> None:
        if not self._done:
            self._done = True
            self.cancelled.emit()
            self.close()

    def closeEvent(self, e):
        if not self._done:   # fechou de outro jeito: conta como cancelar
            self._done = True
            self.cancelled.emit()
        super().closeEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._cancel()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.fillPath(theme.squircle(r, 22), QColor(22, 13, 40, 242))
        theme.paint_glass(p, r, 22, tint=QColor(*theme.GLASS, 10), strength=1.0)
        p.end()
