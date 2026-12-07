"""Resolver o que está na tela: aperte ⌘1 (ou diga "Jarvis, resolve isso"), arraste um
retângulo por cima de uma conta, exercício, pergunta ou erro, e o Jarvis resolve direto.

- Matemática: passos curtos, resposta grande e, se tiver função de x, a curva desenhada.
  O número final é conferido pelo código (plugins.graficos.calc), não fica só na palavra da IA.
- Pergunta / código / texto: resposta curta falada e os detalhes no quadro.
O recorte usa o `screencapture -i` do próprio macOS (Esc cancela).
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import threading
import time

from PyQt6.QtCore import QObject, pyqtSignal

from jarvis import ai, board, diag, screen
from jarvis.tools import tool

HOTKEY = "cmd+1"

PROMPT = """Você é o Jarvis. A imagem é um recorte da tela que o usuário selecionou para você RESOLVER.
Descubra o que é e resolva direto, em português do Brasil, sem perguntar nada.
Responda SÓ com um JSON assim:
{"tipo": "matematica" | "pergunta" | "codigo" | "texto",
 "titulo": "até 5 palavras",
 "enunciado": "a questão transcrita numa linha (use ^ para potência, √ para raiz)",
 "passos": ["até 6 passos curtos; em matemática cada passo mostra a conta daquele passo"],
 "resposta": "a resposta final, curta (ex.: \\"x = 1 ou x = 3\\", \\"R$ 240,00\\", \\"Brasília\\")",
 "valor": "SÓ se a resposta final for UM número: a expressão em Python que dá esse número (ex.: \\"(3*4+2)/7\\"); senão \\"\\"",
 "funcao": "se houver uma função de x que valha desenhar (equação, gráfico, função): ela em Python, ex.: \\"2*x**2-8*x+6\\"; senão \\"\\"",
 "x_min": -10, "x_max": 10,
 "detalhes": "markdown com a explicação para pergunta/código/texto (em matemática pode ficar vazio)",
 "fala": "uma frase curta e natural para falar a resposta em voz"}
