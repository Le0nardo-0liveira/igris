"""Confirmação de ações sensíveis.

A ferramenta fica parada até VOCÊ apertar Confirmar/Cancelar na tela.
O modelo não tem como confirmar sozinho.
"""
from __future__ import annotations

import threading
from typing import Callable


class Request:
    def __init__(self, text: str):
        self.text = text
        self.result = False
        self.event = threading.Event()

    def answer(self, ok: bool) -> None:
        if not self.event.is_set():
            self.result = ok
            self.event.set()


_handler: Callable[[Request], None] | None = None


def set_handler(fn: Callable[[Request], None]) -> None:
    global _handler
    _handler = fn


def ask(text: str, timeout: float = 90.0) -> bool:
    from . import channel
    remote = channel.get("confirm")
    if remote is not None:  # pedido veio do celular: confirma pelo celular
        return bool(remote(text, timeout))
    if _handler is None:
        return False
    req = Request(text)
    _handler(req)
    req.event.wait(timeout)
    req.answer(False)  # sem resposta a tempo = cancelado
    return req.result
