"""Texto -> fala para o modo "texto" da voz (Claude, IA local, Gemini + voz escolhida).

Motores (Ajustes › Voz e áudio › Motor da fala):
- "mac":        voz do macOS (`say`), grátis e offline.
- "elevenlabs": voz realista da ElevenLabs (precisa de chave). Chega em streaming:
                começa a falar antes de gerar tudo. Se falhar (sem crédito, sem rede), usa a do Mac.
- "gemini":     voz nativa do Gemini Live; aqui (modo texto) equivale à do Mac.

Tudo sai em PCM 16-bit mono 24 kHz, o formato do Player.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
import time
import wave
from pathlib import Path
from typing import Callable, Iterator

import requests

from .. import diag, settings

RATE = 24_000
API = "https://api.elevenlabs.io/v1"
_voices_cache: dict = {"t": 0.0, "key": "", "list": []}
_el_off_until = [0.0]   # ElevenLabs falhou por crédito/chave: não tenta de novo por um tempo


def clean(text: str) -> str:
    text = re.sub(r"https?://\S+", "", text)           # não lê links em voz alta
    return re.sub(r"[*_#`>|]+", "", text).strip()


def mac_pcm(text: str) -> bytes:
    text = clean(text)
    if not text:
        return b""
    voice = settings.get("claude_voice") or ""
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "fala.wav"
        base = ["say", "-o", str(f), "--file-format=WAVE", f"--data-format=LEI16@{RATE}"]
        for cmd in ([*base, "-v", voice, text] if voice else None, [*base, text]):
            if cmd and subprocess.run(cmd, capture_output=True, timeout=120).returncode == 0:
                with wave.open(str(f)) as w:
                    return w.readframes(w.getnframes())
    return b""


# ── ElevenLabs ──────────────────────────────────────────────────────────────
def el_key() -> str:
    import os
    return (settings.get("elevenlabs_key") or os.environ.get("ELEVENLABS_API_KEY") or "").strip()


def el_voices(force: bool = False) -> list[dict]:
    """[{id, nome, idioma}] das vozes da conta (cache 10 min)."""
    key = el_key()
    if not key:
        return []
    if not force and _voices_cache["key"] == key and time.time() - _voices_cache["t"] < 600:
        return list(_voices_cache["list"])
    r = requests.get(f"{API}/voices", headers={"xi-api-key": key}, timeout=10)
    r.raise_for_status()
    out = []
    for v in r.json().get("voices", []):
        labels = v.get("labels") or {}
        out.append({"id": v["voice_id"], "nome": v.get("name", v["voice_id"]),
                    "detalhe": ", ".join(x for x in (labels.get("gender"), labels.get("accent"),
                                                      labels.get("description")) if x)})
    _voices_cache.update(t=time.time(), key=key, list=out)
    return out


def _el_voice_id() -> str:
    vid = (settings.get("elevenlabs_voice") or "").strip()
    if vid:
        return vid
    voices = el_voices()
    if not voices:
        raise RuntimeError("nenhuma voz na conta da ElevenLabs")
    return voices[0]["id"]


def el_stream(text: str) -> Iterator[bytes]:
    """PCM 24 kHz em pedaços, conforme a ElevenLabs gera."""
    key = el_key()
    if not key:
        raise RuntimeError("falta a chave da ElevenLabs (Ajustes › Voz e áudio)")
    url = f"{API}/text-to-speech/{_el_voice_id()}/stream?output_format=pcm_24000"
    body = {"text": text, "model_id": settings.get("elevenlabs_model") or "eleven_flash_v2_5",
            "language_code": "pt",
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.8, "speed": 1.05}}
    with requests.post(url, json=body, headers={"xi-api-key": key}, stream=True, timeout=30) as r:
        if r.status_code == 400 and "language_code" in r.text:  # modelo sem suporte a language_code
            body.pop("language_code")
            r.close()
            yield from _el_post(url, body, key)
            return
        if r.status_code >= 400:
            raise RuntimeError(f"ElevenLabs {r.status_code}: {r.text[:200]}")
        yield from _chunks(r)


def _el_post(url: str, body: dict, key: str) -> Iterator[bytes]:
    with requests.post(url, json=body, headers={"xi-api-key": key}, stream=True, timeout=30) as r:
        if r.status_code >= 400:
            raise RuntimeError(f"ElevenLabs {r.status_code}: {r.text[:200]}")
        yield from _chunks(r)


def _chunks(r) -> Iterator[bytes]:
    rest = b""
    for chunk in r.iter_content(chunk_size=4800):
        if not chunk:
            continue
        chunk = rest + chunk
        cut = len(chunk) - (len(chunk) % 2)  # amostras de 2 bytes nunca podem ser cortadas no meio
        rest = chunk[cut:]
        if cut:
            yield chunk[:cut]


# ── API usada pelo motor de voz ─────────────────────────────────────────────
def engine() -> str:
    e = settings.get("tts_engine") or "gemini"
    if e == "elevenlabs" and (not el_key() or time.time() < _el_off_until[0]):
        return "mac"
    return "mac" if e == "gemini" else e


def speak(text: str, feed: Callable[[bytes], None], cancelled: Callable[[], bool] = lambda: False) -> str:
    """Fala o texto mandando o áudio para feed() aos poucos. Devolve o motor usado."""
    text = clean(text)
    if not text:
        return ""
    if engine() == "elevenlabs":
        got = False
        try:
            for pcm in el_stream(text):
                if cancelled():
                    return "elevenlabs"
                feed(pcm)
                got = True
            diag.api_call("elevenlabs")
            return "elevenlabs"
        except Exception as e:
            diag.api_call("elevenlabs", False, e)
            low = str(e).lower()
            if any(w in low for w in ("401", "quota", "credit", "payment", "limit")):
                _el_off_until[0] = time.time() + 1800  # sem crédito: usa a voz do Mac por 30 min
            if got:
                return "elevenlabs"
    pcm = mac_pcm(text)
    if pcm and not cancelled():
        feed(pcm)
    return "mac"
