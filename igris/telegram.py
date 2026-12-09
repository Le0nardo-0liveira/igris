"""Controle pelo celular via bot do Telegram.

Como funciona:
- Você cria um bot no @BotFather e cola o token nos Ajustes (Celular · Telegram).
- A primeira pessoa que mandar /start precisa ser aprovada AQUI NA TELA do Mac; depois disso
  o bot só responde a esse ID do Telegram. Qualquer outra pessoa recebe "não autorizado".
- Texto, áudio (mensagem de voz), fotos e arquivos vão para o Igris em modo texto
  (igris/agent.py), com as mesmas ferramentas. Ações sensíveis pedem botão Confirmar no celular.
- Comandos: /print (print da tela), /status (diagnóstico), /nova (nova conversa), /ajuda.

Usa só a API HTTP do Telegram (long polling), nenhuma porta aberta no Mac.
"""
from __future__ import annotations

import queue
import threading
import time
import uuid
from pathlib import Path

import requests

from . import channel, confirm, diag, settings
from .paths import DATA

API = "https://api.telegram.org/bot{token}/{method}"
FILES = DATA / "telegram"
HELP = ("Sou o Igris, pelo celular. Mande texto, áudio, foto ou arquivo e eu faço no Mac.\n"
        "/print — print da tela do Mac\n/status — diagnóstico (erros, cota)\n"
        "/nova — começar conversa nova\n/ajuda — esta mensagem")

_bot: "Bot | None" = None
_bot_lock = threading.Lock()


