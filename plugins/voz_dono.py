"""Reconhecer a voz do dono: cadastrar, testar, ligar/desligar o bloqueio por voz."""
import threading

from jarvis import runtime, settings
from jarvis.tools import tool


@tool(description="Gerencia o reconhecimento da voz do dono (só obedecer à voz do usuário). "
                  "cadastrar: grava 3 frases que aparecem no quadro (avise o usuário para ler); "
                  "testar: grava 4 s e diz se reconheceu; ligar/desligar: liga o bloqueio; "
                  "apagar: apaga o perfil; status: mostra como está.",
      params={"action": "string[cadastrar|testar|ligar|desligar|apagar|status]: o que fazer"})
def voice_profile(action="status"):
    eng = runtime.engine
    spk = eng.speaker if eng else None
    if action == "cadastrar":
        from jarvis.voice import enroll
        threading.Thread(target=lambda: _safe(enroll.enroll), daemon=True).start()
        return {"status": "gravando", "detail": "Diga ao usuário para ler as 3 frases do quadro (6 s cada) e "
                "depois ficar em silêncio. Não fale enquanto ele lê."}
    if action == "testar":
        if not (spk and spk.enrolled):
            return {"error": "ainda não tem voz cadastrada"}
        from jarvis.voice import enroll
        sc = enroll.test()
        thr = float(settings.get("voice_threshold") or 0.5)
        return {"similaridade": round(sc, 2), "limiar": thr, "reconheceu": sc >= thr}
    if action in ("ligar", "desligar"):
        if action == "ligar" and not (spk and spk.enrolled):
            return {"error": "cadastre a voz primeiro (action=cadastrar)"}
        settings.update(voice_lock=action == "ligar")
        return {"status": "ok", "bloqueio_por_voz": action == "ligar"}
    if action == "apagar":
        if spk:
            spk.forget()
        settings.update(voice_lock=False)
        return {"status": "perfil apagado"}
    return {"cadastrada": bool(spk and spk.enrolled), "bloqueio_ligado": bool(settings.get("voice_lock")),
            "limiar": settings.get("voice_threshold"), "erro": spk.error if spk else ""}


def _safe(fn):
    from jarvis.bus import bus
    try:
        fn()
    except Exception as e:
        bus.log.emit(f"Cadastro de voz falhou: {e}")


@tool(description="Liga ou desliga o modo palavra de ativação ('hey Jarvis'): quando ligado, o Jarvis fica "
                  "dormindo (sem gastar cota) e só acorda ao ouvir 'hey Jarvis'; volta a dormir após um tempo "
                  "sem conversa. dormir: dorme agora.",
      params={"action": "string[ligar|desligar|dormir|status]: o que fazer",
              "timeout": "integer?: segundos sem conversa até dormir (padrão 30)"})
def wake_word(action="status", timeout=None):
    if timeout:
        settings.update(wake_timeout=max(10, int(timeout)))
    eng = runtime.engine
    if action in ("ligar", "dormir"):
        settings.update(wake_word=True)
        if eng:
            eng.awake = action == "ligar"  # a sessão atual segue até o tempo acabar
            if action == "dormir":
                threading.Timer(2.5, eng.go_sleep_now).start()
        return {"status": "ok", "detail": "Diga só uma frase curta de despedida." if action == "dormir"
                else "Modo palavra de ativação ligado. Explique: diga 'hey Jarvis' para me chamar."}
    if action == "desligar":
        settings.update(wake_word=False)
        return {"status": "ok", "detail": "Agora ouço o tempo todo."}
    return {"ligado": bool(settings.get("wake_word")), "acordado": bool(eng and eng.awake),
            "timeout_s": settings.get("wake_timeout")}
