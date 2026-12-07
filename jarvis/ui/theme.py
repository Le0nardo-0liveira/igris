"""Visual: liquid glass + HUD futurista, no estilo Apple."""
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen

ACCENT = QColor(175, 130, 255)     # violeta (tema roxo de teste)
ACCENT2 = QColor(255, 138, 216)     # rosa
TEXT = QColor(244, 246, 250)
SUBTEXT = QColor(215, 200, 255, 150)
GLASS = (205, 185, 255)             # vidro lilás
MUTED = QColor(140, 125, 176)       # azul-aço para estados apagados (mudo, gestos off)
DANGER = QColor(255, 95, 87)
WARN = QColor(255, 190, 40)
MONO = "Menlo"

STATE_COLOR = {
    "online": ACCENT,
    "falando": QColor(205, 185, 255),
    "processando": QColor(205, 185, 255),
    "mudo": QColor(140, 125, 176),
    "conectando": WARN,
    "offline": DANGER,
    "sem_chave": QColor(255, 159, 10),
    "dormindo": QColor(120, 100, 160),
}
STATE_LABEL = {
    "online": "OUVINDO",
    "falando": "FALANDO",
    "processando": "PROCESSANDO",
    "mudo": "MUDO",
    "conectando": "CONECTANDO",
    "offline": "OFFLINE",
    "sem_chave": "SEM CHAVE API",
    "dormindo": "DIGA “HEY JARVIS”",
}


def set_accent(hex_color: str) -> None:
    """Troca a cor de destaque em todo lugar (os QColor são alterados no lugar)."""
    c = QColor(hex_color)
    if not c.isValid():
        return
    ACCENT.setRgb(c.red(), c.green(), c.blue())
    STATE_COLOR["falando"].setRgb(*[min(255, int(v * 0.6 + 255 * 0.4)) for v in (c.red(), c.green(), c.blue())])


_SQ_CACHE: dict = {}


def squircle(rect, r: float) -> QPainterPath:
    """Retângulo com cantos contínuos (curvatura G2, estilo Apple), não o arco circular comum.

    Cada canto é um pedaço de superelipse (|x|^n + |y|^n = 1, n≈4) que começa 1,5×r antes,
    então a curva entra na reta sem "degrau" de curvatura. Pílulas (r ≥ metade da altura)
    continuam com o arredondado normal, que já é o formato certo para elas."""
    rect = QRectF(rect)
    w, h = rect.width(), rect.height()
    if r <= 0 or w <= 0 or h <= 0:
        path = QPainterPath(); path.addRect(rect)
        return path
    if r >= min(w, h) / 2 - 0.5:
        path = QPainterPath(); path.addRoundedRect(rect, r, r)
        return path
    key = (round(w, 1), round(h, 1), round(r, 1))
    base = _SQ_CACHE.get(key)
    if base is None:
        import math
        R = min(r * 1.5, w / 2, h / 2)
        e = 2 / 4.0
        pts = []
        for cx, cy, a0 in ((w - R, R, -90), (w - R, h - R, 0), (R, h - R, 90), (R, R, 180)):
            for i in range(17):
                t = math.radians(a0 + i * 90 / 16)
                c, s = math.cos(t), math.sin(t)
                pts.append((cx + R * math.copysign(abs(c) ** e, c), cy + R * math.copysign(abs(s) ** e, s)))
        base = QPainterPath()
        base.moveTo(*pts[0])
        for x, y in pts[1:]:
            base.lineTo(x, y)
        base.closeSubpath()
        if len(_SQ_CACHE) > 400:
            _SQ_CACHE.clear()
        _SQ_CACHE[key] = base
    return base.translated(rect.left(), rect.top())


def rounded(rect: QRectF, r: float) -> QPainterPath:
    return squircle(rect, r)


