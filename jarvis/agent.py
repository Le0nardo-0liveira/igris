"""Jarvis em modo texto (sem voz): usado pelo Telegram.

Mesmo cérebro e mesmas ferramentas do Jarvis de voz, mas pelo modelo de texto do
Gemini com chamadas de função. Cada conversa (chat) tem o próprio histórico curto.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime

from google.genai import types

from . import ai, channel, diag, memory, settings
from .tools import registry

_WEEKDAYS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
             "sexta-feira", "sábado", "domingo"]
MAX_ROUNDS = 8
MAX_HISTORY = 30   # conteúdos guardados por conversa

PROMPT = """Você é {name}, assistente pessoal inspirado no JARVIS, rodando no Mac do usuário.
Agora ele está falando com você PELO CELULAR (Telegram), possivelmente longe do Mac.
Responda em português do Brasil, em texto curto e direto (pode usar listas curtas), sem markdown pesado.
{address}

[AGORA] Hoje é {weekday}, {date}, {time}.

[COMO AGIR]
- Quando o pedido puder ser feito por uma ferramenta, chame a ferramenta direto.
- Ações sensíveis pedem confirmação com botões no próprio Telegram, automaticamente. Não peça "tem certeza?".
- Se uma ferramenta voltar "cancelado", aceite e não tente de novo.
- Fatos duradouros sobre ele: save_memory. Para lembrar algo: recall_memory.
- Para ver a tela do Mac use screen_process; o print é enviado para ele aqui.
- O que as ferramentas mostram no quadro também chega aqui no celular; não repita tudo, resuma.
- Nunca invente resultados.
{personality}
{memory}"""

_hist: dict[str, list] = {}
_lock = threading.Lock()


def _system() -> str:
    s = settings.load()
    user = (s.get("user_name") or "").strip()
    now = datetime.now()
    return PROMPT.format(
        name=s["assistant_name"],
        address=f"Chame o usuário de {user}." if user else "Chame o usuário de “senhor”, sem exagero.",
        weekday=_WEEKDAYS[now.weekday()], date=now.strftime("%d/%m/%Y"), time=now.strftime("%H:%M"),
        personality=(f"\n[PERSONALIDADE]\n{s['personality'].strip()}\n" if (s.get("personality") or "").strip() else ""),
        memory=memory.prompt_block())


def _trim(h: list) -> list:
    """Corta o começo do histórico sem separar chamada de função da resposta."""
    if len(h) <= MAX_HISTORY:
        return h
    h = h[-MAX_HISTORY:]
    while h and not (h[0].role == "user" and any(p.text for p in h[0].parts or [])):
        h = h[1:]
    return h


def reset(chat: str) -> None:
    with _lock:
        _hist.pop(chat, None)
    for mod in ("agent_claude", "agent_local"):
        try:
            import importlib
            importlib.import_module(f"jarvis.{mod}").reset(chat)
        except Exception:
            pass


def chat(chat_id: str, text: str = "", images: list[bytes] | None = None,
         audio: tuple[bytes, str] | None = None, system: str | None = None) -> str:
    """Manda uma mensagem e devolve a resposta final em texto (executa as ferramentas no caminho)."""
    brain = settings.claude_brain() or ("local" if settings.get("brain") == "local" else None)
    if brain:
        if audio:  # Claude e IA local não ouvem áudio: o Gemini transcreve antes
            heard = transcribe(audio) or "(não consegui entender o áudio)"
            text = (text + "\n\n" if text else "") + f"[mensagem de voz transcrita]: {heard}"
            audio = None
        try:
            if brain == "local":
                from . import agent_local
                return agent_local.chat(chat_id, system or _system(), text, images)
            from . import agent_claude
            return agent_claude.chat(chat_id, brain, system or _system(), text, images)
        except Exception as e:
            diag.error("local" if brain == "local" else "claude", e)
            # sem crédito/erro de rede/IA local fechada: cai no Gemini para não deixar sem resposta
    try:
        return _chat_gemini(chat_id, text, images, audio)
    except Exception as e:
        if not _local_fallback_ok():
            raise
        diag.event("IA local assumiu", str(e)[:120])
        from . import agent_local
        if audio:
            text = (text + "\n\n" if text else "") + "(o usuário mandou um áudio que não consegui ouvir agora)"
        return agent_local.chat(chat_id, system or _system(), text, images)


def _local_fallback_ok() -> bool:
    if not settings.get("local_fallback"):
        return False
    from . import agent_local
    return agent_local.available()


def transcribe(audio: tuple[bytes, str]) -> str:
    """Áudio -> texto pelo Gemini (grátis). Devolve "" se não houver fala ou se falhar."""
    client = ai._client()
    for model in ai._text_models():
        try:
            r = client.models.generate_content(model=model, contents=[
                types.Part.from_bytes(data=audio[0], mime_type=audio[1]),
                "Transcreva este áudio em português, só o texto falado. Se não houver fala, responda vazio."],
                config=ai.for_model(model, types.GenerateContentConfig(
                    thinking_config=types.ThinkingConfig(thinking_budget=0))))
            diag.api_call("transcrição")
            return (r.text or "").strip()
        except Exception as e:
            diag.api_call("transcrição", False, e)
    return ""


def _chat_gemini(chat_id: str, text: str = "", images: list[bytes] | None = None,
                 audio: tuple[bytes, str] | None = None) -> str:
    parts: list = [types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in images or []]
    if audio:
        parts.append(types.Part.from_bytes(data=audio[0], mime_type=audio[1]))
        if not text:
            text = "(mensagem de voz acima: entenda e atenda o pedido)"
    parts.append(types.Part(text=text or "(sem texto)"))
    with _lock:
        hist = list(_hist.get(chat_id, []))
    hist.append(types.Content(role="user", parts=parts))

    decls = registry.declarations()
    cfg = types.GenerateContentConfig(
        system_instruction=_system(),
        tools=[types.Tool(function_declarations=decls)] if decls else None,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        thinking_config=types.ThinkingConfig(thinking_budget=0),  # sem "pensar": responde bem mais rápido
    )
    client = ai._client()
    answer = ""
    for _round in range(MAX_ROUNDS):
        resp, last = None, None
        models = ai._text_models()
        for i, model in enumerate(models + models[:1]):  # o principal ganha uma 2ª chance no fim
            if i == len(models) and not (last is not None and ai.busy(last)):
                break
            try:
                resp = client.models.generate_content(model=model, contents=hist, config=ai.for_model(model, cfg))
                diag.api_call(channel.current() if channel.current() != "voz" else "texto")
                break
            except Exception as e:
                diag.api_call(channel.current() if channel.current() != "voz" else "texto", False, e)
                last = e
                if ai.busy(e):
                    time.sleep(1.5)
        if resp is None:
            raise RuntimeError(f"a IA não respondeu: {last}")
        cand = resp.candidates[0] if resp.candidates else None
        content = cand.content if cand and cand.content else types.Content(role="model", parts=[])
        hist.append(content)
        calls = [p.function_call for p in content.parts or [] if p.function_call]
        if not calls:
            answer = "".join(p.text or "" for p in content.parts or [] if not getattr(p, "thought", False)).strip()
            break
        results = []
        for fc in calls:
            result = registry.execute(fc.name, dict(fc.args or {}))
            results.append(types.Part.from_function_response(name=fc.name, response=result))
        hist.append(types.Content(role="user", parts=results))
    else:
        answer = answer or "Fiz várias etapas e parei por segurança. Quer que eu continue?"
    with _lock:
        _hist[chat_id] = _trim(hist)
    return answer or "Feito."
