"""Controle por gestos pela webcam (igual ao Jarvis antigo, mais tolerante).

    mão fechada (punho) ............ pausa a música
    abrir a mão (depois do punho) .. volta a tocar
    indicador + médio juntos ....... próxima música
    só o dedo do meio .............. o Jarvis para de falar

Roda numa thread própria, ~15 quadros/s, com o MediaPipe Hand Landmarker
(assets/hand_landmarker.task). Nada sai do computador.

Por que cada pose precisa "segurar" um instante: uma mão em movimento passa por
várias formas. Uma pose só conta depois de ficar igual por POSE_HOLD segundos e
só dispara quando MUDA (segurar os dois dedos passa UMA música; para passar
outra, baixe a mão ou mude a pose e faça de novo).
"""
from __future__ import annotations

import math
import subprocess
import threading
import time

from . import screen, settings
from .bus import bus
from .paths import DATA, ROOT

MODEL = ROOT / "assets" / "hand_landmarker.task"
CAM_OK = DATA / ".camera_ok"     # já abriu a câmera uma vez (permissão dada)

# ── ajustes ──────────────────────────────────────────────────────────────────
FPS = 15
POSE_HOLD = 0.30          # s que uma pose precisa durar para contar
LOST_AFTER = 0.6          # s sem mão: esquece a pose atual
NEXT_COOLDOWN = 1.2       # s entre duas trocas de faixa (pose piscando não pula 2)

EXT = 1.15                # ponta/junta acima disso: dedo esticado
FOLD = 1.05               # abaixo disso: dobrado (no meio: indefinido)

_FINGERS = ((8, 6), (12, 10), (16, 14), (20, 18))   # (ponta, junta) indicador..mindinho


def _d(a, b) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def finger_states(lm) -> list:
    """True = esticado, False = dobrado, None = indefinido. Mede até o pulso, então
    funciona com a mão inclinada ou de lado."""
    w = lm[0]
    out = []
    for tip, pip in _FINGERS:
        r = _d(lm[tip], w) / max(1e-6, _d(lm[pip], w))
        out.append(True if r > EXT else (False if r < FOLD else None))
    return out


def classify(lm) -> str:
    """'open', 'fist', 'two', 'middle' ou 'other'."""
    idx, mid, ring, pink = finger_states(lm)
    if idx and mid and ring and pink:
        return "open"
    # Dois dedos: indicador e médio esticados (juntos), anelar e mindinho dobrados.
    if idx and mid and ring is not True and pink is not True and (ring is False or pink is False):
        return "two"
    if mid and idx is False and ring is False and pink is False:
        return "middle"
    # Punho: com a mão de lado, a ponta do anelar some atrás dos outros dedos e
    # o MediaPipe chuta longe. Basta indicador e médio dobrados + 3 de 4 dobrados.
    folded = sum(1 for s in (idx, mid, ring, pink) if s is False)
    if idx is False and mid is False and folded >= 3:
        return "fist"
    return "other"


