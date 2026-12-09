"""Mandar recado de áudio para um amigo pelo Telegram.

O amigo precisa abrir o bot do Igris no Telegram e mandar /start uma vez (regra do
Telegram: bot só fala com quem falou com ele). Aí ele vira contato em
data/telegram_contacts.json e o Igris pode mandar áudio com a voz atual (ElevenLabs ou Mac).

Com ffmpeg (no PATH ou via `pip install imageio-ffmpeg`) sai como mensagem de voz (bolinha);
sem ele, sai como arquivo de áudio .m4a (convertido pelo afconvert do macOS).
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unicodedata
import wave
from pathlib import Path

from igris import telegram
from igris.tools import tool
from igris.voice import tts


def _plain(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def _find(nome: str) -> list[dict]:
    q = _plain(nome).lstrip("@")
    return [c for c in telegram.contacts()
            if q in _plain(c["nome"]) or (c.get("usuario") and q == _plain(c["usuario"]))]


def _ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _pcm(texto: str) -> bytes:
    chunks: list[bytes] = []
    tts.speak(texto, chunks.append)
    return b"".join(chunks)


def _make_audio(texto: str, folder: Path) -> tuple[Path, bool]:
    """Gera o áudio. Devolve (arquivo, é_mensagem_de_voz)."""
    pcm = _pcm(texto)
    if not pcm:
        raise RuntimeError("não consegui gerar a fala")
    wav = folder / "recado.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(tts.RATE)
        w.writeframes(pcm)
    ff = _ffmpeg()
    if ff:
        ogg = folder / "recado.ogg"
        r = subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(wav), "-c:a", "libopus",
                            "-b:a", "48k", str(ogg)], capture_output=True, timeout=60)
        if r.returncode == 0:
            return ogg, True
    m4a = folder / "recado.m4a"
    subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", str(wav), str(m4a)],
                   check=True, capture_output=True, timeout=60)
    return m4a, False


@tool(
    description="Lista os amigos para quem o Igris pode mandar áudio pelo Telegram "
                "(quem já mandou /start no bot).",
    params={},
)
def listar_contatos_telegram():
    cs = telegram.contacts()
    if not cs:
        return {"contatos": [], "dica": "Nenhum ainda. O amigo precisa abrir o bot no Telegram e mandar /start."}
    return {"contatos": [c["nome"] + (f" (@{c['usuario']})" if c.get("usuario") else "") for c in cs]}


@tool(
    description="Manda um recado em ÁUDIO (voz do Igris) para um amigo no Telegram. "
                "Use quando o usuário pedir para mandar áudio/recado de voz para alguém. "
                "Escreva 'texto' exatamente como deve ser falado ao amigo.",
    params={
        "contato": "string: nome ou @usuario do amigo",
        "texto": "string: o que o áudio vai dizer",
    },
    confirm="Mandar áudio no Telegram para {contato}?\n\n“{texto}”",
)
def enviar_audio_telegram(contato, texto):
    b = telegram.bot()
    if b is None:
        return {"erro": "O Telegram está desligado. Ligue em Ajustes › Celular · Telegram."}
    achados = _find(contato)
    if not achados:
        return {"erro": f"Não conheço '{contato}' no Telegram. Ele precisa abrir o bot e mandar /start.",
                "contatos": [c["nome"] for c in telegram.contacts()]}
    if len(achados) > 1:
        return {"erro": "Mais de um contato com esse nome, diga qual.",
                "opcoes": [c["nome"] for c in achados]}
    c = achados[0]
    with tempfile.TemporaryDirectory() as d:
        arq, voz = _make_audio(texto, Path(d))
        (b.send_voice if voz else b.send_audio)(c["id"], arq)
    return {"ok": True, "para": c["nome"], "formato": "mensagem de voz" if voz else "arquivo m4a"}
