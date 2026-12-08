"""Configurações do Igris, guardadas em data/settings.json (fica fora do git)."""
from __future__ import annotations

import json
import os
import threading

from .paths import DATA

FILE = DATA / "settings.json"

VOICES = ["Enceladus", "Charon", "Algenib", "Alnilam", "Puck", "Kore", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr"]

DEFAULTS: dict = {
    "assistant_name": "Igris",
    "user_name": "",
    "gemini_api_key": "",
    "live_model": "models/gemini-4-live",
    "voice": "Enceladus",
    # False = o microfone fica fechado enquanto ele fala (evita ouvir a própria voz
    # sem fone). True = dá para interromper falando por cima (use com fone).
    "barge_in": False,
    "mini_always": False,
    "mini_size": 150,
    "mini_locked": False,
    "mini_pos": None,
    # mini: "ilha" (painelzinho no topo da tela) | "avatar" (orbe flutuante)
    "mini_mode": "ilha",
    "ilha_lado": "centro",          # esquerda | centro | direita
    "ilha_fixa": False,             # True = não deixa arrastar
    "city": "Brasília",             # cidade padrão do clima ("como está o clima?")
    # novos
    "personality": "",
    "mic_device": "",
    "speaker_device": "",
    "avatar_style": "orbe",          # fixo: a orbe de sombra do Igris
    "accent": "#64D2FF",
    "glass_opacity": 170,            # 60 (bem transparente) a 240 (quase sólido)
    "image_model": "gemini-2.5-flash-image",
    "text_model": "gemini-flash-latest",
    "gestures": True,               # controle de música por gestos na webcam
    "camera_index": 0,
    # palavra de ativação "hey Igris" (offline): dorme sem gastar cota e acorda quando chamado
    "wake_word": False,
    "wake_timeout": 30,             # segundos sem conversa até voltar a dormir
    "wake_threshold": 0.5,          # sensibilidade do "hey Igris" (menor = acorda mais fácil)
    # só obedecer à voz do dono (perfil em data/voice/owner.npy)
    "voice_lock": False,
    "voice_threshold": 0.5,
    # Telegram (controle pelo celular)
    "telegram_enabled": False,
    "telegram_token": "",
    "telegram_owner_id": 0,
    # cérebro do Igris (voz, caixa de texto e Telegram):
    # "gemini" (grátis) | "claude-haiku-5-5" | "claude-sonnet-5-5" (pagos, precisam da chave Anthropic)
    "brain": "gemini",
    "anthropic_api_key": "",
    "claude_voice": "Reed (Português (Brasil))",   # voz do Mac usada quando o cérebro é o Claude
    # reuniões
    "meeting_device": "",            # microfone/entrada para gravar reuniões ("" = o mesmo do Igris)
    # ── Fase 6 ──
    # IA local (Ollama / LM Studio, API compatível com OpenAI). brain="local" usa sempre;
    # local_fallback=True usa só quando o Gemini fica sem cota.
    "local_url": "http://localhost:11434/v1",   # Ollama; LM Studio = http://localhost:1234/v1
    "local_model": "",                          # vazio = o primeiro modelo instalado
    "local_fallback": True,
    # motor da fala: "gemini" (voz nativa ao vivo) | "mac" (voz do macOS) | "elevenlabs"
    "tts_engine": "gemini",
    "elevenlabs_key": "",
    "elevenlabs_voice": "",                     # voice_id ("" = primeira voz da conta)
    "elevenlabs_model": "eleven_flash_v2_5",
    # modo proativo
    "proactive": False,
    "proactive_briefing": "08:00",              # resumo do dia ("" = desligado)
    "proactive_quiet": "23:00-07:00",           # sem falar sozinho nesse horário
    "proactive_meeting_min": 10,                # avisar compromissos X min antes (0 = não)
    "proactive_break_min": 120,                 # sugerir pausa depois de X min seguidos no Mac (0 = não)
    # painel web na rede (celular, tablet, outro PC)
    "web_enabled": False,
    "web_port": 8765,
    "web_token": "",
}

ACCENTS = {
    "Azul gelo": "#64D2FF", "Violeta": "#AF82FF", "Menta": "#5EF2C2",
    "Rosa": "#FF7AC6", "Âmbar": "#FFB547", "Vermelho": "#FF5F57", "Branco": "#E8EEF6",
}

_lock = threading.Lock()
_cache: dict | None = None


def load() -> dict:
    global _cache
    with _lock:
        if _cache is None:
            data = {}
            if FILE.exists():
                try:
                    data = json.loads(FILE.read_text(encoding="utf-8"))
                except Exception:
                    data = {}
            _cache = {**DEFAULTS, **data}
        return dict(_cache)


def get(key: str):
    if _cache is None:
        load()
    return _cache.get(key, DEFAULTS.get(key))  # type: ignore[union-attr]


def update(**values) -> None:
    global _cache
    load()
    with _lock:
        _cache.update(values)  # type: ignore[union-attr]
        FILE.write_text(json.dumps(_cache, indent=2, ensure_ascii=False), encoding="utf-8")


def claude_brain() -> str | None:
    """Modelo Claude escolhido, ou None se o cérebro é o Gemini (ou falta a chave)."""
    b = get("brain") or get("telegram_brain") or "gemini"
    return b if b.startswith("claude") and anthropic_key() else None


def text_brain() -> str | None:
    """Cérebro do modo "texto" da voz (fala -> transcrição -> resposta -> TTS).
    None = Gemini Live (voz nativa ao vivo)."""
    b = get("brain") or "gemini"
    if b.startswith("claude") and anthropic_key():
        return b
    if b == "local":
        return "local"
    if (get("tts_engine") or "gemini") in ("mac", "elevenlabs"):
        return "gemini"  # Gemini respondendo em texto, falado pela voz escolhida
    return None


def anthropic_key() -> str:
    return (get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY") or "").strip()


def api_key() -> str:
    return (get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or "").strip()