class Interpreter:
    """Transforma pontos da mão (um quadro por vez) em ações. Sem câmera: dá para testar com vídeo."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.pose = None
        self._cand = None
        self._cand_t = 0.0
        self._seen_t = -9.0
        self._next_t = -9.0
        self.paused_by_me = False

    def feed(self, lm, t: float) -> str | None:
        """Devolve 'pause' | 'play' | 'next' | 'stop_speaking' | None."""
        if lm is None:
            if t - self._seen_t > LOST_AFTER:
                self.pose = self._cand = None
            return None
        self._seen_t = t
        pose = classify(lm)
        if pose != self._cand:
            self._cand, self._cand_t = pose, t
            return None
        if t - self._cand_t < POSE_HOLD or pose == self.pose:
            return None
        self.pose = pose
        if pose == "fist":
            return "pause"
        if pose == "open" and self.paused_by_me:
            return "play"          # só despausa o que o punho pausou
        if pose == "two" and t - self._next_t > NEXT_COOLDOWN:
            self._next_t = t
            return "next"
        if pose == "middle":
            return "stop_speaking"
        return None


# ── música ───────────────────────────────────────────────────────────────────
_SPOTIFY = {"pause": "pause", "play": "play", "next": "next track"}
_LABEL = {"pause": "pausar música", "play": "continuar música", "next": "próxima música",
          "stop_speaking": "parar de falar"}


def _spotify(cmd: str) -> bool:
    """Só mexe no Spotify se ele já estiver aberto (um gesto não abre o app)."""
    script = ['-e', 'if application "Spotify" is running then',
              '-e', f'tell application "Spotify" to {cmd}', '-e', 'return "ok"', '-e', 'end if', '-e', 'return "off"']
    try:
        r = subprocess.run(["osascript", *script], capture_output=True, text=True, timeout=5)
        return r.returncode == 0 and r.stdout.strip() == "ok"
    except Exception:
        return False


# ── liga / desliga ───────────────────────────────────────────────────────────
_control: "GestureControl | None" = None


def enabled() -> bool:
    return bool(settings.get("gestures"))


def set_enabled(on: bool) -> None:
    settings.update(gestures=bool(on))
    if on:
        start()
    bus.gestures_changed.emit(bool(on))


def start() -> None:
    """Sobe a thread (uma vez só). Desligado nos ajustes, ela solta a câmera e espera."""
    global _control
    if _control is None and enabled():
        _control = GestureControl()
        if not _control.start():
            _control = None


def stop() -> None:
    if _control:
        _control.stop()


class GestureControl:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self.brain = Interpreter()

    def start(self) -> bool:
        try:
            import cv2  # noqa: F401
            import mediapipe  # noqa: F401
        except Exception as e:
            bus.log.emit(f"Gestos indisponíveis ({e}). Instale: pip3 install mediapipe opencv-python")
            return False
        if not MODEL.exists():
            bus.log.emit(f"Gestos: falta o modelo em {MODEL}")
            return False
        if not CAM_OK.exists() and threading.current_thread() is threading.main_thread():
            # O macOS só mostra o pedido de permissão da Câmera se a primeira
            # abertura for na thread principal; depois disso a thread funciona.
            cap = self._open()
            if cap is not None:
                cap.release()
        threading.Thread(target=self._run, daemon=True, name="gestos").start()
        return True

    def stop(self) -> None:
        self._stop.set()

    def _open(self):
        import cv2
        cap = cv2.VideoCapture(int(settings.get("camera_index") or 0), cv2.CAP_AVFOUNDATION)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        if cap.isOpened():
            return cap
        cap.release()
        return None

    def _run(self) -> None:
        import cv2
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        detector = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODEL)),
            running_mode=vision.RunningMode.VIDEO, num_hands=1,
            min_hand_detection_confidence=0.55, min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5))
        cap = None
        holding = False          # se esta thread está com a trava da câmera
        t0 = time.monotonic()
        last_ts = -1
        fails = 0

        def release():
            nonlocal cap, holding
            if cap is not None:
                cap.release()
                cap = None
            if holding:
                screen.cam_lock.release()
                holding = False

        try:
            while not self._stop.is_set():
                # desligado, ou alguém (foto da webcam) quer a câmera: solta e espera
                if not enabled() or screen.cam_wanted.is_set():
                    release()
                    self.brain.reset()
                    time.sleep(0.4)
                    continue
                if cap is None:
                    if not screen.cam_lock.acquire(blocking=False):
                        time.sleep(0.4)
                        continue
                    holding = True
                    cap = self._open()
                    if cap is None:
                        release()
                        fails += 1
                        if fails == 1:
                            bus.log.emit("Gestos: não consegui abrir a webcam (permissão de Câmera?). Tentando de novo…")
                        time.sleep(min(30.0, 5.0 * fails))
                        continue
                    fails = 0
                    if not CAM_OK.exists():
                        CAM_OK.touch()
                        bus.log.emit("✋ gestos ligados: punho pausa · mão aberta volta · dois dedos passam a música")

                tick = time.monotonic()
                ok, frame = cap.read()
                if not ok:
                    release()
                    time.sleep(1.0)
                    continue
                ts = max(last_ts + 1, int((tick - t0) * 1000))
                last_ts = ts
                res = detector.detect_for_video(
                    mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), ts)
                hands = getattr(res, "hand_landmarks", None) or []
                act = self.brain.feed(hands[0] if hands else None, tick)
                if act:
                    self._do(act)
                time.sleep(max(0.0, 1.0 / FPS - (time.monotonic() - tick)))
        except Exception as e:
            bus.log.emit(f"Gestos pararam: {e}")
        finally:
            release()
            try:
                detector.close()
            except Exception:
                pass

    def _do(self, act: str) -> None:
        if act == "stop_speaking":
            from . import runtime
            ok = bool(runtime.engine) and (runtime.engine.stop_speaking() or True)
        else:
            ok = _spotify(_SPOTIFY[act])
            if act == "pause" and ok:
                self.brain.paused_by_me = True
            elif act == "play" and ok:
                self.brain.paused_by_me = False
        bus.log.emit(f"✋ gesto · {_LABEL[act]}" + ("" if ok else " (Spotify fechado?)"))
