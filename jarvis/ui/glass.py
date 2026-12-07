"""Desfoque real do macOS (NSVisualEffectView) por trás das janelas Qt sem borda.

É o que dá o efeito "liquid glass": o que está atrás da janela aparece borrado.
Se algo falhar (outro sistema, PyObjC ausente), devolve False e a janela
pinta um fundo mais opaco no lugar.
"""
from __future__ import annotations

import sys


def _mask_image(radius: float, inset: float = 0.0):
    from AppKit import NSBezierPath, NSColor, NSImage
    from Foundation import NSEdgeInsetsMake, NSInsetRect, NSMakeSize

    r = max(1.0, float(radius))
    m = max(0.0, float(inset))
    size = r * 2 + 1 + 2 * m

    def draw(rect):
        NSColor.blackColor().set()
        NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSInsetRect(rect, m, m), r, r).fill()
        return True

    img = NSImage.imageWithSize_flipped_drawingHandler_(NSMakeSize(size, size), False, draw)
    img.setCapInsets_(NSEdgeInsetsMake(r + m, r + m, r + m, r + m))
    img.setResizingMode_(1)  # stretch
    return img


def apply_glass(widget, radius: float, material: int = 13, inset: float = 0.0) -> bool:
    """material 13 = HUD window (escuro e translúcido)."""
    if sys.platform != "darwin":
        return False
    from PyQt6.QtGui import QGuiApplication
    if QGuiApplication.platformName() != "cocoa":
        return False  # ex.: modo offscreen, sem NSView de verdade
    try:
        import objc
        from AppKit import (NSColor, NSViewHeightSizable, NSViewWidthSizable,
                            NSVisualEffectView, NSWindowBelow)

        view = objc.objc_object(c_void_p=int(widget.winId()))
        window = view.window()
        frame_view = view.superview()
        if window is None or frame_view is None:
            return False
        window.setOpaque_(False)
        window.setBackgroundColor_(NSColor.clearColor())
        fx = NSVisualEffectView.alloc().initWithFrame_(frame_view.bounds())
        fx.setAutoresizingMask_(NSViewWidthSizable | NSViewHeightSizable)
        fx.setBlendingMode_(0)   # atrás da janela
        fx.setState_(1)          # sempre ativo
        fx.setMaterial_(material)
        fx.setMaskImage_(_mask_image(radius, inset))
        frame_view.addSubview_positioned_relativeTo_(fx, NSWindowBelow, view)
        window.setHasShadow_(True)
        window.invalidateShadow()
        widget._glass_fx = fx
        return True
    except Exception as e:  # pragma: no cover - depende do sistema
        print(f"[jarvis] glass indisponível: {e}")
        return False


def set_radius(widget, radius: float, inset: float = 0.0) -> None:
    fx = getattr(widget, "_glass_fx", None)
    if fx is not None:
        try:
            fx.setMaskImage_(_mask_image(radius, inset))
            fx.window().invalidateShadow()
        except Exception:
            pass
