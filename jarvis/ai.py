"""Chamadas avulsas à IA (fora da conversa de voz): entender arquivos e gerar imagens."""
from __future__ import annotations

import time
import urllib.parse
from pathlib import Path

import requests
from google import genai
from google.genai import types

from . import diag, settings
from .paths import DATA

IMAGES = DATA / "images"
IMAGES.mkdir(exist_ok=True)


def _client() -> genai.Client:
    return genai.Client(api_key=settings.api_key(),
                        http_options=types.HttpOptions(timeout=180_000))


def _text_models() -> list[str]:
    first = settings.get("text_model") or "gemini-flash-latest"
    return list(dict.fromkeys([first, "gemini-flash-latest", "gemini-flash-lite-latest"]))


def for_model(model: str, cfg):
    """O flash-lite recusa thinking_budget=0 (400 INVALID_ARGUMENT): tira o thinking_config dele."""
    if cfg is not None and "lite" in model and getattr(cfg, "thinking_config", None) is not None:
        return cfg.model_copy(update={"thinking_config": None})
    return cfg


def busy(err) -> bool:
    """Servidor sobrecarregado/instável (vale tentar de novo daqui a pouco)."""
    s = str(err).lower()
    return any(w in s for w in ("503", "unavailable", "high demand", "overloaded", "timed out", "eof occurred"))


def describe_file(path: str | Path, prompt: str) -> str:
    """Manda o arquivo (áudio, vídeo, PDF escaneado…) para o Gemini e devolve o texto."""
    client = _client()
    up = client.files.upload(file=str(path))
    for _ in range(60):  # vídeos passam por processamento
        if not up.state or up.state.name != "PROCESSING":
            break
        time.sleep(2)
        up = client.files.get(name=up.name)
    last = None
    for model in _text_models():
        try:
            r = client.models.generate_content(model=model, contents=[up, prompt])
            diag.api_call("arquivo")
            return (r.text or "").strip()
        except Exception as e:
            diag.api_call("arquivo", False, e)
            last = e
    raise RuntimeError(f"não consegui analisar o arquivo: {last}")


def _web_context(query: str, deep: bool = False) -> tuple[str, list[dict]]:
    """Plano B da pesquisa: resultados do DuckDuckGo (+ texto das páginas principais)."""
    from ddgs import DDGS
    results: list = []
    for region, backend in (("br-pt", "auto"), ("br-pt", "yahoo"), ("br-pt", "bing"), ("wt-wt", "auto")):
        try:
            results = list(DDGS(timeout=8).text(query, region=region, backend=backend, max_results=10 if deep else 6))
            if results:
                break
        except Exception:
            time.sleep(1)
    if not results:
        raise RuntimeError("a pesquisa na web não trouxe resultados agora, tente de novo em instantes")
    sources = [{"titulo": r.get("title", ""), "url": r.get("href", "")} for r in results]
    blocks = []
    for i, r in enumerate(results):
        body = r.get("body", "")
        if i < (4 if deep else 2):  # lê o começo das páginas mais relevantes
            try:
                import re as _re
                html = requests.get(r["href"], timeout=6, headers={"User-Agent": "Mozilla/5.0"}).text
                html = _re.sub(r"(?is)<(script|style|nav|footer|header).*?</\1>", " ", html)
                body = _re.sub(r"\s+", " ", _re.sub(r"<[^>]+>", " ", html))[:4000]
            except Exception:
                pass
        blocks.append(f"[{i + 1}] {r.get('title', '')} — {r.get('href', '')}\n{body}")
    return "\n\n".join(blocks), sources


def ask(prompt: str, youtube_url: str | None = None, web: bool = False,
        search_query: str = "", deep: bool = False, json_mode: bool = False) -> dict:
    """Pergunta avulsa ao Gemini. web=True usa a Pesquisa Google (com fontes); se a cota
    da pesquisa acabar, cai para DuckDuckGo + Gemini. youtube_url faz o Gemini assistir ao vídeo.
    json_mode=True pede a resposta em JSON (só sem web)."""
    if web:
        if time.time() > _grounding_off_until[0]:
            try:
                return _ask(prompt, youtube_url, grounded=True)
            except Exception:
                _grounding_off_until[0] = time.time() + 3600  # sem cota: não tenta de novo por 1 h
        ctx, sources = _web_context(search_query or prompt[:200], deep)
        out = _ask(f"Resultados de busca na web (use-os como fonte, cite [n] quando útil):\n\n{ctx}"
                   f"\n\n---\nTarefa: {prompt}", None, grounded=False)
        out["fontes"] = sources[:8]
        return out
    return _ask(prompt, youtube_url, grounded=False, json_mode=json_mode)


