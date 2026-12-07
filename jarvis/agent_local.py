"""IA local (Ollama ou LM Studio) pela API compatível com OpenAI.

- brain = "local" nos Ajustes: o Jarvis pensa 100% no Mac (sem cota, sem internet para pensar).
- local_fallback = True: o Gemini continua sendo o cérebro, mas quando a cota dele acaba
  (erro 429) o Jarvis passa a responder pela IA local em vez de ficar mudo.

Ollama:    brew install ollama && ollama pull qwen3:8b       (URL http://localhost:11434/v1)
LM Studio: baixe um modelo e ligue o "Local Server"            (URL http://localhost:1234/v1)

Use um modelo que saiba chamar ferramentas (tool calling): qwen3, llama3.1/3.2, mistral-nemo…
"""
from __future__ import annotations

import base64
import json
import threading
import time

import requests

from . import diag, settings
from .tools import registry

MAX_ROUNDS = 8
MAX_HISTORY = 30

_hist: dict[str, list] = {}
_lock = threading.Lock()
_avail = {"t": 0.0, "ok": False, "models": []}


def base_url() -> str:
    return (settings.get("local_url") or "http://localhost:11434/v1").rstrip("/")


def models(force: bool = False) -> list[str]:
    """Modelos instalados no servidor local ([] se ele não estiver rodando). Cache de 30 s."""
    if not force and time.time() - _avail["t"] < 30:
        return list(_avail["models"])
    names: list[str] = []
    try:
        r = requests.get(base_url() + "/models", timeout=2)
        r.raise_for_status()
        names = [m.get("id", "") for m in r.json().get("data", []) if m.get("id")]
        # LM Studio lista também modelos de embedding: não servem para conversar
        names = [n for n in names if "embed" not in n.lower()]
    except Exception:
        names = []
    _avail.update(t=time.time(), ok=bool(names), models=names)
    return names


def available() -> bool:
    return bool(models())


def model() -> str:
    want = (settings.get("local_model") or "").strip()
    have = models()
    if want:
        return want
    if not have:
        raise RuntimeError("IA local desligada: abra o Ollama ou o servidor do LM Studio "
                           f"({base_url()})")
    return have[0]


def _post(payload: dict, timeout: float = 180) -> dict:
    r = requests.post(base_url() + "/chat/completions", json=payload, timeout=timeout,
                      headers={"Authorization": "Bearer local"})
    if r.status_code >= 400:
        raise RuntimeError(f"IA local {r.status_code}: {r.text[:300]}")
    return r.json()


def _tools() -> list[dict]:
    from .agent_claude import _schema  # mesmo conversor Gemini -> JSON Schema
    out = []
    for d in registry.declarations():
        params = _schema(d.get("parameters") or {"type": "OBJECT", "properties": {}})
        out.append({"type": "function", "function": {
            "name": d["name"], "description": d["description"][:1024], "parameters": params}})
    return out


def complete(prompt: str, system: str = "", json_mode: bool = False) -> str:
    """Pergunta avulsa (sem ferramentas). Usado como plano B do ai.ask."""
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    payload: dict = {"model": model(), "messages": msgs, "temperature": 0.4}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    try:
        data = _post(payload)
        diag.api_call("local")
    except Exception as e:
        diag.api_call("local", False, e)
        raise
    return _strip_think(data["choices"][0]["message"].get("content") or "")


def _strip_think(text: str) -> str:
    """Modelos de raciocínio (qwen3, deepseek-r1) mandam <think>…</think> antes da resposta."""
    import re
    return re.sub(r"(?s)<think>.*?</think>", "", text or "").strip()


def reset(chat: str) -> None:
    with _lock:
        _hist.pop(chat, None)


def _trim(h: list) -> list:
    if len(h) <= MAX_HISTORY:
        return h
    h = h[-MAX_HISTORY:]
    while h and not (h[0]["role"] == "user"):  # nunca começa por resposta de ferramenta
        h = h[1:]
    return h


def chat(chat_id: str, system: str, text: str, images: list[bytes] | None = None) -> str:
    """Conversa com ferramentas: o laço de tool calls roda aqui, igual ao Gemini/Claude."""
    if images:
        content: list | str = [{"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode(b).decode()}} for b in images]
        content.append({"type": "text", "text": text or "(sem texto)"})
    else:
        content = text or "(sem texto)"
    with _lock:
        hist = list(_hist.get(chat_id, []))
    hist.append({"role": "user", "content": content})
    tools = _tools()
    name = model()
    answer = ""
    for _round in range(MAX_ROUNDS):
        payload = {"model": name, "messages": [{"role": "system", "content": system}] + hist,
                   "tools": tools, "temperature": 0.4}
        try:
            data = _post(payload)
            diag.api_call("local")
        except Exception as e:
            diag.api_call("local", False, e)
            if "tool" in str(e).lower() and tools:  # modelo sem suporte a ferramentas: conversa sem elas
                tools = []
                payload.pop("tools")
                data = _post(payload)
            else:
                raise
        msg = data["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        hist.append({"role": "assistant", "content": msg.get("content") or "",
                     **({"tool_calls": calls} if calls else {})})
        if not calls:
            answer = _strip_think(msg.get("content") or "")
            break
        for c in calls:
            fn = c.get("function") or {}
            try:
                args = fn.get("arguments") or {}
                args = json.loads(args) if isinstance(args, str) else dict(args)
            except Exception:
                args = {}
            result = registry.execute(fn.get("name", ""), args)
            hist.append({"role": "tool", "tool_call_id": c.get("id", fn.get("name", "")),
                         "name": fn.get("name", ""),
                         "content": json.dumps(result, ensure_ascii=False, default=str)[:20000]})
    else:
        answer = answer or "Fiz várias etapas e parei por segurança. Quer que eu continue?"
    with _lock:
        _hist[chat_id] = _trim(hist)
    return answer or "Feito."
