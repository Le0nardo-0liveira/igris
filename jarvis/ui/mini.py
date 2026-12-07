"""Mini avatar flutuante: só a cabeça do Jarvis, sem fundo, por cima das outras janelas.

Igual ao Jarvis antigo:
- a janela é justa em volta da cabeça e nada no fundo é pintado, então o clique
  fora da cabeça passa para o que estiver embaixo;
- passe o mouse: aparecem mutar, parar, cadeado e uma alça no canto de baixo;
- puxe a alça (para baixo/direita aumenta, para cima/esquerda diminui),
  ou use a roda do mouse / pinça do trackpad em cima da cabeça;
- o cadeado trava o tamanho.
Arraste a cabeça para mover · duplo clique abre a janela · botão direito = menu.
"""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QMenu, QWidget

from .. import settings
from ..bus import bus
from . import theme
from .head import HeadWidget
from .widgets import IconButton, make_controls

MIN_SIZE, MAX_SIZE = 90, 420   # altura da cabeça
WIDTH_RATIO = 0.80             # a cabeça é mais alta que larga: janela estreita
HANDLE_R = 11                  # raio da alça de redimensionar


class MiniAvatar(QWidget):
    def __init__(self, engine, main):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.engine, self.main = engine, main
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setMouseTracking(True)
        self.state = "conectando"
        self.locked = bool(settings.get("mini_locked"))
        self._pinned = False
        self._drag: QPoint | None = None
        self._resizing = False
        self._rs_start = QPointF()
        self._rs_size = 0
        self._hover = False

        self.head = HeadWidget(engine, hud=False, compact=True, parent=self,
                               style="antigo")  # mini: sempre o rosto do Jarvis antigo
        self.head.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self.bar = QWidget(self)
        lay = QHBoxLayout(self.bar); lay.setContentsMargins(5, 3, 5, 3); lay.setSpacing(4)
        self.mute, self.stop, self.gest = make_controls(engine, 26)
        self.lock = IconButton("lock", 26, "Travar tamanho", checkable=True)
        self.lock.setChecked(self.locked)
        self.to_ilha = IconButton("mini", 26, "Voltar para a ilha no topo")
        for b in (self.mute, self.stop, self.gest, self.lock, self.to_ilha):
            lay.addWidget(b)
        self.bar.paintEvent = self._paint_bar
        self.bar.hide()

        self.lock.toggled.connect(self._set_locked)
        self.to_ilha.clicked.connect(lambda: self.main.set_mini_mode("ilha"))

        self._leave_timer = QTimer(self, singleShot=True, interval=400, timeout=self._maybe_unhover)
        self._save_timer = QTimer(self, singleShot=True, interval=500, timeout=self._save)
        self._repaint = QTimer(self, timeout=self.update, interval=50)
        self._repaint.start()

        self._size = 0
        self._set_size(int(settings.get("mini_size") or 150))
        pos = settings.get("mini_pos")
        if pos:
            self.move(*pos)
            self._clamp_to_screen()  # nunca abrir fora da tela
        else:
            scr = QGuiApplication.primaryScreen().availableGeometry()
            self.move(scr.right() - self.width() - 20, scr.bottom() - self.height() - 20)

    def set_state(self, s: str) -> None:
        self.state = s
        self.head.set_state(s)

    def _set_locked(self, on: bool) -> None:
        self.locked = on
        settings.update(mini_locked=on)
        self.unsetCursor()
        self.update()

    # ── tamanho
    def _set_size(self, size: float, keep_center: bool = False) -> None:
        size = int(max(MIN_SIZE, min(MAX_SIZE, size)))
        if size == self._size:
            return
        old_c = self.geometry().center()
        self._size = size
        self.setFixedSize(int(size * WIDTH_RATIO), size)
        if keep_center:
            self.move(old_c.x() - self.width() // 2, old_c.y() - self.height() // 2)
        self._save_timer.start()

    def _save(self) -> None:
        settings.update(mini_size=self._size, mini_pos=[self.x(), self.y()])

    def _clamp_to_screen(self) -> None:
        """Deixa encostar a cabeça nas bordas: usa a tela inteira (inclusive atrás da
        barra de menus) e deixa sair a parte transparente da janela em volta da cabeça."""
        scr = QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()
        g = scr.geometry()
        sx, sy = int(self.width() * 0.20), int(self.height() * 0.13)  # folga transparente
        x = max(g.left() - sx, min(self.x(), g.right() - self.width() + sx))
        y = max(g.top() - sy, min(self.y(), g.bottom() - self.height() + sy))
        self.move(x, y)

    def _handle_center(self) -> QPointF:
        return QPointF(self.width() - HANDLE_R - 3, self.height() - HANDLE_R - 3)

    def _on_handle(self, pos: QPointF) -> bool:
        if self.locked or not self._hover:
            return False
        c = self._handle_center()
        return (pos.x() - c.x()) ** 2 + (pos.y() - c.y()) ** 2 <= (HANDLE_R + 3) ** 2

    # ── janela no macOS
    def showEvent(self, e):
        super().showEvent(e)
        if not self._pinned:
            self._pinned = True
            QTimer.singleShot(0, self._pin_everywhere)

    def _pin_everywhere(self) -> None:
        """Fica sempre visível: em outros apps, em todas as mesas (Spaces) e sobre tela cheia."""
        try:
            if QGuiApplication.platformName() != "cocoa":
                return
            import objc
            win = objc.objc_object(c_void_p=int(self.winId())).window()
            win.setHidesOnDeactivate_(False)
            # canJoinAllSpaces(1) | stationary(16) | ignoresCycle(64) | fullScreenAuxiliary(256)
            win.setCollectionBehavior_(1 | 16 | 64 | 256)
            win.setLevel_(25)  # acima das janelas normais (nível de status)
            win.setOpaque_(False)
            win.setHasShadow_(False)  # sem fundo: sem sombra em volta da cabeça
        except Exception as e:
            print(f"[jarvis] não consegui fixar o mini avatar: {e}")

    def resizeEvent(self, e):
        self.head.setGeometry(self.rect())
        self.bar.adjustSize()
        self.bar.move(int((self.width() - self.bar.width()) / 2),
                      int(self.height() - self.bar.height() - 4))

    # ── desenho: nada no fundo (pixel transparente deixa o clique passar)
    def paintEvent(self, _e):
        if not (self._hover and not self.locked):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._handle_center()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(30, 30, 34, 205))
        p.drawEllipse(c, HANDLE_R, HANDLE_R)
        p.setPen(QPen(QColor(255, 255, 255, 200), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for k in (3.0, 7.0):  # duas riscas diagonais (símbolo de "puxar")
            p.drawLine(QPointF(c.x() + 5.5, c.y() + 5.5 - k * 1.2),
                       QPointF(c.x() + 5.5 - k * 1.2, c.y() + 5.5))
        p.end()

    def _paint_bar(self, _e):
        p = QPainter(self.bar)
        r = QRectF(self.bar.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        theme.paint_glass(p, r, r.height() / 2, tint=QColor(18, 10, 32, 200), strength=1.0)
        p.end()

    # ── hover
    def enterEvent(self, e):
        self._hover = True
        self._leave_timer.stop()
        if self.width() >= 100:
            self.bar.show(); self.bar.raise_()
        self.update()

    def leaveEvent(self, e):
        self._leave_timer.start()

    def _maybe_unhover(self):
        if not self.underMouse() and not self._resizing:
            self._hover = False
            self.bar.hide()
            self.unsetCursor()
            self.update()

    # ── mover / redimensionar
    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._on_handle(e.position()):
            self._resizing = True
            self._rs_start = e.globalPosition()
            self._rs_size = self._size
        else:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._resizing:
            d = e.globalPosition() - self._rs_start
            # puxar para baixo/direita aumenta, para cima/esquerda diminui
            self._set_size(self._rs_size + (d.x() + d.y()) / 2)
        elif self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)
        elif self._on_handle(e.position()):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, e):
        if self._resizing or self._drag is not None:
            self._clamp_to_screen()
            self._save()
        self._resizing = False
        self._drag = None
        if not self.underMouse():
            self._leave_timer.start()

    # roda do mouse e pinça do trackpad
    def wheelEvent(self, e):
        if self.locked:
            e.ignore()
            return
        dy = e.angleDelta().y() or e.pixelDelta().y()
        if dy:
            self._set_size(self._size * (1.0 + dy / 1200.0), keep_center=True)
            self._clamp_to_screen()
        e.accept()

    def event(self, e):
        if e.type() == QEvent.Type.NativeGesture:
            try:
                if e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                    if not self.locked:
                        self._set_size(self._size * (1.0 + e.value()), keep_center=True)
                        self._clamp_to_screen()
                    return True
            except Exception:
                pass
        return super().event(e)

    def mouseDoubleClickEvent(self, e):
        self.main.show_main()

    def contextMenuEvent(self, e):
        m = QMenu(self)
        m.addAction("Abrir janela principal", self.main.show_main)
        m.addAction("Destravar tamanho" if self.locked else "Travar tamanho",
                    lambda: self.lock.setChecked(not self.locked))
        m.addAction("Trocar para a ilha no topo", lambda: self.main.set_mini_mode("ilha"))
        m.addAction("Ligar gestos" if self.gest.isChecked() else "Desligar gestos", self.gest.toggle)
        m.addSeparator()
        m.addAction("Encerrar", bus.quit_requested.emit)
        m.exec(e.globalPos())
