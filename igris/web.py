"""Painel web do Igris na rede local (celular, tablet, outro computador).

Abre em http://<ip-do-mac>:8765. O acesso é por um token secreto: o link com o token aparece
como QR code no quadro (Ajustes › Painel web › Mostrar QR, ou "mostra o painel web").
Depois do primeiro acesso o navegador guarda um cookie e o link limpo funciona.

Segurança:
- Só aceita aparelhos da rede local (IPs privados). Nada fica exposto à internet.
- Sem o token, nenhuma rota /api responde. "Trocar token" desconecta todos os aparelhos.
- Ações sensíveis pedem confirmação NO PRÓPRIO PAINEL (quem pediu pelo painel confirma pelo painel).
- Imagens: só arquivos dentro de data/ do Igris.

No celular: "Adicionar à tela de início" vira um app (PWA).
Só biblioteca padrão do Python, nenhuma dependência nova.
"""
from __future__ import annotations

import ipaddress
import json
import secrets
import socket
import threading
import time
import uuid
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from . import channel, diag, settings
from .paths import DATA, ROOT

STATIC = Path(__file__).parent / "web_static"
ICON = ROOT / "assets" / "icon.png"
MAX_FEED = 300

_server: ThreadingHTTPServer | None = None
_srv_lock = threading.Lock()
_hooked = False


# ── feed de eventos (o que o painel mostra ao vivo) ─────────────────────────
class Feed:
    def __init__(self):
        self.items: list[dict] = []
        self.next_id = 1
        self.cond = threading.Condition()
        self.pending: dict[str, dict] = {}   # confirmações esperando o painel

    def add(self, etype: str, /, **data) -> None:
        with self.cond:
            self.items.append({"id": self.next_id, "t": time.time(), **data, "type": etype})
            self.next_id += 1
            del self.items[:-MAX_FEED]
            self.cond.notify_all()

    def since(self, last: int, wait: float = 25.0) -> list[dict]:
        end = time.time() + wait
        with self.cond:
            if last >= self.next_id:  # o Igris reiniciou e a numeração voltou: manda o recente
                last = max(0, self.next_id - 40)
            while True:
                out = [e for e in self.items if e["id"] > last]
                left = end - time.time()
                if out or left <= 0:
                    return out[-100:]
                self.cond.wait(left)

    def ask(self, question: str, timeout: float = 120) -> bool:
        key = uuid.uuid4().hex[:10]
        p = {"event": threading.Event(), "ok": False, "q": question}
        self.pending[key] = p
        self.add("confirm", key=key, text=question)
        p["event"].wait(timeout)
        self.pending.pop(key, None)
        self.add("confirm_done", key=key, ok=p["ok"])
        return p["ok"]

    def answer(self, key: str, ok: bool) -> bool:
        p = self.pending.get(key)
        if not p:
            return False
        p["ok"] = bool(ok)
        p["event"].set()
        return True


feed = Feed()


def _img_url(path: str | None) -> str | None:
    if not path:
        return None
    try:
        rel = Path(path).resolve().relative_to(DATA.resolve())
    except Exception:
        return None
    return "/api/file?p=" + quote(str(rel))


def _hook_bus() -> None:
    """Liga os sinais da interface ao feed (uma vez)."""
    global _hooked
    if _hooked:
        return
    _hooked = True
    from PyQt6.QtCore import Qt

    from .bus import bus
    d = Qt.ConnectionType.DirectConnection  # roda em quem emitiu; o feed é thread-safe

    def safe(fn):  # exceção num slot derruba o app inteiro no PyQt6: nunca deixa escapar
        def run(*a):
            try:
                fn(*a)
            except Exception as e:
                diag.error("painel", e)
        return run
    bus.user_text.connect(safe(lambda t: feed.add("user", text=t, via=channel.current())), d)
    bus.assistant_text.connect(safe(lambda t: feed.add("assistant", text=t)), d)
    bus.board.connect(safe(lambda c: feed.add("board", title=c.get("title", ""), text=c.get("text", ""),
                                              image=_img_url(c.get("image")), kind=c.get("kind", "info"))), d)
    bus.log.connect(safe(lambda t: feed.add("log", text=t)), d)
    bus.state.connect(safe(lambda s: (_state.__setitem__("engine", s), feed.add("state", state=s))), d)
    bus.tool_event.connect(safe(lambda n, a: feed.add("tool", name=n)), d)


_state: dict = {"engine": "offline"}


# ── ações ───────────────────────────────────────────────────────────────────
def _system() -> dict:
    import shutil

    import psutil
    out = {"cpu": round(psutil.cpu_percent(interval=None)), "ram": round(psutil.virtual_memory().percent),
           "disk_gb": round(shutil.disk_usage("/").free / 1e9)}
    b = psutil.sensors_battery()
    if b:
        out.update(battery=round(b.percent), plugged=bool(b.power_plugged))
    return out


