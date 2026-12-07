"""Cérebro Claude (Anthropic) para o Jarvis em modo texto (Telegram).

Mesmas ferramentas do registry; o laço de chamadas de ferramenta roda aqui.
Haiku 5.5 é o padrão (rápido e barato); Sonnet 5.5 para tarefas mais difíceis.
"""
from __future__ import annotations

import base64
import threading

import anthropic

from . import diag, settings
from .tools import registry

MAX_ROUNDS = 8
MAX_HISTORY = 30

_hist: dict[str, list] = {}
_lock = threading.Lock()
_client: anthropic.Anthropic | None = None
_client_key = ""


def _get_client() -> anthropic.Anthropic:
    global _client, _client_key
    key = settings.anthropic_key()
    if _client is None or key != _client_key:
        _client, _client_key = anthropic.Anthropic(api_key=key, timeout=60), key
    return _client


def _schema(node):
    """Converte o esquema estilo Gemini (tipos em MAIÚSCULAS) para JSON Schema."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            out[k] = v.lower() if k == "type" and isinstance(v, str) else _schema(v)
        return out
    if isinstance(node, list):
        return [_schema(x) for x in node]
    return node


def _tools() -> list[dict]:
    out = []
    for d in registry.declarations():
        params = d.get("parameters") or {"type": "OBJECT", "properties": {}}
        out.append({"name": d["name"], "description": d["description"][:1024],
                    "input_schema": _schema(params)})
    if out:  # cacheia ferramentas + system entre mensagens
        out[-1]["cache_control"] = {"type": "ephemeral"}
    return out


def _trim(h: list) -> list:
    """Corta o começo sem separar tool_use do tool_result."""
    if len(h) <= MAX_HISTORY:
        return h
    h = h[-MAX_HISTORY:]
    while h and not (h[0]["role"] == "user" and isinstance(h[0]["content"], list)
                     and any(b.get("type") == "text" for b in h[0]["content"])):
        h = h[1:]
    return h


def reset(chat: str) -> None:
    with _lock:
        _hist.pop(chat, None)


def _create(client: anthropic.Anthropic, model: str, **kw):
    if model.startswith("claude-sonnet"):
        # se o Sonnet recusar por filtro de segurança, o servidor tenta outro modelo sozinho
        return client.beta.messages.create(model=model, betas=["server-side-fallback-2026-07-01"],
                                           fallbacks="default", **kw)
    return client.messages.create(model=model, **kw)


def chat(chat_id: str, model: str, system: str, text: str, images: list[bytes] | None = None) -> str:
    content: list[dict] = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                        "data": base64.b64encode(b).decode()}}
                           for b in images or []]
    content.append({"type": "text", "text": text or "(sem texto)"})
    with _lock:
        hist = list(_hist.get(chat_id, []))
    hist.append({"role": "user", "content": content})

    client = _get_client()
    tools = _tools()
    answer = ""
    for _round in range(MAX_ROUNDS):
        try:
            resp = _create(client, model, max_tokens=4096, system=system, tools=tools, messages=hist,
                           output_config={"effort": "low"})  # low = respostas rápidas
            diag.api_call("telegram-claude")
        except Exception as e:
            diag.api_call("telegram-claude", False, e)
            raise
        hist.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content]})
        if resp.stop_reason == "refusal":
            answer = "Não posso ajudar com isso."
            break
        calls = [b for b in resp.content if b.type == "tool_use"]
        if not calls:
            answer = "".join(b.text for b in resp.content if b.type == "text").strip()
            break
        results = []
        for b in calls:
            result = registry.execute(b.name, dict(b.input or {}))
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": _json(result),
                            **({"is_error": True} if "error" in result else {})})
        hist.append({"role": "user", "content": results})
    else:
        answer = answer or "Fiz várias etapas e parei por segurança. Quer que eu continue?"
    with _lock:
        _hist[chat_id] = _trim(hist)
    return answer or "Feito."


def _json(obj) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False, default=str)[:20000]
