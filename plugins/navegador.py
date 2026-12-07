"""browser_control: controla o Chrome (ou Safari/Brave/Edge) sem mexer no mouse.

Usa AppleScript + JavaScript dentro da aba ativa. Precisa, uma vez, liberar no navegador:
  Chrome/Brave/Edge: menu Visualizar › Desenvolvedor › Permitir JavaScript de Eventos Apple
  Safari: Ajustes › Avançado › Mostrar menu Desenvolvedor; depois Desenvolvedor › Permitir JavaScript de Eventos Apple
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.parse
from pathlib import Path

from jarvis import board, confirm
from jarvis.tools import tool

_CHROMIUM = ("Google Chrome", "Brave Browser", "Microsoft Edge", "Arc")
_ALL = _CHROMIUM + ("Safari",)
_RISKY = re.compile(r"(?i)\b(compr|pag|finaliz|checkout|exclu|apag|delet|remov|envi|send|submit|confirm|assin|"
                    r"subscribe|buy|pay|order|pedido|transfer|sair|logout|sign out|publicar|postar|post)")
JS_HELP = {
    "Safari": "No Safari: Ajustes › Avançado › marque 'Mostrar menu Desenvolvedor'; depois menu Desenvolvedor › "
              "'Permitir JavaScript de Eventos Apple'.",
    "chromium": "No {app}: menu Visualizar › Desenvolvedor › 'Permitir JavaScript de Eventos Apple'.",
}


def _osa(script: str, *args: str, timeout: int = 20) -> str:
    r = subprocess.run(["osascript", "-e", script, *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "osascript falhou")
    return r.stdout.strip()


def _running() -> list[str]:
    out = _osa('tell application "System Events" to get name of every application process whose background only is false')
    return [n.strip() for n in out.split(", ")]


def _installed(app: str) -> bool:
    return any(Path(d, f"{app}.app").exists() for d in ("/Applications", str(Path.home() / "Applications")))


def pick_browser(running: list[str] | None = None, front: str = "") -> str:
    """Navegador a usar: o que está na frente; senão o Chrome aberto; senão o Safari aberto; senão Chrome/Safari."""
    if front in _ALL and front != "Arc":
        return front
    running = running if running is not None else _running()
    for app in ("Google Chrome", "Brave Browser", "Microsoft Edge", "Safari"):
        if app in running:
            return app
    return "Google Chrome" if _installed("Google Chrome") else "Safari"


def _front() -> str:
    try:
        return _osa('tell application "System Events" to get name of first application process whose frontmost is true')
    except Exception:
        return ""


def _js(app: str, code: str) -> str:
    if app == "Safari":
        script = ('on run argv\ntell application "Safari" to do JavaScript (item 1 of argv) '
                  'in current tab of front window\nend run')
    else:
        script = (f'on run argv\ntell application "{app}" to execute active tab of front window '
                  f'javascript (item 1 of argv)\nend run')
    try:
        return _osa(script, code)
    except RuntimeError as e:
        msg = str(e)
        if "JavaScript" in msg or "-1743" in msg or "Apple Events" in msg or "Eventos Apple" in msg:
            help_ = JS_HELP["Safari"] if app == "Safari" else JS_HELP["chromium"].format(app=app)
            raise RuntimeError(f"o {app} não deixa o Jarvis controlar a página ainda. {help_}") from e
        if "window" in msg.lower() or "-1719" in msg or "-1728" in msg:
            raise RuntimeError(f"não há janela aberta no {app}. Use action 'open' primeiro.") from e
        raise


def _call(app: str, fn: str, *args) -> dict:
    code = f"JSON.stringify(({fn})({', '.join(json.dumps(a) for a in args)}))"
    out = _js(app, code)
    try:
        return json.loads(out) if out else {}
    except json.JSONDecodeError:
        return {"raw": out}


# ---------- JavaScript que roda dentro da página ----------

JS_COMMON = r"""
const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
const visible = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length) &&
  getComputedStyle(e).visibility !== 'hidden';
