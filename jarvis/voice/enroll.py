"""Cadastro da voz do dono (usado pelo botão nos Ajustes e pela ferramenta voice_profile)."""
from __future__ import annotations

import threading
import time

import numpy as np

from .. import board, diag, runtime, settings
from .listen import RATE, record

PHRASES = [
    "Jarvis, abre a minha agenda de amanhã e me diz o primeiro compromisso.",
    "Toca uma música calma no Spotify e baixa um pouco o volume, por favor.",
    "Me lembra de estudar às oito da noite e manda um resumo dos meus e-mails.",
]
SECONDS = 6
_busy = threading.Lock()


def _say(text: str) -> None:
    from ..bus import bus
    bus.log.emit(text)


def enroll(progress=None) -> dict:
    """Grava 3 frases (~6 s cada) e salva o perfil. Bloqueante: rode numa thread."""
    eng = runtime.engine
    if not _busy.acquire(blocking=False):
        raise RuntimeError("já estou cadastrando a voz")
    progress = progress or _say
    try:
        from .live import _resolve
        device = _resolve(settings.get("mic_device"), "input")
        if eng is not None:
            eng.enrolling = True
            eng.stop_speaking()
        time.sleep(0.5)
        clips = []
        for i, phrase in enumerate(PHRASES, 1):
            board.show(f"🎙 Cadastro de voz · {i}/{len(PHRASES)}",
                       f"Leia em voz alta, no seu jeito normal de falar:\n\n## “{phrase}”\n\n"
                       f"Gravando por {SECONDS} segundos…", kind="voz")
            progress(f"Cadastro de voz {i}/{len(PHRASES)}: leia a frase do quadro.")
            time.sleep(1.2)
            clips.append(record(SECONDS, device))
        info = eng.speaker.enroll(clips) if eng else _standalone(clips)
        # limiar automático: um pouco abaixo de quão parecidas suas gravações ficaram entre si
        thr = round(min(0.65, max(0.45, info["consistencia"] - 0.25)), 2)
        info["limiar"] = thr
        settings.update(voice_lock=True, voice_threshold=thr)
        diag.event("voz cadastrada", str(info))
        board.show("✅ Voz cadastrada",
                   f"Pronto: agora só obedeço à sua voz.\n\nConsistência entre as gravações: "
                   f"**{info['consistencia']}** (acima de 0.7 é ótimo) · limiar ajustado para **{thr}**.\n\n"
                   "Se eu começar a te ignorar, baixe o “Rigor da voz” nos Ajustes ou cadastre de novo "
                   "num lugar mais silencioso.", kind="voz")
        progress("Voz cadastrada. Só obedeço a você agora.")
        return info
    finally:
        if eng is not None:
            eng.enrolling = False
        _busy.release()


def _standalone(clips: list[np.ndarray]) -> dict:
    from .listen import Speaker
    return Speaker().enroll(clips)


def test(seconds: float = 4) -> float:
    """Grava alguns segundos e devolve a similaridade com o perfil."""
    eng = runtime.engine
    from .live import _resolve
    if eng is not None:
        eng.enrolling = True
    try:
        pcm = record(seconds, _resolve(settings.get("mic_device"), "input"))
    finally:
        if eng is not None:
            eng.enrolling = False
    from .listen import Speaker, _speech_only
    spk = eng.speaker if eng else Speaker()
    return spk.score(_speech_only(pcm))


__all__ = ["enroll", "test", "RATE"]