class Bot:
    def __init__(self, token: str):
        self.token = token
        self._local = threading.local()  # uma Session por thread (poll x resposta não disputam conexão)
        self.running = True
        self.offset = 0
        self.jobs: queue.Queue = queue.Queue()
        self.pending: dict[str, dict] = {}   # confirmações esperando botão
        self.pairing = False
        threading.Thread(target=self._poll, name="telegram-poll", daemon=True).start()
        threading.Thread(target=self._work, name="telegram-work", daemon=True).start()

    # ── API ──────────────────────────────────────────────────────────────────
    @property
    def http(self) -> requests.Session:
        s = getattr(self._local, "s", None)
        if s is None:
            s = self._local.s = requests.Session()
        return s

    def call(self, method: str, http_timeout: float = 20, files=None, **params):
        r = self.http.post(API.format(token=self.token, method=method), data=params if files else None,
                           json=None if files else params, files=files, timeout=http_timeout)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method}: {data.get('description', r.status_code)}")
        return data["result"]

    def send(self, chat: int, text: str, **extra) -> dict | None:
        text = text.strip() or "…"
        last = None
        for i in range(0, len(text), 4000):  # limite do Telegram: 4096 caracteres
            last = self.call("sendMessage", chat_id=chat, text=text[i:i + 4000], **extra)
        return last

    def send_photo(self, chat: int, path: str | Path, caption: str = "") -> None:
        with open(path, "rb") as f:
            self.call("sendPhoto", http_timeout=60, files={"photo": f}, chat_id=chat, caption=caption[:1000])

    def send_voice(self, chat: int, path: str | Path, caption: str = "") -> None:
        with open(path, "rb") as f:
            self.call("sendVoice", http_timeout=60, files={"voice": f}, chat_id=chat, caption=caption[:1000])

    def send_audio(self, chat: int, path: str | Path, caption: str = "") -> None:
        with open(path, "rb") as f:
            self.call("sendAudio", http_timeout=60, files={"audio": (Path(path).name, f)}, chat_id=chat,
                      caption=caption[:1000], title="Recado do Igris")

    def download(self, file_id: str) -> tuple[bytes, str]:
        info = self.call("getFile", file_id=file_id)
        url = f"https://api.telegram.org/file/bot{self.token}/{info['file_path']}"
        r = self.http.get(url, timeout=120)  # noqa: S113
        r.raise_for_status()
        return r.content, info["file_path"]

    def stop(self) -> None:
        self.running = False
        for p in self.pending.values():
            p["event"].set()

    # ── laços ────────────────────────────────────────────────────────────────
    def _poll(self) -> None:
        backoff = 1
        while self.running:
            try:
                updates = self.call("getUpdates", http_timeout=35, offset=self.offset, limit=20, timeout=25,
                                    allowed_updates=["message", "callback_query"])
                backoff = 1
            except Exception as e:
                if not self.running:
                    break
                diag.error("telegram", e)
                if "Unauthorized" in str(e) or "Not Found" in str(e):
                    _log("Telegram: token inválido. Confira nos Ajustes.")
                    self.running = False
                    break
                time.sleep(backoff)
                self._local.s = None  # conexão travada: abre uma nova
                backoff = min(backoff * 2, 5)
                continue
            for u in updates:
                self.offset = u["update_id"] + 1
                try:
                    if "callback_query" in u:
                        self._on_button(u["callback_query"])
                    elif "message" in u:
                        self._on_message(u["message"])
                except Exception as e:
                    diag.error("telegram", e)

    def _on_button(self, q: dict) -> None:
        owner = int(settings.get("telegram_owner_id") or 0)
        if q["from"]["id"] != owner:
            self.call("answerCallbackQuery", callback_query_id=q["id"], text="Não autorizado.")
            return
        key, _, ans = (q.get("data") or "").rpartition(":")
        p = self.pending.get(key)
        self.call("answerCallbackQuery", callback_query_id=q["id"])
        if p and not p["event"].is_set():
            p["ok"] = ans == "1"
            p["event"].set()

    def _on_message(self, m: dict) -> None:
        user = m.get("from") or {}
        chat = m["chat"]["id"]
        owner = int(settings.get("telegram_owner_id") or 0)
        if not owner:
            if m["chat"].get("type") != "private":
                return
            self._pair(chat, user)
            return
        if user.get("id") != owner or m["chat"].get("type") != "private":
            diag.event("telegram recusado", f"ID {user.get('id')} @{user.get('username', '')}")
            if m["chat"].get("type") == "private":
                save_contact(user)
                self.send(chat, "Oi! Sou o Igris. Agora posso te mandar recados de áudio. "
                                "Só obedeço ao meu dono, então não respondo comandos. 🙂")
            else:
                self.send(chat, "Não autorizado.")
            return
        self.jobs.put(m)

    def _pair(self, chat: int, user: dict) -> None:
        if self.pairing:
            self.send(chat, "Aguarde: já tem um pedido de vínculo na tela do Mac.")
            return
        self.pairing = True
        name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x)
        uname = f"@{user['username']}" if user.get("username") else "sem @"
        self.send(chat, "Pedido recebido. Confirme na tela do Mac para eu obedecer a esta conta.")

        def ask():
            try:
                ok = confirm.ask(f"Vincular o Telegram de {name} ({uname}, ID {user.get('id')})?\n"
                                 "Essa conta vai poder controlar o Igris pelo celular.", timeout=120)
                if ok:
                    settings.update(telegram_owner_id=int(user["id"]))
                    _log(f"Telegram vinculado a {name} ({uname}).")
                    self.send(chat, "Vinculado! ✅\n\n" + HELP)
                else:
                    self.send(chat, "Vínculo recusado no Mac.")
            finally:
                self.pairing = False
        threading.Thread(target=ask, daemon=True).start()

    def _work(self) -> None:
        while self.running:
            try:
                m = self.jobs.get(timeout=1)
            except queue.Empty:
                continue
            chat = m["chat"]["id"]
            try:
                self._handle(chat, m)
            except Exception as e:
                diag.error("telegram", e)
                try:
                    self.send(chat, f"Deu erro: {str(e)[:300]}")
                except Exception:
                    pass

    # ── mensagens ────────────────────────────────────────────────────────────
    def _handle(self, chat: int, m: dict) -> None:
        text = (m.get("text") or m.get("caption") or "").strip()
        cmd = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
        if cmd in ("/start", "/ajuda", "/help"):
            self.send(chat, HELP)
            return
        if cmd == "/nova":
            from . import agent
            agent.reset(str(chat))
            self.send(chat, "Conversa nova. 🧹")
            return
        if cmd == "/status":
            self.send(chat, diag.summary_text().replace("**", ""))
            return
        if cmd == "/print":
            from . import screen
            try:
                _img, path = screen.capture()
                self.send_photo(chat, path, "Tela do Mac agora")
            except Exception as e:
                self.send(chat, f"Não consegui o print: {e}")
            return

        images, audio = [], None
        if m.get("photo"):
            data, _ = self.download(m["photo"][-1]["file_id"])
            images.append(data)
        voice = m.get("voice") or m.get("audio")
        if voice:
            data, fpath = self.download(voice["file_id"])
            mime = voice.get("mime_type") or ("audio/ogg" if fpath.endswith(".oga") else "audio/mpeg")
            audio = (data, mime)
        if m.get("document"):
            doc = m["document"]
            data, _ = self.download(doc["file_id"])
            FILES.mkdir(exist_ok=True)
            dest = FILES / (doc.get("file_name") or f"arquivo_{int(time.time())}")
            dest.write_bytes(data)
            text = (text + "\n\n" if text else "") + f"[Arquivo recebido e salvo no Mac em: {dest}] (use read_file se precisar)"
        if not (text or images or audio):
            self.send(chat, "Ainda não entendo esse tipo de mensagem.")
            return

        _log(f"📱 Telegram: {text[:120] if text else ('🎤 áudio' if audio else '🖼 foto')}")
        from . import agent
        hooks = {"confirm": lambda q, timeout: self.ask(chat, q, timeout),
                 "board": lambda title, body, image: self._board(chat, title, body, image)}
        done = threading.Event()

        def typing():  # o Telegram apaga o "digitando…" depois de ~5 s
            while not done.is_set() and self.running:
                try:
                    self.call("sendChatAction", http_timeout=10, chat_id=chat, action="typing")
                except Exception:
                    pass
                done.wait(4)
        threading.Thread(target=typing, name="telegram-typing", daemon=True).start()
        try:
            with channel.use("telegram", **hooks):
                reply = agent.chat(str(chat), text, images, audio)
        finally:
            done.set()
        self.send(chat, reply)
        _log(f"📱 → {reply[:160]}")

    def _board(self, chat: int, title: str, text: str, image: str | None) -> None:
        if image and Path(image).exists():
            self.send_photo(chat, image, title)
        if text and len(text) > 40:
            self.send(chat, f"{title}\n\n{text}".replace("**", "").replace("## ", ""))

    def ask(self, chat: int, question: str, timeout: float = 90) -> bool:
        """Confirmação com botões no Telegram (o pedido veio do celular)."""
        key = uuid.uuid4().hex[:10]
        p = {"event": threading.Event(), "ok": False}
        self.pending[key] = p
        kb = {"inline_keyboard": [[{"text": "✅ Confirmar", "callback_data": f"{key}:1"},
                                   {"text": "✖️ Cancelar", "callback_data": f"{key}:0"}]]}
        msg = self.send(chat, "⚠️ " + question, reply_markup=kb)
        p["event"].wait(max(timeout, 120))
        self.pending.pop(key, None)
        try:
            self.call("editMessageText", chat_id=chat, message_id=msg["message_id"],
                      text="⚠️ " + question + ("\n\n✅ confirmado" if p["ok"] else "\n\n✖️ cancelado"))
        except Exception:
            pass
        return p["ok"]