def state() -> dict:
    from . import runtime
    from .tools import registry
    eng = runtime.engine
    s = settings.load()
    routines = []
    try:
        routines = sorted(json.loads((DATA / "routines.json").read_text()).keys())
    except Exception:
        pass
    reminders = []
    try:
        items = sorted(json.loads((DATA / "reminders.json").read_text()), key=lambda i: i["at"])[:6]
        reminders = [{"text": i["text"], "at": i["at"]} for i in items]
    except Exception:
        pass
    return {
        "name": s.get("assistant_name") or "Igris",
        "engine": _state["engine"],
        "muted": bool(eng and eng.muted),
        "awake": bool(eng and (eng.awake or not eng.wake_mode())),
        "speaking": bool(eng and eng.speaking),
        "brain": s.get("brain") or "gemini",
        "tts": s.get("tts_engine") or "gemini",
        "proactive": bool(s.get("proactive")),
        "system": _system(),
        "routines": routines,
        "reminders": reminders,
        "has_spotify": "spotify_control" in registry.TOOLS,
        "pending": [{"key": k, "text": p["q"]} for k, p in list(feed.pending.items())],
        "last_id": feed.next_id - 1,
    }


def chat(text: str, where: str = "aqui") -> dict:
    from . import agent, runtime
    text = (text or "").strip()
    if not text:
        return {"error": "mensagem vazia"}
    if where == "mac":  # manda para o Igris do Mac, que responde em voz lá
        if runtime.engine is None:
            return {"error": "o Igris do Mac não está rodando"}
        runtime.engine.send_text(text)
        feed.add("user", text=text, via="painel→mac")
        return {"status": "enviado para o Mac"}
    feed.add("user", text=text, via="painel")

    def run():
        hooks = {"confirm": lambda q, timeout: feed.ask(q, timeout),
                 "board": lambda title, body, image: None}  # o quadro já chega pelo feed (bus.board)
        try:
            with channel.use("painel", **hooks):
                reply = agent.chat("painel", text)
        except Exception as e:
            diag.error("painel", e)
            reply = f"Não consegui responder agora: {_short_err(e)}"
        feed.add("assistant", text=reply, via="painel")
        feed.add("painel_done")

    # responde já: a resposta chega pelo feed. Assim o celular não perde a resposta se a
    # conexão cair (tela apagou, troca de app, Safari matou o pedido demorado).
    threading.Thread(target=run, name="painel-chat", daemon=True).start()
    return {"status": "pensando"}


def _short_err(e: Exception) -> str:
    s = str(e)
    if diag.is_quota(e):
        return "a cota grátis do Gemini acabou por agora (tente em alguns minutos ou ligue a IA local)"
    return s[:160]


def action(name: str, arg: str = "") -> dict:
    from . import agent, runtime
    from .tools import registry
    eng = runtime.engine
    if name in ("mute", "unmute") and eng:
        eng.set_muted(name == "mute")
    elif name == "stop" and eng:
        eng.stop_speaking()
    elif name == "sleep" and eng:
        eng.go_sleep_now()
    elif name == "wake" and eng:
        eng.wake_up()
    elif name == "new_chat":
        agent.reset("painel")
    elif name == "routine":
        return registry.execute("routine_run", {"name": arg})
    elif name == "spotify":
        if arg == "pause_play":
            import subprocess
            subprocess.run(["osascript", "-e", 'tell application "Spotify" to playpause'],
                           capture_output=True, timeout=10)
            return {"status": "ok"}
        return registry.execute("spotify_control", {"action": arg})
    elif name == "proactive":
        settings.update(proactive=arg == "on")
    elif name == "screenshot":
        from . import screen
        img, path = screen.capture()
        url = _img_url(str(path))
        feed.add("board", title="Tela do Mac", text="", image=url, kind="screen")
        return {"image": url}
    else:
        return {"error": f"ação desconhecida: {name}"}
    return {"status": "ok"}


# ── servidor HTTP ───────────────────────────────────────────────────────────
def token() -> str:
    t = (settings.get("web_token") or "").strip()
    if len(t) < 16:
        t = secrets.token_urlsafe(18)
        settings.update(web_token=t)
    return t


def new_token() -> str:
    settings.update(web_token="")
    return token()