def paint_glass(p: QPainter, rect, radius: float, tint: QColor | None = None,
                strength: float = 1.0, ellipse: bool = False) -> None:
    """Uma camada de vidro: tinta translúcida + brilho especular + borda luminosa."""
    rect = QRectF(rect)
    if ellipse:
        path = QPainterPath(); path.addEllipse(rect)
    else:
        path = squircle(rect, radius)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillPath(path, tint if tint is not None else QColor(*GLASS, int(16 * strength)))

    sheen = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    sheen.setColorAt(0.0, QColor(*GLASS, int(38 * strength)))
    sheen.setColorAt(0.28, QColor(*GLASS, int(8 * strength)))
    sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.fillPath(path, sheen)

    rim = QLinearGradient(rect.topLeft(), rect.bottomRight())
    rim.setColorAt(0.0, QColor(*GLASS, int(130 * strength)))
    rim.setColorAt(0.45, QColor(*GLASS, int(20 * strength)))
    rim.setColorAt(1.0, QColor(*GLASS, int(70 * strength)))
    p.setPen(QPen(QBrush(rim), 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    inner = rect.adjusted(0.5, 0.5, -0.5, -0.5)
    if ellipse:
        p.drawEllipse(inner)
    else:
        p.drawPath(squircle(inner, radius))
    p.restore()


def build_qss() -> str:
    a = f"{ACCENT.red()},{ACCENT.green()},{ACCENT.blue()}"
    return f"""
QWidget {{ color: rgb(244,246,250); font-size: 13px; }}
QLabel#sub {{ color: rgba(215,200,255,150); }}
QLabel#section {{ color: rgba(215,200,255,135); font-family: {MONO}; font-size: 10px; letter-spacing: 2px; }}
QLineEdit, QComboBox {{
    background: rgba(205,185,255,0.07);
    border: 1px solid rgba(205,185,255,0.14);
    border-radius: 12px; padding: 8px 12px;
    selection-background-color: rgba({a},0.45);
}}
QLineEdit:focus, QComboBox:focus {{ border: 1px solid rgba({a},0.75); background: rgba(205,185,255,0.10); }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: rgb(26,16,48); border: 1px solid rgba(205,185,255,0.15);
    border-radius: 10px; selection-background-color: rgba({a},0.35); padding: 4px;
}}
QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{ width: 34px; height: 20px; border-radius: 10px;
    background: rgba(205,185,255,0.14); border: 1px solid rgba(205,185,255,0.18); }}
QCheckBox::indicator:checked {{ background: rgba({a},0.85); border: 1px solid rgba(215,195,255,0.9); }}
QPushButton {{
    background: rgba(205,185,255,0.09); border: 1px solid rgba(205,185,255,0.16);
    border-radius: 12px; padding: 8px 16px;
}}
QPushButton:hover {{ background: rgba(205,185,255,0.16); }}
QPushButton#primary {{ background: rgba({a},0.85); color: rgb(20,10,36); border: 1px solid rgba(190,240,255,0.9); font-weight: 600; }}
QPushButton#primary:hover {{ background: rgba(190,165,255,0.95); }}
QPushButton#danger {{ color: rgb(255,120,110); }}
QPlainTextEdit {{ background: rgba(205,185,255,0.07); border: 1px solid rgba(205,185,255,0.14); border-radius: 12px; padding: 6px 8px; }}
QPlainTextEdit:focus {{ border: 1px solid rgba({a},0.75); }}
QSlider::groove:horizontal {{ height: 4px; background: rgba(205,185,255,0.15); border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: rgba({a},0.85); border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 18px; height: 18px; margin: -8px 0; border-radius: 9px;
    background: rgb(245,247,250); border: 1px solid rgba(0,0,0,0.25); }}
QSplitter::handle {{ background: transparent; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px 1px; }}
QScrollBar::handle:vertical {{ background: rgba(205,185,255,0.18); border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: rgba(205,185,255,0.30); }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QToolTip {{ background: rgb(26,16,48); color: white; border: 1px solid rgba(205,185,255,0.2); border-radius: 6px; padding: 4px 8px; }}
QMenu {{ background: rgb(26,16,48); border: 1px solid rgba(205,185,255,0.15); border-radius: 10px; padding: 5px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: rgba({a},0.35); }}
"""


QSS = build_qss()
