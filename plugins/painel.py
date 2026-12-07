"""Painel web na rede local e ferramentas da Fase 6 que não têm outro lugar:
painel (QR code / ligar / desligar), IA local (status) e voz ElevenLabs (vozes)."""
from __future__ import annotations

from jarvis import board, settings
from jarvis.tools import tool


def _ui(fn) -> None:
    """Liga/desliga o servidor na thread da interface (é onde os sinais do quadro são conectados)."""
    try:
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, fn)
    except Exception:
        fn()


@tool(description="Painel web do Jarvis para abrir no celular/tablet/outro PC na mesma rede Wi-Fi "
                  "(chat, quadro ao vivo, confirmações, atalhos). 'qr' mostra o QR code para escanear; "
                  "'novo_token' desconecta todos os aparelhos.",
      params={"action": "string[status|on|off|qr|novo_token]: o que fazer"},
      confirm=lambda a: "Trocar o token do painel? Todos os aparelhos conectados perdem o acesso."
      if a.get("action") == "novo_token" else None)
def web_dashboard(action="status"):
    from jarvis import web
    if action in ("on", "qr") and not settings.get("web_enabled"):
        settings.update(web_enabled=True)
        _ui(web.apply_settings)
    elif action == "off":
        settings.update(web_enabled=False)
        _ui(web.apply_settings)
        return {"status": "painel desligado"}
    elif action == "novo_token":
        web.new_token()
    link = web.url(False)
    if action in ("on", "qr", "novo_token"):
        img = web.qr_png()
        board.show("📱 Painel web", f"Escaneie com a câmera do celular (mesmo Wi-Fi).\n\n{link}\n\n"
                                   "No celular: Compartilhar › Adicionar à Tela de Início = vira app.",
                   image=str(img))
    return {"ligado": bool(settings.get("web_enabled")), "endereco": link,
            "obs": "o QR code com o acesso está no quadro" if action != "status" else ""}


@tool(description="IA local (Ollama / LM Studio): ver se está rodando e quais modelos tem, ou trocar o modelo. "
                  "Use 'usar' para o Jarvis pensar só com a IA local, 'gemini' para voltar.",
      params={"action": "string[status|modelo|usar|gemini]: o que fazer",
              "model": "string?: nome do modelo para action=modelo"})
def local_ai(action="status", model=""):
    from jarvis import agent_local, runtime
    if action == "modelo" and model:
        settings.update(local_model=model)
    elif action == "usar":
        if not agent_local.available():
            return {"error": f"a IA local não está rodando em {agent_local.base_url()}. Abra o Ollama ou o LM Studio."}
        settings.update(brain="local")
        if runtime.engine:
            runtime.engine.restart()
    elif action == "gemini":
        settings.update(brain="gemini")
        if runtime.engine:
            runtime.engine.restart()
    models = agent_local.models(force=True)
    return {"rodando": bool(models), "url": agent_local.base_url(), "modelos": models,
            "modelo_em_uso": settings.get("local_model") or (models[0] if models else ""),
            "cerebro_atual": settings.get("brain"), "plano_b_quando_gemini_sem_cota": bool(settings.get("local_fallback"))}


@tool(description="Voz do Jarvis: trocar o motor da fala (gemini = voz nativa ao vivo, mac = voz do macOS, "
                  "elevenlabs = voz realista) ou listar/escolher vozes da ElevenLabs.",
      params={"action": "string[status|motor|vozes|escolher]: o que fazer",
              "engine": "string[gemini|mac|elevenlabs]?: para action=motor",
              "voice": "string?: nome ou id da voz da ElevenLabs, para action=escolher"})
def voice_engine(action="status", engine="", voice=""):
    from jarvis import runtime
    from jarvis.voice import tts
    if action == "motor" and engine:
        if engine == "elevenlabs" and not tts.el_key():
            return {"error": "falta a chave da ElevenLabs em Ajustes › Voz e áudio"}
        settings.update(tts_engine=engine)
        if runtime.engine:
            runtime.engine.restart()
    elif action in ("vozes", "escolher"):
        voices = tts.el_voices(force=True)
        if action == "escolher":
            v = voice.lower().strip()
            hit = next((x for x in voices if v in (x["id"].lower(), x["nome"].lower())), None) \
                or next((x for x in voices if v and v in x["nome"].lower()), None)
            if not hit:
                return {"error": f"voz '{voice}' não encontrada", "vozes": [x["nome"] for x in voices]}
            settings.update(elevenlabs_voice=hit["id"])
            return {"status": "ok", "voz": hit["nome"]}
        board.show("🎙 Vozes da ElevenLabs", "\n".join(f"- **{x['nome']}** — {x['detalhe']}" for x in voices))
        return {"vozes": [x["nome"] for x in voices]}
    return {"motor": settings.get("tts_engine"), "motor_em_uso_no_modo_texto": tts.engine(),
            "elevenlabs_configurada": bool(tts.el_key()), "voz_elevenlabs": settings.get("elevenlabs_voice") or "(primeira da conta)"}
