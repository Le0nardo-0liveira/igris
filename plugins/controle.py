"""computer_control: mouse e teclado, de forma conservadora.

O alvo do clique é achado pela visão (print da tela → Gemini devolve a caixa do elemento).
O Jarvis marca o alvo no quadro e pede confirmação sempre que o clique não for óbvio
(alvo incerto, ambíguo ou com cara de ação sensível como enviar/comprar/apagar).
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import unicodedata

from PIL import ImageDraw

from jarvis import ai, board, confirm, screen
from jarvis.paths import DATA
from jarvis.tools import tool

_RISKY = ("enviar", "send", "comprar", "buy", "pagar", "pay", "finalizar", "checkout", "apagar", "excluir",
          "deletar", "delete", "remover", "remove", "confirmar", "confirm", "aceitar", "accept", "permitir",
          "allow", "instalar", "install", "sair", "logout", "sign out", "desinstalar", "formatar", "transferir",
          "publicar", "postar", "post", "assinar", "subscribe", "lixeira", "trash", "reset")

_LOCATE = """Você vê um print da tela de um Mac. Encontre o elemento de interface descrito como: "{target}".
Responda SÓ com JSON:
{{"found": true/false, "box_2d": [ymin, xmin, ymax, xmax] (inteiros 0-1000, normalizados à imagem),
 "label": "texto ou descrição curta do elemento encontrado", "confidence": "alta" | "media" | "baixa",
 "ambiguous": true se houver mais de um elemento que combine}}