def _log(text: str) -> None:
    try:
        from .bus import bus
        bus.log.emit(text)
    except Exception:
        print(text)


def apply_settings() -> None:
    """Liga, desliga ou troca o token do bot conforme os Ajustes."""
    global _bot
    on = bool(settings.get("telegram_enabled"))
    token = (settings.get("telegram_token") or "").strip()
    with _bot_lock:
        if _bot and (not on or _bot.token != token or not _bot.running):
            _bot.stop()
            _bot = None
        if on and token and _bot is None:
            _bot = Bot(token)
            diag.event("telegram ligado")


def stop() -> None:
    global _bot
    with _bot_lock:
        if _bot:
            _bot.stop()
            _bot = None


# ── contatos (amigos que deram /start no bot) ──────────────────────────────
CONTACTS = DATA / "telegram_contacts.json"


def contacts() -> list[dict]:
    import json
    try:
        return json.loads(CONTACTS.read_text())
    except Exception:
        return []


def save_contact(user: dict) -> bool:
    """Guarda quem mandou mensagem ao bot (para o Igris poder mandar áudio). True se novo."""
    import json
    uid = user.get("id")
    if not uid:
        return False
    items = contacts()
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or str(uid)
    for c in items:
        if c["id"] == uid:
            c.update(nome=name, usuario=user.get("username", ""))
            break
    else:
        items.append({"id": uid, "nome": name, "usuario": user.get("username", "")})
        _log(f"📇 Telegram: novo contato {name}")
        CONTACTS.write_text(json.dumps(items, ensure_ascii=False, indent=1))
        return True
    CONTACTS.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    return False


def bot() -> "Bot | None":
    return _bot if _bot and _bot.running else None


def notify(text: str, image: str | None = None) -> bool:
    """Manda um aviso para o celular do dono (ex.: lembrete, alerta). False se não der."""
    owner = int(settings.get("telegram_owner_id") or 0)
    b = _bot
    if not (b and b.running and owner):
        return False
    try:
        if image:
            b.send_photo(owner, image, text)
        else:
            b.send(owner, text)
        return True
    except Exception as e:
        diag.error("telegram", e)
        return False
