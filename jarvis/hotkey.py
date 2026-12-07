"""Atalhos de teclado GLOBAIS (funcionam com qualquer app na frente), via Carbon RegisterEventHotKey.

Não precisa de permissão de Acessibilidade e o atalho não "vaza" para o app da frente.

    from jarvis import hotkey
    hotkey.register("alt+space", minha_funcao)   # chamada na thread principal (Qt)
"""
from __future__ import annotations

import ctypes

_KEYS = {"space": 0x31, "return": 0x24, "tab": 0x30, "escape": 0x35,
         **{c: k for c, k in zip("asdfhgzxcv", (0, 1, 2, 3, 4, 5, 6, 7, 8, 9))},
         "b": 0x0B, "q": 0x0C, "w": 0x0D, "e": 0x0E, "r": 0x0F, "y": 0x10, "t": 0x11,
         "1": 0x12, "2": 0x13, "3": 0x14, "4": 0x15, "5": 0x17, "6": 0x16, "7": 0x1A, "8": 0x1C,
         "9": 0x19, "0": 0x1D,
         "o": 0x1F, "u": 0x20, "i": 0x22, "p": 0x23, "l": 0x25, "j": 0x26, "k": 0x28, "n": 0x2D, "m": 0x2E}
_MODS = {"cmd": 0x0100, "shift": 0x0200, "alt": 0x0800, "option": 0x0800, "ctrl": 0x1000, "control": 0x1000}


def _fourcc(s: str) -> int:
    return int.from_bytes(s.encode(), "big")


class _HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _TypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
_carbon = None
_installed = False
_handler_ref = None          # o callback C precisa continuar vivo
_callbacks: dict[int, callable] = {}
_refs: dict[int, ctypes.c_void_p] = {}


def _lib():
    global _carbon
    if _carbon is None:
        c = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        c.GetApplicationEventTarget.restype = ctypes.c_void_p
        c.InstallEventHandler.argtypes = [ctypes.c_void_p, _HANDLER, ctypes.c_uint32, ctypes.POINTER(_TypeSpec),
                                          ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        c.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, _HotKeyID, ctypes.c_void_p,
                                          ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        c.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
        c.GetEventParameter.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                        ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
        _carbon = c
    return _carbon


def _on_event(_call, event, _data) -> int:
    hk = _HotKeyID()
    _lib().GetEventParameter(event, _fourcc("----"), _fourcc("hkid"), None, ctypes.sizeof(hk), None,
                             ctypes.byref(hk))
    fn = _callbacks.get(hk.id)
    if fn:
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, fn)   # sai do callback do Carbon antes de rodar o código
    return 0


def parse(combo: str) -> tuple[int, int]:
    parts = [p.strip().lower() for p in combo.replace("⌥", "alt+").replace("⌘", "cmd+").replace("⌃", "ctrl+")
             .replace("⇧", "shift+").split("+") if p.strip()]
    mods = sum(_MODS[p] for p in parts[:-1])
    return _KEYS[parts[-1]], mods


def register(combo: str, fn) -> bool:
    """Registra o atalho. Devolve False se não deu (combinação inválida ou já usada por outro app)."""
    global _installed, _handler_ref
    try:
        key, mods = parse(combo)
        c = _lib()
        if not _installed:
            _handler_ref = _HANDLER(_on_event)
            spec = _TypeSpec(_fourcc("keyb"), 5)   # kEventClassKeyboard / kEventHotKeyPressed
            c.InstallEventHandler(c.GetApplicationEventTarget(), _handler_ref, 1, ctypes.byref(spec), None, None)
            _installed = True
        hid = len(_callbacks) + 1
        ref = ctypes.c_void_p()
        err = c.RegisterEventHotKey(key, mods, _HotKeyID(_fourcc("JRVS"), hid), c.GetApplicationEventTarget(),
                                    0, ctypes.byref(ref))
        if err != 0:
            return False
        _callbacks[hid], _refs[hid] = fn, ref
        return True
    except Exception:
        return False


def unregister_all() -> None:
    if _carbon is None:
        return
    for ref in _refs.values():
        try:
            _carbon.UnregisterEventHotKey(ref)
        except Exception:
            pass
    _refs.clear(); _callbacks.clear()
