"""Diagnóstico: registra cada ferramenta usada, erros e chamadas à API do Gemini.

Tudo fica em memória (últimos eventos) e em data/diag.jsonl (rotacionado).
Abra o painel com ⌘D ou peça "mostra o diagnóstico".
"""
from __future__ import annotations

import json
import threading
import time
from collections import Counter, deque

from .paths import DATA

FILE = DATA / "diag.jsonl"
MAX_FILE = 2_000_000  # ~2 MB, depois começa um arquivo novo (o velho vira .old)

_lock = threading.Lock()
_events: deque = deque(maxlen=400)
_t0 = time.time()
_counts: Counter = Counter()      # chamadas por API: live, texto, visao, arquivo, imagem
_quota: Counter = Counter()       # erros 429 por API
_tools: dict[str, dict] = {}      # nome -> {n, erros, ms_total}


def _short(v, n: int = 80) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[: n - 1] + "…"


def _write(ev: dict) -> None:
    try:
        if FILE.exists() and FILE.stat().st_size > MAX_FILE:
            FILE.replace(FILE.with_suffix(".old"))
        with FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
    except Exception:
        pass


def _add(ev: dict) -> None:
    ev["t"] = time.time()
    with _lock:
        _events.append(ev)
    _write(ev)
    try:
        from .bus import bus
        bus.diag.emit()
    except Exception:
        pass


def is_quota(err) -> bool:
    s = str(err).lower()
    return "429" in s or "quota" in s or "resource_exhausted" in s


def tool_call(name: str, args: dict, ms: float, result: dict, channel: str = "voz") -> None:
    err = result.get("error") if isinstance(result, dict) else None
    cancelled = isinstance(result, dict) and result.get("status") == "cancelado"
    with _lock:
        t = _tools.setdefault(name, {"n": 0, "erros": 0, "ms": 0.0})
        t["n"] += 1
        t["ms"] += ms
        if err:
            t["erros"] += 1
    _add({"tipo": "tool", "nome": name, "args": _short(args), "ms": round(ms),
          "ok": not err, "cancelado": cancelled, "erro": _short(err, 200) if err else "", "canal": channel})


def api_call(api: str, ok: bool = True, err=None) -> None:
    with _lock:
        _counts[api] += 1
        if err is not None and is_quota(err):
            _quota[api] += 1
    if not ok:
        _add({"tipo": "api", "nome": api, "ok": False, "cota": is_quota(err), "erro": _short(err, 200)})


def error(where: str, err) -> None:
    _add({"tipo": "erro", "nome": where, "ok": False, "erro": _short(err, 300)})


def event(name: str, detail: str = "") -> None:
    _add({"tipo": "evento", "nome": name, "ok": True, "erro": "", "args": detail})


def snapshot() -> dict:
    with _lock:
        evs = list(_events)
        tools = {k: dict(v) for k, v in _tools.items()}
        counts, quota = dict(_counts), dict(_quota)
    errors = [e for e in evs if not e.get("ok")]
    return {"desde": _t0, "eventos": evs, "erros": errors, "ferramentas": tools,
            "api": counts, "cota": quota}


def summary_text() -> str:
    s = snapshot()
    up = int(time.time() - s["desde"])
    lines = [f"**Ligado há** {up // 3600}h{(up % 3600) // 60:02d}m"]
    if s["api"]:
        lines.append("**Chamadas à IA:** " + ", ".join(
            f"{k} {v}" + (f" ({s['cota'][k]}× sem cota)" if s["cota"].get(k) else "")
            for k, v in sorted(s["api"].items())))
    if s["ferramentas"]:
        top = sorted(s["ferramentas"].items(), key=lambda kv: -kv[1]["n"])[:10]
        lines.append("\n| ferramenta | usos | erros | média |\n|---|---|---|---|")
        for n, t in top:
            lines.append(f"| {n} | {t['n']} | {t['erros']} | {t['ms'] / max(1, t['n']) / 1000:.1f}s |")
    errs = s["erros"][-6:]
    if errs:
        lines.append("\n**Últimos erros:**")
        for e in reversed(errs):
            lines.append(f"- {time.strftime('%H:%M', time.localtime(e['t']))} · {e['nome']}: {e.get('erro', '')}")
    else:
        lines.append("\nNenhum erro nesta sessão.")
    return "\n".join(lines)
