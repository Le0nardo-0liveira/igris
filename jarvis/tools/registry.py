"""Registro de ferramentas (skills e plugins).

Para criar uma função nova basta um arquivo em plugins/ com:

    from jarvis.tools import tool

    @tool(description="Diz oi para alguém.", params={"nome": "string: quem cumprimentar"})
    def dizer_oi(nome):
        return {"mensagem": f"Oi, {nome}!"}

Formato dos parâmetros:  "tipo: descrição"
  tipo pode ser string, integer, number, boolean, array<string>
  "?" no fim do tipo = opcional            ex.: "integer?: volume 0-100"
  [a|b|c] depois do tipo = lista de opções  ex.: "string[on|off]: liga ou desliga"

confirm=True (ou um texto como "Enviar e-mail para {to}?") faz o Jarvis pedir
confirmação na tela antes de executar. Quem confirma é você, nunca o modelo.
"""
from __future__ import annotations

import importlib.util
import inspect
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

_TYPES = {
    "string": "STRING", "str": "STRING",
    "integer": "INTEGER", "int": "INTEGER",
    "number": "NUMBER", "float": "NUMBER",
    "boolean": "BOOLEAN", "bool": "BOOLEAN",
    "array": "ARRAY", "object": "OBJECT",
}


@dataclass
class Tool:
    name: str
    description: str
    properties: dict
    required: list
    func: Callable
    confirm: Any = False
    source: str = ""
    extra: dict = field(default_factory=dict)


TOOLS: dict[str, Tool] = {}


def _parse(spec: str) -> tuple[dict, bool]:
    kind, _, desc = spec.partition(":")
    kind = kind.strip()
    optional = kind.endswith("?")
    kind = kind.rstrip("?")
    enum = None
    if "[" in kind:
        kind, opts = kind.split("[", 1)
        enum = [o.strip() for o in opts.rstrip("]").split("|")]
    items = None
    if kind.startswith("array<"):
        items, kind = kind[6:-1], "array"
    schema: dict = {"type": _TYPES[kind.strip().lower()], "description": desc.strip()}
    if enum:
        schema["enum"] = enum
    if items:
        schema["items"] = {"type": _TYPES[items.strip().lower()]}
    return schema, optional


def tool(name: str | None = None, description: str = "", params: dict | None = None,
         confirm: Any = False):
    def deco(fn):
        props, required = {}, []
        for key, spec in (params or {}).items():
            schema, optional = _parse(spec)
            props[key] = schema
            if not optional:
                required.append(key)
        tname = name or fn.__name__
        TOOLS[tname] = Tool(tname, description or (fn.__doc__ or "").strip(), props,
                            required, fn, confirm, getattr(fn, "__module__", ""))
        return fn
    return deco


def declarations() -> list[dict]:
    out = []
    for t in TOOLS.values():
        d: dict = {"name": t.name, "description": t.description}
        if t.properties:
            d["parameters"] = {"type": "OBJECT", "properties": t.properties,
                               "required": t.required}
        out.append(d)
    return out


def _confirm_text(t: Tool, args: dict) -> str | None:
    c = t.confirm
    if callable(c):
        c = c(args)
    if not c:
        return None
    if isinstance(c, str):
        try:
            return c.format(**args)
        except Exception:
            return c
    pretty = ", ".join(f"{k}: {v}" for k, v in args.items())
    return f"Executar “{t.name}”?" + (f"\n{pretty}" if pretty else "")


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def execute(name: str, args: dict) -> dict:
    import time as _time
    from .. import channel, diag
    t0 = _time.monotonic()
    result = _execute(name, args)
    diag.tool_call(name, args, (_time.monotonic() - t0) * 1000, result, channel.current())
    return result


def _execute(name: str, args: dict) -> dict:
    t = TOOLS.get(name)
    if t is None:
        return {"error": f"ferramenta desconhecida: {name}"}
    question = _confirm_text(t, args)
    if question:
        from .. import confirm
        if not confirm.ask(question):
            return {"status": "cancelado", "detail": "O usuário NÃO confirmou. Não tente de novo sem ele pedir."}
    try:
        accepted = inspect.signature(t.func).parameters
        if not any(p.kind == p.VAR_KEYWORD for p in accepted.values()):
            args = {k: v for k, v in args.items() if k in accepted}
        result = t.func(**args)
    except Exception as e:
        traceback.print_exc()
        return {"error": f"{type(e).__name__}: {e}"}
    if result is None:
        result = {"status": "ok"}
    elif not isinstance(result, dict):
        result = {"result": result}
    return _jsonable(result)


def _import_file(path: Path, modname: str) -> None:
    try:
        spec = importlib.util.spec_from_file_location(modname, path)
        mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        sys.modules[modname] = mod
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
    except Exception:
        print(f"[jarvis] falha ao carregar {path.name}:")
        traceback.print_exc()


def load_all() -> None:
    from ..paths import PLUGINS, SKILLS
    for folder, prefix in ((SKILLS, "jarvis.skills"), (PLUGINS, "plugins")):
        for path in sorted(folder.glob("*.py")):
            if path.name.startswith("_"):
                continue
            _import_file(path, f"{prefix}.{path.stem}")
    print(f"[jarvis] {len(TOOLS)} ferramentas: {', '.join(sorted(TOOLS))}")
