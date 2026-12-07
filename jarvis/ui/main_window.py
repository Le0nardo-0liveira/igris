"""Janela principal — layout de HUD em 3 colunas (inspirado no Jarvis antigo), em liquid glass.

┌──────────────────────── cabeçalho: nome · relógio ───────────────────────┐
│ SISTEMA        │        HOLOGRAMA + status + onda        │ REGISTRO       │
│ barras         │                                          │ ARQUIVOS       │
│ chips          │        QUADRO (aparece quando há algo)   │ COMANDO/botões │
└──────────────────────────── rodapé: atalhos ─────────────────────────────┘
"""
from __future__ import annotations

import platform
import threading
import time
from datetime import datetime
from pathlib import Path

import psutil
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QKeySequence, QPainter, QPen, QRadialGradient, QShortcut
from PyQt6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QLabel,
                             QLineEdit, QPushButton, QSizeGrip, QSplitter,
                             QVBoxLayout, QWidget)

from .. import files, gestures, memory, settings
from ..bus import bus
from ..tools import TOOLS
from . import glass, theme
from .head import HeadWidget
from .hud import DropZone, GlassPanel, MetricBar, StatusChip, Waveform, section
from .pages import ConfirmSheet, DiagPage, DropOverlay, MemoryPage, OverlaySheet, SettingsPage
from .widgets import AttachChip, Board, ChatView, IconButton, TrafficLight

RADIUS = 26
WEEKDAYS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def _mono(size: int, bold: bool = False, spacing: float = 0) -> QFont:
    f = QFont(theme.MONO, size)
    if bold:
        f.setWeight(QFont.Weight.Bold)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f


# ─────────────────────────────────────────────────────────────── cabeçalho
class Header(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setFixedHeight(74)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 6, 20, 4)
        lay.setSpacing(8)
        self.lights = [TrafficLight(k) for k in ("close", "min", "zoom")]
        for b in self.lights:
            lay.addWidget(b)
        self.lights[0].clicked.connect(win.hide_to_mini)
        self.lights[1].clicked.connect(win.minimize_to_mini)
        self.lights[2].clicked.connect(lambda: win.showNormal() if win.isMaximized() else win.showMaximized())
        lay.addSpacing(12)
        badge = QLabel("MARK II"); badge.setFont(_mono(9, spacing=2)); badge.setObjectName("sub")
        lay.addWidget(badge)
        lay.addSpacing(6)
        self.gear = IconButton("gear", 30, "Ajustes  [⌘,]"); self.gear.flat = True
        self.brain = IconButton("spark", 30, "Memória"); self.brain.flat = True
        lay.addWidget(self.gear); lay.addWidget(self.brain)
        lay.addStretch(1)

        mid = QVBoxLayout(); mid.setSpacing(2)
        self.title = QLabel(); self.title.setFont(_mono(19, True, 6))
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub = QLabel("ASSISTENTE PESSOAL"); self.sub.setFont(_mono(8, spacing=3))
        self.sub.setAlignment(Qt.AlignmentFlag.AlignCenter); self.sub.setObjectName("sub")
        mid.addWidget(self.title); mid.addWidget(self.sub)
        lay.addLayout(mid)
        lay.addStretch(1)

        right = QVBoxLayout(); right.setSpacing(2)
        self.clock = QLabel("00:00:00"); self.clock.setFont(_mono(17, True, 1))
        self.clock.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.date = QLabel(); self.date.setFont(_mono(8, spacing=1.5)); self.date.setObjectName("sub")
        self.date.setAlignment(Qt.AlignmentFlag.AlignRight)
        right.addWidget(self.clock); right.addWidget(self.date)
        lay.addLayout(right)
        self.set_name(settings.get("assistant_name"))
        self.recolor()

    def recolor(self) -> None:
        a = theme.ACCENT
        col = f"color: rgb({a.red()},{a.green()},{a.blue()}); font-family: {theme.MONO}; font-weight: 700;"
        self.title.setStyleSheet(col + " font-size: 24px; letter-spacing: 7px;")
        self.clock.setStyleSheet(col + " font-size: 20px; letter-spacing: 1px;")
        self.date.setStyleSheet(f"color: rgba(255,255,255,130); font-family: {theme.MONO}; font-size: 10px; letter-spacing: 2px;")
        self.sub.setStyleSheet(f"color: rgba(255,255,255,120); font-family: {theme.MONO}; font-size: 10px; letter-spacing: 4px;")

    def set_name(self, name: str) -> None:
        self.title.setText(name.upper())

    def tick(self) -> None:
        now = datetime.now()
        self.clock.setText(now.strftime("%H:%M:%S"))
        self.date.setText(f"{WEEKDAYS[now.weekday()]} {now.day:02d} {MONTHS[now.month - 1]} {now.year}".upper())

    def enterEvent(self, e):
        for b in self.lights:
            b.hovering = True; b.update()

    def leaveEvent(self, e):
        for b in self.lights:
            b.hovering = False; b.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.win.windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, e):
        self.win.showNormal() if self.win.isMaximized() else self.win.showMaximized()

    def paintEvent(self, _e):
        p = QPainter(self)
        c = QColor(theme.ACCENT); c.setAlpha(45)
        p.setPen(QPen(c, 1))
        p.drawLine(QPointF(18, self.height() - 1), QPointF(self.width() - 18, self.height() - 1))
        p.end()


