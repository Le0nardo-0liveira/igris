"""Painéis da janela: ajustes, memória, confirmação e sobreposições."""
from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import QRectF, Qt, QTimer, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QPainter, QPen
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout,
                             QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTextBrowser,
                             QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget)

from .. import autostart, memory, settings
from ..bus import bus
from ..paths import DATA
from . import theme


def _mac_voices() -> list[str]:
    """Vozes do Mac em português do Brasil (para o modo Claude)."""
    import subprocess
    try:
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return ["Luciana"]
    import re
    names = [m.group(1) for line in out.splitlines() if (m := re.match(r"^(.*?)\s+pt_BR\s", line))]
    return sorted(names, key=lambda n: (not n.startswith("Reed"), n)) or ["Luciana"]
from .widgets import IconButton

RADIUS = 26


# ─────────────────────────────────────────────────────────────── overlays
class DropOverlay(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(14, 14, -14, -14)
        p.fillPath(theme.rounded(r, RADIUS - 8), QColor(18, 10, 34, 190))
        p.setPen(QPen(theme.ACCENT, 2, Qt.PenStyle.DashLine))
        p.drawRoundedRect(r, RADIUS - 8, RADIUS - 8)
        f = QFont(theme.MONO, 14); f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        p.setFont(f); p.setPen(theme.TEXT)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter,
                   "SOLTE PARA ANEXAR\n\nqualquer arquivo · imagens · pdf · word · planilhas · áudio · vídeo · código")
        p.end()


