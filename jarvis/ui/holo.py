"""Holograma de cabeça humana (estilo low-poly sombreado), desenhado com QPainter.

O rosto usa a malha canônica do MediaPipe (assets/face_model.obj, Apache-2.0):
anatomia real de olhos, nariz, lábios e maçãs. Em volta dela este módulo gera
o crânio (varrendo a borda do rosto para trás sobre um elipsoide) e o pescoço.

Renderização: triângulos com sombreamento chapado + brilho de borda (fresnel),
ordenados por profundidade, com descarte de faces de costas. A mandíbula gira
com o volume da fala; olhos têm íris, seguem o cursor e piscam.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF, QRadialGradient

ASSET = Path(__file__).resolve().parents[2] / "assets" / "face_model.obj"

EYE_L = [33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246]
EYE_R = [263, 249, 390, 373, 374, 380, 381, 382, 362, 398, 384, 385, 386, 387, 388, 466]
LIPS_IN = [78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308, 415, 310, 311, 312, 13, 82, 81, 80, 191]
BROW_L = [70, 63, 105, 66, 107]
BROW_R = [300, 293, 334, 296, 336]

LIGHT = np.array([-0.45, 0.55, 0.70])
LIGHT = LIGHT / np.linalg.norm(LIGHT)
LEVELS = 40


def _load_obj(path: Path):
    V, F = [], []
    for line in path.read_text().splitlines():
        if line.startswith("v "):
            V.append([float(x) for x in line.split()[1:4]])
        elif line.startswith("f "):
            F.append([int(x.split("/")[0]) - 1 for x in line.split()[1:4]])
    return np.array(V, float), np.array(F, int)


def _border_loop(F) -> list[int]:
    count = Counter()
    for a, b, c in F:
        for e in ((a, b), (b, c), (c, a)):
            count[tuple(sorted(e))] += 1
    adj = defaultdict(list)
    for (a, b), n in count.items():
        if n == 1:
            adj[a].append(b)
            adj[b].append(a)
    start = next(iter(adj))
    loop, prev, cur = [start], None, start
    while True:
        nxt = [v for v in adj[cur] if v != prev and v != start and v not in loop]
        if not nxt:
            break
        prev, cur = cur, nxt[0]
        loop.append(cur)
    return loop


def _slerp(a, b, t):
    d = float(np.clip(np.dot(a, b), -1, 1))
    om = math.acos(d)
    if om < 1e-5:
        return a
    return (math.sin((1 - t) * om) * a + math.sin(t * om) * b) / math.sin(om)


def _smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


class HoloHead:
    def __init__(self):
        V, F = _load_obj(ASSET)
        n_face = len(V)
        verts = [v for v in V]
        faces = [tuple(f) for f in F]

        # ── crânio: varre a borda do rosto para trás sobre um elipsoide
        border = _border_loop(F)
        c = np.array([0.0, 1.2, -1.6])
        R = np.array([7.7, 10.6, 9.0])
        pole = np.array([0.0, 0.30, -1.0]); pole /= np.linalg.norm(pole)
        rings = 7

        def ell(u):
            return c + R * u

        prev_ring = border
        for k in range(1, rings + 1):
            t = k / (rings + 1)
            ring = []
            for b in border:
                pb = V[b]
                u0 = (pb - c) / R
                u0 /= np.linalg.norm(u0)
                u = _slerp(u0, pole, t)
                u /= np.linalg.norm(u)
                p = ell(u) * 1.0 + (pb - ell(u0)) * (1 - t) ** 3
                verts.append(p)
                ring.append(len(verts) - 1)
            m = len(border)
            for i in range(m):
                a, b2 = prev_ring[i], prev_ring[(i + 1) % m]
                d, e = ring[i], ring[(i + 1) % m]
                faces += [(a, b2, e), (a, e, d)]
            prev_ring = ring
        verts.append(ell(pole))
        tip = len(verts) - 1
        m = len(border)
        for i in range(m):
            faces.append((prev_ring[i], prev_ring[(i + 1) % m], tip))

        # ── pescoço
        seg, nrings = 16, 5
        neck_top, neck_bot = -5.0, -12.0
        neck_rings = []
        for k in range(nrings):
            y = neck_top + (neck_bot - neck_top) * k / (nrings - 1)
            flare = 1.0 + 0.10 * (k / (nrings - 1)) ** 2
            ring = []
            for j in range(seg):
                a = 2 * math.pi * j / seg
                verts.append(np.array([4.1 * flare * math.sin(a), y, -2.4 + 3.9 * flare * math.cos(a)]))
                ring.append(len(verts) - 1)
            neck_rings.append(ring)
        self.neck_start = None
        neck_faces_from = len(faces)
        for k in range(nrings - 1):
            r0, r1 = neck_rings[k], neck_rings[k + 1]
            for j in range(seg):
                a, b2 = r0[j], r0[(j + 1) % seg]
                d, e = r1[j], r1[(j + 1) % seg]
                faces += [(a, d, e), (a, e, b2)]

        P = np.array(verts)
        Fa = np.array(faces)
        # orienta para fora as faces geradas (crânio + pescoço)
        tri = P[Fa]
        nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        cen = tri.mean(1)
        ref = np.where(np.arange(len(Fa))[:, None] >= neck_faces_from,
                       np.stack([np.zeros(len(Fa)), cen[:, 1], np.full(len(Fa), -2.6)], 1), c)
        flip = (np.einsum("ij,ij->i", nrm, cen - ref) < 0) & (np.arange(len(Fa)) >= len(F))
        Fa[flip] = Fa[flip][:, ::-1]

        # normaliza: altura total ~2.4, centro no meio do rosto
        P[:, 1] -= 0.5
        s = 1.0 / 9.6
        P *= s
        self.P0 = P
        self.F = Fa
        self.n_face = n_face
        self.neck_from = neck_faces_from
        self.ymin = P[:, 1].min()
        # quanto cada face do pescoço desbota (some embaixo)
        cen_y = P[Fa].max(1)[:, 1]
        self.fade = np.where(np.arange(len(Fa)) >= neck_faces_from,
                             np.clip((cen_y - self.ymin) / 0.55, 0, 1) ** 0.8, 1.0)

        # mandíbula: pesos por vértice
        y_mouth = (P[13, 1] + P[14, 1]) / 2
        H = np.ptp(P[:n_face, 1])
        W = np.ptp(P[:n_face, 0])
        w = _smooth((y_mouth - P[:, 1]) / (0.035 * H))
        w *= np.exp(-(P[:, 0] / (0.40 * W)) ** 2)
        w *= _smooth((P[:, 2] - (-0.05)) / 0.35)
        w[n_face:] *= 0.6
        self.jaw_w = w
        self.pivot = np.array([0.0, P[33, 1] - 0.06, -0.15])

    def posed(self, jaw_open: float):
        P = self.P0.copy()
        if jaw_open > 0.002:
            a = jaw_open * 0.30 * self.jaw_w
            y = P[:, 1] - self.pivot[1]
            z = P[:, 2] - self.pivot[2]
            ca, sa = np.cos(a), np.sin(a)
            P[:, 1] = self.pivot[1] + y * ca - z * sa
            P[:, 2] = self.pivot[2] + y * sa + z * ca
        return P


def _rot(P, yaw, pitch, roll=0.0):
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    x, y, z = P[..., 0], P[..., 1], P[..., 2]
    x2 = x * cy + z * sy
    z2 = -x * sy + z * cy
    y3 = y * cp - z2 * sp
    z3 = y * sp + z2 * cp
    if roll:
        cr, sr = math.cos(roll), math.sin(roll)
        x2, y3 = x2 * cr - y3 * sr, x2 * sr + y3 * cr
    return np.stack([x2, y3, z3], -1)


class HoloRenderer:
    """Desenha um HoloHead. Cache de pincéis por cor para ficar leve."""

    def __init__(self):
        self.head = _shared_head()
        self._color_key = None
        self._brushes = []

    def _build_brushes(self, color: QColor):
        key = (color.red(), color.green(), color.blue())
        if key == self._color_key:
            return
        self._color_key = key
        dark = np.array([1, 6, 12], float)
        base = np.array([color.red(), color.green(), color.blue()], float)
        lite = np.minimum(255, base * 0.95 + 25)
        self._brushes = []
        for fade in range(5):
            row = []
            for lv in range(LEVELS):
                f = (lv / (LEVELS - 1)) ** 1.35
                rgb = dark + (lite - dark) * f
                row.append(QBrush(QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]), int(255 * fade / 4))))
            self._brushes.append(row)

    def paint(self, p: QPainter, cx: float, cy: float, size: float, color: QColor,
              yaw: float, pitch: float, jaw: float, blink: float, gaze=(0.0, 0.0), roll=0.0):
        h = self.head
        self._build_brushes(color)
        P = _rot(h.posed(jaw), yaw, pitch, roll)
        cam = 4.2
        persp = cam / (cam - P[:, 2])
        X = cx + P[:, 0] * size * persp
        Y = cy - P[:, 1] * size * persp

        tri = P[h.F]
        nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-9
        vis = nrm[:, 2] > 0.0
        diffuse = np.clip(nrm @ LIGHT, 0, 1)
        rim = (1 - np.clip(nrm[:, 2], 0, 1)) ** 2.2
        shade = np.clip(0.10 + 0.55 * diffuse + 0.70 * rim, 0, 1)
        level = (shade * (LEVELS - 1)).astype(int)
        fade = np.clip((h.fade * 4).round().astype(int), 0, 4)
        depth = tri[:, :, 2].mean(1)
        idx = np.nonzero(vis & (fade > 0))[0]
        idx = idx[np.argsort(depth[idx])]

        F = h.F
        brushes = self._brushes
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        edge = QColor(color).lighter(140)
        edge.setAlpha(60)
        p.setPen(QPen(edge, 0))
        pts = [QPointF(x, y) for x, y in zip(X.tolist(), Y.tolist())]
        lv, fd = level.tolist(), fade.tolist()
        last = None
        for i, (a, b, c) in zip(idx.tolist(), F[idx].tolist()):
            br = brushes[fd[i]][lv[i]]
            if br is not last:
                p.setBrush(br)
                last = br
            p.drawPolygon(QPolygonF((pts[a], pts[b], pts[c])))
        p.restore()
        # olhos
        for ring in (EYE_L, EYE_R):
            pts = np.stack([X[ring], Y[ring]], 1)
            if P[ring, 2].mean() < 0.05:
                continue
            mid = pts.mean(0)
            eye_w = np.ptp(pts[:, 0])
            lid = pts.copy()
            lid[:, 1] = mid[1] + (pts[:, 1] - mid[1]) * blink
            poly = QPolygonF([QPointF(x, y) for x, y in lid])
            p.setPen(QPen(QColor(color).lighter(160), 0.9))
            p.setBrush(QColor(0, 6, 14, 235))
            p.drawPolygon(poly)
            if blink > 0.25:
                p.save()
                from PyQt6.QtGui import QPainterPath
                clip = QPainterPath(); clip.addPolygon(poly)
                p.setClipPath(clip)
                ix = mid[0] + gaze[0] * eye_w * 0.22
                iy = mid[1] + gaze[1] * eye_w * 0.10
                r = eye_w * 0.26
                g = QRadialGradient(QPointF(ix, iy), r)
                g.setColorAt(0, QColor(color).lighter(170))
                g.setColorAt(0.55, QColor(color))
                g.setColorAt(1, QColor(color.red(), color.green(), color.blue(), 0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(g)
                p.drawEllipse(QPointF(ix, iy), r, r)
                p.setBrush(QColor(0, 10, 20, 230))
                p.drawEllipse(QPointF(ix, iy), r * 0.30, r * 0.30)
                p.setBrush(QColor(255, 255, 255, 200))
                p.drawEllipse(QPointF(ix - r * 0.25, iy - r * 0.25), r * 0.12, r * 0.12)
                p.restore()

        # boca aberta
        if jaw > 0.04 and P[LIPS_IN, 2].mean() > 0:
            poly = QPolygonF([QPointF(X[i], Y[i]) for i in LIPS_IN])
            p.setPen(QPen(QColor(color).lighter(170), 1.0))
            p.setBrush(QColor(0, 4, 10, 240))
            p.drawPolygon(poly)

        # sobrancelhas (linhas de luz)
        p.setBrush(Qt.BrushStyle.NoBrush)
        bc = QColor(color).lighter(160); bc.setAlpha(70)
        p.setPen(QPen(bc, 1.2, cap=Qt.PenCapStyle.RoundCap))
        for ring in (BROW_L, BROW_R):
            if P[ring, 2].mean() > 0:
                p.drawPolyline(QPolygonF([QPointF(X[i], Y[i]) for i in ring]))


_HEAD = None


def _shared_head() -> HoloHead:
    global _HEAD
    if _HEAD is None:
        _HEAD = HoloHead()
    return _HEAD