class HudButton(QPushButton):
    """Botão grande de HUD (interromper, microfone…)."""

    def __init__(self, text: str, color: QColor, parent=None):
        super().__init__(text, parent)
        self.color = QColor(color)
        self.setFixedHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(_mono(10, True, 1.5))
        self._hover = False
        self.setStyleSheet("background: transparent; border: none;")

    def set_color(self, c: QColor) -> None:
        self.color = QColor(c); self.update()

    def enterEvent(self, e):
        self._hover = True; self.update()

    def leaveEvent(self, e):
        self._hover = False; self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        tint = QColor(self.color); tint.setAlpha(60 if self._hover or self.isDown() else 30)
        theme.paint_glass(p, r, 12, tint=tint, strength=0.8)
        border = QColor(self.color); border.setAlpha(200 if self._hover else 140)
        p.setPen(QPen(border, 1.1)); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 11, 11)
        p.setPen(self.color); p.setFont(self.font())
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()


# ─────────────────────────────────────────────────────────────── janela
class MainWindow(QWidget):
    def __init__(self, engine):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.engine = engine
        self.mini = None   # avatar flutuante
        self.ilha = None   # ilha no topo da tela
        self._glass = False
        self._net = "conectando"
        self._t0 = time.time()
        self._net_last = psutil.net_io_counters()
        self._net_t = time.time()
        self.glass_opacity = int(settings.get("glass_opacity") or 170)
        self.pending: list[str] = []
        self._thinking_since = 0.0   # >0: pedido enviado, esperando a resposta começar
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAcceptDrops(True)
        self.setWindowTitle(settings.get("assistant_name"))
        self.resize(1380, 820)
        self.setMinimumSize(1080, 660)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        self.header = Header(self)
        root.addWidget(self.header)
        # Layout "rosto em destaque": painéis flutuam nas laterais, rosto grande no meio,
        # barra de comando (dock) embaixo.
        body = QHBoxLayout(); body.setContentsMargins(16, 10, 16, 6); body.setSpacing(14)
        root.addLayout(body, 1)

        # ── esquerda: sistema (painel compacto no topo)
        left_col = QVBoxLayout(); left_col.setSpacing(10)
        left = GlassPanel()
        left.setFixedWidth(230)
        left.lay.addWidget(section("◈ SISTEMA"))
        self.bars = {
            "CPU": MetricBar("CPU"),
            "MEM": MetricBar("MEMÓRIA", QColor(255, 196, 70)),
            "DSK": MetricBar("DISCO", QColor(175, 130, 255)),
            "BAT": MetricBar("BATERIA", QColor(80, 230, 150)),
            "NET": MetricBar("REDE", QColor(255, 120, 190)),
        }
        for b in self.bars.values():
            left.lay.addWidget(b)
        left.lay.addSpacing(4)
        self.info = QLabel(); self.info.setFont(_mono(9)); self.info.setObjectName("sub")
        self.info.setStyleSheet("line-height: 150%;")
        left.lay.addWidget(self.info)
        self.chip_ai = StatusChip("NÚCLEO IA")
        self.chip_mem = StatusChip("MEMÓRIA")
        self.chip_tools = StatusChip("FERRAMENTAS")
        for c in (self.chip_ai, self.chip_mem, self.chip_tools):
            left.lay.addWidget(c)
        left_col.addWidget(left)
        left_col.addStretch(1)
        body.addLayout(left_col)

        # ── centro: rosto grande sem moldura + quadro
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.setHandleWidth(12)
        self.split.setChildrenCollapsible(False)
        stage = QWidget()
        st_lay = QVBoxLayout(stage); st_lay.setContentsMargins(0, 0, 0, 0); st_lay.setSpacing(4)
        self.head = HeadWidget(engine, hud=True, style=settings.get("avatar_style"))
        self.head.setMinimumHeight(260)
        st_lay.addWidget(self.head, 1)
        self.status = QLabel(); self.status.setFont(_mono(13, True, 4))
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        st_lay.addWidget(self.status)
        self.wave = Waveform(engine)
        st_lay.addWidget(self.wave)
        self.board = Board()
        self.board.hide()
        self.split.addWidget(stage); self.split.addWidget(self.board)
        self.split.setStretchFactor(0, 3); self.split.setStretchFactor(1, 2)
        body.addWidget(self.split, 1)

        # ── direita: registro + anexos pendentes
        right_col = QVBoxLayout(); right_col.setSpacing(10)
        right = GlassPanel()
        right.setFixedWidth(340)
        right.lay.addWidget(section("▸ REGISTRO"))
        self.chat = ChatView(max_bubble=290)
        right.lay.addWidget(self.chat, 1)
        self.chips_box = QWidget()
        self.chips = QVBoxLayout(self.chips_box); self.chips.setContentsMargins(0, 0, 0, 0); self.chips.setSpacing(4)
        self.chips_box.hide()
        right.lay.addWidget(self.chips_box)
        right_col.addWidget(right, 1)
        body.addLayout(right_col)

        # ── dock: comando + botões
        dock_row = QHBoxLayout(); dock_row.setContentsMargins(16, 4, 16, 6)
        dock = GlassPanel(radius=30)
        dock.setFixedHeight(64)
        dock.setMaximumWidth(1100)
        dock.lay.setContentsMargins(14, 0, 14, 0)
        bar = QHBoxLayout(); bar.setSpacing(8)
        self.input = QLineEdit(); self.input.setPlaceholderText("Digite um comando ou pergunta…  (ou arraste arquivos)")
        self.input.setAcceptDrops(False); self.input.setMinimumHeight(40); self.input.setMinimumWidth(320)
        self.input.setStyleSheet("border-radius: 20px; padding: 0 16px;")
        self.send = IconButton("send", 40, "Enviar  [Enter]"); self.send.accent = True
        self.dropzone = IconButton("attach", 40, "Anexar arquivos (ou arraste na janela)")
        self.btn_stop = HudButton("✋  PARAR  [ESC]", theme.DANGER)
        self.btn_mic = HudButton("", QColor(80, 230, 150))
        self.btn_mini = HudButton("◱  MINI", theme.ACCENT)
        self.btn_board = HudButton("▣  QUADRO", theme.ACCENT)
        self.btn_gest = HudButton("", theme.ACCENT)
        self.btn_mini.hide()   # o mini continua no ⌘M e no botão amarelo
        bar.addWidget(self.input, 1); bar.addWidget(self.send); bar.addWidget(self.dropzone)
        for b in (self.btn_mic, self.btn_stop, self.btn_gest, self.btn_board, self.btn_mini):
            b.setMinimumWidth(110)
            bar.addWidget(b)
        dock.lay.addStretch(1); dock.lay.addLayout(bar); dock.lay.addStretch(1)
        dock_row.addStretch(1); dock_row.addWidget(dock, 8); dock_row.addStretch(1)
        root.addLayout(dock_row)

        # ── rodapé
        foot = QHBoxLayout(); foot.setContentsMargins(24, 0, 28, 10)
        hint = QLabel("[ESC] interromper  ·  [F4] mudo  ·  [⌘,] ajustes  ·  [⌘M] mini avatar  ·  [⌘B] quadro  ·  [⌘D] diagnóstico")
        hint.setFont(_mono(8, spacing=1)); hint.setObjectName("sub")
        sig = QLabel("JARVIS 2 · GEMINI LIVE"); sig.setFont(_mono(8, spacing=2)); sig.setObjectName("sub")
        foot.addWidget(hint); foot.addStretch(1); foot.addWidget(sig)
        root.addLayout(foot)

        # ── sobreposições
        self.settings_page = SettingsPage(self)
        self.memory_page = MemoryPage()
        self.settings_sheet = OverlaySheet(self, "Ajustes", self.settings_page)
        self.memory_sheet = OverlaySheet(self, "Memória", self.memory_page, size=(680, 560))
        self.diag_page = DiagPage()
        self.diag_sheet = OverlaySheet(self, "Diagnóstico", self.diag_page, size=(820, 640))
        self.drop = DropOverlay(self)
        self.sheet = ConfirmSheet(self)
        self.grip = QSizeGrip(self); self.grip.setFixedSize(18, 18)
        self.grip.setStyleSheet("background: transparent;")

        # ── ligações
        self.header.gear.clicked.connect(self.settings_sheet.open)
        self.header.brain.clicked.connect(self.memory_sheet.open)
        self.input.returnPressed.connect(self.send_typed)
        self.send.clicked.connect(self.send_typed)
        self.dropzone.clicked.connect(self.pick_files)
        self.btn_stop.clicked.connect(lambda: (self._stop_thinking(), engine.stop_speaking()))
        self.btn_mic.clicked.connect(lambda: engine.set_muted(not engine.muted))
        self.btn_mini.clicked.connect(self.hide_to_mini)
        self.btn_board.clicked.connect(self.toggle_board)
        self.btn_gest.clicked.connect(lambda: gestures.set_enabled(not gestures.enabled()))
        bus.gestures_changed.connect(lambda _on: self._style_gest())
        self.board.closed.connect(self.toggle_board)
        bus.muted_changed.connect(lambda _m: self._style_mic())
        bus.state.connect(self._on_net)
        bus.user_partial.connect(lambda x: self.chat.partial("user", x))
        bus.user_text.connect(lambda x: (self.chat.final("user", x), self._start_thinking()))
        bus.assistant_partial.connect(lambda x: (self.chat.partial("assistant", x), self._stop_thinking()))
        bus.assistant_text.connect(lambda x: (self.chat.final("assistant", x), self._stop_thinking()))
        bus.tool_event.connect(lambda n, a: self.chat.add("system", f"⚙  {n}"))
        bus.log.connect(lambda x: self.chat.add("system", x))
        bus.confirm_request.connect(self._confirm)
        bus.board.connect(self.show_card)
        bus.memory_changed.connect(self._stats)

        for seq, fn in (("Esc", self._escape), ("F4", lambda: engine.set_muted(not engine.muted)),
                        ("Ctrl+,", self.settings_sheet.open), ("Ctrl+M", self.hide_to_mini),
                        ("Ctrl+B", self.toggle_board), ("Ctrl+D", self.diag_sheet.open)):
            QShortcut(QKeySequence(seq), self, activated=fn)

        self._style_mic()
        self._style_gest()
        self._ui_timer = QTimer(self, timeout=self._tick, interval=50); self._ui_timer.start()
        self._stats_timer = QTimer(self, timeout=self._stats, interval=1500); self._stats_timer.start()
        psutil.cpu_percent()
        self._stats()

    # ── estado
    def visual_state(self) -> str:
        if self._net != "online":
            return self._net
        if self.engine.muted:
            return "mudo"
        if self.engine.speaking:
            self._thinking_since = 0.0
            return "falando"
        if self._thinking_since:
            if time.time() - self._thinking_since < 30:   # trava de segurança se a resposta não vier
                return "processando"
            self._thinking_since = 0.0
        return "online"

    def _start_thinking(self) -> None:
        self._thinking_since = time.time()

    def _stop_thinking(self) -> None:
        self._thinking_since = 0.0

    def _on_net(self, s: str) -> None:
        self._net = s
        if s == "sem_chave":
            self.settings_sheet.open()

    def _style_mic(self) -> None:
        if self.engine.muted:
            self.btn_mic.setText("🔇  MUDO  [F4]"); self.btn_mic.set_color(theme.DANGER)
        else:
            self.btn_mic.setText("🎙  MIC  [F4]"); self.btn_mic.set_color(QColor(80, 230, 150))

    def _style_gest(self) -> None:
        on = gestures.enabled()
        self.btn_gest.setText("✋  GESTOS" if on else "✋  GESTOS OFF")
        self.btn_gest.set_color(theme.ACCENT if on else QColor(theme.MUTED))
        self.btn_gest.setToolTip("Gestos pela webcam: punho pausa, mão aberta volta, indicador + médio juntos passam a música.\n"
                                 "Clique para " + ("desligar e soltar a câmera." if on else "ligar."))

    def _tick(self) -> None:
        st = self.visual_state()
        self.head.set_state(st)
        self.wave.state = st
        self.wave.tick()
        for m in (self.mini, self.ilha):
            if m:
                m.set_state(st)
        col = theme.STATE_COLOR.get(st, theme.ACCENT)
        self.status.setText(f"◉  {theme.STATE_LABEL.get(st, st.upper())}")
        self.status.setStyleSheet(f"color: rgb({col.red()},{col.green()},{col.blue()}); font-family: {theme.MONO};"
                                  " font-size: 16px; font-weight: 700; letter-spacing: 5px;")
        self.header.tick()

    def _stats(self) -> None:
        cpu = psutil.cpu_percent()
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        bat = psutil.sensors_battery()
        now = time.time()
        io = psutil.net_io_counters()
        rate = ((io.bytes_recv - self._net_last.bytes_recv) + (io.bytes_sent - self._net_last.bytes_sent)) / max(0.1, now - self._net_t)
        self._net_last, self._net_t = io, now
        self.bars["CPU"].set_value(cpu, f"{cpu:.0f}%")
        self.bars["MEM"].set_value(vm.percent, f"{vm.used / 1e9:.1f} GB")
        self.bars["DSK"].set_value(disk.percent, f"{disk.free / 1e9:.0f} GB livres")
        if bat:
            self.bars["BAT"].set_value(bat.percent, f"{bat.percent:.0f}%{' ⚡' if bat.power_plugged else ''}")
        self.bars["NET"].set_value(min(100, rate / 2e6 * 100), f"{rate / 1e3:.0f} KB/s" if rate < 1e6 else f"{rate / 1e6:.1f} MB/s")
        up = int(now - self._t0)
        self.info.setText(f"ATIVO   {up // 3600:02d}:{up % 3600 // 60:02d}:{up % 60:02d}\n"
                          f"PROC    {len(psutil.pids())}\n"
                          f"SO      macOS {platform.mac_ver()[0]}\n"
                          f"VOZ     {settings.get('voice').upper()}")
        st = self.visual_state()
        self.chip_ai.set("ONLINE" if self._net == "online" else theme.STATE_LABEL.get(self._net, self._net.upper()),
                         theme.STATE_COLOR.get(st if self._net != "online" else "online"))
        self.chip_mem.set(f"{len(memory.all_facts())} FATOS", QColor(255, 196, 70))
        self.chip_tools.set(f"{len(TOOLS)} ATIVAS", QColor(175, 130, 255))

    def apply_appearance(self) -> None:
        theme.set_accent(settings.get("accent"))
        QApplication.instance().setStyleSheet(theme.build_qss())
        self.glass_opacity = int(settings.get("glass_opacity"))
        style = settings.get("avatar_style")
        self.head.set_style(style)
        if self.mini:
            pass  # o mini fica sempre com o rosto antigo
            self.mini.update()
        if self.ilha:
            self.ilha.reload_settings()
        self.header.set_name(settings.get("assistant_name"))
        self.header.recolor()
        for b in (self.btn_mini, self.btn_board):
            b.set_color(theme.ACCENT)
        self._style_gest()
        self.update_mini_visibility()
        self.update()

    # ── quadro
    def toggle_board(self) -> None:
        self.board.setVisible(not self.board.isVisible())

    def show_card(self, card: dict) -> None:
        self.board.add(card)
        if not self.board.isVisible():
            self.board.show()
            total = sum(self.split.sizes()) or self.split.height()
            self.split.setSizes([int(total * 0.56), int(total * 0.44)])

    # ── anexos
    def pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Anexar arquivos", str(Path.home()))
        for p in paths:
            self.add_attachment(p)

    def add_attachment(self, path: str) -> None:
        if path in self.pending:
            return
        self.pending.append(path)
        chip = AttachChip(path)
        chip.removed.connect(self.remove_attachment)
        self.chips.addWidget(chip)
        self.chips_box.show()
        self.input.setFocus()

    def remove_attachment(self, path: str) -> None:
        self.pending = [p for p in self.pending if p != path]
        for i in range(self.chips.count()):
            w = self.chips.itemAt(i).widget()
            if isinstance(w, AttachChip) and w.path == path:
                w.deleteLater()
        if not self.pending:
            self.chips_box.hide()

    def send_typed(self) -> None:
        text = self.input.text().strip()
        paths = list(self.pending)
        if not text and not paths:
            return
        self.input.clear()
        for p in paths:
            self.remove_attachment(p)
        if text:
            self.chat.add("user", text)
        self._start_thinking()
        if not paths:
            self.engine.send_text(text)
            return
        for p in paths:
            self.chat.add("system", f"📎  {Path(p).name} · lendo…")
            if Path(p).suffix.lower() in files.IMAGE_EXT:
                self.show_card({"title": Path(p).name, "text": "", "image": p})
        question = text or "Dê uma olhada no que eu anexei e me diga em poucas palavras do que se trata."
        threading.Thread(target=self._process_attachments, args=(paths, question), daemon=True).start()

    def _process_attachments(self, paths: list[str], question: str) -> None:
        from .. import board
        parts, images = [], []
        for p in paths:
            a = files.analyze(p)
            if a.image:
                images.append(a.image)
            else:
                board.show(a.name, f"**{a.kind}** · {a.size_h}\n\n```\n{(a.text or a.note)[:1500]}\n```", kind="file")
            if a.note:
                bus.log.emit(f"{a.name}: {a.note}")
            parts.append(a.prompt())
        self.engine.send_message("\n\n".join(parts + [f"Pedido do usuário: {question}"]), images)

    # ── ações
    def _escape(self) -> None:
        for s in (self.settings_sheet, self.memory_sheet):
            if s.isVisible():
                s.hide()
                return
        self._stop_thinking()
        self.engine.stop_speaking()

    def _confirm(self, req) -> None:
        if not self.isVisible() or self.isMinimized():
            self.show_main()
        self.sheet.push(req)

    def active_mini(self):
        """O mini em uso: a ilha no topo ou o avatar flutuante (ajuste "mini_mode")."""
        if settings.get("mini_mode") == "avatar" or not self.ilha:
            return self.mini
        return self.ilha

    def set_mini_mode(self, mode: str) -> None:
        settings.update(mini_mode=mode)
        self.update_mini_visibility()

    def hide_to_mini(self) -> None:
        self.hide()
        self.update_mini_visibility()

    def minimize_to_mini(self) -> None:
        self.showMinimized()
        self.update_mini_visibility()

    def show_main(self) -> None:
        self.showNormal(); self.raise_(); self.activateWindow()
        self.update_mini_visibility()

    def update_mini_visibility(self) -> None:
        active = self.active_mini()
        if not active:
            return
        hidden = not self.isVisible() or self.isMinimized()
        for m in (self.mini, self.ilha):
            if m and m is not active:
                m.hide()
        active.setVisible(hidden or bool(settings.get("mini_always")))

    # ── arrastar arquivos
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self.drop.setGeometry(self.rect()); self.drop.show(); self.drop.raise_()

    def dragLeaveEvent(self, e):
        self.drop.hide()

    def dropEvent(self, e):
        self.drop.hide()
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self.add_attachment(u.toLocalFile())
        e.acceptProposedAction()

    # ── Qt
    def showEvent(self, e):
        super().showEvent(e)
        if not self._glass:
            QTimer.singleShot(0, self._enable_glass)
        self.update_mini_visibility()

    def _enable_glass(self) -> None:
        self._glass = glass.apply_glass(self, RADIUS)
        self.update()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == e.Type.WindowStateChange:
            self.update_mini_visibility()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.grip.move(self.width() - 22, self.height() - 22)
        for s in (self.sheet, self.settings_sheet, self.memory_sheet):
            if s.isVisible():
                s.relayout()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = theme.rounded(r, RADIUS)
        p.fillPath(path, QColor(14, 8, 28, self.glass_opacity if self._glass else 245))
        p.save(); p.setClipPath(path)
        glow = QRadialGradient(QPointF(r.width() * 0.5, r.height() * 0.38), r.width() * 0.45)
        a = QColor(theme.ACCENT); a.setAlpha(46)
        glow.setColorAt(0, a); glow.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(r, glow)
        p.setPen(QPen(QColor(255, 255, 255, 6), 1))
        step = 26
        for x in range(0, int(r.width()), step):
            p.drawLine(QPointF(x, 0), QPointF(x, r.height()))
        for y in range(0, int(r.height()), step):
            p.drawLine(QPointF(0, y), QPointF(r.width(), y))
        p.restore()
        theme.paint_glass(p, r, RADIUS, tint=QColor(0, 0, 0, 0), strength=1.0)
        p.end()