class ConfirmSheet(QWidget):
    """Folha de confirmação: o Jarvis espera VOCÊ decidir."""

    def __init__(self, parent):
        super().__init__(parent)
        self.queue = []
        self.current = None
        self.hide()
        self.card = QWidget(self)
        self.card.setFixedSize(440, 210)
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(26, 22, 26, 20)
        head = QLabel("CONFIRMAR AÇÃO"); head.setObjectName("section")
        self.text = QLabel(); self.text.setWordWrap(True)
        self.text.setStyleSheet("font-size: 16px;")
        row = QHBoxLayout()
        self.no = QPushButton("Cancelar")
        self.yes = QPushButton("Confirmar"); self.yes.setObjectName("primary")
        row.addStretch(1); row.addWidget(self.no); row.addWidget(self.yes)
        lay.addWidget(head); lay.addSpacing(6); lay.addWidget(self.text, 1); lay.addLayout(row)
        self.no.clicked.connect(lambda: self._answer(False))
        self.yes.clicked.connect(lambda: self._answer(True))
        self.card.paintEvent = self._paint_card
        self._watch = QTimer(self, timeout=self._expire, interval=500)

    def _paint_card(self, _e):
        p = QPainter(self.card)
        theme.paint_glass(p, QRectF(self.card.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 22,
                          tint=QColor(40, 28, 64, 240), strength=1.2)
        p.end()

    def push(self, req) -> None:
        self.queue.append(req)
        if self.current is None:
            self._next()

    def _next(self) -> None:
        if not self.queue:
            self.current = None
            self.hide(); self._watch.stop()
            return
        self.current = self.queue.pop(0)
        self.text.setText(self.current.text)
        self.relayout()
        self.show(); self.raise_(); self._watch.start()
        self.yes.setFocus()

    def relayout(self) -> None:
        self.setGeometry(self.parent().rect())
        self.card.move((self.width() - self.card.width()) // 2, (self.height() - self.card.height()) // 2)

    def _answer(self, ok: bool) -> None:
        if self.current:
            self.current.answer(ok)
        self._next()

    def _expire(self) -> None:
        if self.current and self.current.event.is_set():
            self._next()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillPath(theme.rounded(QRectF(self.rect()), RADIUS), QColor(0, 0, 0, 120))
        p.end()


# ─────────────────────────────────────────────────────────────── páginas
class GlassCard(QFrame):
    def __init__(self, title: str):
        super().__init__()
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(18, 14, 18, 16)
        self.lay.setSpacing(10)
        t = QLabel(title.upper()); t.setObjectName("section")
        self.lay.addWidget(t)
        self.form = QFormLayout()
        self.form.setSpacing(10)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lay.addLayout(self.form)

    def paintEvent(self, _e):
        p = QPainter(self)
        theme.paint_glass(p, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 18,
                          tint=QColor(*theme.GLASS, 12), strength=0.8)
        p.end()


class Swatches(QWidget):
    def __init__(self, current: str):
        super().__init__()
        self.value = current.upper()
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(8)
        self.buttons = []
        for name, hexc in settings.ACCENTS.items():
            b = QPushButton(); b.setFixedSize(26, 26); b.setToolTip(name)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, h=hexc: self.pick(h))
            b.hexc = hexc
            self.buttons.append(b); lay.addWidget(b)
        lay.addStretch(1)
        self.pick(self.value)

    def pick(self, hexc: str) -> None:
        self.value = hexc.upper()
        for b in self.buttons:
            sel = b.hexc.upper() == self.value
            b.setStyleSheet(f"background: {b.hexc}; border-radius: 13px; padding: 0;"
                            f"border: {'3px solid white' if sel else '1px solid rgba(255,255,255,0.3)'};")


class SettingsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(10)
        area = QScrollArea(); area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box = QWidget(); area.setWidget(box)
        lay = QVBoxLayout(box); lay.setContentsMargins(2, 2, 12, 2); lay.setSpacing(12)
        outer.addWidget(area, 1)
        s = settings.load()

        # Geral
        g = GlassCard("Geral")
        self.name = QLineEdit(s["assistant_name"])
        self.user = QLineEdit(s["user_name"]); self.user.setPlaceholderText("como ele deve te chamar")
        self.personality = QPlainTextEdit(s.get("personality") or "")
        self.personality.setPlaceholderText("Ex.: seja mais sarcástico, fale de forma mais formal, "
                                            "use gírias de São Paulo, me chame de chefe…")
        self.personality.setFixedHeight(80)
        g.form.addRow("Nome do assistente", self.name)
        g.form.addRow("Seu nome", self.user)
        g.form.addRow("Personalidade", self.personality)
        lay.addWidget(g)

        # Voz e áudio
        v = GlassCard("Voz e áudio")
        self.voice = QComboBox(); self.voice.addItems(settings.VOICES); self.voice.setCurrentText(s["voice"])
        test = QPushButton("Testar voz"); test.clicked.connect(self.test_voice)
        vrow = QHBoxLayout(); vrow.addWidget(self.voice, 1); vrow.addWidget(test)
        try:
            from ..voice.live import list_devices
            mics, spks = list_devices("input"), list_devices("output")
        except Exception:
            mics, spks = [], []
        self.mic = QComboBox(); self.mic.addItem("Padrão do sistema", ""); [self.mic.addItem(m, m) for m in mics]
        self.spk = QComboBox(); self.spk.addItem("Padrão do sistema", ""); [self.spk.addItem(m, m) for m in spks]
        self.mic.setCurrentIndex(max(0, self.mic.findData(s.get("mic_device") or "")))
        self.spk.setCurrentIndex(max(0, self.spk.findData(s.get("speaker_device") or "")))
        self.barge = QCheckBox("Interromper falando por cima (use com fone)")
        self.barge.setChecked(bool(s["barge_in"]))
        self.tts = QComboBox()
        for label, val in (("Gemini (voz nativa ao vivo, grátis)", "gemini"),
                           ("Voz do Mac (offline, grátis)", "mac"),
                           ("ElevenLabs (voz realista, precisa de chave)", "elevenlabs")):
            self.tts.addItem(label, val)
        self.tts.setCurrentIndex(max(0, self.tts.findData(s.get("tts_engine") or "gemini")))
        self.el_key = QLineEdit(s.get("elevenlabs_key") or ""); self.el_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.el_key.setPlaceholderText("chave da ElevenLabs (elevenlabs.io › API keys)")
        self.el_voice = QComboBox(); self.el_voice.setEditable(False)
        cur = s.get("elevenlabs_voice") or ""
        self.el_voice.addItem("Primeira voz da conta" if not cur else f"(id {cur[:8]}…)", cur)
        el_load = QPushButton("Carregar vozes"); el_load.clicked.connect(self.load_el_voices)
        el_row = QHBoxLayout(); el_row.addWidget(self.el_voice, 1); el_row.addWidget(el_load)
        tts_hint = QLabel("Mac/ElevenLabs: o Jarvis ouve, pensa em texto e fala com essa voz "
                          "(um pouco mais lento que a voz ao vivo do Gemini, sem interromper por cima).")
        tts_hint.setObjectName("sub"); tts_hint.setWordWrap(True)
        v.form.addRow("Voz", vrow)
        v.form.addRow("Motor da fala", self.tts)
        v.lay.addWidget(tts_hint)
        v.form.addRow("Chave ElevenLabs", self.el_key)
        v.form.addRow("Voz ElevenLabs", el_row)
        v.form.addRow("Microfone", self.mic)
        v.form.addRow("Alto-falante", self.spk)
        v.lay.addWidget(self.barge)
        lay.addWidget(v)

        # Ouvido: palavra de ativação + voz do dono
        o = GlassCard("Ouvido")
        self.wake = QCheckBox("Palavra de ativação: fico dormindo e acordo com “hey Jarvis” (economiza cota)")
        self.wake.setChecked(bool(s.get("wake_word")))
        self.wake_timeout = QSpinBox(); self.wake_timeout.setRange(10, 600); self.wake_timeout.setSuffix(" s")
        self.wake_timeout.setValue(int(s.get("wake_timeout") or 30))
        self.voice_lock = QCheckBox("Só obedecer à minha voz (ignora outras pessoas e a TV)")
        self.voice_lock.setChecked(bool(s.get("voice_lock")))
        self.voice_thr = QSlider(Qt.Orientation.Horizontal); self.voice_thr.setRange(25, 80)
        self.voice_thr.setValue(int(float(s.get("voice_threshold") or 0.5) * 100))
        self.voice_thr_lbl = QLabel(); self.voice_thr_lbl.setObjectName("sub")
        self.voice_thr.valueChanged.connect(lambda val: self.voice_thr_lbl.setText(f"{val / 100:.2f}"))
        self.voice_thr_lbl.setText(f"{self.voice_thr.value() / 100:.2f}")
        thr_row = QHBoxLayout(); thr_row.addWidget(self.voice_thr, 1); thr_row.addWidget(self.voice_thr_lbl)
        enroll_btn = QPushButton("Cadastrar minha voz"); enroll_btn.clicked.connect(self.enroll_voice)
        test_btn = QPushButton("Testar"); test_btn.clicked.connect(self.test_voice_id)
        self.voice_status = QLabel(); self.voice_status.setObjectName("sub"); self.voice_status.setWordWrap(True)
        self._voice_status()
        vr = QHBoxLayout(); vr.addWidget(enroll_btn); vr.addWidget(test_btn); vr.addStretch(1)
        o.lay.addWidget(self.wake)
        o.form.addRow("Dormir após", self.wake_timeout)
        o.lay.addWidget(self.voice_lock)
        o.form.addRow("Rigor da voz", thr_row)
        o.lay.addLayout(vr); o.lay.addWidget(self.voice_status)
        lay.addWidget(o)

        # Celular (Telegram)
        t = GlassCard("Celular · Telegram")
        self.tg_on = QCheckBox("Controlar o Jarvis pelo Telegram")
        self.tg_on.setChecked(bool(s.get("telegram_enabled")))
        self.tg_token = QLineEdit(s.get("telegram_token") or ""); self.tg_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.tg_token.setPlaceholderText("token do @BotFather (ex.: 123456:ABC…)")
        owner = int(s.get("telegram_owner_id") or 0)
        self.tg_owner = QLabel(f"vinculado ao ID {owner}" if owner else
                               "ninguém vinculado: mande /start para o bot e confirme aqui na tela")
        self.tg_owner.setObjectName("sub"); self.tg_owner.setWordWrap(True)
        unlink = QPushButton("Desvincular"); unlink.clicked.connect(self.tg_unlink)
        tr = QHBoxLayout(); tr.addWidget(self.tg_owner, 1); tr.addWidget(unlink)
        t.lay.addWidget(self.tg_on)
        t.form.addRow("Token do bot", self.tg_token)
        t.lay.addLayout(tr)
        lay.addWidget(t)

        # Painel web na rede
        w = GlassCard("Painel web · celular, tablet, outro PC")
        self.web_on = QCheckBox("Abrir o painel na rede Wi-Fi (só aparelhos da rede local, com token)")
        self.web_on.setChecked(bool(s.get("web_enabled")))
        self.web_port = QSpinBox(); self.web_port.setRange(1024, 65535); self.web_port.setValue(int(s.get("web_port") or 8765))
        qr = QPushButton("Mostrar QR"); qr.clicked.connect(self.web_qr)
        newtok = QPushButton("Trocar token"); newtok.clicked.connect(self.web_new_token)
        self.web_status = QLabel(); self.web_status.setObjectName("sub"); self.web_status.setWordWrap(True)
        wr = QHBoxLayout(); wr.addWidget(qr); wr.addWidget(newtok); wr.addStretch(1)
        w.lay.addWidget(self.web_on)
        w.form.addRow("Porta", self.web_port)
        w.lay.addLayout(wr); w.lay.addWidget(self.web_status)
        self._web_status()
        lay.addWidget(w)

        # Modo proativo
        pr = GlassCard("Modo proativo")
        self.pro_on = QCheckBox("Puxar assunto sozinho (resumo do dia, compromissos, pausas, boa noite)")
        self.pro_on.setChecked(bool(s.get("proactive")))
        self.pro_brief = QLineEdit(s.get("proactive_briefing") or ""); self.pro_brief.setPlaceholderText("08:00 (vazio = sem resumo)")
        self.pro_quiet = QLineEdit(s.get("proactive_quiet") or ""); self.pro_quiet.setPlaceholderText("23:00-07:00")
        self.pro_meet = QSpinBox(); self.pro_meet.setRange(0, 120); self.pro_meet.setSuffix(" min antes")
        self.pro_meet.setValue(int(s.get("proactive_meeting_min") or 0))
        self.pro_break = QSpinBox(); self.pro_break.setRange(0, 600); self.pro_break.setSingleStep(15)
        self.pro_break.setSuffix(" min seguidos"); self.pro_break.setValue(int(s.get("proactive_break_min") or 0))
        pro_hint = QLabel("Longe do Mac (tela bloqueada ou 5 min parado) o aviso vai para o Telegram; sem Telegram, "
                          "fica guardado e ele conta quando você voltar. 0 = desligado.")
        pro_hint.setObjectName("sub"); pro_hint.setWordWrap(True)
        pr.lay.addWidget(self.pro_on)
        pr.form.addRow("Resumo do dia", self.pro_brief)
        pr.form.addRow("Silêncio", self.pro_quiet)
        pr.form.addRow("Compromissos", self.pro_meet)
        pr.form.addRow("Pausa após", self.pro_break)
        pr.lay.addWidget(pro_hint)
        lay.addWidget(pr)

        # Reuniões
        r = GlassCard("Reuniões")
        self.meet_dev = QComboBox(); self.meet_dev.addItem("Mesmo microfone do Jarvis", "")
        [self.meet_dev.addItem(m, m) for m in mics]
        self.meet_dev.setCurrentIndex(max(0, self.meet_dev.findData(s.get("meeting_device") or "")))
        hint = QLabel("Para gravar também o som das outras pessoas sem fone, use um dispositivo agregado "
                      "(ex.: BlackHole + microfone) e escolha-o aqui.")
        hint.setObjectName("sub"); hint.setWordWrap(True)
        r.form.addRow("Gravar de", self.meet_dev)
        r.lay.addWidget(hint)
        lay.addWidget(r)

        # Aparência
        a = GlassCard("Aparência")
        self.avatar = QComboBox()
        self.avatar.addItem("Cabeça wireframe neon", "imagem")
        self.avatar.addItem("Holograma (rosto 3D)", "holograma"); self.avatar.addItem("Orbe liquid glass", "orbe"); self.avatar.addItem("Rosto do Jarvis antigo", "antigo")
        self.avatar.setCurrentIndex(max(0, self.avatar.findData(s.get("avatar_style") or "holograma")))
        self.swatches = Swatches(s.get("accent") or "#64D2FF")
        self.opacity = QSlider(Qt.Orientation.Horizontal); self.opacity.setRange(60, 240)
        self.opacity.setValue(int(s.get("glass_opacity") or 170))
        self.opacity.valueChanged.connect(lambda val: (setattr(win, "glass_opacity", val), win.update()))
        self.mini_always = QCheckBox("Mini sempre visível")
        self.mini_always.setChecked(bool(s["mini_always"]))
        self.mini_mode = QComboBox()
        self.mini_mode.addItem("Ilha no topo da tela (mini quadro)", "ilha")
        self.mini_mode.addItem("Avatar flutuante (cabeça)", "avatar")
        self.mini_mode.setCurrentIndex(max(0, self.mini_mode.findData(s.get("mini_mode") or "ilha")))
        self.ilha_lado = QComboBox()
        for label, val in (("Esquerda", "esquerda"), ("Centro", "centro"), ("Direita", "direita")):
            self.ilha_lado.addItem(label, val)
        self.ilha_lado.setCurrentIndex(max(0, self.ilha_lado.findData(s.get("ilha_lado") or "centro")))
        self.city = QLineEdit(s.get("city") or "Brasília")
        self.city.setPlaceholderText("Brasília")
        self.ilha_fixa = QCheckBox("Fixar a ilha no lugar (não deixa arrastar)")
        self.ilha_fixa.setChecked(bool(s.get("ilha_fixa")))
        self.mini_mode.currentIndexChanged.connect(
            lambda: [w.setEnabled(self.mini_mode.currentData() == "ilha") for w in (self.ilha_lado, self.ilha_fixa)])
        for w in (self.ilha_lado, self.ilha_fixa):
            w.setEnabled(self.mini_mode.currentData() == "ilha")
        a.form.addRow("Avatar", self.avatar)
        a.form.addRow("Cor de destaque", self.swatches)
        a.form.addRow("Opacidade do vidro", self.opacity)
        a.form.addRow("Mini", self.mini_mode)
        a.form.addRow("Posição da ilha", self.ilha_lado)
        a.form.addRow("Cidade do clima", self.city)
        a.lay.addWidget(self.ilha_fixa)
        a.lay.addWidget(self.mini_always)
        lay.addWidget(a)

        # IA
        i = GlassCard("Inteligência")
        self.key = QLineEdit(s["gemini_api_key"]); self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("cole sua chave do Google AI Studio")
        self.model = QLineEdit(s["live_model"])
        self.text_model = QLineEdit(s.get("text_model") or "")
        self.image_model = QLineEdit(s.get("image_model") or "")
        self.brain = QComboBox()
        for label, val in (("Gemini (grátis, voz ao vivo)", "gemini"),
                           ("Claude Haiku 5.5 (rápido, pago)", "claude-haiku-5-5"),
                           ("Claude Sonnet 5.5 (mais esperto, mais caro)", "claude-sonnet-5-5"),
                           ("IA local · Ollama / LM Studio (offline, sem cota)", "local")):
            self.brain.addItem(label, val)
        self.brain.setCurrentIndex(max(0, self.brain.findData(s.get("brain") or s.get("telegram_brain") or "gemini")))
        self.ant_key = QLineEdit(s.get("anthropic_api_key") or ""); self.ant_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ant_key.setPlaceholderText("chave da Anthropic (sk-ant-…), só para o Claude")
        self.claude_voice = QComboBox()
        for v in _mac_voices():
            self.claude_voice.addItem(v.split(" (")[0], v)
        self.claude_voice.setCurrentIndex(max(0, self.claude_voice.findData(s.get("claude_voice") or "")))
        i.form.addRow("Cérebro", self.brain)
        i.form.addRow("Chave Claude", self.ant_key)
        i.form.addRow("Voz do Mac", self.claude_voice)
        self.local_url = QLineEdit(s.get("local_url") or "")
        self.local_url.setPlaceholderText("Ollama http://localhost:11434/v1 · LM Studio http://localhost:1234/v1")
        self.local_model = QComboBox(); self.local_model.setEditable(True)
        self.local_model.addItem(s.get("local_model") or "")
        self.local_model.lineEdit().setPlaceholderText("vazio = primeiro modelo instalado")
        lm_btn = QPushButton("Procurar"); lm_btn.clicked.connect(self.load_local_models)
        lm_row = QHBoxLayout(); lm_row.addWidget(self.local_model, 1); lm_row.addWidget(lm_btn)
        self.local_fb = QCheckBox("Se a cota do Gemini acabar, responder pela IA local")
        self.local_fb.setChecked(bool(s.get("local_fallback")))
        self.local_status = QLabel(); self.local_status.setObjectName("sub"); self.local_status.setWordWrap(True)
        i.form.addRow("IA local (URL)", self.local_url)
        i.form.addRow("Modelo local", lm_row)
        i.lay.addWidget(self.local_fb)
        i.lay.addWidget(self.local_status)
        i.form.addRow("Chave Gemini", self.key)
        i.form.addRow("Modelo de voz", self.model)
        i.form.addRow("Modelo de texto", self.text_model)
        i.form.addRow("Modelo de imagem", self.image_model)
        lay.addWidget(i)

        # Sistema
        y = GlassCard("Sistema")
        self.autostart = QCheckBox("Abrir o Jarvis ao ligar o Mac")
        self.autostart.setChecked(autostart.enabled())
        y.lay.addWidget(self.autostart)
        self.gestures = QCheckBox("Gestos pela webcam (punho pausa · mão aberta volta · dois dedos passam a música)")
        self.gestures.setChecked(bool(s.get("gestures")))
        y.lay.addWidget(self.gestures)
        from ..bus import bus
        bus.gestures_changed.connect(self.gestures.setChecked)
        row = QHBoxLayout()
        folder = QPushButton("Abrir pasta de dados")
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA))))
        diagb = QPushButton("Diagnóstico")
        diagb.clicked.connect(lambda: win.diag_sheet.open())
        newconv = QPushButton("Nova conversa")
        newconv.clicked.connect(lambda: (win.engine.restart(keep_context=False), win.chat.add("system", "nova conversa")))
        self.wipe = QPushButton("Apagar toda a memória"); self.wipe.setObjectName("danger")
        self.wipe.clicked.connect(self.wipe_memory)
        row.addWidget(folder); row.addWidget(diagb); row.addWidget(newconv); row.addStretch(1); row.addWidget(self.wipe)
        y.lay.addLayout(row)
        lay.addWidget(y)
        lay.addStretch(1)

        save = QPushButton("Salvar"); save.setObjectName("primary")
        save.clicked.connect(self.save)
        self.status = QLabel(); self.status.setObjectName("sub")
        bottom = QHBoxLayout(); bottom.addWidget(self.status, 1); bottom.addWidget(save)
        outer.addLayout(bottom)

    def test_voice(self) -> None:
        if self.voice.currentText() != settings.get("voice"):
            self.save()
            QTimer.singleShot(2500, self.test_voice)
            return
        self.win.engine.send_text("Diga uma frase curta e elegante para eu testar a sua voz.")

    def _voice_status(self) -> None:
        eng = self.win.engine
        if eng.speaker.enrolled:
            self.voice_status.setText("Voz cadastrada. “Rigor” maior = ignora mais (e pode te ignorar às vezes).")
        else:
            self.voice_status.setText("Nenhuma voz cadastrada ainda: clique em “Cadastrar minha voz” e leia as 3 "
                                      "frases que aparecem no quadro (≈20 s).")

    def enroll_voice(self) -> None:
        import threading
        from ..voice import enroll
        self.voice_status.setText("Gravando: leia as frases do quadro…")
        self.win.settings_sheet.hide()  # deixa o quadro com as frases à vista
        if self.win.board.isHidden():
            self.win.toggle_board()

        def run():
            try:
                enroll.enroll()
            except Exception as e:
                bus.log.emit(f"Cadastro de voz falhou: {e}")
        threading.Thread(target=run, daemon=True).start()
        QTimer.singleShot(25000, self._voice_status)
        QTimer.singleShot(25000, lambda: (self.voice_lock.setChecked(bool(settings.get("voice_lock"))),
                                          self.voice_thr.setValue(int(float(settings.get("voice_threshold") or 0.5) * 100))))

    def test_voice_id(self) -> None:
        import threading
        from ..voice import enroll
        if not self.win.engine.speaker.enrolled:
            self.voice_status.setText("Cadastre a voz primeiro.")
            return
        self.voice_status.setText("Fale qualquer coisa por 4 segundos…")

        def run():
            try:
                sc = enroll.test()
                thr = self.voice_thr.value() / 100
                bus.log.emit(f"Teste de voz: similaridade {sc:.2f} (limiar {thr:.2f}) → "
                             + ("reconheci você ✓" if sc >= thr else "NÃO reconheci"))
            except Exception as e:
                bus.log.emit(f"Teste de voz falhou: {e}")
        threading.Thread(target=run, daemon=True).start()
        QTimer.singleShot(5000, lambda: self.voice_status.setText("Resultado no registro (à direita)."))

    def load_el_voices(self) -> None:
        from ..voice import tts
        settings.update(elevenlabs_key=self.el_key.text().strip())
        try:
            voices = tts.el_voices(force=True)
        except Exception as e:
            self.status.setText(f"ElevenLabs: {str(e)[:90]}")
            return
        cur = self.el_voice.currentData() or settings.get("elevenlabs_voice") or ""
        self.el_voice.clear()
        for v in voices:
            self.el_voice.addItem(f"{v['nome']}" + (f" · {v['detalhe'][:40]}" if v["detalhe"] else ""), v["id"])
        self.el_voice.setCurrentIndex(max(0, self.el_voice.findData(cur)))
        self.status.setText(f"{len(voices)} vozes carregadas.")

    def load_local_models(self) -> None:
        from .. import agent_local
        settings.update(local_url=self.local_url.text().strip() or settings.DEFAULTS["local_url"])
        models = agent_local.models(force=True)
        cur = self.local_model.currentText()
        self.local_model.clear()
        self.local_model.addItem("")
        for m in models:
            self.local_model.addItem(m)
        self.local_model.setCurrentText(cur)
        self.local_status.setText(f"IA local rodando · {len(models)} modelo(s)." if models else
                                  f"Nada respondendo em {agent_local.base_url()}. Abra o Ollama ou ligue o "
                                  "servidor do LM Studio.")

    def _web_status(self) -> None:
        from .. import web
        if settings.get("web_enabled"):
            self.web_status.setText(f"Ligado em {web.url(False)} · “Mostrar QR” para conectar um aparelho.")
        else:
            self.web_status.setText("Desligado.")

    def web_qr(self) -> None:
        if not self.web_on.isChecked():
            self.web_on.setChecked(True)
        self.save()
        from .. import board, web
        board.show("📱 Painel web", f"Escaneie com a câmera do celular (mesmo Wi-Fi).\n\n{web.url(False)}\n\n"
                                   "No celular: Compartilhar › Adicionar à Tela de Início = vira app.",
                   image=str(web.qr_png()))
        self.win.settings_sheet.hide()
        if self.win.board.isHidden():
            self.win.toggle_board()

    def web_new_token(self) -> None:
        from .. import web
        web.new_token()
        self.web_status.setText("Token trocado: aparelhos antigos perderam o acesso. Use “Mostrar QR” de novo.")

    def tg_unlink(self) -> None:
        settings.update(telegram_owner_id=0)
        self.tg_owner.setText("ninguém vinculado: mande /start para o bot e confirme aqui na tela")

    def wipe_memory(self) -> None:
        if self.wipe.text() != "Clique de novo para confirmar":
            self.wipe.setText("Clique de novo para confirmar")
            QTimer.singleShot(4000, lambda: self.wipe.setText("Apagar toda a memória"))
            return
        for f in memory.all_facts():
            memory.delete(f["id"])
        self.wipe.setText("Apagar toda a memória")
        self.status.setText("Memória apagada.")

    def save(self) -> None:
        old = settings.load()
        new = dict(
            assistant_name=self.name.text().strip() or "Jarvis",
            user_name=self.user.text().strip(),
            personality=self.personality.toPlainText().strip(),
            voice=self.voice.currentText(),
            mic_device=self.mic.currentData() or "",
            speaker_device=self.spk.currentData() or "",
            barge_in=self.barge.isChecked(),
            avatar_style=self.avatar.currentData(),
            accent=self.swatches.value,
            glass_opacity=self.opacity.value(),
            mini_always=self.mini_always.isChecked(),
            mini_mode=self.mini_mode.currentData() or "ilha",
            ilha_lado=self.ilha_lado.currentData() or "centro",
            ilha_fixa=self.ilha_fixa.isChecked(),
            city=self.city.text().strip() or "Brasília",
            gemini_api_key=self.key.text().strip(),
            live_model=self.model.text().strip() or settings.DEFAULTS["live_model"],
            text_model=self.text_model.text().strip() or settings.DEFAULTS["text_model"],
            image_model=self.image_model.text().strip() or settings.DEFAULTS["image_model"],
            wake_word=self.wake.isChecked(),
            wake_timeout=self.wake_timeout.value(),
            voice_lock=self.voice_lock.isChecked() and self.win.engine.speaker.enrolled,
            voice_threshold=self.voice_thr.value() / 100,
            telegram_enabled=self.tg_on.isChecked(),
            telegram_token=self.tg_token.text().strip(),
            brain=self.brain.currentData() or "gemini",
            anthropic_api_key=self.ant_key.text().strip(),
            claude_voice=self.claude_voice.currentData() or "",
            meeting_device=self.meet_dev.currentData() or "",
            tts_engine=self.tts.currentData() or "gemini",
            elevenlabs_key=self.el_key.text().strip(),
            elevenlabs_voice=self.el_voice.currentData() or "",
            local_url=self.local_url.text().strip() or settings.DEFAULTS["local_url"],
            local_model=self.local_model.currentText().strip(),
            local_fallback=self.local_fb.isChecked(),
            web_enabled=self.web_on.isChecked(),
            web_port=self.web_port.value(),
            proactive=self.pro_on.isChecked(),
            proactive_briefing=self.pro_brief.text().strip(),
            proactive_quiet=self.pro_quiet.text().strip(),
            proactive_meeting_min=self.pro_meet.value(),
            proactive_break_min=self.pro_break.value(),
        )
        settings.update(**new)
        if self.voice_lock.isChecked() and not new["voice_lock"]:
            self.voice_lock.setChecked(False)
            self.voice_status.setText("Cadastre a voz antes de ligar o bloqueio.")
        if new["wake_word"] and not old.get("wake_word"):
            self.win.engine.awake = True  # segue a conversa atual; dorme depois do tempo sem falar
        from .. import telegram
        telegram.apply_settings()
        from .. import web
        web.apply_settings()
        self._web_status()
        from .. import gestures
        if self.gestures.isChecked() != gestures.enabled():
            gestures.set_enabled(self.gestures.isChecked())
        try:
            autostart.set_enabled(self.autostart.isChecked())
        except Exception as e:
            self.status.setText(f"Erro no início automático: {e}")
        self.win.apply_appearance()
        if (old.get("mic_device"), old.get("speaker_device")) != (new["mic_device"], new["speaker_device"]):
            self.win.engine.restart_audio()
        reconnect_keys = ("assistant_name", "user_name", "personality", "voice", "gemini_api_key", "live_model",
                          "brain", "anthropic_api_key", "tts_engine", "local_url", "local_model")
        if any(old.get(k) != new[k] for k in reconnect_keys):
            self.win.engine.restart()
            self.status.setText("Salvo. Reconectando…")
        else:
            self.status.setText("Salvo.")
        QTimer.singleShot(3000, lambda: self.status.setText(""))


