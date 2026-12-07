"""file_controller: listar, criar, mover, copiar, renomear, apagar (Lixeira) e buscar arquivos.

Apagar sempre manda para a Lixeira (com confirmação e desfazer). Ações que mudam algo só
valem dentro da sua pasta pessoal (ou de discos externos em /Volumes), nunca no sistema.
"""
from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from jarvis import board, undo
from jarvis.tools import tool

HOME = Path.home()
_ALIASES = {
    "mesa": "Desktop", "área de trabalho": "Desktop", "area de trabalho": "Desktop", "desktop": "Desktop",
    "downloads": "Downloads", "transferências": "Downloads",
    "documentos": "Documents", "documents": "Documents",
    "imagens": "Pictures", "fotos": "Pictures", "pictures": "Pictures",
    "músicas": "Music", "musicas": "Music", "música": "Music", "music": "Music",
    "vídeos": "Movies", "videos": "Movies", "filmes": "Movies", "movies": "Movies",
    "home": "", "pasta pessoal": "", "~": "",
}
_PROTECTED = {HOME / n for n in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Movies",
                                  "Library", "Applications", "Public")} | {HOME}


def resolve(path: str) -> Path:
    """Aceita caminho absoluto, ~/..., ou começando por um apelido (mesa/downloads/documentos...)."""
    p = (path or "").strip().strip('"').strip("'")
    if not p:
        return HOME / "Desktop"
    if p.startswith("~"):
        return Path(p).expanduser()
    if p.startswith("/"):
        return Path(p)
    first, _, rest = p.replace("\\", "/").partition("/")
    key = first.lower()
    if key in _ALIASES:
        base = HOME / _ALIASES[key] if _ALIASES[key] else HOME
        return base / rest if rest else base
    return HOME / p


def _writable(p: Path) -> None:
    rp = p.expanduser().resolve() if p.exists() else p.expanduser().parent.resolve() / p.name
    inside = rp == HOME or HOME in rp.parents or str(rp).startswith("/Volumes/") or str(rp).startswith("/private/var/folders/") \
        or str(rp).startswith("/private/tmp/") or str(rp).startswith("/tmp/")
    if not inside:
        raise PermissionError(f"por segurança só mexo em arquivos dentro da sua pasta pessoal ({rp})")
    if rp in _PROTECTED:
        raise PermissionError(f"não mexo na pasta do sistema “{rp.name or rp}” em si")


def _size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _dir_size(p: Path, limit_s: float = 3.0) -> int:
    total, t0 = 0, time.time()
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
        if time.time() - t0 > limit_s:
            break
    return total


def _free_target(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suf = dest.stem, dest.suffix
    for i in range(2, 1000):
        cand = dest.with_name(f"{stem} {i}{suf}")
        if not cand.exists():
            return cand
    raise FileExistsError(dest)


def trash(p: Path) -> Path | None:
    """Manda para a Lixeira do macOS. Devolve onde ficou (para poder desfazer)."""
    from Foundation import NSFileManager, NSURL
    ok, result, err = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
        NSURL.fileURLWithPath_(str(p)), None, None)
    if not ok:
        raise OSError(str(err) if err else "não consegui mandar para a Lixeira")
    return Path(result.path()) if result else None


def _move_back(src: Path, dst: Path) -> None:
    if src.exists() and not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))


def _dest_for(src: Path, dest: str) -> Path:
    d = resolve(dest)
    if d.is_dir():
        d = d / src.name
    return d


