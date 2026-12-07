"""Quadro: área acima do chat onde aparecem imagens, cartões de informação, código etc.

Qualquer skill ou plugin pode mostrar algo:
    from jarvis import board
    board.show("Clima em SP", "**22°C** · garoa", image="/caminho/foto.png")
"""
from __future__ import annotations

import time


def show(title: str, text: str = "", image: str | None = None, kind: str = "info",
         data: dict | None = None) -> None:
    """`data` (opcional) deixa o quadro e a ilha desenharem um cartão rico:
    kind="weather" ou kind="news" (veja jarvis/ui/cards.py). `text` continua sendo
    o resumo usado no Telegram e no painel web."""
    from . import channel
    remote = channel.get("board")
    if remote is not None:  # pedido do Telegram: manda o cartão também para o celular
        try:
            remote(title, text, image)
        except Exception:
            pass
    from .bus import bus
    bus.board.emit({"title": title, "text": text, "image": image, "kind": kind, "data": data, "time": time.time()})
