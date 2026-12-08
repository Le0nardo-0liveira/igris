"""Ouvido local (offline): palavra de ativação e reconhecimento da voz do dono.

- Wake: "hey Igris" pelo detector de palavras do sherpa-onnx (frase livre) e, de reserva,
  "hey Jarvis" pelo openWakeWord. Tudo roda no Mac, sem internet, sem gastar cota.
- Speaker: embedding de voz (modelo wespeaker CAM++ via sherpa-onnx). Você cadastra a sua voz
  uma vez; depois o Igris compara cada fala com o seu perfil e ignora outras pessoas e a TV.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

from ..paths import DATA

RATE = 16_000
MODEL = DATA / "models" / "wespeaker_en_voxceleb_CAM++.onnx"
MODEL_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
             "speaker-recongition-models/wespeaker_en_voxceleb_CAM++.onnx")
PROFILE = DATA / "voice" / "owner.npy"


KWS_DIR = DATA / "models" / "kws"
KWS_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/"
           "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01.tar.bz2")
_KWS_FILES = {
    "encoder": "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx",
    "decoder": "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx",
    "joiner": "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx",
    "tokens": "tokens.txt",
}
# "hey Igris" e variações de pronúncia, já quebradas nos tokens BPE do modelo
_KEYWORDS = [
    "▁HE Y ▁I G RI S", "▁HI ▁I G RI S", "▁I G RI S", "▁A Y ▁I G RI S",
    "▁HE Y ▁E G RI S", "▁HE Y ▁E A G RI S", "▁HE Y ▁E E G RE ES",
]


def _download_kws() -> None:
    import io
    import tarfile

    import requests
    KWS_DIR.mkdir(parents=True, exist_ok=True)
    r = requests.get(KWS_URL, timeout=120)
    r.raise_for_status()
    with tarfile.open(fileobj=io.BytesIO(r.content), mode="r:bz2") as tar:
        for m in tar.getmembers():
            name = Path(m.name).name
            if m.isfile() and name in _KWS_FILES.values():
                (KWS_DIR / name).write_bytes(tar.extractfile(m).read())


class Wake:
    """Detector da palavra de ativação. feed() recebe int16 a 16 kHz em qualquer tamanho.

    Escuta "hey Igris" (sherpa-onnx) e, de reserva, "hey Jarvis" (openWakeWord).
    threshold vai de 0 a 1: menor = acorda mais fácil.
    """

    FRAME = 1280  # 80 ms, o que o openWakeWord espera

    def __init__(self, threshold: float = 0.5):
        self.threshold = threshold
        self._kws = None
        self._stream = None
        self._kws_thr = None
        self._oww = None
        self._oww_tried = False
        self._buf = np.zeros(0, dtype=np.int16)
        self._cool = 0  # quadros a ignorar depois de uma detecção
        self.error = ""

    def _load_kws(self):
        # recria o detector quando a sensibilidade muda
        if self._kws is not None and self._kws_thr == self.threshold:
            return self._kws
        try:
            import sherpa_onnx
            if not all((KWS_DIR / f).exists() for f in _KWS_FILES.values()):
                _download_kws()
            kw_file = KWS_DIR / "keywords.txt"
            # threshold 0.5 (padrão) ~ 0.12 no sherpa; 0 = mais fácil, 1 = mais difícil
            thr = round(0.02 + 0.2 * self.threshold, 3)
            kw_file.write_text("".join(f"{k} :2.5 #{thr} @HEY_IGRIS\n" for k in _KEYWORDS))
            self._kws = sherpa_onnx.KeywordSpotter(
                tokens=str(KWS_DIR / _KWS_FILES["tokens"]),
                encoder=str(KWS_DIR / _KWS_FILES["encoder"]),
                decoder=str(KWS_DIR / _KWS_FILES["decoder"]),
                joiner=str(KWS_DIR / _KWS_FILES["joiner"]),
                keywords_file=str(kw_file), num_threads=1, provider="cpu")
            self._stream = self._kws.create_stream()
            self._kws_thr = self.threshold
        except Exception as e:  # pacote ou modelo faltando
            self.error = f"'hey Igris' indisponível: {e}"
            self._kws = None
        return self._kws

    def _load_oww(self):
        if not self._oww_tried:
            self._oww_tried = True
            try:
                from openwakeword.model import Model
                self._oww = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
            except Exception as e:
                if self._kws is None:
                    self.error = f"palavra de ativação indisponível: {e}"
        return self._oww

    def reset(self) -> None:
        self._buf = np.zeros(0, dtype=np.int16)
        if self._kws is not None:
            self._stream = self._kws.create_stream()
        if self._oww is not None:
            self._oww.reset()

    def feed(self, pcm: np.ndarray) -> float:
        """Devolve o score máximo (0–1) dos quadros processados; >= threshold = detectou."""
        kws, oww = self._load_kws(), self._load_oww()
        if kws is None and oww is None:
            return 0.0
        self._buf = np.concatenate([self._buf, pcm])
        best = 0.0
        while len(self._buf) >= self.FRAME:
            frame, self._buf = self._buf[:self.FRAME], self._buf[self.FRAME:]
            score = 0.0
            if kws is not None:
                self._stream.accept_waveform(RATE, frame.astype(np.float32) / 32768)
                while kws.is_ready(self._stream):
                    kws.decode_stream(self._stream)
                    if kws.get_result(self._stream):
                        score = 1.0
                        kws.reset_stream(self._stream)
            if oww is not None:
                score = max(score, float(oww.predict(frame).get("hey_jarvis", 0.0)))
            if self._cool > 0:
                self._cool -= 1
                continue
            best = max(best, score)
        if best >= self.threshold:
            self._cool = 25  # ~2 s sem detectar de novo
            self.reset()
        return best


class Speaker:
    """Verificação de quem está falando (o dono ou não)."""

    def __init__(self):
        self._ext = None
        self._lock = threading.Lock()
        self.profile: np.ndarray | None = None
        self.error = ""
        if PROFILE.exists():
            try:
                self.profile = np.load(PROFILE)
            except Exception:
                self.profile = None

    @property
    def enrolled(self) -> bool:
        return self.profile is not None

    def available(self) -> bool:
        return self._load() is not None

    def _load(self):
        if self._ext is None and not self.error:
            try:
                import sherpa_onnx
                if not MODEL.exists():
                    _download_model()
                cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(MODEL), num_threads=1)
                self._ext = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
            except Exception as e:
                self.error = f"reconhecimento de voz indisponível: {e}"
        return self._ext

    def embed(self, pcm: np.ndarray) -> np.ndarray | None:
        ext = self._load()
        if ext is None or len(pcm) < RATE * 0.4:
            return None
        wav = pcm.astype(np.float32) / 32768.0
        with self._lock:
            s = ext.create_stream()
            s.accept_waveform(RATE, wav)
            s.input_finished()
            v = np.array(ext.compute(s), dtype=np.float32)
        n = np.linalg.norm(v)
        return v / n if n else None

    def score(self, pcm: np.ndarray) -> float:
        """Similaridade de cosseno com o seu perfil: ~0.6+ costuma ser você; <0.4 outra pessoa."""
        if self.profile is None:
            return 1.0
        v = self.embed(pcm)
        if v is None:
            return 0.0
        return float(np.dot(v, self.profile))

    def enroll(self, clips: list[np.ndarray]) -> dict:
        vecs = [v for v in (self.embed(_speech_only(c)) for c in clips) if v is not None]
        if len(vecs) < 2:
            raise RuntimeError(self.error or "não ouvi voz suficiente; fale mais perto do microfone")
        prof = np.mean(vecs, axis=0)
        prof /= np.linalg.norm(prof)
        # consistência entre as gravações: ajuda a escolher o limiar
        sims = [float(np.dot(v, prof)) for v in vecs]
        PROFILE.parent.mkdir(parents=True, exist_ok=True)
        np.save(PROFILE, prof)
        self.profile = prof
        return {"gravacoes": len(vecs), "consistencia": round(min(sims), 2)}

    def forget(self) -> None:
        self.profile = None
        try:
            PROFILE.unlink()
        except FileNotFoundError:
            pass


def _speech_only(pcm: np.ndarray, block: int = 480) -> np.ndarray:
    """Tira os silêncios (o embedding fica melhor só com voz)."""
    if len(pcm) < block:
        return pcm
    n = len(pcm) // block
    blocks = pcm[: n * block].reshape(n, block).astype(np.float32) / 32768.0
    rms = np.sqrt((blocks ** 2).mean(axis=1))
    thr = max(0.01, np.percentile(rms, 30) * 2.5)
    keep = blocks[rms > thr]
    if len(keep) < 20:
        return pcm
    return (keep.reshape(-1) * 32768.0).astype(np.int16)


def _download_model() -> None:
    import requests
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    tmp = MODEL.with_suffix(".part")
    with requests.get(MODEL_URL, stream=True, timeout=60) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
    tmp.replace(MODEL)


def record(seconds: float, device=None) -> np.ndarray:
    """Grava do microfone (bloqueante) e devolve int16 a 16 kHz."""
    import sounddevice as sd
    data = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="int16", device=device)
    sd.wait()
    return data.reshape(-1)
