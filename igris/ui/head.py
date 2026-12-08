"""Rosto 3D holográfico, gerado por código (sem modelos externos).

Uma malha de cabeça é esculpida a partir de uma esfera (nariz, órbitas,
maçãs do rosto, lábios, queixo), girada em 3D com numpy e desenhada com
QPainter como uma malha de luz. A mandíbula abre com o volume da voz.
"""
from __future__ import annotations

import math
import random
import time

import numpy as np
from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (QColor, QCursor, QFont, QLinearGradient, QPainter,
                         QPainterPath, QPen, QPolygonF, QRadialGradient)
from PyQt6.QtWidgets import QWidget

from . import theme


def _g(x, y, cx, cy, sx, sy):
    return np.exp(-(((x - cx) / sx) ** 2 + ((y - cy) / sy) ** 2))


class HeadModel:
    def __init__(self, rows: int = 34, cols: int = 52):
        lat = np.linspace(-1.18, 1.52, rows)
        lon = np.linspace(-math.pi, math.pi, cols, endpoint=False)
        la, lo = np.meshgrid(lat, lon, indexing="ij")
        x = np.cos(la) * np.sin(lo)
        y = np.sin(la)
        z = np.cos(la) * np.cos(lo)
        x, y, z = x * 0.80, y * 1.08, z * 0.92

        chin = np.clip((-0.15 - y) / 0.95, 0, 1)
        x = x * (1 - 0.38 * chin ** 1.3)
        z = np.where(z < 0, z * 1.08, z * (1 - 0.18 * chin))
        f = np.clip(z / 0.55, 0, 1)  # só a frente do rosto recebe feições

        z = z + f * 0.17 * _g(x, y, 0, -0.10, 0.085, 0.20)    # nariz
        z = z + f * 0.06 * _g(x, y, 0, -0.23, 0.06, 0.05)     # ponta do nariz
        for s in (-1, 1):
            z = z - f * 0.085 * _g(x, y, 0.29 * s, 0.13, 0.13, 0.085)  # órbitas
            z = z + f * 0.035 * _g(x, y, 0.43 * s, -0.12, 0.14, 0.16)  # maçãs
        z = z + f * 0.045 * _g(x, y, 0, 0.27, 0.5, 0.05)      # sobrancelha
        z = z + f * 0.045 * _g(x, y, 0, -0.45, 0.17, 0.065)   # lábios
        z = z + f * 0.035 * _g(x, y, 0, -0.74, 0.15, 0.10)    # queixo

        self.base = np.stack([x, y, z], -1)
        self.rows, self.cols = rows, cols
        self.jaw = (np.clip((-0.46 - y) / 0.10, 0, 1) * np.exp(-(x / 0.5) ** 2)
                    * np.clip(z / 0.3, 0, 1))
        self.eyes = [self._surface(0.29 * s, 0.13) for s in (-1, 1)]
        self.mouth = self._surface(0.0, -0.46)

    def _surface(self, cx, cy):
        pts = self.base.reshape(-1, 3)
        d = (pts[:, 0] - cx) ** 2 + (pts[:, 1] - cy) ** 2
        d[pts[:, 2] <= 0] = 1e9
        p = pts[int(np.argmin(d))].copy()
        p[0], p[1] = cx, cy
        return p

    def posed(self, jaw_open: float):
        P = self.base.copy()
        P[..., 1] -= jaw_open * 0.13 * self.jaw
        P[..., 2] -= jaw_open * 0.03 * self.jaw
        return P


def _rotate(P, yaw, pitch):
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    x, y, z = P[..., 0], P[..., 1], P[..., 2]
    x2 = x * cy + z * sy
    z2 = -x * sy + z * cy
    y3 = y * cp - z2 * sp
    z3 = y * sp + z2 * cp
    return np.stack([x2, y3, z3], -1)


