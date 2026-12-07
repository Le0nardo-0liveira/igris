"""desktop_control: papel de parede, organizar a mesa por tipo e limpar a mesa.

Nada é apagado: organizar e limpar só MOVEM arquivos (e dá para desfazer).
"""
from __future__ import annotations

import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path

import requests

from jarvis import board, undo
from jarvis.paths import DATA
from jarvis.tools import tool

DESKTOP = Path.home() / "Desktop"
ARCHIVE = Path.home() / "Documents" / "Mesa arquivada"
WALLS = DATA / "wallpapers"

CATEGORIES = {
    "Imagens": "png jpg jpeg gif heic heif webp bmp tiff tif svg raw cr2 nef psd ai",
    "PDFs": "pdf",
    "Documentos": "doc docx txt rtf md pages odt epub",
    "Planilhas": "xls xlsx csv numbers ods",
    "Apresentações": "ppt pptx key odp",
    "Vídeos": "mp4 mov avi mkv m4v webm wmv flv",
    "Áudios": "mp3 wav m4a aac flac ogg aiff opus",
    "Código": "py js ts tsx jsx html css json ipynb java c cpp h swift go rs rb php sh sql yml yaml xml",
    "Compactados": "zip rar 7z tar gz tgz bz2 xz",
    "Instaladores": "dmg pkg iso app",
}
_EXT = {e: cat for cat, exts in CATEGORIES.items() for e in exts.split()}


def _category(p: Path) -> str:
    return _EXT.get(p.suffix[1:].lower(), "Outros")


def _items(include_dirs: bool) -> list[Path]:
    out = []
    for p in DESKTOP.iterdir():
        if p.name.startswith(".") or p.name == "Icon\r":
            continue
        if p.is_dir() and p.suffix.lower() != ".app" and not include_dirs:
            continue
        out.append(p)
    return sorted(out, key=lambda p: p.name.lower())


def _free(dest: Path) -> Path:
    if not dest.exists():
        return dest
    for i in range(2, 1000):
        cand = dest.with_name(f"{dest.stem} {i}{dest.suffix}")
        if not cand.exists():
            return cand
    raise FileExistsError(dest)


def _move_all(pairs: list[tuple[Path, Path]]) -> list[tuple[Path, Path]]:
    done = []
    for src, dst in pairs:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst = _free(dst)
        shutil.move(str(src), str(dst))
        done.append((src, dst))
    return done


def _revert(done: list[tuple[Path, Path]], cleanup: list[Path]) -> None:
    for src, dst in reversed(done):
        if dst.exists() and not src.exists():
            shutil.move(str(dst), str(src))
    for d in cleanup:  # remove pastas que ficaram vazias
        try:
            if d.exists() and not any(x for x in d.iterdir() if x.name != ".DS_Store"):
                (d / ".DS_Store").unlink(missing_ok=True)
                d.rmdir()
        except OSError:
            pass


def _plan_organize() -> list[tuple[Path, Path]]:
    cats = set(CATEGORIES) | {"Outros"}
    return [(p, DESKTOP / _category(p) / p.name) for p in _items(include_dirs=False) if p.name not in cats]


# ---------- papel de parede ----------

def _osa(script: str) -> str:
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "osascript falhou")
    return r.stdout.strip()


def _get_wallpapers() -> list[str]:
    out = _osa('tell application "System Events" to get picture of every desktop')
    return [s.strip() for s in out.split(", ") if s.strip()]


def _set_wallpaper(path: str, which: int | None = None) -> None:
    esc = path.replace('"', '\\"')
    target = f"desktop {which}" if which else "every desktop"
    _osa(f'tell application "System Events" to tell {target} to set picture to POSIX file "{esc}"')


def _restore_wallpapers(old: list[str]) -> None:
    for i, pic in enumerate(old, 1):
        if pic and Path(pic).exists():
            _set_wallpaper(pic, i)