def _list(p: Path, hidden: bool) -> dict:
    if not p.is_dir():
        return {"error": f"pasta não encontrada: {p}"}
    items = []
    for e in p.iterdir():
        if not hidden and e.name.startswith("."):
            continue
        try:
            st = e.stat()
        except OSError:
            continue
        items.append({"nome": e.name, "tipo": "pasta" if e.is_dir() else (e.suffix[1:].lower() or "arquivo"),
                      "tamanho": "" if e.is_dir() else _size(st.st_size),
                      "modificado": datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M")})
    items.sort(key=lambda i: (i["tipo"] != "pasta", i["nome"].lower()))
    rows = "\n".join(f"| {'📁' if i['tipo'] == 'pasta' else '📄'} {i['nome']} | {i['tamanho']} | {i['modificado']} |"
                     for i in items[:60])
    more = f"\n\n… e mais {len(items) - 60}" if len(items) > 60 else ""
    board.show(f"📂 {p.name or p}", f"| nome | tamanho | modificado |\n|---|---|---|\n{rows}{more}" if items
               else "Pasta vazia.", kind="files")
    return {"pasta": str(p), "total": len(items), "itens": items[:80]}


def _search(query: str, base: Path, limit: int = 30) -> dict:
    found: list[str] = []
    try:  # Spotlight: rápido e acha por nome em todo o disco indexado
        r = subprocess.run(["mdfind", "-onlyin", str(base), "-name", query],
                           capture_output=True, text=True, timeout=10)
        found = [l for l in r.stdout.splitlines() if l and "/Library/" not in l and "/." not in l]
    except Exception:
        pass
    if not found:  # plano B: varre as pastas (com limite de tempo)
        pat = f"*{query.lower()}*" if not any(c in query for c in "*?") else query.lower()
        t0 = time.time()
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "Library"]
            for n in dirs + files:
                if fnmatch.fnmatch(n.lower(), pat):
                    found.append(os.path.join(root, n))
            if len(found) >= limit or time.time() - t0 > 8:
                break
    found = sorted(found, key=lambda f: -os.path.getmtime(f) if os.path.exists(f) else 0)[:limit]
    rows = "\n".join(f"- `{f.replace(str(HOME), '~')}`" for f in found)
    board.show(f"🔎 “{query}”", rows or "Nada encontrado.", kind="files")
    return {"busca": query, "em": str(base), "total": len(found), "resultados": found}


ACTIONS = "list|search|info|open|reveal|create_folder|create_file|move|copy|rename|delete"


@tool(description="Gerencia arquivos e pastas do Mac: listar, buscar, ver detalhes, abrir, mostrar no Finder, "
                  "criar pasta/arquivo, mover, copiar, renomear e apagar (vai para a Lixeira, dá para desfazer). "
                  "Caminhos aceitam apelidos: 'mesa/...', 'downloads/...', 'documentos/...', 'imagens/...' ou ~/... "
                  "Se não souber o caminho exato, use 'search' antes.",
      params={"action": f"string[{ACTIONS}]: o que fazer",
              "path": "string?: arquivo/pasta alvo (em 'search' é onde procurar; padrão: pasta pessoal)",
              "dest": "string?: destino para move/copy (pasta ou caminho completo)",
              "name": "string?: novo nome (rename) ou texto a buscar (search)",
              "content": "string?: conteúdo do arquivo novo (create_file)",
              "show_hidden": "boolean?: incluir arquivos ocultos ao listar"},
      confirm=lambda a: (f"Mover para a Lixeira?\n{a.get('path', '')}" if a.get("action") == "delete" else None))
def file_controller(action, path="", dest="", name="", content="", show_hidden=False):
    if action == "search":
        if not name:
            return {"error": "diga o que buscar em 'name'"}
        return _search(name, resolve(path) if path else HOME)
    p = resolve(path)
    if action == "list":
        return _list(p, bool(show_hidden))
    if action in ("info", "open", "reveal", "move", "copy", "rename", "delete") and not p.exists():
        return {"error": f"não existe: {p}. Use action 'search' para achar o caminho certo."}
    if action == "info":
        st = p.stat()
        size = _dir_size(p) if p.is_dir() else st.st_size
        info = {"caminho": str(p), "tipo": "pasta" if p.is_dir() else (p.suffix[1:] or "arquivo"),
                "tamanho": _size(size), "criado": datetime.fromtimestamp(st.st_birthtime).strftime("%d/%m/%Y %H:%M"),
                "modificado": datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M")}
        if p.is_dir():
            info["itens"] = sum(1 for _ in p.iterdir())
        board.show(f"ℹ️ {p.name}", "\n".join(f"**{k}:** {v}  " for k, v in info.items()), kind="files")
        return info
    if action == "open":
        subprocess.run(["open", str(p)])
        return {"status": "aberto", "caminho": str(p)}
    if action == "reveal":
        subprocess.run(["open", "-R", str(p)])
        return {"status": "mostrado no Finder", "caminho": str(p)}

    if action == "create_folder":
        _writable(p)
        if p.exists():
            return {"status": "já existia", "caminho": str(p)}
        p.mkdir(parents=True)
        undo.push(f"criar pasta {p.name}", lambda: p.rmdir() if p.exists() and not any(p.iterdir()) else None)
        return {"status": "pasta criada", "caminho": str(p)}
    if action == "create_file":
        _writable(p)
        if p.exists():
            return {"error": f"já existe um arquivo com esse nome: {p}"}
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content or "", encoding="utf-8")
        undo.push(f"criar arquivo {p.name}", lambda: trash(p) if p.exists() else None)
        return {"status": "arquivo criado", "caminho": str(p)}

    _writable(p)
    if action in ("move", "copy"):
        if not dest:
            return {"error": "diga o destino em 'dest'"}
        target = _dest_for(p, dest)
        _writable(target)
        if target.exists():
            return {"error": f"já existe “{target.name}” no destino; não sobrescrevo. Renomeie antes."}
        target.parent.mkdir(parents=True, exist_ok=True)
        if action == "move":
            shutil.move(str(p), str(target))
            undo.push(f"mover {p.name}", lambda: _move_back(target, p))
            return {"status": "movido", "de": str(p), "para": str(target)}
        if p.is_dir():
            shutil.copytree(p, target)
        else:
            shutil.copy2(p, target)
        undo.push(f"copiar {p.name}", lambda: trash(target) if target.exists() else None)
        return {"status": "copiado", "de": str(p), "para": str(target)}
    if action == "rename":
        if not name or "/" in name:
            return {"error": "diga o novo nome (só o nome, sem pasta) em 'name'"}
        if not Path(name).suffix and p.suffix and p.is_file():
            name += p.suffix  # “renomeia para relatório final” mantém o .pdf
        target = p.with_name(name)
        if target.exists():
            return {"error": f"já existe “{name}” nessa pasta"}
        p.rename(target)
        undo.push(f"renomear {name}", lambda: _move_back(target, p))
        return {"status": "renomeado", "de": p.name, "para": target.name}
    if action == "delete":
        where = trash(p)
        if where:
            undo.push(f"apagar {p.name}", lambda: _move_back(where, p))
        return {"status": "na Lixeira (dá para desfazer)", "arquivo": p.name}
    return {"error": f"ação desconhecida: {action}"}
