"""Captura de tela e webcam, e checagem das permissões do macOS que isso exige."""
from __future__ import annotations

import ctypes
import io
import subprocess
import time
from pathlib import Path

from PIL import Image

from .paths import DATA

SHOTS = DATA / "screens"
SHOTS.mkdir(exist_ok=True)


def _ax():
    lib = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    lib.AXIsProcessTrusted.restype = ctypes.c_bool
    return lib


def accessibility_ok() -> bool:
    """Permissão de Acessibilidade (mexer mouse/teclado) para o app que roda o Jarvis."""
    try:
        return bool(_ax().AXIsProcessTrusted())
    except Exception:
        return True  # não deu para checar: tenta assim mesmo


def screen_recording_ok() -> bool:
    try:
        import Quartz
        return bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception:
        return True


def request_screen_recording() -> None:
    try:
        import Quartz
        Quartz.CGRequestScreenCaptureAccess()
    except Exception:
        pass


ACCESSIBILITY_HELP = ("Falta a permissão de Acessibilidade: Ajustes do Sistema > Privacidade e Segurança > "
                      "Acessibilidade > ative o Terminal (ou o app de onde o Jarvis roda) e reinicie o Jarvis.")
SCREEN_HELP = ("Falta a permissão de Gravação de Tela: Ajustes do Sistema > Privacidade e Segurança > "
               "Gravação de Tela > ative o Terminal (ou o app de onde o Jarvis roda) e reinicie o Jarvis.")


def main_size_points() -> tuple[float, float]:
    """Tamanho da tela principal em pontos (o sistema de coordenadas do mouse)."""
    import Quartz
    b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    return float(b.size.width), float(b.size.height)


def _cleanup(keep: int = 12) -> None:
    files = sorted(SHOTS.glob("*.*"), key=lambda p: p.stat().st_mtime)
    for p in files[:-keep]:
        p.unlink(missing_ok=True)


def capture(display: int | None = None) -> tuple[Image.Image, Path]:
    """Print da tela (principal, ou a de número `display` a partir de 1), sem som."""
    path = SHOTS / f"tela_{time.strftime('%Y%m%d_%H%M%S')}.png"
    cmd = ["screencapture", "-x"]
    if display and int(display) > 1:
        cmd += ["-D", str(int(display))]
    r = subprocess.run(cmd + [str(path)], capture_output=True, text=True, timeout=15)
    if r.returncode != 0 or not path.exists():
        raise RuntimeError(r.stderr.strip() or "não consegui capturar a tela")
    _cleanup()
    return Image.open(path).convert("RGB"), path


_th = __import__("threading")
cam_lock = _th.Lock()        # quem está com a câmera aberta (foto ou gestos)
cam_wanted = _th.Event()     # a foto pede a câmera; os gestos soltam enquanto isso


def webcam(warmup: int = 12, timeout: float = 12.0) -> tuple[Image.Image, Path]:
    """Foto da webcam. Roda numa thread com limite de tempo: no macOS o OpenCV às vezes trava no read()."""
    import threading
    import cv2
    cam_wanted.set()
    if not cam_lock.acquire(timeout=4.0):
        cam_wanted.clear()
        raise RuntimeError("a webcam ainda está ocupada; tente de novo em instantes")
    box: dict = {}

    def grab():
        try:
            cap = cv2.VideoCapture(0, cv2.CAP_AVFOUNDATION)
            box["cap"] = cap
            if not cap.isOpened():
                box["err"] = "não consegui abrir a webcam (veja a permissão de Câmera em Privacidade e Segurança)"
                return
            frame = None
            for _ in range(warmup):  # primeiros quadros saem escuros enquanto a câmera ajusta a luz
                ok, f = cap.read()
                if ok:
                    frame = f
                if box.get("stop"):
                    break
                time.sleep(0.05)
            box["frame"] = frame
        except Exception as e:
            box["err"] = str(e)
        finally:
            try:
                box["cap"].release()
            except Exception:
                pass
            cam_lock.release()
            cam_wanted.clear()

    t = threading.Thread(target=grab, name="webcam", daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        box["stop"] = True
        raise RuntimeError("a webcam não respondeu (travou ou está em uso por outro app). Tente de novo.")
    if box.get("err"):
        raise RuntimeError(box["err"])
    frame = box.get("frame")
    if frame is None:
        raise RuntimeError("a webcam não devolveu imagem")
    img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    path = SHOTS / f"webcam_{time.strftime('%Y%m%d_%H%M%S')}.jpg"
    img.save(path, quality=85)
    _cleanup()
    return img, path


def to_jpeg(img: Image.Image, max_side: int = 1600, quality: int = 80) -> bytes:
    im = img.copy()
    im.thumbnail((max_side, max_side))
    if im.mode != "RGB":   # recorte do macOS vem em RGBA (com transparência); JPEG não aceita
        bg = Image.new("RGB", im.size, "white")
        im = im.convert("RGBA")
        bg.paste(im, mask=im.getchannel("A"))
        im = bg
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()
