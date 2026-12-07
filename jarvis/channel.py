"""De onde veio o pedido atual (voz no Mac ou Telegram), por thread.

Usado para mandar a confirmação e o quadro para o lugar certo: quem pediu pelo
celular confirma pelo celular.
"""
from __future__ import annotations

import threading

_local = threading.local()


def current() -> str:
    return getattr(_local, "name", "voz")


def get(attr: str, default=None):
    return getattr(_local, attr, default)


class use:
    """with channel.use("telegram", confirm=fn, board=fn): ..."""

    def __init__(self, name: str, **hooks):
        self.name, self.hooks = name, hooks

    def __enter__(self):
        self._old = dict(_local.__dict__)
        _local.name = self.name
        for k, v in self.hooks.items():
            setattr(_local, k, v)
        return self

    def __exit__(self, *_):
        _local.__dict__.clear()
        _local.__dict__.update(self._old)