class MemoryPage(QWidget):
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self); lay.setContentsMargins(2, 4, 2, 4)
        head = QHBoxLayout()
        t = QLabel("MEMÓRIA DE LONGO PRAZO"); t.setObjectName("section")
        self.count = QLabel(); self.count.setObjectName("sub")
        head.addWidget(t); head.addStretch(1); head.addWidget(self.count)
        lay.addLayout(head)
        self.area = QScrollArea(); self.area.setWidgetResizable(True)
        self.box = QWidget(); self.list = QVBoxLayout(self.box)
        self.list.setSpacing(6); self.list.setContentsMargins(0, 4, 8, 4)
        self.area.setWidget(self.box)
        lay.addWidget(self.area, 1)
        bus.memory_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        while self.list.count():
            item = self.list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        facts = memory.all_facts()
        self.count.setText(f"{len(facts)} fatos")
        if not facts:
            empty = QLabel("Ainda não sei nada sobre você. Me conte algo!")
            empty.setObjectName("sub")
            self.list.addWidget(empty)
        for f in facts:
            row = QWidget()
            h = QHBoxLayout(row); h.setContentsMargins(12, 8, 8, 8)
            txt = QLabel(f["text"]); txt.setWordWrap(True)
            when = QLabel(datetime.fromtimestamp(f["created"]).strftime("%d/%m %H:%M"))
            when.setObjectName("sub")
            rm = QPushButton("Esquecer"); rm.setObjectName("danger")
            rm.clicked.connect(lambda _=False, i=f["id"]: memory.delete(i))
            h.addWidget(txt, 1); h.addWidget(when); h.addWidget(rm)
            row.paintEvent = (lambda e, w=row: self._paint_row(w))
            self.list.addWidget(row)
        self.list.addStretch(1)

    @staticmethod
    def _paint_row(w):
        p = QPainter(w)
        theme.paint_glass(p, QRectF(w.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 14,
                          tint=QColor(*theme.GLASS, 14), strength=0.7)
        p.end()




class DiagPage(QWidget):
    """Painel de diagnóstico: uso de ferramentas, erros e chamadas à IA (⌘D)."""

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self); lay.setContentsMargins(2, 4, 2, 4)
        head = QHBoxLayout()
        t = QLabel("DIAGNÓSTICO"); t.setObjectName("section")
        self.only_err = QCheckBox("só erros")
        log = QPushButton("Abrir log")
        log.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA / "diag.jsonl"))))
        head.addWidget(t); head.addStretch(1); head.addWidget(self.only_err); head.addWidget(log)
        lay.addLayout(head)
        self.view = QTextBrowser(); self.view.setOpenExternalLinks(True)
        self.view.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(self.view, 1)
        self._dirty = True
        self._timer = QTimer(self, timeout=self._maybe_refresh, interval=1000); self._timer.start()
        bus.diag.connect(lambda: setattr(self, "_dirty", True))
        self.only_err.toggled.connect(lambda _x: self.refresh())

    def _maybe_refresh(self) -> None:
        if self._dirty and self.isVisible():
            self.refresh()

    def showEvent(self, e):
        self.refresh()
        super().showEvent(e)

    def refresh(self) -> None:
        from .. import diag
        self._dirty = False
        s = diag.snapshot()
        evs = s["erros"] if self.only_err.isChecked() else s["eventos"]
        md = [diag.summary_text(), "\n---\n**Eventos recentes**\n"]
        for e in reversed(evs[-80:]):
            hora = datetime.fromtimestamp(e["t"]).strftime("%H:%M:%S")
            if e["tipo"] == "tool":
                mark = "⛔" if e.get("erro") else ("✋" if e.get("cancelado") else "✓")
                extra = f" — {e['erro']}" if e.get("erro") else ""
                md.append(f"- `{hora}` {mark} **{e['nome']}** ({e['ms'] / 1000:.1f}s, {e.get('canal', 'voz')}) "
                          f"{e.get('args', '')}{extra}")
            elif e["tipo"] == "evento":
                md.append(f"- `{hora}` • {e['nome']} {e.get('args', '')}")
            else:
                cota = " · **sem cota (429)**" if e.get("cota") else ""
                md.append(f"- `{hora}` ⛔ {e['tipo']} {e['nome']}{cota}: {e.get('erro', '')}")
        self.view.setMarkdown("\n".join(md))


