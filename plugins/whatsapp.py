"""WhatsApp (app do Mac) sem mexer no mouse.

Acha o número nos Contatos do Mac, pede confirmação na tela, abre a conversa pelo link
whatsapp://send com o texto já escrito e aperta Enter só dentro do processo do WhatsApp.
Depois devolve o foco para o app que você estava usando.

Permissões (uma vez): Ajustes do Sistema > Privacidade e Segurança >
  Automação (Contatos e System Events) e Acessibilidade, para o Terminal/Python que roda o Jarvis.
"""
from __future__ import annotations

import re
import subprocess
import time
import unicodedata
import urllib.parse

from jarvis import confirm
from jarvis.tools import tool


def _osa(script: str, timeout: int = 20) -> str:
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "osascript falhou")
    return r.stdout.strip()


def _digits(phone: str) -> str:
    d = re.sub(r"\D", "", phone)
    if len(d) in (10, 11):  # número brasileiro sem o 55
        d = "55" + d
    return d


def _plain(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def _contacts(name: str) -> list[tuple[str, str]]:
    """(nome, telefone) dos Contatos do Mac cujo nome contém o texto (sem ligar para acento)."""
    words = [w for w in _plain(name).split() if w]
    first = name.split()[0].replace('"', "") if name.split() else name
    # pede nomes e telefones de uma vez só (contato por contato passava de 20 s)
    out = _osa(f'''
    set saida to ""
    tell application "Contacts"
        set ns to name of (every person whose name contains "{first}")
        set ps to value of every phone of (every person whose name contains "{first}")
    end tell
    repeat with i from 1 to count of ns
        repeat with t in item i of ps
            set saida to saida & (item i of ns) & "|" & t & linefeed
        end repeat
    end repeat
    return saida''', timeout=45)
    found: list[tuple[str, str]] = []
    for line in out.splitlines():
        if "|" not in line:
            continue
        n, t = line.split("|", 1)
        d = _digits(t)
        if d and all(w in _plain(n) for w in words) and (n, d) not in found:
            found.append((n, d))
    return found


def _frontmost() -> str:
    try:
        return _osa('tell application "System Events" to get name of first process whose frontmost is true', 5)
    except Exception:
        return ""


@tool(description="Envia mensagem no WhatsApp do Mac para um contato (nome dos Contatos do Mac) ou número. "
                  "Não usa o mouse. Pede confirmação na tela antes de enviar. Se houver mais de uma pessoa "
                  "com o nome, a função devolve as opções: pergunte qual e chame de novo com o nome completo "
                  "ou o número. NUNCA use cliques/computer control para WhatsApp.",
      params={"contact": "string: nome do contato ou número de telefone",
              "message": "string: texto da mensagem"})
def whatsapp_send(contact, message):
    contact, message = (contact or "").strip(), (message or "").strip()
    if not contact or not message:
        return {"error": "preciso do contato e da mensagem"}
    if len(re.sub(r"\D", "", contact)) >= 8:
        name, phone = contact, _digits(contact)
    else:
        try:
            found = _contacts(contact)
        except Exception as e:
            return {"error": "não consegui ler os Contatos do Mac. Libere em Ajustes do Sistema > "
                             f"Privacidade e Segurança > Automação/Contatos. ({e})"}
        if not found:
            return {"error": f"não achei '{contact}' nos Contatos do Mac. Peça o número."}
        exact = [f for f in found if _plain(f[0]) == _plain(contact)]
        if exact:
            found = exact
        if len({n for n, _ in found}) > 1 or len(found) > 1:
            return {"status": "ambiguo", "pergunte_qual": [f"{n} (final {p[-4:]})" for n, p in found[:8]]}
        name, phone = found[0]

    if not confirm.ask(f"Enviar no WhatsApp para {name} (+{phone}):\n\n{message}"):
        return {"status": "cancelado", "detail": "O usuário NÃO confirmou. Não tente de novo sem ele pedir."}

    previous = _frontmost()
    try:
        was_open = _osa('application "WhatsApp" is running', 5) == "true"
    except Exception:
        was_open = False
    url = "whatsapp://send?" + urllib.parse.urlencode({"phone": phone, "text": message},
                                                      quote_via=urllib.parse.quote)
    subprocess.run(["open", url], capture_output=True)
    for _ in range(30):  # espera o WhatsApp vir para frente (até ~9 s)
        if "WhatsApp" in _frontmost():
            break
        time.sleep(0.3)
    else:
        return {"error": "abri o WhatsApp mas ele não apareceu a tempo; a mensagem ficou escrita, "
                         "é só apertar Enter."}
    time.sleep(1.5 if was_open else 4.0)  # conversa carregar e o texto entrar na caixa
    try:
        _osa('tell application "System Events" to tell process "WhatsApp" to key code 36')  # Enter
    except Exception:
        return {"error": "abri a conversa com o texto escrito, mas não consegui apertar Enter. Libere o "
                         "Jarvis em Ajustes > Privacidade e Segurança > Acessibilidade."}
    if previous and previous != "WhatsApp":
        time.sleep(0.6)
        try:
            _osa(f'tell application "System Events" to set frontmost of process "{previous}" to true', 5)
        except Exception:
            pass
    return {"status": "enviado", "para": name, "mensagem": message}


@tool(description="Abre a conversa de um contato no WhatsApp do Mac (sem enviar nada).",
      params={"contact": "string: nome do contato ou número"})
def whatsapp_open(contact):
    if len(re.sub(r"\D", "", contact)) >= 8:
        name, phone = contact, _digits(contact)
    else:
        found = _contacts(contact)
        if not found:
            return {"error": f"não achei '{contact}' nos Contatos do Mac"}
        if len(found) > 1:
            return {"status": "ambiguo", "pergunte_qual": [f"{n} (final {p[-4:]})" for n, p in found[:8]]}
        name, phone = found[0]
    subprocess.run(["open", f"whatsapp://send?phone={phone}"], capture_output=True)
    return {"status": "aberto", "contato": name}