def _wallpaper_file(image: str) -> Path:
    WALLS.mkdir(exist_ok=True)
    s = image.strip().strip('"')
    local = Path(s).expanduser()
    if local.is_file():
        dst = WALLS / local.name
        if local.resolve() != dst.resolve():
            shutil.copy2(local, dst)  # cópia própria: o papel não some se o original for apagado
        return dst
    if s.startswith(("http://", "https://")):
        r = requests.get(s, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        ext = ".png" if "png" in r.headers.get("content-type", "") else ".jpg"
        name = Path(urllib.parse.urlparse(s).path).stem[:40] or "papel"
        dst = WALLS / f"{name}_{time.strftime('%Y%m%d_%H%M%S')}{ext}"
        dst.write_bytes(r.content)
        return dst
    from jarvis import ai  # descrição: gera a imagem
    gen = ai.generate_image(f"Papel de parede de computador em alta resolução, paisagem 16:9, sem texto: {s}")
    dst = WALLS / gen.name
    shutil.copy2(gen, dst)
    return dst


@tool(description="Área de trabalho do Mac: trocar o papel de parede (arquivo, URL de imagem ou uma descrição "
                  "para gerar), ver o que há na mesa por tipo, organizar a mesa em pastas por tipo, ou limpar a "
                  "mesa movendo tudo para Documentos/Mesa arquivada. Nunca apaga nada; dá para desfazer.",
      params={"action": "string[wallpaper|preview|organize|clean]: o que fazer",
              "image": "string?: para wallpaper: caminho do arquivo, URL da imagem ou descrição do que gerar"},
      confirm=lambda a: {"organize": "Organizar a mesa em pastas por tipo (Imagens, PDFs, Documentos…)?",
                         "clean": "Limpar a mesa? Tudo vai para Documentos › Mesa arquivada (dá para desfazer)."}
      .get(a.get("action", "")))
def desktop_control(action, image=""):
    if action == "wallpaper":
        if not image:
            return {"error": "diga qual imagem (arquivo, URL ou descrição) em 'image'"}
        try:
            old = _get_wallpapers()
        except Exception:
            old = []
        f = _wallpaper_file(image)
        _set_wallpaper(str(f))
        if old:
            undo.push("papel de parede anterior", lambda: _restore_wallpapers(old))
        board.show("🖼️ Papel de parede", f.name, image=str(f), kind="image")
        return {"status": "papel de parede trocado", "arquivo": str(f)}

    if action == "preview":
        groups: dict[str, list[str]] = {}
        for p in _items(include_dirs=True):
            groups.setdefault("Pastas" if p.is_dir() and p.suffix.lower() != ".app" else _category(p), []).append(p.name)
        lines = [f"**{k}** ({len(v)}): " + ", ".join(v[:8]) + (" …" if len(v) > 8 else "") for k, v in sorted(groups.items())]
        board.show("🖥️ Na mesa", "\n\n".join(lines) or "A mesa está vazia.", kind="files")
        return {"total": sum(len(v) for v in groups.values()), "por_tipo": {k: len(v) for k, v in groups.items()}}

    if action == "organize":
        plan = _plan_organize()
        if not plan:
            return {"status": "a mesa já está organizada (não há arquivos soltos)"}
        done = _move_all(plan)
        folders = sorted({d.parent for _, d in done})
        undo.push("organizar a mesa", lambda: _revert(done, folders))
        count: dict[str, int] = {}
        for _, d in done:
            count[d.parent.name] = count.get(d.parent.name, 0) + 1
        board.show("🗂️ Mesa organizada", "\n".join(f"- **{k}:** {v}" for k, v in sorted(count.items())), kind="files")
        return {"status": "organizada", "movidos": len(done), "por_pasta": count}

    if action == "clean":
        items = _items(include_dirs=True)
        if not items:
            return {"status": "a mesa já está limpa"}
        folder = ARCHIVE / time.strftime("%Y-%m-%d %H.%M")
        done = _move_all([(p, folder / p.name) for p in items])
        undo.push("limpar a mesa", lambda: _revert(done, [folder, ARCHIVE]))
        board.show("🧹 Mesa limpa", f"{len(done)} itens movidos para  \n`{str(folder).replace(str(Path.home()), '~')}`",
                   kind="files")
        return {"status": "mesa limpa", "movidos": len(done), "pasta": str(folder)}
    return {"error": f"ação desconhecida: {action}"}