def lan_ip() -> str:
    """IP do Mac na rede local (não manda nada para fora: só escolhe a interface de saída)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def url(with_token: bool = True) -> str:
    port = int(settings.get("web_port") or 8765)
    return f"http://{lan_ip()}:{port}/" + (f"?t={token()}" if with_token else "")


_TAILSCALE_V4 = ipaddress.ip_network("100.64.0.0/10")  # rede privada do Tailscale (CGNAT)
_TAILSCALE_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")


def _private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
        if getattr(a, "ipv4_mapped", None):
            a = a.ipv4_mapped
        if a in (_TAILSCALE_V4 if a.version == 4 else _TAILSCALE_V6):
            return True
        return a.is_private or a.is_loopback or a.is_link_local
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = "Igris"
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):  # sem log no terminal
        pass

    # helpers
    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True  # o aparelho desconectou (tela apagou etc.): nada a fazer

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode(), "application/json; charset=utf-8")

    def _authed(self) -> bool:
        want = token()
        got = self.headers.get("X-Igris-Token", "")
        if not got:
            c = cookies.SimpleCookie(self.headers.get("Cookie", ""))
            got = c["jt"].value if "jt" in c else ""
        return bool(got) and secrets.compare_digest(got, want)

    def _guard(self) -> bool:
        if not _private(self.client_address[0]):
            self._send(403, b"so na rede local", "text/plain")
            return False
        return True

    def _body(self) -> dict:
        n = min(int(self.headers.get("Content-Length") or 0), 200_000)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return {}

    # rotas
    def do_GET(self):  # noqa: N802
        if not self._guard():
            return
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/":
            t = (q.get("t") or [""])[0]
            if t and secrets.compare_digest(t, token()):
                # guarda o token num cookie e tira ele da barra de endereço
                self._send(303, b"", "text/plain", {
                    "Location": "/",
                    "Set-Cookie": f"jt={t}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict"})
                return
            page = "index.html" if self._authed() else "login.html"
            self._send(200, (STATIC / page).read_bytes(), "text/html; charset=utf-8")
            return
        if u.path == "/manifest.webmanifest":
            self._send(200, (STATIC / "manifest.webmanifest").read_bytes(), "application/manifest+json")
            return
        if u.path == "/sw.js":
            self._send(200, (STATIC / "sw.js").read_bytes(), "text/javascript", {"Service-Worker-Allowed": "/"})
            return
        if u.path == "/icon.png" and ICON.exists():
            self._send(200, ICON.read_bytes(), "image/png")
            return
        if not u.path.startswith("/api/"):
            self._send(404, b"nao encontrado", "text/plain")
            return
        if not self._authed():
            self._json({"error": "sem acesso"}, 401)
            return
        if u.path == "/api/state":
            self._json(state())
        elif u.path == "/api/feed":
            last = int((q.get("since") or ["0"])[0] or 0)
            self._json({"events": feed.since(last, 0 if last < 0 else 25)})
        elif u.path == "/api/file":
            self._file((q.get("p") or [""])[0])
        else:
            self._json({"error": "rota desconhecida"}, 404)

    def do_POST(self):  # noqa: N802
        if not self._guard():
            return
        if not self._authed():
            self._json({"error": "sem acesso"}, 401)
            return
        # SameSite=Strict no cookie + exigir JSON = outro site não consegue disparar ações
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            self._json({"error": "envie JSON"}, 415)
            return
        u = urlparse(self.path)
        b = self._body()
        if u.path == "/api/chat":
            self._json(chat(str(b.get("text", "")), str(b.get("where", "aqui"))))
        elif u.path == "/api/confirm":
            self._json({"ok": feed.answer(str(b.get("key", "")), bool(b.get("ok")))})
        elif u.path == "/api/action":
            try:
                self._json(action(str(b.get("action", "")), str(b.get("arg", ""))))
            except Exception as e:
                diag.error("painel", e)
                self._json({"error": str(e)})
        else:
            self._json({"error": "rota desconhecida"}, 404)

    def _file(self, rel: str) -> None:
        try:
            p = (DATA / rel).resolve()
            p.relative_to(DATA.resolve())
        except Exception:
            self._json({"error": "fora da pasta do Igris"}, 403)
            return
        types = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                 ".gif": "image/gif"}
        if p.suffix.lower() not in types or not p.is_file():
            self._json({"error": "não é imagem"}, 404)
            return
        self._send(200, p.read_bytes(), types[p.suffix.lower()])


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def running() -> bool:
    return _server is not None


def apply_settings() -> None:
    """Liga/desliga conforme os Ajustes (chamar na thread da interface)."""
    global _server
    on = bool(settings.get("web_enabled"))
    port = int(settings.get("web_port") or 8765)
    with _srv_lock:
        if _server and (not on or _server.server_address[1] != port):
            _stop_locked()
        if on and _server is None:
            try:
                _hook_bus()
            except Exception:
                pass
            token()
            try:
                _server = _Server(("0.0.0.0", port), Handler)  # noqa: S104 (só a rede local passa no _guard)
            except OSError as e:
                diag.error("painel", e)
                _log(f"Painel web: porta {port} ocupada ({e})")
                return
            threading.Thread(target=_server.serve_forever, name="painel-web", daemon=True).start()
            diag.event("painel web ligado", url(False))
            _log(f"Painel web: {url(False)}")


def _stop_locked() -> None:
    global _server
    if _server:
        srv, _server = _server, None
        threading.Thread(target=lambda: (srv.shutdown(), srv.server_close()), daemon=True).start()


def stop() -> None:
    with _srv_lock:
        _stop_locked()


def qr_png() -> Path:
    import qrcode
    out = DATA / "images" / "painel_qr.png"
    out.parent.mkdir(exist_ok=True)
    qrcode.make(url(True), box_size=8, border=2).save(out)
    return out


def _log(text: str) -> None:
    try:
        from .bus import bus
        bus.log.emit(text)
    except Exception:
        print(text)
