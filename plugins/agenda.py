"""Google Agenda com duas contas (pessoal e faculdade): ver, criar, alterar e cancelar eventos."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from jarvis import board, undo
from jarvis.google_auth import ACCOUNTS, account_name, service
from jarvis.tools import tool

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
_ACC = "string[pessoal|faculdade]?: conta do Google (padrão: pessoal)"
_WD = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def _events(account):
    return service("calendar", "v3", SCOPES, account).events()


def _tz():
    return datetime.now().astimezone().tzinfo


def _parse(value: str) -> datetime | date:
    """'2026-12-06' (dia inteiro) ou '2026-12-06T15:00' / '2026-12-06 15:00'."""
    value = value.strip().replace(" ", "T")
    if "T" not in value:
        return date.fromisoformat(value)
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=_tz())


def _when(v: datetime | date) -> dict:
    if isinstance(v, datetime):
        return {"dateTime": v.isoformat()}
    return {"date": v.isoformat()}


def _fmt(ev: dict) -> dict:
    s, e = ev.get("start", {}), ev.get("end", {})
    all_day = "date" in s
    start = s.get("dateTime") or s.get("date", "")
    end = e.get("dateTime") or e.get("date", "")
    return {"id": ev["id"], "titulo": ev.get("summary", "(sem título)"), "inicio": start, "fim": end,
            "dia_inteiro": all_day, "local": ev.get("location", ""),
            "descricao": (ev.get("description") or "")[:500], "link": ev.get("hangoutLink", "")}


def _label(e: dict) -> str:
    if e["dia_inteiro"]:
        d = date.fromisoformat(e["inicio"])
        return f"{_WD[d.weekday()]} {d:%d/%m} · dia todo"
    d = datetime.fromisoformat(e["inicio"])
    return f"{_WD[d.weekday()]} {d:%d/%m} · {d:%H:%M}"


@tool(description="Mostra os compromissos da Google Agenda. Sem conta = as duas (pessoal e faculdade). "
                  "Ex.: hoje → days=1; semana → days=7; um dia específico → start_date.",
      params={"account": "string[pessoal|faculdade|ambas]?: conta (padrão: ambas)",
              "start_date": "string?: data inicial AAAA-MM-DD (padrão: hoje)",
              "days": "integer?: quantos dias a partir da data inicial (padrão 1)",
              "query": "string?: filtrar por texto no título/descrição"})
def calendar_list(account="ambas", start_date="", days=1, query=""):
    first = date.fromisoformat(start_date) if start_date else date.today()
    t0 = datetime.combine(first, datetime.min.time(), _tz())
    t1 = t0 + timedelta(days=max(1, min(60, int(days or 1))))
    accounts = ACCOUNTS if (account or "ambas") in ("ambas", "todas", "") else [account_name(account)]
    events, errors = [], {}
    for acc in accounts:
        try:
            res = _events(acc).list(calendarId="primary", timeMin=t0.isoformat(), timeMax=t1.isoformat(),
                                    singleEvents=True, orderBy="startTime", maxResults=100,
                                    q=query or None).execute()
            events += [{"conta": acc, **_fmt(ev)} for ev in res.get("items", [])]
        except Exception as e:
            errors[acc] = f"{type(e).__name__}: {e}"
    events.sort(key=lambda e: e["inicio"])
    period = f"{first:%d/%m}" + (f" a {(t1 - timedelta(days=1)):%d/%m}" if int(days or 1) > 1 else "")
    rows = "\n".join(f"| {_label(e)} | {e['titulo'][:50]} | {e['conta']} |" for e in events)
    board.show(f"Agenda · {period}",
               f"| quando | o quê | conta |\n|---|---|---|\n{rows}" if events else "Nada marcado. 🎉",
               kind="calendar")
    result = {"periodo": period, "agora": datetime.now().strftime("%Y-%m-%d %H:%M"),
              "total": len(events), "eventos": events}
    if errors:
        result["erros"] = errors
    return result


def _times(start: str, end: str, duration_minutes):
    s = _parse(start)
    if end:
        e = _parse(end)
    elif isinstance(s, datetime):
        e = s + timedelta(minutes=int(duration_minutes or 60))
    else:
        e = s + timedelta(days=1)
    if isinstance(s, date) and not isinstance(s, datetime) and isinstance(e, date) and e <= s:
        e = s + timedelta(days=1)  # no Google o fim de dia inteiro é exclusivo
    return s, e


@tool(description="Cria um compromisso na Google Agenda. Pede confirmação na tela.",
      params={"title": "string: título do evento",
              "start": "string: início AAAA-MM-DDTHH:MM (ou AAAA-MM-DD para dia inteiro)",
              "end": "string?: fim no mesmo formato (padrão: início + duração)",
              "duration_minutes": "integer?: duração se não houver fim (padrão 60)",
              "location": "string?: local", "description": "string?: observações",
              "reminder_minutes": "integer?: aviso do Google X minutos antes (padrão do calendário)",
              "account": _ACC},
      confirm="Criar na agenda ({account}): {title}\nInício: {start}")
def calendar_create(title, start, end="", duration_minutes=60, location="", description="",
                    reminder_minutes=None, account="pessoal"):
    account = account_name(account)
    s, e = _times(start, end, duration_minutes)
    body = {"summary": title, "start": _when(s), "end": _when(e)}
    if location:
        body["location"] = location
    if description:
        body["description"] = description
    if reminder_minutes is not None:
        body["reminders"] = {"useDefault": False,
                             "overrides": [{"method": "popup", "minutes": int(reminder_minutes)}]}
    ev = _events(account).insert(calendarId="primary", body=body).execute()
    undo.push(f"criar evento “{title}”",
              lambda: _events(account).delete(calendarId="primary", eventId=ev["id"]).execute())
    out = {"status": "criado", "conta": account, **_fmt(ev)}
    board.show("Evento criado", f"**{title}**  \n{_label(out)}" + (f"  \n📍 {location}" if location else ""),
               kind="calendar")
    return out


def _change_question(args):
    try:
        ev = _events(account_name(args.get("account"))).get(calendarId="primary", eventId=args["id"]).execute()
        name = ev.get("summary", "evento")
    except Exception:
        name = "evento"
    changes = ", ".join(f"{k}: {v}" for k, v in args.items() if k not in ("id", "account") and v)
    return f"Alterar “{name}” ({args.get('account', 'pessoal')})?\n{changes}"


@tool(description="Altera um compromisso existente (id vindo de calendar_list): título, horário, local, "
                  "descrição. Só mande o que muda. Pede confirmação.",
      params={"id": "string: id do evento", "title": "string?: novo título",
              "start": "string?: novo início AAAA-MM-DDTHH:MM (ou AAAA-MM-DD)",
              "end": "string?: novo fim (se mudar só o início, a duração é mantida)",
              "location": "string?: novo local", "description": "string?: nova descrição",
              "account": _ACC},
      confirm=_change_question)
def calendar_update(id, title="", start="", end="", location="", description="", account="pessoal"):
    account = account_name(account)
    evs = _events(account)
    old = evs.get(calendarId="primary", eventId=id).execute()
    patch: dict = {}
    if title:
        patch["summary"] = title
    if location:
        patch["location"] = location
    if description:
        patch["description"] = description
    if start:
        s = _parse(start)
        if end:
            e = _parse(end)
        else:  # mantém a duração original
            os_, oe = old["start"], old["end"]
            if "dateTime" in os_ and isinstance(s, datetime):
                dur = datetime.fromisoformat(oe["dateTime"]) - datetime.fromisoformat(os_["dateTime"])
                e = s + dur
            else:
                e = _times(start, "", 60)[1]
        patch["start"], patch["end"] = _when(s), _when(e)
    elif end:
        patch["end"] = _when(_parse(end))
    if not patch:
        return {"error": "nada para alterar"}
    ev = evs.patch(calendarId="primary", eventId=id, body=patch).execute()
    restore = {k: old.get(k) for k in ("summary", "location", "description", "start", "end") if k in old}
    undo.push(f"alterar evento “{old.get('summary', '')}”",
              lambda: evs.patch(calendarId="primary", eventId=id, body=restore).execute())
    return {"status": "alterado", "conta": account, **_fmt(ev)}


def _cancel_question(args):
    try:
        ev = _fmt(_events(account_name(args.get("account"))).get(calendarId="primary",
                                                                  eventId=args["id"]).execute())
        return f"Cancelar “{ev['titulo']}” ({_label(ev)})?"
    except Exception:
        return "Cancelar esse evento da agenda?"


@tool(description="Cancela (apaga) um compromisso da agenda pelo id. Pede confirmação. Dá para desfazer.",
      params={"id": "string: id do evento", "account": _ACC},
      confirm=_cancel_question)
def calendar_delete(id, account="pessoal"):
    account = account_name(account)
    evs = _events(account)
    old = evs.get(calendarId="primary", eventId=id).execute()
    evs.delete(calendarId="primary", eventId=id).execute()
    keep = {k: old[k] for k in ("summary", "location", "description", "start", "end", "reminders",
                                "attendees", "recurrence") if k in old}
    undo.push(f"cancelar evento “{old.get('summary', '')}”",
              lambda: evs.insert(calendarId="primary", body=keep).execute())
    return {"status": "cancelado", "conta": account, "titulo": old.get("summary", "")}