class HeadWidget(QWidget):
    """compact=True é a versão leve do mini avatar."""

    def __init__(self, engine=None, hud: bool = True, compact: bool = False, parent=None,
                 style: str = "orbe"):
        super().__init__(parent)
        self.engine = engine
        self.hud = hud
        self.style = style
        self.compact = compact
        self.show_labels = False
        self.rings = True
        self._holo = None
        self.model = HeadModel(22, 34) if compact else HeadModel()
        self.state = "conectando"
        self.info: dict[str, str] = {}
        self._open = 0.0
        self._in = 0.0
        self._t0 = time.monotonic()
        self._next_blink = self._t0 + 2.5
        self._blink_until = 0.0
        self._smoke: list[list[float]] = []  # fumaça da orbe: [x, y, vx, vy, vida, tamanho, matiz]
        self._eye = 1.0
        self._lvl = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._timer = QTimer(self, timeout=self.update)
        self._timer.start(16 if not compact else 33)

    def set_state(self, state: str) -> None:
        self.state = state

    def set_style(self, style: str) -> None:
        self.style = style

    # ── desenho ──────────────────────────────────────────────────────────────
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        now = time.monotonic()
        t = now - self._t0
        color = QColor(theme.STATE_COLOR.get(self.state, theme.ACCENT))

        out = self.engine.out_level if self.engine else 0.0
        inp = self.engine.in_level if self.engine else 0.0
        target = min(1.0, out * 7.5)
        self._open += (target - self._open) * (0.55 if target > self._open else 0.25)
        self._in += (min(1.0, inp * 9) - self._in) * 0.3

        cx, cy = w / 2, h / 2 + (h * 0.02 if self.hud else 0)
        R = min(w, h) * (0.27 if self.hud else 0.33)

        # halo (no mini não: o brilho "seguraria" o clique em volta da cabeça)
        if not self.compact and self.style != "orbe":
            glow = QRadialGradient(QPointF(cx, cy), R * 2.0)
            c1 = QColor(color); c1.setAlpha(int(60 + 50 * self._open))
            c2 = QColor(theme.ACCENT2); c2.setAlpha(18)
            glow.setColorAt(0, c1); glow.setColorAt(0.45, c2); glow.setColorAt(1, QColor(0, 0, 0, 0))
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(glow)
            p.drawEllipse(QPointF(cx, cy), R * 2.0, R * 2.0)

        if self.style == "imagem":
            self._paint_old(p, w, h, color, neon=True)
            if self.show_labels:
                self._paint_labels(p, w, h, color)
            p.end()
            return

        if self.style == "antigo":
            self._paint_old(p, w, h, color)
            if self.show_labels:
                self._paint_labels(p, w, h, color)
            p.end()
            return

        if self.style != "orbe":
            self._paint_holo(p, w, h, t, color)
            if self.show_labels:
                self._paint_labels(p, w, h, color)
            p.end()
            return

        if self.hud and self.rings:
            self._paint_rings(p, cx, cy, R, t, color)

        if self.style == "orbe":
            self._paint_orb(p, cx, cy, R, t, color)
            if self.show_labels:
                self._paint_labels(p, w, h, color)
            p.end()
            return

        # pose: olha levemente para o cursor
        cur = self.mapFromGlobal(QCursor.pos())
        mx = max(-1.0, min(1.0, (cur.x() - cx) / max(w, 1)))
        my = max(-1.0, min(1.0, (cur.y() - cy) / max(h, 1)))
        yaw = 0.20 * math.sin(t * 0.37) + 0.35 * mx
        pitch = -0.06 + 0.05 * math.sin(t * 0.29) + 0.18 * my - 0.04 * self._open
        self._paint_mesh(p, cx, cy, R, yaw, pitch, color, t)

        if self.hud:
            self._paint_labels(p, w, h, color)
        p.end()

    def _paint_old(self, p, w, h, color, neon: bool = False):
        """Rosto holográfico do Igris antigo (MARK LIV), com boca, sobrancelhas e olhar animados."""
        from .old_avatar import HoloAvatar
        if getattr(self, "_old", None) is None:
            self._old = HoloAvatar()
            self._old_t = time.monotonic()
        self._old.neon = neon
        now = time.monotonic()
        dt, self._old_t = now - self._old_t, now
        out = self.engine.out_level if self.engine else 0.0
        speaking = bool(self.engine and getattr(self.engine, "speaking", False))
        st = {"conectando": "THINKING", "processando": "THINKING", "offline": "OFFLINE", "sem_chave": "OFFLINE"}.get(self.state, "")
        player = getattr(self.engine, "player", None) if self.engine else None
        seq = None
        if speaking and player is not None and hasattr(player, "visemes_since"):
            frames = player.visemes_since(getattr(self, "_vis_t", 0.0))
            if frames:
                self._vis_t = frames[-1][0]
            # (nível, abertura, largura) de cada 20 ms tocado desde o último quadro
            seq = [(min(1.0, lv * 6.0), op, wd) for _t, lv, op, wd in frames]
            self._vis_last = frames[-1] if frames else getattr(self, "_vis_last", None)
        if speaking and seq is not None:
            wd = self._vis_last[3] if getattr(self, "_vis_last", None) else 0.0
            op = self._vis_last[2] if getattr(self, "_vis_last", None) else 1.0
            self._old.step(dt, min(1.0, out * 7.5), speaking=True, state=st,
                           v_open=op, v_wide=wd, v_seq=seq, v_hop=0.02)
        elif speaking:  # sem visemas: só volume
            self._old.step(dt, min(1.0, out * 7.5), speaking=True, state=st,
                           v_open=1.0, v_level=min(1.0, out * 6.0))
        else:
            self._old.step(dt, self._in, speaking=False, muted=self.state == "mudo", state=st or "LISTENING")
        span = self._old.SPAN
        if self.compact:
            r = min(w * 0.36, h * 0.80 / (span + 0.08))
        else:
            r = min(w * 0.355, h * 0.86 / (span + 0.08))
        cy = (h - span * r) / 2.0 + r
        acc = QColor(theme.STATE_COLOR.get("falando")) if speaking else QColor(color)
        if neon:
            acc = QColor(color)
        self._old.paint(p, w / 2, cy, r, QColor(theme.ACCENT), acc, QColor(6, 10, 18),
                       aura=not self.compact)

    def _paint_holo(self, p, w, h, t, color):
        """Cabeça humana holográfica (malha real do MediaPipe)."""
        from .holo import HoloRenderer
        if self._holo is None:
            self._holo = HoloRenderer()
        if self.compact:
            size = min(w / 2.5, h / 2.75)
            cx, cy = w / 2, h * 0.43
        else:
            size = min(w / 2.1, h / 2.5)
            cx, cy = w / 2, h * 0.46
        # brilho de fundo e "piso" de luz
        glow = QRadialGradient(QPointF(cx, cy), size * 1.9)
        g = QColor(color); g.setAlpha(int(40 + 70 * self._open))
        glow.setColorAt(0, g); glow.setColorAt(1, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(glow)
        p.drawEllipse(QPointF(cx, cy), size * 1.9, size * 1.9)

        now = time.monotonic()
        if now > self._next_blink:
            self._blink_until = now + 0.14
            self._next_blink = now + random.uniform(2.5, 6.0)
        blink = 0.08 if now < self._blink_until else 1.0
        cur = self.mapFromGlobal(QCursor.pos())
        mx = max(-1.0, min(1.0, (cur.x() - cx) / max(w, 1) * 1.6))
        my = max(-1.0, min(1.0, (cur.y() - cy) / max(h, 1) * 1.6))
        thinking = self.state in ("conectando", "processando")
        yaw = 0.16 * math.sin(t * 0.31) + 0.30 * mx + (0.25 * math.sin(t * 0.8) if thinking else 0)
        pitch = -0.04 + 0.035 * math.sin(t * 0.23) + 0.14 * my - 0.05 * self._open
        roll = 0.025 * math.sin(t * 0.19)
        self._holo.paint(p, cx, cy, size, color, yaw, pitch, self._open, blink,
                         gaze=(mx * 0.8, my * 0.8), roll=roll)

        # linhas de varredura do holograma
        scan = QColor(color); scan.setAlpha(16)
        p.setPen(QPen(scan, 1))
        top, bottom = int(cy - size * 1.15), int(cy + size * 1.9)
        for y in range(top, bottom, 4):
            p.drawLine(QPointF(cx - size * 1.1, y), QPointF(cx + size * 1.1, y))
        band = (t * 0.35) % 1.0
        by = top + (bottom - top) * band
        bg = QLinearGradient(QPointF(0, by - 10), QPointF(0, by + 10))
        c0 = QColor(color); c0.setAlpha(0)
        c1 = QColor(color).lighter(150); c1.setAlpha(18)
        bg.setColorAt(0, c0); bg.setColorAt(0.5, c1); bg.setColorAt(1, c0)
        p.fillRect(QRectF(cx - size * 0.85, by - 10, size * 1.7, 20), bg)

    def _paint_orb(self, p, cx, cy, R, t, color):
        """Orbe de sombra: vidro escuro com aurora roxa, olhos roxos e fumaça."""
        now = time.monotonic()
        muted = self.state in ("mudo", "offline")
        asleep = self.state == "dormindo"
        base = {"dormindo": 0.05, "processando": 0.35}.get(self.state, 0.2)
        target = max(base, self._open, self._in * 0.6)
        self._lvl += (target - self._lvl) * 0.12
        lvl = self._lvl
        r = R * (1.0 if self.hud else 1.12) * (1 + 0.05 * lvl)
        k = r / 100  # medidas do protótipo eram para raio 100
        tint = (120, 110, 150) if muted else None

        def purple(rgb, a):
            c = QColor(*(tint or rgb)); c.setAlphaF(max(0.0, min(1.0, a)))
            return c

        def radial(x, y, rad, c0, c1=QColor(0, 0, 0, 0), s0=0.0):
            g = QRadialGradient(QPointF(x, y), rad)
            g.setColorAt(s0, c0); g.setColorAt(1, c1)
            return g

        p.setPen(Qt.PenStyle.NoPen)
        # brilho de sombra ao fundo
        if not self.compact:
            p.setBrush(radial(cx, cy, 230 * k, purple((120, 50, 220), 0.18 + lvl * 0.25), s0=0.09))
            p.drawEllipse(QPointF(cx, cy), 230 * k, 230 * k)

        # fumaça saindo de todos os lados (não no mini, para não segurar cliques)
        if not self.compact:
            n = 1 if asleep else 2 + round(lvl * 4)
            for _ in range(n):
                a = random.uniform(0, 2 * math.pi)
                rr = r * random.uniform(0.8, 1.05)
                self._smoke.append([cx + math.cos(a) * rr, cy + math.sin(a) * rr,
                                    random.uniform(-0.2, 0.2) * k, -random.uniform(0.4, 1.3) * k,
                                    1.0, random.uniform(10, 32) * k, random.uniform(265, 290)])
            alive = []
            for sm in self._smoke:
                sm[0] += sm[2] + math.sin(t * 2 + sm[1] * 0.03) * 0.5 * k
                sm[1] += sm[3] * (1 + lvl)
                sm[4] -= 0.012
                sm[5] *= 1.012
                if sm[4] <= 0:
                    continue
                alive.append(sm)
                c0 = QColor.fromHslF(sm[6] / 360, 0.15 if muted else 0.7, 0.3, sm[4] * 0.35)
                c1 = QColor.fromHslF(sm[6] / 360, 0.7, 0.1, 0.0)
                p.setBrush(radial(sm[0], sm[1], sm[5], c0, c1))
                p.drawEllipse(QPointF(sm[0], sm[1]), sm[5], sm[5])
            self._smoke = alive[-400:]

        # pensando: três arcos girando
        if self.state == "processando":
            p.save(); p.translate(cx, cy); p.setBrush(Qt.BrushStyle.NoBrush)
            for i in range(3):
                p.rotate(math.degrees(t * (0.8 + i * 0.3)) % 360)
                p.setPen(QPen(purple((180, 120, 255), 0.35 - i * 0.08), 2.0))
                rad = r + (30 + i * 14) * k
                p.drawArc(QRectF(-rad, -rad, rad * 2, rad * 2), 0, int(-180 * (0.4 + i * 0.2) * 16))
            p.restore(); p.setPen(Qt.PenStyle.NoPen)

        # borda que ondula com a voz
        pts = []
        for i in range(140):
            a = 2 * math.pi * i / 140
            d = (0.006 * math.sin(3 * a + t * 1.3) + 0.004 * math.sin(5 * a - t * 1.7)
                 + lvl * (0.055 * math.sin(4 * a + t * 5.0) + 0.035 * math.sin(7 * a - t * 6.3)
                          + 0.02 * math.sin(11 * a + t * 8.1)))
            pts.append(QPointF(cx + math.cos(a) * r * (1 + d), cy + math.sin(a) * r * (1 + d)))
        shape = QPainterPath()
        shape.addPolygon(QPolygonF(pts))
        shape.closeSubpath()

        # brilho em volta
        p.setBrush(radial(cx, cy, r * 1.7, purple((175, 130, 255), (55 + 120 * lvl) / 255 * 0.6), s0=0.55))
        p.drawEllipse(QPointF(cx, cy), r * 1.7, r * 1.7)

        # corpo de vidro escuro
        body = QRadialGradient(QPointF(cx - r * 0.3, cy - r * 0.35), r * 1.5)
        body.setColorAt(0, QColor(45, 25, 90, 242)); body.setColorAt(1, QColor(8, 3, 20, 247))
        p.fillPath(shape, body)

        # aurora roxa dentro
        p.save()
        p.setClipPath(shape)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        pal = [(150, 90, 255), (110, 40, 200), (200, 120, 255), (70, 30, 160)]
        for col, (size, speed, ph) in zip(pal, ((0.62, 0.9, 0.3), (0.55, 1.25, 1.9),
                                               (0.48, 0.75, 3.7), (0.42, 1.1, 5.1))):
            bx = cx + r * 0.42 * math.sin(t * speed * 0.7 + ph) * (1 + 0.3 * lvl)
            by = cy + r * 0.38 * math.cos(t * speed * 0.9 + ph * 1.3) * (1 + 0.3 * lvl)
            rad = r * (size + 0.22 * lvl)
            p.setBrush(radial(bx, by, rad, purple(col, 0.18 if asleep else 0.32 + 0.4 * lvl)))
            p.drawEllipse(QPointF(bx, by), rad, rad)
        p.restore()

        # reflexo do vidro
        p.save()
        p.translate(cx - r * 0.1, cy - r * 0.69); p.rotate(-18)
        hg = QLinearGradient(QPointF(0, -r * 0.19), QPointF(0, r * 0.19))
        hg.setColorAt(0, QColor(255, 255, 255, 77)); hg.setColorAt(0.6, QColor(255, 255, 255, 10))
        hg.setColorAt(1, QColor(255, 255, 255, 0))
        p.setBrush(hg); p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(0, 0), r * 0.45, r * 0.19)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 41), 1.2)); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(shape)
        p.setPen(Qt.PenStyle.NoPen)

        # olhos
        if now > self._next_blink and not asleep:
            self._blink_until = now + 0.14
            self._next_blink = now + random.uniform(2.5, 6.0)
        blink = 0.0 if now < self._blink_until else 1.0
        self._eye += ((0.08 if asleep else 1.0) - self._eye) * 0.08
        eh = max(1.5 * k, 10 * k * self._eye * blink)
        bright = 0.55 + lvl * 0.45
        for dx, sgn in ((-30, 1), (30, -1)):
            p.save()
            p.translate(cx + dx * k, cy - 8 * k); p.rotate(math.degrees(-sgn * 0.22))
            p.setBrush(radial(0, 0, 40 * k, purple((200, 140, 255), 0.5 * bright * self._eye),
                              purple((120, 40, 220), 0.0)))
            p.drawEllipse(QPointF(0, 0), 40 * k, 40 * k)
            p.setBrush(purple((170, 90, 255), bright))
            p.drawEllipse(QPointF(0, 0), 16 * k, eh / 2 + 2 * k)
            p.setBrush(purple((235, 215, 255), bright * max(self._eye, 0.3)))
            p.drawEllipse(QPointF(0, 0), 16 * k, eh / 2)
            p.restore()

        # dormindo: zz subindo
        if asleep and not self.compact:
            p.setPen(purple((200, 170, 255), 0.5))
            f = QFont(); f.setPixelSize(max(10, int(14 * k))); p.setFont(f)
            p.drawText(QPointF(cx + 70 * k, cy - 70 * k - (t * 20 * k) % (30 * k)), "z")
            p.drawText(QPointF(cx + 85 * k, cy - 90 * k - (t * 20 * k + 15 * k) % (30 * k)), "z")

    def _project(self, P, cx, cy, R):
        persp = 3.4 / (3.4 - P[..., 2])
        return cx + P[..., 0] * R * persp, cy - P[..., 1] * R * persp

    def _paint_mesh(self, p, cx, cy, R, yaw, pitch, color, t):
        m = self.model
        P = _rotate(m.posed(self._open), yaw, pitch)
        X, Y = self._project(P, cx, cy, R)
        Z = P[..., 2]

        # linhas (latitudes e longitudes) só na parte visível
        lines_front, lines_back = [], []
        rows, cols = m.rows, m.cols
        for i in range(rows):
            for j in range(cols):
                j2 = (j + 1) % cols
                seg = QLineF(X[i, j], Y[i, j], X[i, j2], Y[i, j2])
                (lines_front if Z[i, j] + Z[i, j2] > 0 else lines_back).append(seg)
                if i + 1 < rows and j % 2 == 0:
                    seg = QLineF(X[i, j], Y[i, j], X[i + 1, j], Y[i + 1, j])
                    (lines_front if Z[i, j] + Z[i + 1, j] > 0 else lines_back).append(seg)

        back = QColor(color); back.setAlpha(18)
        p.setPen(QPen(back, 0.7)); p.drawLines(lines_back)
        front = QColor(color); front.setAlpha(70)
        p.setPen(QPen(front, 0.8)); p.drawLines(lines_front)

        # pontos brilhantes, com uma faixa de "scan" passando
        scan_y = math.sin(t * 0.9) * 1.1
        near = np.abs(P[..., 1] - scan_y) < 0.07
        vis = Z > 0.05
        pts_dim = [QPointF(a, b) for a, b in zip(X[vis & ~near], Y[vis & ~near])]
        pts_hot = [QPointF(a, b) for a, b in zip(X[vis & near], Y[vis & near])]
        dot = QColor(color).lighter(130); dot.setAlpha(170)
        p.setPen(QPen(dot, 1.6, cap=Qt.PenCapStyle.RoundCap)); p.drawPoints(QPolygonF(pts_dim))
        p.setPen(QPen(QColor(255, 255, 255, 230), 2.2, cap=Qt.PenCapStyle.RoundCap))
        p.drawPoints(QPolygonF(pts_hot))

        # olhos (com piscada)
        now = time.monotonic()
        if now > self._next_blink:
            self._blink_until = now + 0.13
            self._next_blink = now + random.uniform(2.5, 6.0)
        blink = 0.12 if now < self._blink_until else 1.0
        eyes = _rotate(np.array(m.eyes), yaw, pitch)
        ex, ey = self._project(eyes, cx, cy, R)
        for k in range(2):
            if eyes[k, 2] <= 0:
                continue
            g = QRadialGradient(QPointF(ex[k], ey[k]), R * 0.08)
            c = QColor(color).lighter(140); c.setAlpha(220)
            g.setColorAt(0, c); g.setColorAt(1, QColor(0, 0, 0, 0))
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(g)
            p.drawEllipse(QPointF(ex[k], ey[k]), R * 0.08, R * 0.05 * blink)
            p.setBrush(QColor(255, 255, 255, 220))
            p.drawEllipse(QPointF(ex[k], ey[k]), R * 0.03, R * 0.022 * blink)

        # boca
        mouth = _rotate(np.array([m.mouth]), yaw, pitch)[0]
        if mouth[2] > 0:
            mx, my = self._project(mouth[None, :], cx, cy, R)
            mx, my = float(mx[0]), float(my[0]) + self._open * R * 0.06
            mw = R * 0.21 * (1 - 0.15 * self._open)
            mh = R * (0.012 + 0.11 * self._open)
            p.setBrush(QColor(0, 8, 16, 200))
            rim = QColor(color).lighter(150); rim.setAlpha(230)
            p.setPen(QPen(rim, 1.4))
            p.drawEllipse(QPointF(mx, my), mw, mh)

    def _paint_rings(self, p, cx, cy, R, t, color):
        lvl = max(self._open, self._in)
        c = QColor(color)
        c.setAlpha(45); p.setPen(QPen(c, 1)); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), R * 1.42, R * 1.42)
        p.drawEllipse(QPointF(cx, cy), R * 1.78, R * 1.78)

        # arcos girando
        for k, (rad, speed, span, width, alpha) in enumerate(
                ((1.52, 22, 70, 2.2, 190), (1.52, 22, 40, 2.2, 120),
                 (1.66, -14, 110, 1.2, 140), (1.88, 8, 30, 3.0, 110))):
            c = QColor(color); c.setAlpha(alpha)
            p.setPen(QPen(c, width, cap=Qt.PenCapStyle.RoundCap))
            r = R * rad
            start = (t * speed + k * 140) % 360
            p.drawArc(QRectF(cx - r, cy - r, 2 * r, 2 * r), int(start * 16), int(span * 16))

        # régua de ticks que reage ao áudio
        r0 = R * 1.98
        ticks = []
        for i in range(120):
            a = i / 120 * 2 * math.pi
            wave = 0.5 + 0.5 * math.sin(i * 0.7 + t * 6) * math.sin(i * 0.23 - t * 2.3)
            L = 3 + (5 if i % 10 == 0 else 0) + 22 * lvl * wave
            ca, sa = math.cos(a), math.sin(a)
            ticks.append(QLineF(cx + ca * r0, cy + sa * r0, cx + ca * (r0 + L), cy + sa * (r0 + L)))
        c = QColor(color); c.setAlpha(110)
        p.setPen(QPen(c, 1.2)); p.drawLines(ticks)

    def _paint_labels(self, p, w, h, color):
        f = QFont(theme.MONO, 9)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.6)
        p.setFont(f)
        c = QColor(color); c.setAlpha(200)
        dim = QColor(255, 255, 255, 110)
        pad = 14
        p.setPen(c)
        p.drawText(QPointF(pad, pad + 10), f"● {theme.STATE_LABEL.get(self.state, self.state.upper())}")
        p.setPen(dim)
        right = [f"{k} {v}" for k, v in self.info.items()]
        for i, line in enumerate(right):
            tw = p.fontMetrics().horizontalAdvance(line)
            p.drawText(QPointF(w - pad - tw, pad + 10 + i * 15), line)
        # cantoneiras do HUD
        c.setAlpha(120); p.setPen(QPen(c, 1.4))
        L = 16
        for x, y, dx, dy in ((4, 4, 1, 1), (w - 4, 4, -1, 1), (4, h - 4, 1, -1), (w - 4, h - 4, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + dx * L, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + dy * L))
