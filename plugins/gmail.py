"""Gmail com duas contas (pessoal e faculdade): listar, ler, responder, enviar, marcar lido, apagar."""
from __future__ import annotations

import base64
import html
import re
from email.message import EmailMessage
from email.utils import parseaddr

from jarvis import board, undo
from jarvis.google_auth import ACCOUNTS, account_name, service
from jarvis.tools import tool

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
_ACC = "string[pessoal|faculdade]?: conta do Gmail (padrão: pessoal)"


def _gmail(account):
    return service("gmail", "v1", SCOPES, account).users()


def _header(msg, name):
    for h in msg.get("payload", {}).get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _decode(data):
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "ignore")


def _find(payload, mime):
    if payload.get("mimeType") == mime and payload.get("body", {}).get("data"):
        return _decode(payload["body"]["data"])
    for part in payload.get("parts", []) or []:
        text = _find(part, mime)
        if text:
            return text
    return ""


def _body(payload):
    text = _find(payload, "text/plain")
    if not text:
        raw = _find(payload, "text/html")
        raw = re.sub(r"(?is)<(script|style).*?</\1>", "", raw)
        raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", raw)
        text = html.unescape(re.sub(r"<[^>]+>", "", raw))
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


def _sender(value):
    name, addr = parseaddr(value)
    return name or addr


def _attachments(payload):
    out = []
    for part in payload.get("parts", []) or []:
        if part.get("filename"):
            out.append(part["filename"])
        out += _attachments(part)
    return out


def _list_one(account, query, limit):
    g = _gmail(account)
    ids = g.messages().list(userId="me", q=query, maxResults=limit).execute().get("messages", [])
    out = []
    for m in ids:
        msg = g.messages().get(userId="me", id=m["id"], format="metadata",
                               metadataHeaders=["From", "Subject", "Date"]).execute()
        out.append({"conta": account, "id": m["id"], "de": _sender(_header(msg, "From")),
                    "assunto": _header(msg, "Subject") or "(sem assunto)",
                    "data": _header(msg, "Date"), "resumo": html.unescape(msg.get("snippet", "")),
                    "nao_lido": "UNREAD" in msg.get("labelIds", [])})
    return out


@tool(description="Lista e-mails do Gmail. Sem conta = mostra as duas (pessoal e faculdade). "
                  "query usa a busca do Gmail (ex.: 'is:unread', 'from:fulano', 'newer_than:2d', "
                  "'subject:prova'). Use os ids retornados para ler, responder, marcar ou apagar.",
      params={"account": "string[pessoal|faculdade|ambas]?: conta (padrão: ambas)",
              "query": "string?: busca do Gmail (padrão: is:unread)",
              "max_results": "integer?: quantos por conta (padrão 5, máximo 20)"})
def email_list(account="ambas", query="is:unread", max_results=5):
    limit = max(1, min(20, int(max_results or 5)))
    query = query or "is:unread"
    accounts = ACCOUNTS if (account or "ambas") in ("ambas", "todas", "") else [account_name(account)]
    emails, errors = [], {}
    for acc in accounts:
        try:
            emails += _list_one(acc, query, limit)
        except Exception as e:
            errors[acc] = f"{type(e).__name__}: {e}"
    if emails:
        rows = "\n".join(f"| {e['conta']} | {'●' if e['nao_lido'] else ''} {e['de'][:28]} | {e['assunto'][:60]} |"
                         for e in emails)
        board.show(f"E-mails · {query}", f"| conta | de | assunto |\n|---|---|---|\n{rows}", kind="email")
    result = {"total": len(emails), "emails": emails}
    if errors:
        result["erros"] = errors
    return result


@tool(description="Lê o conteúdo completo de um e-mail pelo id (vindo de email_list) e mostra no quadro.",
      params={"id": "string: id do e-mail", "account": _ACC,
              "mark_read": "boolean?: marcar como lido depois de ler (padrão true)"})
def email_read(id, account="pessoal", mark_read=True):
    account = account_name(account)
    g = _gmail(account)
    msg = g.messages().get(userId="me", id=id, format="full").execute()
    text = _body(msg["payload"])
    files = _attachments(msg["payload"])
    if mark_read and "UNREAD" in msg.get("labelIds", []):
        g.messages().modify(userId="me", id=id, body={"removeLabelIds": ["UNREAD"]}).execute()
    subject = _header(msg, "Subject") or "(sem assunto)"
    board.show(subject, f"**De:** {_header(msg, 'From')}  \n**Data:** {_header(msg, 'Date')}"
               + (f"  \n**Anexos:** {', '.join(files)}" if files else "") + f"\n\n{text[:8000]}",
               kind="email")
    return {"conta": account, "id": id, "de": _header(msg, "From"), "para": _header(msg, "To"),
            "assunto": subject, "data": _header(msg, "Date"), "anexos": files,
            "texto": text[:6000] + (" […cortado]" if len(text) > 6000 else "")}