_grounding_off_until = [0.0]


def _ask(prompt: str, youtube_url: str | None, grounded: bool, json_mode: bool = False) -> dict:
    client = _client()
    contents: list = []
    if youtube_url:
        contents.append(types.Part(file_data=types.FileData(file_uri=youtube_url)))
    contents.append(prompt)
    cfg = (types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())])
           if grounded else None)
    if json_mode and not grounded:
        cfg = types.GenerateContentConfig(response_mime_type="application/json")
    last = None
    for model in _text_models():
        try:
            r = client.models.generate_content(model=model, contents=contents, config=cfg)
            diag.api_call("texto")
            sources = []
            try:
                for ch in r.candidates[0].grounding_metadata.grounding_chunks or []:
                    if ch.web and ch.web.uri:
                        sources.append({"titulo": ch.web.title or "", "url": ch.web.uri})
            except Exception:
                pass
            return {"texto": (r.text or "").strip(), "fontes": sources[:8]}
        except Exception as e:
            diag.api_call("texto", False, e)
            last = e
    if settings.get("local_fallback") and not youtube_url:  # sem cota/sem rede: tenta a IA local
        try:
            from . import agent_local
            if agent_local.available():
                return {"texto": agent_local.complete(prompt, json_mode=json_mode), "fontes": [],
                        "obs": "respondido pela IA local (Gemini indisponível)"}
        except Exception as e:
            diag.error("local", e)
    raise RuntimeError(f"a IA não respondeu: {last}")


def generate_image(prompt: str) -> Path:
    """Gera uma imagem. Tenta o Gemini; se não houver cota, usa o Pollinations (grátis)."""
    out = IMAGES / f"img_{time.strftime('%Y%m%d_%H%M%S')}.png"
    try:
        r = _client().models.generate_content(
            model=settings.get("image_model"), contents=prompt,
            config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"]))
        for part in r.candidates[0].content.parts:
            if part.inline_data and part.inline_data.data:
                out.write_bytes(part.inline_data.data)
                return out
    except Exception as e:
        diag.api_call("imagem", False, e)
        print(f"[jarvis] imagem Gemini indisponível ({str(e)[:80]}), usando Pollinations")
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
           + "?width=1024&height=1024&nologo=true")
    resp = requests.get(url, timeout=120)
    resp.raise_for_status()
    out = out.with_suffix(".jpg")
    out.write_bytes(resp.content)
    return out


_vision_cool: dict[str, float] = {}   # modelo sem cota (429) → só tenta de novo depois deste horário
VISION_COOL_S = 30 * 60


def vision(images: list[bytes], prompt: str, json_mode: bool = False, timeout_s: float = 180) -> str:
    """Manda imagens JPEG (tela, webcam) para o Gemini e devolve o texto da resposta.

    Modelo que respondeu "sem cota" fica de lado por 30 min (não perde tempo tentando toda vez);
    `timeout_s` limita cada tentativa, para um servidor travado não segurar a resposta por minutos."""
    client = genai.Client(api_key=settings.api_key(),
                          http_options=types.HttpOptions(timeout=int(timeout_s * 1000)))
    parts: list = [types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in images]
    parts.append(prompt)
    cfg = types.GenerateContentConfig(response_mime_type="application/json") if json_mode else None
    now = time.time()
    models = _text_models()
    models = [m for m in models if _vision_cool.get(m, 0) <= now] or models
    last = None
    for model in models[:2]:  # visão: no máximo 2 tentativas, para não deixar o Jarvis mudo
        try:
            r = client.models.generate_content(model=model, contents=parts, config=for_model(model, cfg))
            diag.api_call("visao")
            return (r.text or "").strip()
        except Exception as e:
            diag.api_call("visao", False, e)
            if diag.is_quota(e):
                _vision_cool[model] = time.time() + VISION_COOL_S
            last = e
    raise RuntimeError(f"a IA não conseguiu ver a imagem: {last}")