class OverlaySheet(QWidget):
    """Folha de vidro centralizada sobre a janela (ajustes, memória)."""

    def __init__(self, parent, title: str, content: QWidget, size=(760, 640)):
        super().__init__(parent)
        self.hide()
        self.card = QWidget(self)
        self.size_ = size
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(22, 16, 18, 18)
        head = QHBoxLayout()
        t = QLabel(title.upper())
        f = QFont(theme.MONO, 11); f.setWeight(QFont.Weight.Bold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        t.setFont(f)
        close = IconButton("close", 28, "Fechar  [Esc]"); close.flat = True
        close.clicked.connect(self.hide)
        head.addWidget(t, 1); head.addWidget(close)
        lay.addLayout(head)
        lay.addWidget(content, 1)
        self.card.paintEvent = self._paint_card

    def _paint_card(self, _e):
        p = QPainter(self.card)
        theme.paint_glass(p, QRectF(self.card.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 24,
                          tint=QColor(24, 15, 42, 245), strength=1.2)
        p.end()

    def open(self) -> None:
        self.relayout(); self.show(); self.raise_()

    def relayout(self) -> None:
        self.setGeometry(self.parent().rect())
        w = min(self.size_[0], self.width() - 60)
        h = min(self.size_[1], self.height() - 60)
        self.card.setGeometry((self.width() - w) // 2, (self.height() - h) // 2, w, h)

    def mousePressEvent(self, e):
        if not self.card.geometry().contains(e.position().toPoint()):
            self.hide()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillPath(theme.rounded(QRectF(self.rect()), RADIUS), QColor(0, 0, 0, 140))
        p.end()
