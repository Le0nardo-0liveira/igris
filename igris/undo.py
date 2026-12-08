"""Pilha de desfazer: cada ação que muda algo registra como voltar atrás."""
from __future__ import annotations

import threading
from typing import Callable

_stack: list[tuple[str, Callable[[], object]]] = []
_lock = threading.Lock()


def push(description: str, revert: Callable[[], object]) -> None:
    with _lock:
        _stack.append((description, revert))
        del _stack[:-50]


def undo() -> dict:
    with _lock:
        if not _stack:
            return {"status": "nada para desfazer"}
        description, revert = _stack.pop()
    revert()
    return {"status": "desfeito", "acao": description}