def _send(account, to, subject, text, thread=None, in_reply_to=None, references=None):
    m = EmailMessage()
    m["To"], m["Subject"] = to, subject
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
        m["References"] = references or in_reply_to
    m.set_content(text)
    body = {"raw": base64.urlsafe_b64encode(m.as_bytes()).decode()}
    if thread:
        body["threadId"] = thread
    sent = _gmail(account).messages().send(userId="me", body=body).execute()
    return {"status": "enviado", "conta": account, "para": to, "assunto": subject, "id": sent.get("id")}


def _reply_question(args):
    try:
        account = account_name(args.get("account"))
        msg = _gmail(account).messages().get(userId="me", id=args["id"], format="metadata",
                                             metadataHeaders=["From", "Subject"]).execute()
        who, subj = _sender(_header(msg, "From")), _header(msg, "Subject")
    except Exception:
        account, who, subj = args.get("account", "pessoal"), "?", "?"
    return f"Responder no Gmail ({account}) para {who}\nAssunto: {subj}\n\n{args.get('text', '')}"


@tool(description="Responde um e-mail NA MESMA CONVERSA (thread). Pede confirmação na tela.",
      params={"id": "string: id do e-mail a responder", "text": "string: texto da resposta",
              "account": _ACC, "reply_all": "boolean?: responder a todos (padrão false)"},
      confirm=_reply_question)
def email_reply(id, text, account="pessoal", reply_all=False):
    account = account_name(account)
    msg = _gmail(account).messages().get(
        userId="me", id=id, format="metadata",
        metadataHeaders=["From", "Reply-To", "To", "Cc", "Subject", "Message-ID", "References"]).execute()
    to = _header(msg, "Reply-To") or _header(msg, "From")
    if reply_all:
        to = ", ".join(x for x in (to, _header(msg, "To"), _header(msg, "Cc")) if x)
    subject = _header(msg, "Subject")
    if not subject.lower().startswith("re:"):
        subject = "Re: " + subject
    mid = _header(msg, "Message-ID")
    return _send(account, to, subject, text, thread=msg.get("threadId"), in_reply_to=mid,
                 references=(_header(msg, "References") + " " + mid).strip())


@tool(description="Envia um e-mail novo. Pede confirmação na tela antes de enviar.",
      params={"to": "string: e-mail do destinatário (vários separados por vírgula)",
              "subject": "string: assunto", "text": "string: corpo do e-mail", "account": _ACC},
      confirm="Enviar e-mail ({account}) para {to}\nAssunto: {subject}\n\n{text}")
def email_send(to, subject, text, account="pessoal"):
    if "@" not in to:
        return {"error": "preciso do endereço de e-mail completo do destinatário"}
    return _send(account_name(account), to, subject, text)


def _modify(account, ids, add=None, remove=None):
    _gmail(account).messages().batchModify(
        userId="me", body={"ids": ids, "addLabelIds": add or [], "removeLabelIds": remove or []}).execute()


@tool(description="Marca e-mails como lidos (ou não lidos). Aceita um ou vários ids.",
      params={"ids": "array<string>: ids dos e-mails", "account": _ACC,
              "unread": "boolean?: true = marcar como NÃO lido"})
def email_mark_read(ids, account="pessoal", unread=False):
    account = account_name(account)
    ids = [ids] if isinstance(ids, str) else list(ids)
    if unread:
        _modify(account, ids, add=["UNREAD"])
        undo.push(f"marcar {len(ids)} e-mail(s) como não lido", lambda: _modify(account, ids, remove=["UNREAD"]))
    else:
        _modify(account, ids, remove=["UNREAD"])
        undo.push(f"marcar {len(ids)} e-mail(s) como lido", lambda: _modify(account, ids, add=["UNREAD"]))
    return {"status": "ok", "conta": account, "quantidade": len(ids), "como": "não lido" if unread else "lido"}


def _delete_question(args):
    ids = args.get("ids") or []
    ids = [ids] if isinstance(ids, str) else ids
    return f"Mover {len(ids)} e-mail(s) da conta {args.get('account', 'pessoal')} para a lixeira?"


@tool(description="Apaga e-mails (manda para a lixeira do Gmail, dá para desfazer). Pede confirmação.",
      params={"ids": "array<string>: ids dos e-mails", "account": _ACC},
      confirm=_delete_question)
def email_delete(ids, account="pessoal"):
    account = account_name(account)
    ids = [ids] if isinstance(ids, str) else list(ids)
    g = _gmail(account)
    for i in ids:
        g.messages().trash(userId="me", id=i).execute()

    def restore():
        for i in ids:
            g.messages().untrash(userId="me", id=i).execute()
    undo.push(f"apagar {len(ids)} e-mail(s)", restore)
    return {"status": "na lixeira", "conta": account, "quantidade": len(ids)}
