"""Ilha: o mini Igris em forma de painelzinho no topo da tela (estilo Dynamic Island).

- Recolhida: cápsula de vidro escuro com o anel do Igris na cor do estado
  (ouvindo, falando, mudo...). Passe o mouse: ela alarga e mostra mutar,
  parar de falar e gestos.
- Expandida: uma versão pequena do QUADRO. Tudo que chega por board.show()
  aparece aqui também, com histórico (‹ ›). Clima e notícias ganham cartões
  ricos (igris/ui/cards.py).
- Arraste para a esquerda ou para a direita: ela gruda no lado mais perto
  (esquerda · centro · direita) e o quadro abre para o lado livre.
- "Fixar" trava a posição. Nos ajustes (ou no botão direito) dá para voltar ao avatar.
- Pet do Claude Code: vigia as sessões do Claude Code (igris/claude_watch.py). A cápsula mostra
  ao vivo o que ele faz ("my-app · Edita LoginForm.tsx"); ao terminar chega um cartão com brilho
  verde, e quando uma ferramenta fica parada (pedindo permissão?) o brilho fica laranja.
- Ao abrir o Igris a ilha dá as boas-vindas ("bem-vindo ao Igris") e depois encolhe.
Clique abre/fecha · duplo clique abre a janela principal · botão direito = menu.
"""
from __future__ import annotations

import math
import time