const textOf = e => (e.innerText || e.value || e.getAttribute('aria-label') || e.title || e.alt || '').trim();
"""

JS_FIND_CLICK = "function(q, doClick){" + JS_COMMON + r"""
  let el = null;
  if (/^[#.\[]|^[a-z]+[#.\[]/i.test(q)) { try { el = document.querySelector(q); } catch (e) {} }
  if (!el) {
    const n = norm(q);
    const cands = [...document.querySelectorAll('a,button,input[type=submit],input[type=button],input[type=checkbox],' +
      'input[type=radio],[role=button],[role=link],[role=tab],[role=menuitem],[role=option],[role=checkbox],summary,label,[onclick]')]
      .filter(visible);
    const t = e => norm(textOf(e));
    el = cands.find(e => t(e) === n) || cands.find(e => t(e).startsWith(n)) || cands.find(e => t(e).includes(n));
    if (!el) {  // qualquer elemento visível com esse texto (ex.: um card)
      const all = [...document.querySelectorAll('body *')].filter(e => e.children.length === 0 && visible(e) && norm(e.innerText) === n);
      el = all[0] || null;
    }
  }
  if (!el) return {ok: false};
  const label = textOf(el).slice(0, 100);
  if (!doClick) return {ok: true, label, tag: el.tagName.toLowerCase(), type: el.type || '', href: el.href || ''};
  el.scrollIntoView({block: 'center'});
  el.click();
  return {ok: true, label, tag: el.tagName.toLowerCase(), href: el.href || ''};
}"""

JS_FILL = "function(q, value, submit){" + JS_COMMON + r"""
  const fields = [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button])' +
    ':not([type=checkbox]):not([type=radio]),textarea,select,[contenteditable=true],[role=textbox],[role=combobox]')].filter(visible);
  let el = null;
  if (q && /^[#.\[]|^[a-z]+[#.\[]/i.test(q)) { try { el = document.querySelector(q); } catch (e) {} }
  if (!el && q) {
    const n = norm(q);
    const desc = e => { const t = [e.placeholder, e.name, e.id, e.getAttribute('aria-label'), e.title];
      if (e.labels) for (const l of e.labels) t.push(l.innerText);
      return norm(t.filter(Boolean).join(' | ')); };
    el = fields.find(e => desc(e) === n) || fields.find(e => desc(e).includes(n));
  }
  // sem nome de campo: o que está em foco, o único campo, ou a busca
  if (!el && !q && document.activeElement && fields.includes(document.activeElement)) el = document.activeElement;
  if (!el && !q && fields.length === 1) el = fields[0];
  if (!el && !q) el = fields.find(e => e.type === 'search' || /search|busca|pesquis|q$/i.test(e.name || '')) || null;
  if (!el) return {ok: false, fields: fields.slice(0, 15).map(e => e.placeholder || e.name || e.getAttribute('aria-label') || e.id || e.tagName)};
  if ((el.type || '').toLowerCase() === 'password') return {ok: false, password: true};
  el.scrollIntoView({block: 'center'});
  el.focus();
  if (el.isContentEditable) { el.innerText = value; }
  else if (el.tagName === 'SELECT') {
    const n = norm(value);
    const opt = [...el.options].find(o => norm(o.text) === n) || [...el.options].find(o => norm(o.text).includes(n));
    if (!opt) return {ok: false, options: [...el.options].map(o => o.text).slice(0, 20)};
    el.value = opt.value;
  } else {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);  // funciona em sites React/Vue
  }
  el.dispatchEvent(new Event('input', {bubbles: true}));
  el.dispatchEvent(new Event('change', {bubbles: true}));
  const label = el.placeholder || el.name || el.getAttribute('aria-label') || el.id || el.tagName.toLowerCase();
  if (submit) {
    if (el.form) { el.form.requestSubmit ? el.form.requestSubmit() : el.form.submit(); }
    else { for (const t of ['keydown', 'keypress', 'keyup'])
      el.dispatchEvent(new KeyboardEvent(t, {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true})); }
  }
  return {ok: true, field: label, submitted: !!submit};
}"""

JS_READ = r"""function(max){
  const main = document.querySelector('main, article, [role=main]');
  const src = (main && main.innerText.length > 400) ? main : document.body;
  const text = (src ? src.innerText : '').replace(/\n{3,}/g, '\n\n').trim();
  return {title: document.title, url: location.href, text: text.slice(0, max), total: text.length};
}"""

JS_LINKS = JS_COMMON.join(("function(){", r"""
  const seen = new Set(), out = [];
  for (const a of document.querySelectorAll('a[href]')) {
    const t = textOf(a).replace(/\s+/g, ' ').slice(0, 80);
    if (!t || !visible(a) || seen.has(a.href) || a.href.startsWith('javascript')) continue;
    seen.add(a.href); out.push({text: t, href: a.href});
    if (out.length >= 40) break;
  }
  return {links: out};
}"""))

JS_SCROLL = r"""function(dir){
  const h = innerHeight * 0.85, el = document.scrollingElement || document.body;
  if (dir === 'top') scrollTo(0, 0); else if (dir === 'bottom') scrollTo(0, el.scrollHeight);
  else scrollBy(0, dir === 'up' ? -h : h);
  const max = Math.max(1, el.scrollHeight - innerHeight);
  return {percent: Math.round(100 * Math.min(1, scrollY / max))};
}"""


def _url(target: str) -> str:
    t = target.strip()
    if re.match(r"^[a-z]+://", t):
        return t
    if " " not in t and re.match(r"^[\w.-]+\.[a-z]{2,}(:\d+)?(/.*)?$", t, re.I):
        return "https://" + t
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(t)


def _wait_loaded(app: str, seconds: float = 10) -> None:
    t0 = time.time()
    time.sleep(0.6)
    while time.time() - t0 < seconds:
        try:
            if _js(app, "document.readyState") == "complete":
                return
        except Exception:
            pass
        time.sleep(0.4)


def _tabs(app: str) -> list[dict]:
    if app == "Safari":
        script = ('tell application "Safari"\nset out to ""\nrepeat with t in tabs of front window\n'
                  'set out to out & (name of t) & "\t" & (URL of t) & linefeed\nend repeat\nreturn out\nend tell')
    else:
        script = (f'tell application "{app}"\nset out to ""\nrepeat with t in tabs of front window\n'
                  'set out to out & (title of t) & "\t" & (URL of t) & linefeed\nend repeat\nreturn out\nend tell')
    rows = [l.split("\t") for l in _osa(script).splitlines() if l.strip()]
    return [{"n": i + 1, "titulo": r[0], "url": r[1] if len(r) > 1 else ""} for i, r in enumerate(rows)]


def _switch(app: str, n: int) -> None:
    if app == "Safari":
        _osa(f'tell application "Safari" to set current tab of front window to tab {n} of front window')
    else:
        _osa(f'tell application "{app}" to set active tab index of front window to {n}')
    _osa(f'tell application "{app}" to activate')


ACTIONS = "open|read|click|fill|scroll|links|tabs|switch_tab|back|forward|reload"


@tool(description="Controla o navegador (Chrome ou Safari) sem mexer no mouse: abrir site ou pesquisa, ler o "
                  "texto da página, clicar em link/botão pelo texto, preencher campos (e enviar), rolar, listar "
                  "links e abas, trocar de aba, voltar/avançar/recarregar. Para tocar no YouTube/Spotify use as "
                  "tools próprias. Não preenche senhas.",
      params={"action": f"string[{ACTIONS}]: o que fazer",
              "target": "string?: open: URL ou o que pesquisar · click: texto do link/botão (ou seletor CSS) · "
                        "fill: nome/placeholder/rótulo do campo · switch_tab: número ou parte do título",
              "value": "string?: texto para escrever no campo (fill)",
              "submit": "boolean?: fill: apertar Enter/enviar o formulário depois (pede confirmação)",
              "direction": "string[down|up|top|bottom]?: scroll (padrão: down)",
              "new_tab": "boolean?: open: abrir em aba nova (padrão: sim)"},
      confirm=lambda a: (f"Enviar o formulário com “{a.get('value', '')}”?"
                         if a.get("action") == "fill" and a.get("submit") else None))
def browser_control(action, target="", value="", submit=False, direction="down", new_tab=True):
    running = _running()
    app = pick_browser(running, _front())
    if action != "open" and app not in running:  # sem isso o AppleScript abriria o navegador sozinho
        return {"error": f"o {app} não está aberto. Use action 'open' com o site primeiro."}

    if action == "open":
        if not target:
            return {"error": "diga o site ou a pesquisa em 'target'"}
        url = _url(target)
        if new_tab or app not in running:
            subprocess.run(["open", "-a", app, url])
        else:
            _js(app, f"location.href = {json.dumps(url)}")
            _osa(f'tell application "{app}" to activate')
        try:
            _wait_loaded(app)
            title = _js(app, "document.title")
        except Exception:
            title = ""
        return {"status": "aberto", "navegador": app, "url": url, "titulo": title}

    if action == "tabs":
        tabs = _tabs(app)
        board.show(f"🗂️ Abas · {app}", "\n".join(f"{t['n']}. {t['titulo']}" for t in tabs), kind="info")
        return {"navegador": app, "abas": tabs}
    if action == "switch_tab":
        tabs = _tabs(app)
        n = int(target) if str(target).strip().isdigit() else next(
            (t["n"] for t in tabs if str(target).lower() in (t["titulo"] + " " + t["url"]).lower()), 0)
        if not 1 <= n <= len(tabs):
            return {"error": f"não achei a aba “{target}”", "abas": tabs}
        _switch(app, n)
        return {"status": "aba trocada", "aba": tabs[n - 1]}

    if action in ("back", "forward", "reload"):
        _js(app, {"back": "history.back()", "forward": "history.forward()", "reload": "location.reload()"}[action])
        return {"status": "ok", "acao": action}
    if action == "read":
        page = _call(app, JS_READ, 12000)
        board.show(f"📄 {page.get('title', '')[:60]}", page.get("url", ""), kind="info")
        return {"titulo": page.get("title"), "url": page.get("url"), "texto": page.get("text", ""),
                "cortado": page.get("total", 0) > 12000}
    if action == "links":
        links = _call(app, JS_LINKS).get("links", [])
        board.show("🔗 Links da página", "\n".join(f"- [{l['text']}]({l['href']})" for l in links[:30]), kind="info")
        return {"total": len(links), "links": links}
    if action == "scroll":
        return {"status": "rolado", **_call(app, JS_SCROLL, direction or "down")}

    if action == "click":
        if not target:
            return {"error": "diga o texto do link/botão em 'target'"}
        found = _call(app, JS_FIND_CLICK, target, False)
        if not found.get("ok"):
            return {"error": f"não achei “{target}” na página. Use action 'read' ou 'links' para ver o que existe."}
        if _RISKY.search(found.get("label", "")) or _RISKY.search(target):
            if not confirm.ask(f"Clicar em “{found['label'] or target}” no {app}?"):
                return {"status": "cancelado", "detail": "O usuário NÃO confirmou. Não tente de novo sem ele pedir."}
        done = _call(app, JS_FIND_CLICK, target, True)
        time.sleep(0.8)
        return {"status": "clicado", "elemento": done.get("label"), "link": done.get("href", "")}

    if action == "fill":
        if value is None or value == "":
            return {"error": "diga o texto em 'value'"}
        r = _call(app, JS_FILL, target or "", value, bool(submit))
        if r.get("password"):
            return {"error": "esse campo é de senha: por segurança o usuário digita ele mesmo"}
        if not r.get("ok"):
            return {"error": f"não achei o campo “{target}”", "campos_visiveis": r.get("fields") or r.get("options")}
        if submit:
            _wait_loaded(app, 6)
        return {"status": "preenchido" + (" e enviado" if submit else ""), "campo": r.get("field")}
    return {"error": f"ação desconhecida: {action}"}
