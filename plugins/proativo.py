"""Modo proativo: o Jarvis fala sozinho quando faz sentido.

- Bom dia: no primeiro uso depois do horário do resumo (padrão 08:00, até 13h), resume o dia:
  agenda de hoje, lembretes, e-mails não lidos e clima.
- Compromissos: avisa X minutos antes de cada evento da Google Agenda (com o link da reunião).
- Pausa: depois de muito tempo seguido no Mac, sugere uma pausa.
- Boa noite: no começo do horário silencioso, se você ainda estiver no Mac, um aviso leve.
- Longe do Mac (tela bloqueada ou sem mexer há 5 min): o aviso vai para o celular (Telegram) se
  estiver ligado; senão fica guardado e ele conta quando você voltar.

Nada é dito no horário silencioso (exceto compromissos), nem durante a gravação de reunião.
Estado em data/proactive.json.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

from jarvis import board, channel, diag, runtime, settings
from jarvis.paths import DATA
from jarvis.tools import tool

FILE = DATA / "proactive.json"
TICK = 30
AWAY_AFTER = 300           # 5 min sem mexer = longe do Mac
_lock = threading.Lock()
_mem = {"active_since": None, "away_since": None, "last_cal": 0.0, "events": []}


# ── estado ───────────────────────────────────────────────────────────────────
def _load() -> dict:
    try:
        return json.loads(FILE.read_text())
    except Exception:
        return {}


def _save(st: dict) -> None:
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1))
    tmp.replace(FILE)


# ── contexto do Mac ──────────────────────────────────────────────────────────
def idle_seconds() -> float:
    """Segundos desde o último toque no teclado/mouse."""
    try:
        out = subprocess.run(["ioreg", "-c", "IOHIDSystem"], capture_output=True, text=True, timeout=5).stdout
        m = re.search(r'"HIDIdleTime" = (\d+)', out)
        return int(m.group(1)) / 1e9 if m else 0.0
    except Exception:
        return 0.0


def screen_locked() -> bool:
    try:
        import Quartz
        d = Quartz.CGSessionCopyCurrentDictionary() or {}
        return bool(d.get("CGSSessionScreenIsLocked"))
    except Exception:
        return False


def _hm(s: str) -> tuple[int, int] | None:
    m = re.match(r"^\s*(\d{1,2})(?::(\d{2}))?\s*$", s or "")
    return (int(m.group(1)) % 24, int(m.group(2) or 0)) if m else None


def in_quiet(now: datetime, quiet: str) -> bool:
    """quiet = "23:00-07:00" (pode virar a meia-noite)."""
    try:
        a, b = (quiet or "").split("-")
        ha, hb = _hm(a), _hm(b)
    except ValueError:
        return False
    if not ha or not hb:
        return False
    cur = now.hour * 60 + now.minute
    s, e = ha[0] * 60 + ha[1], hb[0] * 60 + hb[1]
    return (s <= cur < e) if s < e else (cur >= s or cur < e)


def _recording_meeting() -> bool:
    mod = sys.modules.get("plugins.reunioes")
    return bool(mod and getattr(mod, "_rec", None))


# ── entregar o aviso ─────────────────────────────────────────────────────────
def _telegram_ready() -> bool:
    try:
        from jarvis import telegram
        return bool(telegram._bot and telegram._bot.running and int(settings.get("telegram_owner_id") or 0))
    except Exception:
        return False


def _to_phone(instruction: str = "", text: str = "") -> bool:
    """Manda para o celular: texto pronto, ou pede ao agente para montar a mensagem (usa ferramentas)."""
    if not _telegram_ready():
        return False
    from jarvis import agent, telegram
    if not text:
        hooks = {"confirm": lambda q, timeout: False,          # nada sensível sem você ver
                 "board": lambda *a: None}
        with channel.use("proativo", **hooks):
            text = agent.chat("proativo", instruction + "\nEscreva como uma mensagem curta para o celular.")
    return telegram.notify("🤖 " + text)


def deliver(kind: str, instruction: str, text: str, present: bool, urgent: bool = False) -> str:
    """present: fala no Mac. Longe: celular, senão guarda para quando voltar.
    Devolve onde foi entregue: voz | celular | guardado."""
    diag.event("proativo", f"{kind}: {text[:80]}")
    eng = runtime.engine
    if present and eng is not None:
        board.show(f"🤖 {kind}", text, kind="info")
        eng.send_text(f"[MODO PROATIVO · {kind.upper()} · ninguém pediu, você está puxando o assunto] "
                      f"{instruction} Fale curto e natural, sem dizer que é um aviso automático.")
        return "voz"
    try:
        if _to_phone(instruction if not urgent else "", text if urgent else ""):
            return "celular"
    except Exception as e:
        diag.error("proativo", e)
    with _lock:
        st = _load()
        st.setdefault("pending", []).append({"t": time.time(), "kind": kind, "text": text})
        st["pending"] = st["pending"][-10:]
        _save(st)
    return "guardado"


# ── regras ───────────────────────────────────────────────────────────────────
def _upcoming(window_min: int) -> list[dict]:
    """Eventos da agenda que começam nos próximos window_min minutos (consulta a cada 2 min)."""
    now = time.time()
    if now - _mem["last_cal"] < 120:
        return _mem["events"]
    _mem["last_cal"] = now
    mod = sys.modules.get("plugins.agenda")
    if mod is None:
        return []
    events = []
    t0 = datetime.now().astimezone()
    t1 = t0 + timedelta(minutes=max(window_min, 15) + 2)
    for acc in getattr(mod, "ACCOUNTS", ["pessoal"]):
        try:
            res = mod._events(acc).list(calendarId="primary", timeMin=t0.isoformat(), timeMax=t1.isoformat(),
                                        singleEvents=True, orderBy="startTime", maxResults=10).execute()
            for ev in res.get("items", []):
                if "dateTime" in (ev.get("start") or {}):     # dia inteiro não tem "daqui a 10 min"
                    events.append({"conta": acc, **mod._fmt(ev)})
        except Exception as e:
            diag.error("proativo/agenda", e)
    _mem["events"] = events
    return events


def tick(now: datetime | None = None, idle: float | None = None, locked: bool | None = None) -> list[str]:
    """Uma rodada das regras. Devolve o que foi disparado (usado nos testes)."""
    now = now or datetime.now()
    idle = idle_seconds() if idle is None else idle
    locked = screen_locked() if locked is None else locked
    present = idle < AWAY_AFTER and not locked
    ts = now.timestamp()
    fired: list[str] = []
    s = settings.load()
    quiet = in_quiet(now, s.get("proactive_quiet") or "")
    busy = _recording_meeting() or (runtime.engine is not None and runtime.engine.speaking)

    # presença: quanto tempo seguido no Mac / quanto tempo longe
    if present:
        if _mem["away_since"] and ts - _mem["away_since"] >= 1800:
            _welcome_back()
            fired.append("volta")
        _mem["away_since"] = None
        _mem["active_since"] = _mem["active_since"] or ts - idle
    else:
        _mem["away_since"] = _mem["away_since"] or ts - idle
        _mem["active_since"] = None

    with _lock:
        st = _load()
    today = now.strftime("%Y-%m-%d")

    # 1) compromissos (valem até no horário silencioso)
    lead = int(s.get("proactive_meeting_min") or 0)
    if lead > 0 and not _recording_meeting():
        told = st.setdefault("meetings", {})
        for ev in _upcoming(lead):
            try:
                start = datetime.fromisoformat(ev["inicio"]).astimezone().replace(tzinfo=None)
            except Exception:
                continue
            mins = (start - now).total_seconds() / 60
            key = f"{ev['id']}@{ev['inicio']}"
            if -1 <= mins <= lead and key not in told:
                told[key] = ts
                link = f" Link: {ev['link']}" if ev.get("link") else ""
                text = f"“{ev['titulo']}” às {start:%H:%M} (em {max(0, round(mins))} min).{link}"
                deliver("compromisso", f"Avise que o compromisso {text} Se houver link, ofereça abrir.",
                        "📅 " + text, present, urgent=True)
                fired.append("compromisso")
        st["meetings"] = {k: v for k, v in told.items() if ts - v < 2 * 86400}

    # 2) resumo do dia
    hm = _hm(s.get("proactive_briefing") or "")
    if (hm and st.get("briefing_day") != today and not quiet and not busy and not fired  # um assunto por vez
            and (now.hour, now.minute) >= hm and now.hour < 13):
        if present or _telegram_ready():
            st["briefing_day"] = today
            deliver("bom dia",
                    "Dê bom dia e um resumo do dia em 3 a 5 frases: use calendar_list (hoje), reminder_list, "
                    "email_list (não lidos, as duas contas) e weather. Mostre os detalhes no quadro.",
                    "Resumo do dia: agenda, lembretes, e-mails e clima.", present)
            fired.append("bom dia")

    # 3) pausa
    brk = int(s.get("proactive_break_min") or 0)
    if (brk > 0 and present and not quiet and not busy and _mem["active_since"]
            and ts - _mem["active_since"] >= brk * 60 and ts - st.get("last_break", 0) >= brk * 60):
        st["last_break"] = ts
        hours = (ts - _mem["active_since"]) / 3600
        deliver("pausa", f"O usuário está há {hours:.1f} h seguidas no computador. Sugira uma pausa rápida "
                         "(água, alongar, olhar longe), com leveza.",
                f"Você está há {hours:.1f} h seguidas no Mac. Que tal uma pausa?", present)
        _mem["active_since"] = ts
        fired.append("pausa")

    # 4) boa noite: começo do horário silencioso, se ainda estiver no Mac
    if quiet and present and not busy and st.get("night_day") != today and 18 <= now.hour <= 23:
        st["night_day"] = today
        deliver("boa noite", f"Já são {now:%H:%M}. Comente com leveza que está tarde; se houver algo cedo "
                             "amanhã na agenda (calendar_list de amanhã), mencione. Uma ou duas frases.",
                f"Já são {now:%H:%M}.", present)
        fired.append("boa noite")

    with _lock:
        cur = _load()
        cur.update({k: v for k, v in st.items() if k != "pending"})
        _save(cur)
    return fired


def _welcome_back() -> None:
    with _lock:
        st = _load()
        pending = st.pop("pending", [])
        _save(st)
    if not pending or runtime.engine is None:
        return
    items = "; ".join(f"{p['kind']}: {p['text']}" for p in pending)
    board.show("🤖 Enquanto você estava fora", "\n".join(f"- {p['text']}" for p in pending))
    runtime.engine.send_text(f"[MODO PROATIVO · VOLTOU] O usuário voltou ao Mac. Dê boas-vindas curtas e conte "
                             f"o que ficou guardado enquanto ele estava fora: {items}")


def _loop() -> None:
    time.sleep(45)  # deixa o Jarvis terminar de abrir
    while True:
        try:
            if settings.get("proactive"):
                tick()
            else:
                _mem["active_since"] = _mem["away_since"] = None
        except Exception as e:
            diag.error("proativo", e)
        time.sleep(TICK)


@tool(description="Modo proativo (o Jarvis puxa assunto sozinho: resumo do dia de manhã, aviso antes de "
                  "compromissos, sugestão de pausa, boa noite; longe do Mac manda no Telegram). "
                  "Ver, ligar, desligar, ajustar horários ou dar o resumo do dia agora.",
      params={"action": "string[status|on|off|set|briefing]: o que fazer",
              "briefing_time": "string?: hora do resumo do dia HH:MM ('' desliga)",
              "quiet": "string?: horário silencioso HH:MM-HH:MM",
              "meeting_min": "integer?: avisar compromissos quantos min antes (0 = não)",
              "break_min": "integer?: sugerir pausa depois de quantos min seguidos (0 = não)"})
def proactive_mode(action="status", briefing_time=None, quiet=None, meeting_min=None, break_min=None):
    if action == "on":
        settings.update(proactive=True)
    elif action == "off":
        settings.update(proactive=False)
    elif action == "set":
        new = {}
        if briefing_time is not None:
            if briefing_time and not _hm(briefing_time):
                return {"error": "hora inválida, use HH:MM"}
            new["proactive_briefing"] = briefing_time
        if quiet is not None:
            new["proactive_quiet"] = quiet
        if meeting_min is not None:
            new["proactive_meeting_min"] = max(0, int(meeting_min))
        if break_min is not None:
            new["proactive_break_min"] = max(0, int(break_min))
        settings.update(**new)
    elif action == "briefing":
        return {"status": "ok", "instrucao": "Faça agora o resumo do dia: calendar_list (hoje), reminder_list, "
                                             "email_list (não lidos) e weather; fale 3 a 5 frases."}
    s = settings.load()
    info = {"ligado": bool(s.get("proactive")), "resumo_do_dia": s.get("proactive_briefing") or "desligado",
            "horario_silencioso": s.get("proactive_quiet"),
            "aviso_compromisso_min": s.get("proactive_meeting_min"), "pausa_apos_min": s.get("proactive_break_min"),
            "celular_quando_longe": _telegram_ready()}
    board.show("🤖 Modo proativo", "\n".join(f"- **{k.replace('_', ' ')}**: {v}" for k, v in info.items()))
    return info


threading.Thread(target=_loop, name="proativo", daemon=True).start()
