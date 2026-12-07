"""Leitor universal de arquivos: transforma qualquer arquivo em algo que a IA entende.

imagem  -> JPEG enviado para a visão do Gemini
texto/código/csv/json -> texto
pdf / word / excel / powerpoint -> texto extraído
áudio / vídeo / pdf escaneado -> o Gemini transcreve e descreve
zip -> lista do conteúdo · pasta -> lista dos arquivos
"""
from __future__ import annotations

import io
import mimetypes
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif"}
TEXT_EXT = {".txt", ".md", ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".csv", ".tsv", ".html",
            ".htm", ".css", ".scss", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
            ".log", ".sh", ".zsh", ".bash", ".c", ".h", ".cpp", ".hpp", ".cs", ".java", ".kt",
            ".swift", ".go", ".rs", ".rb", ".php", ".sql", ".r", ".m", ".tex", ".srt", ".vtt",
            ".ipynb", ".lua", ".dart", ".vue", ".svelte", ".env", ".gitignore", ".rtf"}
MEDIA_PREFIX = ("audio/", "video/")
MAX_TEXT = 24_000


@dataclass
class Attachment:
    path: str
    name: str
    kind: str = "arquivo"
    size: int = 0
    text: str = ""
    image: bytes | None = None
    note: str = ""

    @property
    def size_h(self) -> str:
        n = float(self.size)
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024:
                return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
            n /= 1024
        return f"{n:.1f} TB"

    def prompt(self) -> str:
        head = f"[Arquivo anexado: {self.name} · {self.kind} · {self.size_h} · {self.path}]"
        if self.kind == "imagem":
            return head + "\n(A imagem foi enviada para a sua visão.)"
        body = self.text or self.note or "(sem conteúdo legível)"
        return f"{head}\n{body}"


def _clip(text: str) -> str:
    text = text.strip()
    if len(text) > MAX_TEXT:
        return text[:MAX_TEXT] + f"\n…[cortado: {len(text) - MAX_TEXT} caracteres a mais]"
    return text


def image_jpeg(path: Path, max_side: int = 1600) -> bytes:
    from PIL import Image
    src = path
    if path.suffix.lower() in (".heic", ".heif"):
        tmp = Path(tempfile.mkdtemp()) / "conv.jpg"
        subprocess.run(["sips", "-s", "format", "jpeg", str(path), "--out", str(tmp)],
                       capture_output=True, check=True)
        src = tmp
    img = Image.open(src)
    img.seek(0)
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=86)
    return buf.getvalue()


def _pdf(path: Path) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            return "\n\n".join(f"--- página {i + 1} ---\n{p.extract_text() or ''}"
                               for i, p in enumerate(pdf.pages[:80]))
    except Exception:
        from PyPDF2 import PdfReader
        return "\n\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages[:80])


def _docx(path: Path) -> str:
    import docx
    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(parts)


def _xlsx(path: Path) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets[:6]:
        out.append(f"### planilha: {ws.title}")
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= 300:
                out.append("…")
                break
            if any(v is not None for v in row):
                out.append(" | ".join("" if v is None else str(v) for v in row))
    return "\n".join(out)


def _pptx(path: Path) -> str:
    from pptx import Presentation
    out = []
    for i, slide in enumerate(Presentation(str(path)).slides, 1):
        texts = [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
        out.append(f"--- slide {i} ---\n" + "\n".join(texts))
    return "\n\n".join(out)


def _looks_text(path: Path) -> bool:
    try:
        chunk = path.read_bytes()[:4096]
        chunk.decode("utf-8")
        return b"\x00" not in chunk
    except Exception:
        return False


def analyze(path: str | Path) -> Attachment:
    p = Path(path).expanduser()
    a = Attachment(str(p), p.name, size=p.stat().st_size if p.exists() else 0)
    if not p.exists():
        a.note = "arquivo não encontrado"
        return a
    ext = p.suffix.lower()
    mime = mimetypes.guess_type(p.name)[0] or ""
    try:
        if p.is_dir():
            a.kind = "pasta"
            items = sorted(p.iterdir())[:300]
            a.text = "\n".join(("📁 " if i.is_dir() else "📄 ") + i.name for i in items)
        elif ext in IMAGE_EXT:
            a.kind = "imagem"
            a.image = image_jpeg(p)
        elif ext == ".pdf":
            a.kind = "pdf"
            a.text = _pdf(p)
            if len(a.text.replace("--- página", "").strip()) < 80:
                from . import ai
                a.text = ai.describe_file(p, "Este PDF parece escaneado. Transcreva o texto e resuma em português.")
        elif ext == ".docx":
            a.kind, a.text = "word", _docx(p)
        elif ext in (".xlsx", ".xlsm"):
            a.kind, a.text = "planilha", _xlsx(p)
        elif ext == ".pptx":
            a.kind, a.text = "apresentação", _pptx(p)
        elif ext == ".zip":
            a.kind = "zip"
            with zipfile.ZipFile(p) as z:
                a.text = "\n".join(z.namelist()[:300])
        elif ext in TEXT_EXT or mime.startswith("text/") or _looks_text(p):
            a.kind = "código" if ext not in (".txt", ".md", ".csv", ".tsv", ".json", ".log") else "texto"
            a.text = p.read_text(encoding="utf-8", errors="replace")
        elif mime.startswith(MEDIA_PREFIX):
            a.kind = "áudio" if mime.startswith("audio/") else "vídeo"
            from . import ai
            a.text = ai.describe_file(p, "Transcreva as falas (se houver) e descreva o conteúdo deste arquivo, em português.")
        else:
            a.kind = "binário"
            a.note = f"Arquivo binário ({mime or ext or 'sem extensão'}); não dá para ler o conteúdo diretamente."
    except Exception as e:
        a.note = f"Não consegui ler o arquivo: {e}"
    a.text = _clip(a.text)
    return a