Se não tiver certeza de que o elemento existe, use found=false. Não chute."""


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


def _risky(*texts: str) -> bool:
    t = " ".join(_norm(x) for x in texts)
    return any(re.search(rf"\b{re.escape(_norm(w))}", t) for w in _RISKY)


def _parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    data = json.loads(m.group(0) if m else text)
    return data[0] if isinstance(data, list) else data


def locate(target: str) -> dict:
    """Acha o alvo na tela principal. Devolve pontos (x, y) no sistema do mouse + imagem marcada."""
    if not screen.screen_recording_ok():
        screen.request_screen_recording()
        raise PermissionError(screen.SCREEN_HELP)
    img, _ = screen.capture()
    data = _parse_json(ai.vision([screen.to_jpeg(img, max_side=2000, quality=85)],
                                 _LOCATE.format(target=target), json_mode=True))
    if not data.get("found") or not data.get("box_2d"):
        return {"found": False}
    y0, x0, y1, x1 = [max(0, min(1000, float(v))) for v in data["box_2d"]]
    if x1 <= x0 or y1 <= y0:
        return {"found": False}
    w_pt, h_pt = screen.main_size_points()
    cx, cy = (x0 + x1) / 2000, (y0 + y1) / 2000  # centro, de 0 a 1
    # marca o alvo no print (em pixels) para mostrar no quadro
    W, H = img.size
    box = (x0 / 1000 * W, y0 / 1000 * H, x1 / 1000 * W, y1 / 1000 * H)
    draw = ImageDraw.Draw(img)
    r = max(14, W // 120)
    draw.rectangle(box, outline=(255, 40, 40), width=max(3, W // 600))
    draw.ellipse((cx * W - r, cy * H - r, cx * W + r, cy * H + r), outline=(255, 40, 40), width=max(3, W // 600))
    pad_x, pad_y = W * 0.18, H * 0.16
    crop = img.crop((max(0, box[0] - pad_x), max(0, box[1] - pad_y), min(W, box[2] + pad_x), min(H, box[3] + pad_y)))
    marked = DATA / "screens" / f"alvo_{time.strftime('%Y%m%d_%H%M%S')}.png"
    crop.save(marked)
    return {"found": True, "x": round(cx * w_pt), "y": round(cy * h_pt), "label": data.get("label") or target,
            "confidence": str(data.get("confidence", "baixa")).lower(), "ambiguous": bool(data.get("ambiguous")),
            "image": str(marked)}


# ---------- eventos de mouse e teclado (Quartz, sem dependência nova) ----------

def _mouse_click(x: float, y: float, button: str = "left", count: int = 1) -> None:
    import Quartz as Q
    down, up, btn = {
        "left": (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp, Q.kCGMouseButtonLeft),
        "right": (Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp, Q.kCGMouseButtonRight),
    }[button]
    pt = (x, y)
    Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, pt, btn))
    time.sleep(0.08)
    for i in range(1, count + 1):
        for kind in (down, up):
            ev = Q.CGEventCreateMouseEvent(None, kind, pt, btn)
            Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventClickState, i)
            Q.CGEventPost(Q.kCGHIDEventTap, ev)
            time.sleep(0.03)
        time.sleep(0.06)


def _mouse_move(x: float, y: float) -> None:
    import Quartz as Q
    Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, (x, y), Q.kCGMouseButtonLeft))


def _scroll(direction: str, amount: int) -> None:
    import Quartz as Q
    n = max(1, min(30, int(amount or 5)))
    dy = {"up": n, "down": -n}.get(direction, 0)
    dx = {"left": n, "right": -n}.get(direction, 0)
    Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitLine, 2, dy, dx))


def _type_text(text: str) -> None:
    """Digita qualquer texto (com acentos e emojis) no campo em foco."""
    import Quartz as Q
    for i in range(0, len(text), 16):
        chunk = text[i:i + 16]
        for down in (True, False):
            ev = Q.CGEventCreateKeyboardEvent(None, 0, down)
            Q.CGEventKeyboardSetUnicodeString(ev, len(chunk.encode("utf-16-le")) // 2, chunk)
            Q.CGEventPost(Q.kCGHIDEventTap, ev)
        time.sleep(0.02)


_KEYCODES = {"enter": 36, "return": 36, "tab": 48, "space": 49, "espaço": 49, "backspace": 51, "delete": 51,
             "apagar": 51, "esc": 53, "escape": 53, "left": 123, "esquerda": 123, "right": 124, "direita": 124,
             "down": 125, "baixo": 125, "up": 126, "cima": 126, "home": 115, "end": 119, "pageup": 116,
             "pagedown": 121, "forwarddelete": 117, "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96,
             "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111}
_MODS = {"cmd": "command", "command": "command", "comando": "command", "ctrl": "control", "control": "control",
         "alt": "option", "option": "option", "opt": "option", "shift": "shift"}


def keys_script(combo: str) -> str:
    """'cmd+shift+t' → AppleScript do System Events."""
    parts = [p.strip().lower() for p in re.split(r"[+\-](?=.)", combo.strip()) if p.strip()]
    if not parts:
        raise ValueError("tecla vazia")
    *mods, key = parts
    bad = [m for m in mods if m not in _MODS]
    if bad:
        raise ValueError(f"modificador desconhecido: {bad[0]} (use cmd, ctrl, alt/option, shift)")
    using = f" using {{{', '.join(_MODS[m] + ' down' for m in mods)}}}" if mods else ""
    if key in _KEYCODES:
        return f'tell application "System Events" to key code {_KEYCODES[key]}{using}'
    if len(key) == 1:
        k = key.replace("\\", "\\\\").replace('"', '\\"')
        return f'tell application "System Events" to keystroke "{k}"{using}'
    raise ValueError(f"tecla desconhecida: {key}")


def _press(combo: str) -> None:
    r = subprocess.run(["osascript", "-e", keys_script(combo)], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())


def needs_confirm(found: dict, target: str) -> bool:
    return found["confidence"] != "alta" or found["ambiguous"] or _risky(target, found["label"])


@tool(description="ÚLTIMO RECURSO para mexer no mouse e teclado do Mac: clicar em algo visível na tela "
                  "(o alvo é achado pela visão e marcado no quadro; cliques não óbvios pedem confirmação), "
                  "digitar texto no campo em foco, apertar atalhos (ex.: cmd+c, enter), rolar, ou só localizar algo. "
                  "NÃO use para WhatsApp (whatsapp_send), Spotify (spotify_*), e-mail (email_*), sites "
                  "(browser_control), arquivos (file_controller) ou ajustes do Mac (computer_settings): eles têm tools próprias "
                  "e mais seguras.",
      params={"action": "string[click|double_click|right_click|locate|move|type|key|scroll]: o que fazer",
              "target": "string?: o que clicar/achar, descrito como aparece na tela (ex.: 'botão azul Salvar')",
              "text": "string?: texto para digitar (type)",
              "keys": "string?: atalho para 'key', ex.: cmd+c, cmd+shift+t, enter, esc",
              "direction": "string[up|down|left|right]?: direção do scroll",
              "amount": "integer?: quanto rolar (1-30, padrão 5)"})
def computer_control(action, target="", text="", keys="", direction="down", amount=5):
    if action != "locate" and not screen.accessibility_ok():
        return {"error": screen.ACCESSIBILITY_HELP}
    if action == "type":
        if not text:
            return {"error": "diga o texto em 'text'"}
        _type_text(text)
        return {"status": "digitado", "caracteres": len(text)}
    if action == "key":
        if not keys:
            return {"error": "diga o atalho em 'keys' (ex.: cmd+c)"}
        _press(keys)
        return {"status": "ok", "teclas": keys}
    if action == "scroll" and not target:
        _scroll(direction, amount)
        return {"status": "rolado", "direcao": direction}

    if not target:
        return {"error": "diga o alvo em 'target' (como ele aparece na tela)"}
    found = locate(target)
    if not found["found"]:
        return {"error": f"não achei “{target}” na tela. Peça para o usuário descrever melhor ou use screen_process "
                         f"para ver o que está aberto. Não clique às cegas."}
    where = f"“{found['label']}” em ({found['x']}, {found['y']}) · confiança {found['confidence']}"
    board.show("🎯 Alvo na tela", where, image=found["image"], kind="image")
    if action == "locate":
        return {"status": "achado", "alvo": found["label"], "x": found["x"], "y": found["y"],
                "confianca": found["confidence"], "ambiguo": found["ambiguous"]}
    if action == "move":
        _mouse_move(found["x"], found["y"])
        return {"status": "mouse em cima", "alvo": found["label"]}
    if action == "scroll":
        _mouse_move(found["x"], found["y"])
        time.sleep(0.05)
        _scroll(direction, amount)
        return {"status": "rolado", "alvo": found["label"], "direcao": direction}

    verb = {"click": "Clicar", "double_click": "Dar duplo clique", "right_click": "Clicar com o botão direito"}[action]
    if needs_confirm(found, target):
        if not confirm.ask(f"{verb} em “{found['label']}”?\n(marcado em vermelho no quadro)"):
            return {"status": "cancelado", "detail": "O usuário NÃO confirmou o clique. Não tente de novo sem ele pedir."}
    _mouse_click(found["x"], found["y"], "right" if action == "right_click" else "left",
                 2 if action == "double_click" else 1)
    return {"status": "clicado", "alvo": found["label"], "x": found["x"], "y": found["y"]}