Escolha x_min/x_max para mostrar o que importa (raízes, vértice, cruzamentos).
Se não der para ler a imagem, use tipo "texto" e diga o que faltou em "resposta"."""

_lock = threading.Lock()


def _json(raw: str) -> dict:
    s = re.sub(r"^```(?:json)?|```$", "", (raw or "").strip()).strip()
    try:
        d = json.loads(s)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", s, re.S)
        d = json.loads(m.group(0)) if m else {}
    return d if isinstance(d, dict) else {}


def _num(v, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _nice(raw: float) -> float:
    """Passo "redondo" (1, 2, 2,5, 5 × 10^k) mais próximo acima de raw."""
    raw = abs(raw) or 1.0
    mag = 10 ** math.floor(math.log10(raw))
    return next(s * mag for s in (1, 2, 2.5, 5, 10) if s * mag >= raw - 1e-12)


def _marks(xs: list[float], ys: list[float], f: str, calc) -> list[dict]:
    """Raízes (onde a curva cruza o zero, refinadas por bisseção) e o mínimo/máximo de dentro."""
    from jarvis import charts
    out = []
    n = len(xs)
    for i in range(n - 1):
        a, b, ya, yb = xs[i], xs[i + 1], ys[i], ys[i + 1]
        if ya == 0 or ya * yb < 0:
            if ya != 0:
                for _ in range(40):
                    m = (a + b) / 2
                    ym = calc(f, {"x": m})
                    if ya * ym <= 0:
                        b, yb = m, ym
                    else:
                        a, ya = m, ym
            r = a if ya == 0 else (a + b) / 2
            fi = (r - xs[0]) / (xs[-1] - xs[0]) * (n - 1)
            if not any(abs(fi - o["i"]) < 0.5 for o in out):
                out.append({"i": fi, "y": 0.0, "label": f"x = {charts.fmt(round(r, 6), short=False)}"})
    for k, pick in ((ys.index(min(ys)), "mín"), (ys.index(max(ys)), "máx")):
        if 0 < k < n - 1 and len(out) < 6:
            out.append({"i": float(k), "y": ys[k], "label": f"{pick} {charts.fmt(ys[k], short=False)}"})
    return out[:6]


def capture_region() -> str | None:
    """Abre o recorte do macOS e devolve o caminho do PNG (None se o usuário apertou Esc)."""
    screen.SHOTS.mkdir(exist_ok=True)
    path = screen.SHOTS / f"recorte_{time.strftime('%Y%m%d_%H%M%S')}.png"
    subprocess.run(["screencapture", "-i", "-x", "-o", str(path)], timeout=300)
    return str(path) if path.exists() and path.stat().st_size > 0 else None


def solve(path: str, question: str = "") -> dict:
    """Lê o recorte, resolve e mostra no quadro. Devolve o resumo para falar."""
    from PIL import Image
    from plugins.graficos import calc
    from jarvis import charts

    board.show("Questão", "", image=path, kind="image")   # aparece já, enquanto a IA pensa
    img = Image.open(path)
    prompt = PROMPT + (f"\n\nO usuário disse: {question}" if question else "")
    d = _json(ai.vision([screen.to_jpeg(img, max_side=1600, quality=85)], prompt, json_mode=True, timeout_s=25))
    if not d:
        board.show("⚠️ Não entendi", "Não consegui ler o recorte. Tente pegar a questão inteira e com zoom.")
        return {"error": "não consegui ler o recorte"}

    tipo = str(d.get("tipo") or "texto")
    titulo = str(d.get("titulo") or "Resolvido")[:60]
    resposta = str(d.get("resposta") or "").strip()
    passos = [str(p) for p in (d.get("passos") or []) if str(p).strip()][:6]
    enunciado = str(d.get("enunciado") or "").strip()
    conferido = None

    if tipo == "matematica":
        if d.get("valor"):
            try:
                conferido = calc(str(d["valor"]))
                if not resposta:
                    resposta = charts.fmt(conferido, short=False)
            except Exception:
                conferido = None
        series, labels, marks = [], [], []
        f = str(d.get("funcao") or "").strip()
        if f:
            x0, x1 = _num(d.get("x_min"), -10), _num(d.get("x_max"), 10)
            if x1 <= x0:
                x0, x1 = -10, 10
            step = _nice((x1 - x0) / 48)
            x0 = math.floor(x0 / step) * step
            n = min(200, int(math.ceil((x1 - x0) / step)))
            xs = [round(x0 + i * step, 10) for i in range(n + 1)]
            ys = []
            try:
                ys = [calc(f, {"x": x}) for x in xs]
            except Exception:
                ys = []
            if ys:
                pretty = f.replace("**", "^").replace("*", "")
                series = [{"name": f"f(x) = {pretty}", "values": ys}]
                tick = _nice((xs[-1] - xs[0]) / 6)
                labels = [charts.fmt(x, short=False) if abs(x / tick - round(x / tick)) < 1e-6 else "" for x in xs]
                marks = _marks(xs, ys, f, calc)
        plot = {"kind": "linha", "labels": labels, "series": series, "function": bool(series), "marks": marks,
                "result": {"label": "Resposta", "text": resposta or "—"}, "steps": passos}
        text = (f"**{enunciado}**\n\n" if enunciado else "") + "\n".join(f"{i + 1}. {p}" for i, p in enumerate(passos)) \
            + f"\n\n## {resposta}"
        board.show(f"🧮 {titulo}", text, kind="chart", data={"plot": plot, "caption": enunciado})
    else:
        det = str(d.get("detalhes") or "").strip()
        body = (f"## {resposta}\n\n" if resposta else "") + (det or "\n".join(f"- {p}" for p in passos))
        board.show(("💻 " if tipo == "codigo" else "💡 ") + titulo, body, kind="info")

    out = {"ok": True, "tipo": tipo, "resposta": resposta, "fala": str(d.get("fala") or resposta)}
    if conferido is not None:
        out["conferido_pelo_codigo"] = round(conferido, 10)
    return out


class _Bridge(QObject):
    captured = pyqtSignal(str)   # recorte pronto (vem da thread) → painel na thread da interface


_bridge: _Bridge | None = None
_panel = None


def _ask_send(path: str) -> None:
    """Mostra o painel com a miniatura, o campo de pergunta e o botão Enviar."""
    global _panel
    from jarvis.ui.send_panel import SendPanel
    _panel = SendPanel(path)
    _panel.sent.connect(lambda q: _solve_async(path, q))
    _panel.cancelled.connect(_lock.release)
    _panel.destroyed.connect(lambda *_: globals().__setitem__("_panel", None))
    _panel.popup()


def _solve_async(path: str, question: str) -> None:
    from jarvis import runtime
    if runtime.engine:   # já abre a conexão de voz enquanto a IA lê o recorte (em paralelo)
        try:
            runtime.engine.wake_up(sound=False)
        except Exception:
            pass

    def run():
        try:
            out = solve(path, question)
            from jarvis import runtime
            if runtime.engine and out.get("ok"):
                runtime.engine.send_text(
                    "[RESOLVI UM RECORTE DA TELA; a solução já está no quadro] Fale para o usuário, em uma frase "
                    f"curta e natural, sem repetir os passos: {out['fala']}")
        except Exception as e:
            diag.error("resolver", e)
            board.show("⚠️ Resolver", f"Não deu certo: {e}")
        finally:
            _lock.release()

    threading.Thread(target=run, daemon=True, name="resolver").start()


def from_hotkey() -> None:
    """⌘1: recorta → painel com Enviar (e pergunta opcional) → resolve e o Jarvis fala a resposta.
    Roda na thread da interface (o atalho chama por QTimer)."""
    global _bridge
    if _panel is not None:   # painel já aberto: só traz de volta
        _panel.popup()
        return
    if not _lock.acquire(blocking=False):
        return   # recorte aberto ou resolvendo
    if _bridge is None:
        _bridge = _Bridge()
        _bridge.captured.connect(_ask_send)

    def run():
        sent = False
        try:
            if not screen.screen_recording_ok():
                screen.request_screen_recording()
                board.show("⚠️ Permissão", screen.SCREEN_HELP)
                return
            path = capture_region()
            if path:
                _bridge.captured.emit(path)   # o painel solta o lock (Cancelar) ou o envio solta
                sent = True
        except Exception as e:
            diag.error("resolver", e)
            board.show("⚠️ Resolver", f"Não deu certo: {e}")
        finally:
            if not sent:
                _lock.release()

    threading.Thread(target=run, daemon=True, name="recorte").start()


@tool(description="RESOLVE algo da tela: abre o recorte para o usuário arrastar por cima de uma conta, exercício, "
                  "pergunta, código ou erro, e resolve direto (passos e resposta no quadro, gráfico se tiver função). "
                  "Use quando ele disser 'resolve isso', 'responde essa questão', 'olha essa conta'. "
                  "Atalho: ⌘1. Depois fale só a resposta em uma frase.",
      params={"question": "string?: o que o usuário quer com o recorte, se ele disse algo além de 'resolve'"})
def resolver_tela(question=""):
    if not _lock.acquire(blocking=False):
        return {"error": "já tem um recorte aberto"}
    try:
        if not screen.screen_recording_ok():
            screen.request_screen_recording()
            return {"error": screen.SCREEN_HELP}
        path = capture_region()
        if not path:
            return {"status": "cancelado"}
        return solve(path, question)
    finally:
        _lock.release()