from PyQt6.QtCore import QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QLinearGradient, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import (QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
                             QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from .. import settings
from ..bus import bus
from . import theme
from .cards import ChartView, NewsView, WeatherView, mono_font, rounded_pixmap
from .widgets import IconButton, make_controls

PILL_W, PILL_H = 230, 36
PILL_HOVER_W = 360     # com o mouse em cima: espaço para os botões
TYPE_W, TYPE_H = 460, 46   # modo escrever: campo de texto na cápsula
BIG_W = 560
BIG_H = {"weather": 238, "news": 268, "chart": 0, "claude": 156}   # altura por tipo de cartão (chart: pela imagem)
CHART_W = 660          # gráficos ganham uma ilha mais larga
CHART_MAX_H = 560
BIG_H_DEFAULT = 214
MARGIN = 8             # distância da barra de menus e das bordas da tela
IMG = 148              # lado da imagem nos cartões comuns
AUTO_CLOSE_MS = 14000  # recolhe sozinha depois disso sem mouse em cima
LADOS = ("esquerda", "centro", "direita")
LIVE_W = 380           # cápsula com o status ao vivo do Claude Code
INTRO_W, INTRO_H = 330, 74   # boas-vindas
TONES = {"done": QColor(70, 220, 130), "wait": QColor(255, 160, 60), "work": QColor(175, 130, 255)}


def _btn(text: str, kind: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    bg, fg = {"main": ("rgba(255,255,255,225)", "rgb(20,14,30)"),
              "no": ("rgba(255,80,90,40)", "rgb(255,140,150)")}.get(kind, ("rgba(255,255,255,26)", "rgb(235,235,245)"))
    b.setStyleSheet(f"QPushButton {{ background: {bg}; color: {fg}; border: none; border-radius: 11px;"
                    " padding: 4px 14px; font-size: 12px; font-weight: 600; }"
                    " QPushButton:hover { background: rgba(255,255,255,60); color: white; }")
    return b


class ClaudeView(QWidget):
    """Cartão do pet: sessão do Claude Code concluída ou esperando você."""

    def __init__(self, ilha):
        super().__init__()
        self.ilha = ilha
        self.cwd = ""
        lay = QVBoxLayout(self); lay.setContentsMargins(64, 0, 4, 0); lay.setSpacing(5)
        self.head = QLabel(); self.head.setTextFormat(Qt.TextFormat.RichText)
        self.body = QLabel(); self.body.setWordWrap(True)
        self.body.setStyleSheet("color: rgb(240,242,248); font-size: 13px; font-weight: 600;")
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        row = QHBoxLayout(); row.setSpacing(8)
        self.open_b = _btn("Abrir pasta", "main"); self.open_b.clicked.connect(self._open)
        self.ok_b = _btn("OK"); self.ok_b.clicked.connect(ilha.collapse)
        row.addWidget(self.open_b); row.addWidget(self.ok_b); row.addStretch(1)
        lay.addWidget(self.head); lay.addWidget(self.body, 1); lay.addLayout(row)

    def set_data(self, d: dict) -> None:
        self.cwd = d.get("cwd") or ""
        c = TONES.get(d.get("tone"), TONES["work"])
        what = {"done": "concluído", "wait": "esperando você"}.get(d.get("tone"), "trabalhando")
        self.head.setText(f"<span style='color: rgb({c.red()},{c.green()},{c.blue()});'>●</span> "
                          f"<b style='color: white;'>{d.get('project', 'claude')}</b> "
                          f"<span style='color: rgba(255,255,255,140);'>{what}</span>")
        self.body.setText(d.get("detail") or "")
        self.open_b.setVisible(bool(self.cwd))

    def _open(self) -> None:
        import subprocess
        if not self.cwd:
            return
        try:   # VS Code se tiver; senão o Finder
            if subprocess.run(["open", "-a", "Visual Studio Code", self.cwd]).returncode != 0:
                subprocess.run(["open", self.cwd])
        except Exception:
            pass
        self.ilha.collapse()


class Ilha(QWidget):
    def __init__(self, engine, main):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.engine, self.main = engine, main
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setMouseTracking(True)
        self.state = "conectando"
        self.cards: list[dict] = []
        self.index = -1
        self.big = False
        self._pinned = False
        self._hover = False
        self._wide = False          # cápsula alargada (mouse em cima)
        self._press: QPoint | None = None
        self._press_x = 0
        self._dragging = False
        self._flash = 0.0           # brilho rápido quando chega cartão novo
        self._typing = False        # modo escrever (campo de texto em vez de voz)
        self._smoke: list[list[float]] = []   # fumaça dentro do vidro: [x, y, vx, vy, vida, tamanho]
        self._lvl = 0.0             # intensidade (voz) para olhos e fumaça
        self._eye = 1.0             # abertura dos olhos (fecham ao dormir)
        self._next_blink = time.time() + 3
        self._blink_until = 0.0
        self._live: list[dict] = []   # sessões ativas do Claude Code
        self._intro = 0.0             # hora em que a boas-vindas começou (0 = sem intro)
        self.lado = settings.get("ilha_lado") or "centro"
        if self.lado not in LADOS:
            self.lado = "centro"
        self.fixa = bool(settings.get("ilha_fixa"))

        # ── botões da cápsula (aparecem com o mouse em cima)
        self.pill_ctl = QWidget(self)
        pl = QHBoxLayout(self.pill_ctl); pl.setContentsMargins(0, 0, 0, 0); pl.setSpacing(4)
        kb = IconButton("keyboard", 26, "Escrever para o Igris"); kb.flat = True
        kb.clicked.connect(self.start_typing)
        pl.addWidget(kb)
        for b in make_controls(engine, 26, flat=True):
            pl.addWidget(b)
        self.pill_ctl.adjustSize()
        self.pill_ctl.hide()

        # ── modo escrever: campo de texto dentro da cápsula
        self.type_bar = QWidget(self)
        tl = QHBoxLayout(self.type_bar); tl.setContentsMargins(36, 6, 8, 6); tl.setSpacing(6)
        self.type_input = QLineEdit()
        self.type_input.setPlaceholderText("Escreva para o Igris…  (Enter envia · Esc fecha)")
        self.type_input.setStyleSheet("QLineEdit { background: rgba(255,255,255,18); border: 1px solid rgba(255,255,255,40);"
                                      " border-radius: 14px; padding: 0 12px; color: rgb(240,244,250); font-size: 13px; }")
        self.type_input.setMinimumHeight(30)
        self.type_input.returnPressed.connect(self.send_typed)
        self.type_input.keyPressEvent = self._type_key
        send = IconButton("send", 30, "Enviar  [Enter]"); send.accent = True
        send.clicked.connect(self.send_typed)
        cancel = IconButton("close", 26, "Fechar  [Esc]"); cancel.flat = True
        cancel.clicked.connect(self.stop_typing)
        self.type_input.focusOutEvent = self._type_focus_out
        tl.addWidget(self.type_input, 1); tl.addWidget(send); tl.addWidget(cancel)
        self.type_bar.hide()

        # ── conteúdo do cartão (só aparece expandida)
        self.content = QWidget(self)
        lay = QVBoxLayout(self.content); lay.setContentsMargins(18, 10, 12, 14); lay.setSpacing(8)
        head = QHBoxLayout(); head.setSpacing(3)
        self.title = QLabel("QUADRO")
        self.counter = QLabel()
        self.counter.setStyleSheet(f"color: rgba(255,255,255,120); font-family: {theme.MONO}; font-size: 10px;")
        self.prev = IconButton("left", 24, "Anterior"); self.prev.flat = True
        self.next = IconButton("right", 24, "Próximo"); self.next.flat = True
        self.open_btn = IconButton("open", 24, "Abrir imagem"); self.open_btn.flat = True
        self.close_btn = IconButton("close", 24, "Recolher"); self.close_btn.flat = True
        head.addSpacing(22)  # espaço do anel, desenhado no paintEvent
        head.addWidget(self.title, 1); head.addWidget(self.counter)
        for b in (self.prev, self.next):
            head.addWidget(b)
        sep = QWidget(); sep.setFixedSize(1, 16); sep.setStyleSheet("background: rgba(255,255,255,40);")
        head.addSpacing(4); head.addWidget(sep); head.addSpacing(4)
        kb2 = IconButton("keyboard", 24, "Escrever para o Igris"); kb2.flat = True
        kb2.clicked.connect(self.start_typing)
        head.addWidget(kb2)
        for b in make_controls(engine, 24, flat=True):
            head.addWidget(b)
        head.addWidget(self.open_btn); head.addWidget(self.close_btn)
        lay.addLayout(head)

        self.stack = QStackedWidget()
        generic = QWidget(); body = QHBoxLayout(generic); body.setContentsMargins(0, 0, 0, 0); body.setSpacing(14)
        self.image = QLabel(); self.image.setFixedSize(IMG, IMG)
        self.image.setCursor(Qt.CursorShape.PointingHandCursor)
        self.image.mousePressEvent = lambda e: self.open_current()
        self.text = QLabel(); self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.MarkdownText)
        self.text.setOpenExternalLinks(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.text.setStyleSheet("color: rgb(232,238,245); font-size: 13px;")
        self.area = QScrollArea(); self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setWidget(self.text)
        body.addWidget(self.image, 0, Qt.AlignmentFlag.AlignTop); body.addWidget(self.area, 1)
        self.weather = WeatherView()
        self.news = NewsView()
        self.news.skip.connect(self._skip_news)
        self.chart = ChartView()
        self.claude = ClaudeView(self)
        for w in (generic, self.weather, self.news, self.chart, self.claude):
            self.stack.addWidget(w)
        lay.addWidget(self.stack, 1)
        self.fade = QGraphicsOpacityEffect(self.content); self.fade.setOpacity(0)
        self.content.setGraphicsEffect(self.fade)
        self.content.hide()

        self.prev.clicked.connect(lambda: self.go(self.index - 1))
        self.next.clicked.connect(lambda: self.go(self.index + 1))
        self.open_btn.clicked.connect(self.open_current)
        self.close_btn.clicked.connect(self.collapse)
        bus.board.connect(self.add)

        self.anim = QPropertyAnimation(self, b"geometry", self)
        self.anim.setDuration(380)
        self.anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self.fade_anim = QPropertyAnimation(self.fade, b"opacity", self)
        self.fade_anim.setDuration(240)
        self.fade_anim.finished.connect(self._fade_done)
        self._close_timer = QTimer(self, singleShot=True, interval=AUTO_CLOSE_MS, timeout=self._auto_close)
        self._unhover_timer = QTimer(self, singleShot=True, interval=350, timeout=self._unhover)
        self._intro_timer = QTimer(self, singleShot=True, interval=2700, timeout=self._end_intro)
        self._repaint = QTimer(self, timeout=self.update, interval=33)
        self._repaint.start()
        self._style_title()
        self.setGeometry(self._target())
        self._render()

        from .. import claude_watch
        w = claude_watch.get()
        w.live.connect(self._on_live)
        w.done.connect(lambda st: self._claude_card(st, "done"))
        w.waiting.connect(lambda st: self._claude_card(st, "wait"))
        w.start()

    # ── pet do Claude Code
    def _on_live(self, sessions: list) -> None:
        was = bool(self._live)
        self._live = sessions
        if was != bool(sessions) and not self.big and not self._typing:
            self._animate()

    def _claude_card(self, st: dict, tone: str) -> None:
        detail = st["detail"] if tone == "done" else f"Parado em: {st['detail']}  (pedindo permissão?)"
        self.add({"kind": "claude", "title": "CLAUDE CODE",
                  "data": dict(st, tone=tone, detail=detail)})

    def intro(self) -> None:
        """Boas-vindas: a cápsula cresce, mostra o nome e volta."""
        if self.big or self._typing:
            return
        self._intro = time.time()
        self._animate()
        self._intro_timer.start()

    def _end_intro(self) -> None:
        self._intro = 0.0
        self._animate()

    def _tone(self) -> QColor | None:
        if self.big and self._kind() == "claude":
            return TONES.get(self.cards[self.index]["data"].get("tone"))
        return None

    # ── API para o resto do Igris
    def set_state(self, s: str) -> None:
        self.state = s

    def add(self, card: dict) -> None:
        self.cards.append(card)
        del self.cards[:-40]
        self._flash = time.time()
        self.go(len(self.cards) - 1, fade=self.big)
        if self.isVisible():
            self.expand()

    def go(self, i: int, fade: bool = True) -> None:
        if self.cards:
            self.index = max(0, min(len(self.cards) - 1, i))
        if fade and self.big:          # troca suave de cartão
            self.fade.setOpacity(0.15)
            self._fade_to(1.0)
        self._render()
        if self.big:
            self._animate()            # a altura muda conforme o tipo de cartão
        self._close_timer.start()

    # ── modo escrever
    def start_typing(self) -> None:
        if self._typing:
            self.type_input.setFocus(); return
        self._typing = True
        if self.big:
            self.big = False; self._close_timer.stop(); self._fade_to(0.0)
        self._wide = False; self.pill_ctl.hide()
        self._animate()
        QTimer.singleShot(160, self._show_type_bar)

    def _show_type_bar(self) -> None:
        if not self._typing:
            return
        self.type_bar.show(); self.type_bar.raise_()
        self._focus_me()
        self.type_input.setFocus()

    def _focus_me(self) -> None:
        """A ilha nasce sem roubar o foco; para digitar ela precisa receber o teclado."""
        try:
            if QGuiApplication.platformName() == "cocoa":
                from AppKit import NSApp
                NSApp.activateIgnoringOtherApps_(True)
        except Exception:
            pass
        self.raise_(); self.activateWindow()

    def stop_typing(self) -> None:
        if not self._typing:
            return
        self._typing = False
        self.type_bar.hide(); self.type_input.clear()
        self._animate()

    def send_typed(self) -> None:
        text = self.type_input.text().strip()
        if not text:
            return
        self.type_input.clear()
        # mesmo caminho da janela principal: aparece no registro e vai para o cérebro
        self.main.input.setText(text)
        self.main.send_typed()
        self.stop_typing()

    def _type_focus_out(self, e) -> None:
        """Clicou fora (outra janela) com o campo vazio: fecha sozinho."""
        QLineEdit.focusOutEvent(self.type_input, e)
        QTimer.singleShot(250, lambda: self._typing and not self.type_input.hasFocus()
                          and not self.type_input.text().strip() and self.stop_typing())

    def _type_key(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.stop_typing(); return
        QLineEdit.keyPressEvent(self.type_input, e)

    def expand(self) -> None:
        self._intro = 0.0
        if self._typing:
            self.stop_typing()
        if not self.big:
            self.big = True
            self._wide = False; self.pill_ctl.hide()
            self.content.show(); self.content.raise_()
            self._animate()
            self._fade_to(1.0)
        self._close_timer.start()

    def collapse(self) -> None:
        if self.big:
            self.big = False
            self._close_timer.stop()
            self._fade_to(0.0)
            self._animate()

    def toggle(self) -> None:
        self.collapse() if self.big else self.expand()

    def set_lado(self, lado: str) -> None:
        if lado in LADOS:
            self.lado = lado
            settings.update(ilha_lado=lado)
            self._animate()

    def set_fixa(self, on: bool) -> None:
        self.fixa = on
        settings.update(ilha_fixa=on)
        self.unsetCursor()

    def reload_settings(self) -> None:
        self.fixa = bool(settings.get("ilha_fixa"))
        lado = settings.get("ilha_lado") or "centro"
        self.lado = lado if lado in LADOS else "centro"
        self._style_title()
        self._animate()

    # ── posição e tamanho
    def _screen(self):
        return QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()

    def _kind(self) -> str:
        if 0 <= self.index < len(self.cards):
            c = self.cards[self.index]
            if c.get("data") and c.get("kind") in BIG_H:
                return c["kind"]
        return ""

    def _size(self) -> tuple[int, int]:
        if self.big:
            kind = self._kind()
            if kind == "chart":   # altura pela proporção da imagem (cabeçalho + margens = 66 px)
                aspect = float(self.cards[self.index]["data"].get("aspect") or 0.56)
                return CHART_W, int(min(CHART_MAX_H, 66 + (CHART_W - 30) * aspect))
            return BIG_W, BIG_H.get(kind, BIG_H_DEFAULT)
        if self._typing:
            return TYPE_W, TYPE_H
        if self._intro:
            return INTRO_W, INTRO_H
        if self._wide:
            return PILL_HOVER_W, PILL_H
        return (LIVE_W if self._live else PILL_W), PILL_H

    def _target(self) -> QRect:
        g = self._screen().availableGeometry()   # sem a barra de menus
        w, h = self._size()
        if self._dragging:
            x = self.x()
        elif self.lado == "esquerda":
            x = g.left() + MARGIN
        elif self.lado == "direita":
            x = g.right() - MARGIN - w
        else:
            x = g.center().x() - w // 2
        return QRect(x, g.top() + MARGIN, w, h)

    def _animate(self) -> None:
        self.anim.stop()
        self.anim.setStartValue(self.geometry())
        self.anim.setEndValue(self._target())
        self.anim.start()

    def _fade_to(self, v: float) -> None:
        self.fade_anim.stop()
        self.fade_anim.setStartValue(self.fade.opacity())
        self.fade_anim.setEndValue(v)
        self.fade_anim.start()

    def _fade_done(self) -> None:
        if not self.big and self.fade.opacity() <= 0.01:
            self.content.hide()

    def _lado_de(self, center_x: int) -> str:
        g = self._screen().availableGeometry()
        rel = (center_x - g.left()) / max(1, g.width())
        return "esquerda" if rel < 1 / 3 else "direita" if rel > 2 / 3 else "centro"

    def _auto_close(self) -> None:
        if self._hover:
            self._close_timer.start()
        else:
            self.collapse()

    def _skip_news(self) -> None:
        """"Pular notícias": volta para o cartão anterior que não seja notícia, ou recolhe."""
        for i in range(self.index - 1, -1, -1):
            if self.cards[i].get("kind") != "news":
                self.go(i)
                return
        self.collapse()

    # ── cartão
    def _style_title(self) -> None:
        a = theme.ACCENT
        self.title.setStyleSheet(f"color: rgb({a.red()},{a.green()},{a.blue()}); font-family: {theme.MONO};"
                                 " font-size: 11px; letter-spacing: 3px;")

    def open_current(self) -> None:
        if 0 <= self.index < len(self.cards) and self.cards[self.index].get("image"):
            from PyQt6.QtCore import QUrl
            from PyQt6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.cards[self.index]["image"]))

    def _render(self) -> None:
        many = len(self.cards) > 1
        self.prev.setVisible(many); self.next.setVisible(many)
        self.counter.setText(f"{self.index + 1}/{len(self.cards)}" if many else "")
        if not (0 <= self.index < len(self.cards)):
            self.title.setText("QUADRO")
            self.text.setText("Imagens, arquivos e informações que o Igris mostrar aparecem aqui.\n\n"
                              "Pergunte *“como está o clima?”* ou *“quais são as notícias de hoje?”*.")
            self.image.hide(); self.open_btn.hide(); self.stack.setCurrentIndex(0)
            return
        c = self.cards[self.index]
        self.title.setText((c.get("title") or "QUADRO").upper())
        kind = self._kind()
        if kind == "weather":
            self.weather.set_data(c["data"]); self.stack.setCurrentWidget(self.weather)
            self.open_btn.hide()
            return
        if kind == "news":
            self.news.set_data(c["data"]); self.stack.setCurrentWidget(self.news)
            self.open_btn.hide()
            return
        if kind == "claude":
            self.claude.set_data(c["data"]); self.stack.setCurrentWidget(self.claude)
            self.open_btn.hide()
            return
        if kind == "chart":
            self.chart.set_data(c["data"]); self.stack.setCurrentWidget(self.chart)
            self.open_btn.show()
            return
        self.stack.setCurrentIndex(0)
        self.text.setText(c.get("text") or "")
        pm = rounded_pixmap(c.get("image"), IMG, IMG, 12)
        if pm is None:
            self.image.hide(); self.open_btn.hide()
        else:
            self.image.setPixmap(pm); self.image.show(); self.open_btn.show()

    # ── macOS: visível em todas as mesas e por cima de tela cheia (igual ao mini avatar)
    def showEvent(self, e):
        super().showEvent(e)
        self.setGeometry(self._target())
        if not self._pinned:
            self._pinned = True
            QTimer.singleShot(0, self._pin_everywhere)
            QTimer.singleShot(400, self.intro)

    def _pin_everywhere(self) -> None:
        try:
            if QGuiApplication.platformName() != "cocoa":
                return
            import objc
            win = objc.objc_object(c_void_p=int(self.winId())).window()
            win.setHidesOnDeactivate_(False)
            win.setCollectionBehavior_(1 | 16 | 64 | 256)
            win.setLevel_(25)
            win.setOpaque_(False)
            win.setHasShadow_(False)
        except Exception as e:
            print(f"[igris] não consegui fixar a ilha: {e}")

    def resizeEvent(self, e):
        self.content.setGeometry(self.rect())
        self.type_bar.setGeometry(self.rect())
        self.pill_ctl.move(self.width() - self.pill_ctl.width() - 10, (PILL_H - self.pill_ctl.height()) // 2)

    # ── desenho
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = min(r.height() / 2, 26)
        path = theme.rounded(r, radius)
        body = QLinearGradient(r.topLeft(), r.bottomLeft())
        body.setColorAt(0, QColor(38, 20, 74, 245)); body.setColorAt(1, QColor(8, 3, 20, 250))
        p.fillPath(path, body)
        # brilho suave do destaque no topo do vidro
        p.save(); p.setClipPath(path)
        g = QRadialGradient(QPointF(r.center().x(), r.top() - r.height() * 0.2), max(r.width(), r.height()) * 0.7)
        a = QColor(theme.ACCENT); a.setAlpha(34 if r.height() > PILL_H + 30 else 22)
        g.setColorAt(0, a); g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(r, g); p.restore()
        theme.paint_glass(p, r, radius, tint=QColor(0, 0, 0, 0), strength=0.8)
        flash = max(0.0, 1.0 - (time.time() - self._flash) / 1.2) if self._flash else 0.0
        tone = self._tone()
        if tone is not None:   # brilho do cartão do Claude: verde (pronto) ou laranja (esperando)
            p.save(); p.setClipPath(path)
            pulse = 0.75 + 0.25 * math.sin(time.time() * 3)
            g2 = QRadialGradient(QPointF(r.center().x(), r.bottom() + r.height() * 0.15), r.width() * 0.62)
            c0 = QColor(tone); c0.setAlpha(int(95 * pulse)); g2.setColorAt(0, c0); g2.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(r, g2); p.restore()
        edge = QColor(tone if tone is not None else theme.ACCENT)
        edge.setAlpha(int(min(255, (150 if self._hover or self._dragging else 105) + 100 * flash)))
        p.setPen(QPen(edge, 1 + flash)); p.setBrush(Qt.BrushStyle.NoBrush); p.drawPath(path)

        t = time.time()
        self._tick(t)
        collapsed = r.height() < PILL_H + 30
        p.save(); p.setClipPath(path)
        self._paint_smoke(p, r, collapsed)
        p.restore()
        if self.state == "processando":     # pensando: luz correndo pela borda
            run = QColor(180, 120, 255, 170)
            pen = QPen(run, 1.6); pen.setDashPattern([18, 120]); pen.setDashOffset(-t * 60)
            p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush); p.drawPath(path)

        if self._intro:                     # boas-vindas estilo abertura de jogo
            el = t - self._intro
            out = max(0.0, min(1.0, 1 - (el - 2.0) / 0.5))          # some no fim
            sub = "bem-vindo ao"                                    # digitando
            n = min(len(sub), int(el / 0.045))
            f = QFont("Snell Roundhand"); f.setPointSize(19); f.setItalic(True); p.setFont(f)
            p.setPen(QColor(255, 255, 255, int(210 * out)))
            p.drawText(QRectF(r.left(), r.top() + 6, r.width(), 30), Qt.AlignmentFlag.AlignCenter, sub[:n])
            f = QFont(); f.setPointSize(17); f.setBold(True); p.setFont(f)
            fm = p.fontMetrics(); word = "IGRIS"; gap = 5
            total = sum(fm.horizontalAdvance(ch) for ch in word) + gap * (len(word) - 1)
            x = r.center().x() - total / 2; base = r.top() + 58
            for i, ch in enumerate(word):                           # cada letra cai com brilho
                k = max(0.0, min(1.0, (el - 0.55 - i * 0.12) / 0.28))
                e = 1 - (1 - k) ** 3
                w = fm.horizontalAdvance(ch)
                if k > 0:
                    p.save(); p.translate(x + w / 2, base - 6); sc = 2.4 - 1.4 * e; p.scale(sc, sc)
                    glow = QColor(theme.ACCENT); glow.setAlpha(int(120 * (1 - e) * out + 40 * out))
                    p.setPen(glow)
                    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        p.drawText(QPointF(-w / 2 + dx, 6 + dy), ch)
                    c = QColor(255, 255, 255).toRgb() if k < 1 else QColor(theme.ACCENT)
                    c.setAlpha(int(255 * e * out)); p.setPen(c)
                    p.drawText(QPointF(-w / 2, 6), ch); p.restore()
                x += w + gap
            if 1.3 < el < 1.9:                                      # brilho passando
                sx = r.left() + (el - 1.3) / 0.6 * r.width()
                sh = QLinearGradient(sx - 40, 0, sx + 40, 0)
                sh.setColorAt(0, QColor(255, 255, 255, 0)); sh.setColorAt(0.5, QColor(255, 255, 255, 60))
                sh.setColorAt(1, QColor(255, 255, 255, 0))
                p.save(); p.setClipPath(path); p.fillRect(r, sh); p.restore()
        elif self._typing:                  # escrevendo: olhos pequenos à esquerda
            self._eyes(p, QPointF(r.left() + 20, r.center().y()), 5, 9)
        elif collapsed and self._live and not self.pill_ctl.isVisible():   # status ao vivo do Claude Code
            s = self._live[0]
            self._eyes(p, QPointF(r.left() + 30, r.center().y()), 5, 9)
            dot = TONES["wait"] if s["status"] == "wait" else TONES["done"]
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(dot)
            p.drawEllipse(QPointF(r.left() + 54, r.center().y()), 3, 3)
            f = QFont(); f.setPointSize(11); f.setBold(True); p.setFont(f)
            p.setPen(QColor(255, 255, 255, 230))
            name = s["project"] + (f" +{len(self._live) - 1}" if len(self._live) > 1 else "")
            fm = p.fontMetrics(); nw = fm.horizontalAdvance(name)
            p.drawText(QPointF(r.left() + 63, r.center().y() + 4), name)
            f.setBold(False); p.setFont(f); p.setPen(QColor(255, 255, 255, 150))
            room = int(r.width() - 63 - nw - 14 - 40)
            p.drawText(QPointF(r.left() + 63 + nw + 8, r.center().y() + 4),
                       p.fontMetrics().elidedText(s["detail"], Qt.TextElideMode.ElideRight, room))
            self._wave(p, r.right() - 34, r.center().y(), 22, 14)
        elif collapsed:                     # recolhida: só os olhos no meio
            right = self.pill_ctl.width() + 16 if self.pill_ctl.isVisible() else 0
            cx = r.left() + (r.width() - right) / 2
            self._eyes(p, QPointF(cx, r.center().y()), 8, 17)
            if not self.pill_ctl.isVisible():
                self._wave(p, r.right() - 62, r.center().y(), 46, 16)
                x = r.left() + 30
                if self.fixa:                   # alfinete
                    p.setPen(QPen(QColor(255, 255, 255, 120), 1.5)); p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawEllipse(QPointF(x - 4, r.center().y() - 3), 3, 3)
                    p.drawLine(QPointF(x - 4, r.center().y()), QPointF(x - 4, r.center().y() + 6))
                elif self.cards:                # ponto: tem cartão no quadro
                    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(theme.ACCENT))
                    p.drawEllipse(QPointF(x - 4, r.center().y()), 3, 3)
        elif tone is not None:              # cartão do Claude: pet grande à esquerda
            self._eyes(p, QPointF(r.left() + 46, r.top() + 90), 7, 13)
        else:                               # expandida: olhos pequenos no cabeçalho
            self._eyes(p, QPointF(r.left() + 24, r.top() + 22), 5, 9)
        p.end()

    # ── sombra: olhos e fumaça
    def _tick(self, t: float) -> None:
        out = self.engine.out_level if self.engine else 0.0
        inp = self.engine.in_level if self.engine else 0.0
        base = {"dormindo": 0.03, "processando": 0.35}.get(self.state, 0.2)
        target = max(base, min(1.0, out * 7.5), min(1.0, inp * 9) * 0.6)
        self._lvl += (target - self._lvl) * 0.2
        asleep = self.state == "dormindo"
        self._eye += ((0.08 if asleep else 1.0) - self._eye) * 0.12
        if t > self._next_blink and not asleep:
            self._blink_until = t + 0.14
            self._next_blink = t + 2.5 + 3.5 * ((t * 7.3) % 1)

    def _paint_smoke(self, p: QPainter, r: QRectF, collapsed: bool) -> None:
        import random
        muted = self.state in ("mudo", "offline")
        n = (1 if random.random() < 0.3 else 0) if self.state == "dormindo" else 1 + round(self._lvl * 2)
        for _ in range(n):
            y = r.bottom() - random.uniform(0, 8) if collapsed else r.bottom() - random.uniform(0, r.height() * 0.3)
            self._smoke.append([r.left() + random.uniform(0.05, 0.95) * r.width(), y,
                                random.uniform(-0.2, 0.2), -random.uniform(0.25, 0.75), 1.0,
                                random.uniform(4, 9) if collapsed else random.uniform(8, 18)])
        alive = []
        p.setPen(Qt.PenStyle.NoPen)
        for sm in self._smoke:
            sm[0] += sm[2] + math.sin(time.time() * 2 + sm[1] * 0.05) * 0.3
            sm[1] += sm[3] * (1 + self._lvl)
            sm[4] -= 0.02 if collapsed else 0.012
            sm[5] *= 1.015
            if sm[4] <= 0 or sm[1] < r.top() - sm[5]:
                continue
            alive.append(sm)
            g = QRadialGradient(QPointF(sm[0], sm[1]), sm[5])
            g.setColorAt(0, QColor.fromHslF(0.76, 0.15 if muted else 0.7, 0.34, sm[4] * (0.32 if collapsed else 0.18)))
            g.setColorAt(1, QColor(0, 0, 0, 0))
            p.setBrush(g); p.drawEllipse(QPointF(sm[0], sm[1]), sm[5], sm[5])
        self._smoke = alive[-200:]

    def _wave(self, p: QPainter, x0: float, cy: float, w: float, h: float) -> None:
        """Barrinhas de áudio: dançam quando ele fala, respiram quando ouve."""
        t = time.time()
        muted = self.state in ("mudo", "offline")
        c = QColor(150, 140, 175) if muted else QColor(200, 150, 255)
        c.setAlphaF(min(1.0, 0.5 + self._lvl * 0.4))
        pen = QPen(c, 2.0); pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        n = 12
        for i in range(n):
            if self.state == "falando":
                a = 0.25 + 0.75 * abs(math.sin(t * 9 + i * 1.3) * math.sin(t * 3.1 + i))
            elif self.state == "dormindo" or muted:
                a = 0.08
            else:
                a = 0.15 + 0.1 * math.sin(t * 3 + i * 0.6)
            px = x0 + i * w / (n - 1)
            p.drawLine(QPointF(px, cy - a * h / 2), QPointF(px, cy + a * h / 2))

    def _eyes(self, p: QPainter, c: QPointF, size: float, gap: float) -> None:
        muted = self.state in ("mudo", "offline")
        blink = 0.0 if time.time() < self._blink_until else 1.0
        eh = max(1.2, size * 0.62 * self._eye * blink)
        br = 0.55 + self._lvl * 0.45

        def col(rgb, a):
            q = QColor(*((150, 140, 175) if muted else rgb)); q.setAlphaF(max(0.0, min(1.0, a)))
            return q
        p.setPen(Qt.PenStyle.NoPen)
        for d, sgn in ((-1, 1), (1, -1)):
            p.save()
            p.translate(c.x() + d * gap, c.y()); p.rotate(math.degrees(-sgn * 0.22))
            g = QRadialGradient(QPointF(0, 0), size * 2.4)
            g.setColorAt(0, col((200, 140, 255), 0.5 * br * self._eye)); g.setColorAt(1, QColor(0, 0, 0, 0))
            p.setBrush(g); p.drawEllipse(QPointF(0, 0), size * 2.4, size * 2.4)
            p.setBrush(col((170, 90, 255), br))
            p.drawEllipse(QPointF(0, 0), size, eh / 2 + size * 0.12)
            p.setBrush(col((235, 215, 255), br * max(self._eye, 0.3)))
            p.drawEllipse(QPointF(0, 0), size, eh / 2)
            p.restore()

    def _ring(self, p: QPainter, c: QPointF, rad: float, col: QColor, t: float) -> None:
        if self.state == "online":         # ouvindo: pulsa
            rad *= 1 + 0.12 * (0.5 + 0.5 * math.sin(t * 6))
        glow = QColor(col); glow.setAlpha(60)
        p.setPen(QPen(glow, 5)); p.setBrush(Qt.BrushStyle.NoBrush); p.drawEllipse(c, rad, rad)
        p.setPen(QPen(col, 2)); p.drawEllipse(c, rad, rad)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(col); p.drawEllipse(c, rad * 0.42, rad * 0.42)

    # ── mouse
    def enterEvent(self, e):
        self._hover = True
        self._unhover_timer.stop()
        if not self.fixa:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        if not self.big and not self._dragging and not self._wide and not self._typing:
            self._wide = True
            self._animate()
            QTimer.singleShot(200, lambda: (self._wide and not self.big) and (self.pill_ctl.show(), self.pill_ctl.raise_()))

    def leaveEvent(self, e):
        self._unhover_timer.start()

    def _unhover(self) -> None:
        if self.underMouse() or self.pill_ctl.underMouse():
            return
        self._hover = False
        if self._typing:
            return
        if self.big:
            self._close_timer.start()
        if self._wide:
            self._wide = False
            self.pill_ctl.hide()
            if not self.big:
                self._animate()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.globalPosition().toPoint()
            self._press_x = self.x()
            self._dragging = False

    def mouseMoveEvent(self, e):
        if self._press is None or self.fixa:
            return
        dx = e.globalPosition().toPoint().x() - self._press.x()
        if not self._dragging and abs(dx) > 6:
            self._dragging = True
            self.anim.stop()
            if self.big:              # recolhe para arrastar a cápsula
                self.big = False; self._fade_to(0.0)
            self._wide = False; self.pill_ctl.hide()
            w, h = self._size()
            self.setGeometry(e.globalPosition().toPoint().x() - w // 2, self.y(), w, h)
            self._press_x = self.x(); self._press = e.globalPosition().toPoint(); dx = 0
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self._dragging:
            g = self._screen().availableGeometry()
            x = max(g.left() + MARGIN, min(g.right() - MARGIN - self.width(), self._press_x + dx))
            self.move(x, self.y())

    def mouseReleaseEvent(self, e):
        if self._press is None:
            return
        self._press = None
        if self._dragging:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.set_lado(self._lado_de(self.geometry().center().x()))
        elif e.button() == Qt.MouseButton.LeftButton:
            self.stop_typing() if self._typing else self.toggle()   # clicar na cápsula sai do modo escrever

    def mouseDoubleClickEvent(self, e):
        self.main.show_main()

    def contextMenuEvent(self, e):
        m = QMenu(self)
        m.addAction("Abrir janela principal", self.main.show_main)
        m.addAction("Escrever para o Igris", self.start_typing)
        m.addAction("Soltar ilha" if self.fixa else "Fixar ilha no lugar", lambda: self.set_fixa(not self.fixa))
        pos = m.addMenu("Posição")
        for lado in LADOS:
            a = pos.addAction(lado.capitalize(), lambda l=lado: self.set_lado(l))
            a.setCheckable(True); a.setChecked(lado == self.lado)
        m.addAction("Trocar para o avatar flutuante", lambda: self.main.set_mini_mode("avatar"))
        if self.cards:
            m.addAction("Limpar quadro da ilha", self._clear)
        m.addSeparator()
        m.addAction("Encerrar", bus.quit_requested.emit)
        m.exec(e.globalPos())

    def _clear(self) -> None:
        self.cards.clear(); self.index = -1
        self._render(); self.collapse()
