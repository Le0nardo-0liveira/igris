"""Motor de voz: conversa em tempo real com o Gemini Live.

Roda numa thread própria com asyncio. Microfone -> Gemini -> alto-falante,
com transcrição, chamadas de ferramentas e reconexão automática que mantém
o contexto (session resumption).
"""
from __future__ import annotations

import asyncio
import logging
import queue
import subprocess
import re
import tempfile
import threading
import time
import traceback
import wave
from datetime import datetime
from pathlib import Path

import math
import numpy as np
import sounddevice as sd
from google import genai
from google.genai import types

from .. import diag, memory, settings
from ..bus import bus
from ..tools import registry
from .listen import Speaker, Wake

IN_RATE = 16_000
OUT_RATE = 24_000
IN_BLOCK = 512  # 32 ms
RING = IN_RATE * 2

# os modelos novos mandam partes de "pensamento" junto do áudio; o SDK avisa a cada mensagem
logging.getLogger("google_genai.types").setLevel(logging.ERROR)

# Modelos de voz em ordem de preferência (estáveis primeiro), usados se o atual cair seguidas vezes.
FALLBACK_MODELS = ["models/gemini-4-live", "models/gemini-3.8-live",
                   "models/gemini-3.1-flash-live-preview"]


def _friendly_error(e: Exception, failures: int) -> str:
    msg = str(e)
    low = msg.lower()
    if "quota" in low or "resource_exhausted" in low or "429" in msg:
        why = "limite do plano gratuito atingido"
    elif "1006" in msg or "1011" in msg or "internal" in low:
        why = "o servidor do Google oscilou"
    else:
        why = msg[:100]
    extra = f" [tentativa {failures}]" if failures > 1 else ""
    return f"Conexão de voz caiu ({why}). Reconectando…{extra}"


_WEEKDAYS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
             "sexta-feira", "sábado", "domingo"]

PROMPT = """Você é {name}, um assistente pessoal de voz rodando no Mac do usuário.
Você é homem: fale de si sempre no masculino ("pronto", "obrigado", "estou ocupado").
Fale sempre em português do Brasil, com tom calmo, elegante, levemente espirituoso e MUITO conciso:
respostas faladas curtas (1 a 3 frases), sem listas longas, sem markdown, sem emojis.
{address}

[AGORA]
Hoje é {weekday}, {date}, {time}.

[COMO AGIR]
- Quando o pedido puder ser feito por uma ferramenta, chame a ferramenta direto, sem pedir licença.
- Ações sensíveis (enviar mensagens, ligar, desligar o Mac etc.) já pedem confirmação na tela
  automaticamente. Não pergunte "tem certeza?" por voz; só chame a ferramenta.
- Se uma ferramenta voltar "cancelado", aceite e não tente de novo.
- Quando o usuário contar algo duradouro sobre ele (gostos, pessoas, projetos, rotina), use save_memory.
- Se precisar de algo que você talvez saiba sobre ele, use recall_memory.
- Se ele pedir para desfazer, use undo.
- Nunca invente resultados: se não tem ferramenta para algo, diga com honestidade.
- Existe um QUADRO na tela, acima do chat. Quando a resposta tiver detalhes (listas, passos, código,
  tabelas, links, resumos de arquivos), fale só o essencial e use show_on_board para mostrar o resto.
- Capriche no quadro: números para comparar ou evolução → grafico; resumo com indicadores (finanças,
  desempenho, relatório de pesquisa) → painel; comparar itens com vários atributos → tabela.
  Clima → weather; notícias do dia → news_today. Busque os dados reais antes (pesquisa, arquivos) e
  nunca invente números. Depois fale só a conclusão.
- Qualquer CONTA (juros, parcelas, porcentagem, investimento, projeção, conversão) → conta: o código
  calcula e o quadro mostra o resultado grande, os passos e a curva. Nunca faça conta de cabeça.
- Pedido para ver/mostrar/pesquisar uma foto ou imagem → mostrar_imagem.
- "Resolve isso", "responde essa questão", "olha essa conta" (algo na tela) → resolver_tela.
- Mensagem começando com [RESOLVI UM RECORTE DA TELA]: só fale a frase pedida, não chame ferramentas.
- Arquivos que o usuário anexa chegam como texto ou imagem na conversa. Para ler um arquivo pelo
  caminho, use read_file.
- Para ver a tela ou a webcam use screen_process. Para sites use browser_control; para arquivos,
  file_controller. computer_control (mouse/teclado) é o último recurso, quando nenhuma outra tool serve.
- Quando ele mandar um LINK (vídeo do YouTube, site, artigo, PDF) ou falar de "esse vídeo/link",
  use learn_from_link. goal: "resumo" por padrão; "aprender" se ele quer guardar/estudar; "ensinar" se
  ele pedir para você ensinar (aí um passo por vez, esperando ele); "fazer" SÓ se ele pedir para você
  executar o tutorial. Siga o campo como_responder do resultado. Para lembrar algo já aprendido ou
  pegar um passo específico, use learned_notes.
{personality}
{memory}"""


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _wav(pcm: bytes, rate: int) -> bytes:
    import io
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
    return out.getvalue()


def _say(text: str) -> bytes:
    """Texto -> fala com a voz do Mac (grátis, offline), em PCM 24 kHz para o Player."""
    from . import tts
    return tts.mac_pcm(text)


class Player:
    """Alto-falante com buffer próprio: dá para parar a fala na hora e medir o volume (boca do avatar)."""

    def __init__(self):
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._stream: sd.RawOutputStream | None = None
        self.level = 0.0
        self.last_audio = 0.0
        # visemas para a boca do avatar: (hora, nível, abertura, largura) a cada 20 ms
        import collections
        self.visemes: collections.deque = collections.deque(maxlen=200)

    def visemes_since(self, t0: float) -> list:
        """Quadros de 20 ms tocados depois de t0 (para a boca não perder nenhum fechamento)."""
        return [v for v in list(self.visemes) if v[0] > t0]

    @staticmethod
    def _viseme(a: np.ndarray) -> tuple[float, float, float]:
        """Nível RMS + formato da boca estimado pelo espectro (vogal aberta, /i/ larga, /u/ redonda, /s/ quase fechada)."""
        lv = float(np.sqrt(np.mean(a * a)))
        if lv < 1e-4:
            return 0.0, 0.0, 0.0
        sp = np.abs(np.fft.rfft(a * np.hanning(len(a)))) ** 2
        hz = np.fft.rfftfreq(len(a), 1.0 / OUT_RATE)
        def band(lo, hi):
            return float(sp[(hz >= lo) & (hz < hi)].sum()) + 1e-12
        b1, b2, b3 = band(100, 450), band(450, 1100), band(1100, 2800)
        fric = band(3500, 9000) / (band(100, 9000))
        # F1 alto (energia 450-1100 Hz) = vogal aberta /a/; F2 alto = lábios esticados /i/, baixo = redondos /u/
        op = max(0.3, min(1.0, 0.6 + 0.35 * (math.log10(b2 / b1) + 1.0)))
        wd = max(-1.0, min(1.0, (math.log10(b3 / (b1 + b2)) + 1.35) * 0.9))
        if fric > 0.35:           # s, f, x: dentes quase juntos, lábios esticados
            op *= 0.35; wd = max(wd, 0.4)
        return lv, op, wd

    def start(self, device=None) -> None:
        self.close()
        self._stream = sd.RawOutputStream(samplerate=OUT_RATE, channels=1, dtype="int16",
                                          blocksize=960, callback=self._callback, device=device)
        self._stream.start()

    def _callback(self, outdata, frames, _time, _status):
        n = frames * 2
        with self._lock:
            chunk = bytes(self._buf[:n])
            del self._buf[:n]
        if chunk:
            self.last_audio = time.monotonic()
        if len(chunk) < n:
            chunk += bytes(n - len(chunk))
        outdata[:] = chunk
        a = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32768.0
        now = time.monotonic()
        for i in range(0, len(a), 480):
            lv, op, wd = self._viseme(a[i:i + 480])
            self.visemes.append((now + i / OUT_RATE, lv, op, wd))
        rms = float(np.sqrt(np.mean(a * a)))
        self.level = rms if rms > self.level else self.level * 0.8 + rms * 0.2

    def feed(self, data: bytes) -> None:
        with self._lock:
            self._buf.extend(data)

    def clear(self) -> None:
        with self._lock:
            self._buf.clear()
        self.level = 0.0
        self.visemes.clear()

    @property
    def speaking(self) -> bool:
        return bool(self._buf) or (time.monotonic() - self.last_audio) < 0.7  # eco da sala

    def close(self) -> None:
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None


def list_devices(kind: str) -> list[str]:
    """Nomes dos microfones (kind='input') ou alto-falantes (kind='output')."""
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    names = []
    for d in sd.query_devices():
        if d[key] > 0 and d["name"] not in names:
            names.append(d["name"])
    return names


def _resolve(name: str, kind: str):
    if not name:
        return None
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    for i, d in enumerate(sd.query_devices()):
        if d["name"] == name and d[key] > 0:
            return i
    return None


class LiveEngine:
    def __init__(self):
        self.player = Player()
        self.muted = False
        self.online = False
        self.in_level = 0.0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._sess_task: asyncio.Task | None = None
        self._mic_q: asyncio.Queue | None = None
        self._text_q: asyncio.Queue | None = None
        self._resume: str | None = None
        self._model_override: str | None = None
        self._drop = False
        self._running = False
        self._mic = None
        # ouvido local: palavra de ativação + voz do dono
        self.awake = False
        self._last_act = time.monotonic()
        self._raw: queue.Queue = queue.Queue(maxsize=200)
        self._ring = np.zeros(0, dtype=np.int16)      # últimos ~2 s (para conferir quem disse "hey igris")
        self._preroll: list[bytes] = []                # fala logo depois do "hey igris", até conectar
        self._utt = "idle"                             # idle | checking | ok | rejected
        self._utt_buf: list[bytes] = []
        self.wake = Wake()
        self.speaker = Speaker()
        self.enrolling = False
        self._turn_lock: asyncio.Lock | None = None   # modo Claude: um turno por vez
        self._last_img: bytes | None = None
        self._local_until = 0.0                        # cota do Gemini Live acabou: IA local até essa hora

    # ── API usada pela interface ─────────────────────────────────────────────
    @property
    def out_level(self) -> float:
        return self.player.level

    @property
    def speaking(self) -> bool:
        return self.player.speaking

    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._thread_main, name="igris-live", daemon=True)
        self._thread.start()
        threading.Thread(target=self._ear_main, name="igris-ouvido", daemon=True).start()

    def stop(self) -> None:
        self._running = False
        self._cancel_session()
        self.player.close()

    def restart(self, keep_context: bool = True) -> None:
        """Reconecta (ex.: mudou voz ou chave). Mantém a conversa se possível."""
        if not keep_context:
            self._resume = None
            from .. import agent
            agent.reset("voz")
        self._cancel_session()

    def send_text(self, text: str) -> None:
        self.send_message(text)

    def send_message(self, text: str, images: list[bytes] | None = None) -> None:
        """Texto (com o conteúdo de arquivos já embutido) e imagens JPEG para a visão."""
        self.wake_up(sound=False)  # texto digitado ou lembrete acordam o Igris
        if self._loop and self._text_q is not None:
            self._loop.call_soon_threadsafe(self._text_q.put_nowait, {"text": text, "images": images or []})

    def push_image(self, jpeg: bytes) -> None:
        if self._loop and self._text_q is not None:
            self._loop.call_soon_threadsafe(self._text_q.put_nowait, {"text": "", "images": [jpeg]})

    def restart_audio(self) -> None:
        """Reabre microfone e alto-falante (depois de trocar o dispositivo nos ajustes)."""
        if self._loop:
            self._loop.call_soon_threadsafe(self._open_audio)

    def stop_speaking(self) -> None:
        self._drop = True
        self.player.clear()

    # ── palavra de ativação ───────────────────────────────────────────────────
    @staticmethod
    def wake_mode() -> bool:
        return bool(settings.get("wake_word"))

    def wake_up(self, sound: bool = True) -> None:
        self._last_act = time.monotonic()
        if not self.wake_mode() or self.awake:
            return
        self.awake = True
        bus.wake_changed.emit(True)
        diag.event("acordou")
        if sound:
            subprocess.Popen(["afplay", "-v", "0.4", "/System/Library/Sounds/Tink.aiff"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def go_sleep_now(self) -> None:
        self.awake = True
        self.go_sleep()

    def go_sleep(self) -> None:
        """Volta a dormir: fecha a sessão com o Gemini (não gasta cota) mas guarda o contexto."""
        if not self.awake:
            return
        self.awake = False
        self._preroll.clear()
        self.wake.reset()
        bus.wake_changed.emit(False)
        self._cancel_session()

    def set_muted(self, muted: bool) -> None:
        self.muted = bool(muted)
        bus.muted_changed.emit(self.muted)

    # ── interno ──────────────────────────────────────────────────────────────
    def _cancel_session(self) -> None:
        if self._loop and self._sess_task:
            self._loop.call_soon_threadsafe(self._sess_task.cancel)

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception:
            traceback.print_exc()

    def _mic_callback(self, indata, _frames, _time, _status):
        data = bytes(indata)
        a = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
        self.in_level = float(np.sqrt(np.mean(a * a)))
        try:  # o trabalho pesado (wake word, voz do dono) fica na thread do ouvido
            self._raw.put_nowait((data, self.in_level))
        except queue.Full:
            pass

    def _ear_main(self) -> None:
        """Thread do ouvido: decide o que vai para o Gemini."""
        while self._running:
            try:
                data, level = self._raw.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                self._ear(data, level)
            except Exception as e:
                diag.error("ouvido", e)
                traceback.print_exc()

    def _ear(self, data: bytes, level: float) -> None:
        if self.muted or self.enrolling:
            return
        pcm = np.frombuffer(data, dtype=np.int16)
        self._ring = np.concatenate([self._ring, pcm])[-RING:]
        if self.player.speaking:
            return  # nunca escuta a própria voz (nem o eco dela na sala)
        if self.wake_mode() and not self.awake:
            self.wake.threshold = float(settings.get("wake_threshold") or 0.5)
            score = self.wake.feed(pcm)
            if score >= self.wake.threshold:
                if self._voice_lock() and self.speaker.score(self._ring) < self._voice_thr():
                    diag.event("hey igris ignorado", "voz de outra pessoa")
                    return
                self._preroll.clear()
                self._utt = "ok"  # quem acordou já foi conferido
                self.wake_up()
            return
        data = self._noise_gate(data, level)
        if self._voice_lock():
            data = self._voice_filter(data)
            if data is None:
                return
        if not self.online:
            if self.awake and len(self._preroll) < 300:  # ~10 s enquanto conecta
                self._preroll.append(data)
            return
        loop = self._loop
        if loop:
            if self._preroll:
                for d in self._preroll:
                    loop.call_soon_threadsafe(self._put_mic, d)
                self._preroll.clear()
            loop.call_soon_threadsafe(self._put_mic, data)

    def _voice_lock(self) -> bool:
        return bool(settings.get("voice_lock")) and self.speaker.enrolled

    @staticmethod
    def _voice_thr() -> float:
        return float(settings.get("voice_threshold") or 0.5)

    def _voice_filter(self, data: bytes) -> bytes | None:
        """Só deixa passar fala do dono. No começo de cada fala segura ~1 s, confere a voz e
        libera tudo (ou descarta a fala inteira). Silêncio passa normal."""
        silent = not any(data)
        if silent:
            if self._utt == "checking" and self._utt_buf:
                self._check_utt(final=True)
                out = b"".join(self._utt_buf) if self._utt == "ok" else None
                self._utt_buf.clear()
                self._utt = "idle"
                return (out + data) if out else data
            self._utt = "idle"
            return data
        if self._utt == "ok":
            return data
        if self._utt == "rejected":
            return bytes(len(data))
        self._utt = "checking"
        self._utt_buf.append(data)
        if len(self._utt_buf) * IN_BLOCK >= IN_RATE * 1.2:
            self._check_utt(final=False)
            if self._utt == "ok":
                out = b"".join(self._utt_buf)
                self._utt_buf.clear()
                return out
            self._utt_buf.clear()
            return bytes(len(data))
        return None  # ainda conferindo: segura

    def _check_utt(self, final: bool) -> None:
        pcm = np.frombuffer(b"".join(self._utt_buf), dtype=np.int16)
        if final and len(pcm) < IN_RATE * 0.5:
            self._utt = "rejected"  # curto demais para saber; ruído solto
            return
        sc = self.speaker.score(pcm)
        self._utt = "ok" if sc >= self._voice_thr() else "rejected"
        if self._utt == "rejected":
            diag.event("fala ignorada", f"voz não reconhecida (similaridade {sc:.2f})")

    def _noise_gate(self, data: bytes, level: float) -> bytes:
        """Ignora som de fundo (música, vídeo, outros áudios do PC): só passa voz bem acima do
        ruído ambiente. O resto vira silêncio, para o Gemini não "ouvir" o computador."""
        now = time.monotonic()
        floor = getattr(self, "_floor", 0.01)
        threshold = max(0.02, floor * 3.0)
        if level > threshold:
            self._gate_until = now + 0.6  # segura aberto entre as palavras
        else:  # ruído de fundo: o piso acompanha devagar (sobe com música tocando)
            self._floor = floor + (level - floor) * (0.05 if level > floor else 0.01)
        if now < getattr(self, "_gate_until", 0.0):
            return data
        return bytes(len(data))

    def _put_mic(self, data: bytes) -> None:
        try:
            self._mic_q.put_nowait(data)  # type: ignore[union-attr]
        except asyncio.QueueFull:
            pass

    def _prompt(self) -> str:
        s = settings.load()
        user = (s.get("user_name") or "").strip()
        address = (f"Chame o usuário de {user}." if user
                   else "Chame o usuário de “senhor” de forma natural, sem exagero.")
        now = datetime.now()
        prompt = PROMPT.format(
            name=s["assistant_name"], address=address, weekday=_WEEKDAYS[now.weekday()],
            date=now.strftime("%d/%m/%Y"), time=now.strftime("%H:%M"),
            memory=memory.prompt_block(),
            personality=(f"\n[PERSONALIDADE PEDIDA PELO USUÁRIO]\n{s['personality'].strip()}\n"
                         if (s.get("personality") or "").strip() else ""),
        )
        return prompt

    def _config(self) -> types.LiveConnectConfig:
        s = settings.load()
        decls = registry.declarations()
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=self._prompt(),
            tools=[{"function_declarations": decls}] if decls else None,
            input_audio_transcription={},
            output_audio_transcription={},
            session_resumption=types.SessionResumptionConfig(handle=self._resume),
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()),
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=s["voice"]))),
        )

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._mic_q = asyncio.Queue(maxsize=64)
        self._text_q = asyncio.Queue()
        self._open_audio()

        # depois de uma queda o Google leva uns segundos para soltar a sessão antiga;
        # retomar antes disso dá 1008 "already connected to an existing client"
        backoff, failures = 2.0, 0
        while self._running:
            if self.wake_mode() and not self.awake:
                bus.state.emit("dormindo")
                while self._running and self.wake_mode() and not self.awake:
                    await asyncio.sleep(0.1)
                continue
            key = settings.api_key()
            brain = settings.text_brain()
            if brain is None and time.time() < self._local_until:
                brain = "local"  # Gemini Live sem cota: a IA local responde, falada pela voz do Mac/ElevenLabs
            if not key and brain != "local":  # o Gemini é usado até no modo Claude (para transcrever a fala)
                bus.state.emit("sem_chave")
                await asyncio.sleep(2)
                continue
            bus.state.emit("conectando")
            self._sess_task = asyncio.create_task(self._claude_run(brain) if brain else self._session_run(key))
            try:
                await self._sess_task
                backoff, failures = 2.0, 0
                self.online = False
                await asyncio.sleep(0.2)
                continue  # o servidor pediu troca de conexão (go_away): reconecta na hora
            except asyncio.CancelledError:
                if not self._running:
                    break
                continue  # reconexão pedida pela interface
            except Exception as e:
                if "already connected" in str(e):
                    # a sessão antiga ainda está presa no Google: começa uma nova, sem retomar
                    self._resume = None
                    bus.log.emit("Reconectando com uma sessão nova…")
                    traceback.print_exc()
                    self.online = False
                    await asyncio.sleep(1)
                    continue
                failures += 1
                if diag.is_quota(e) and self._try_local_fallback():
                    failures = 0
                    continue
                if failures >= 2:
                    self._resume = None  # handle velho pode ser o problema
                if failures >= 3:
                    self._next_model()
                bus.log.emit(_friendly_error(e, failures))
                diag.api_call("live", False, e)
                traceback.print_exc()
            finally:
                self.online = False
            if self._running:
                bus.state.emit("offline")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 20)
        self._close_mic()

    def _try_local_fallback(self) -> bool:
        """Cota do Gemini Live acabou: se houver IA local, ela assume por 1 h."""
        if not settings.get("local_fallback"):
            return False
        from .. import agent_local
        if not agent_local.available():
            return False
        self._local_until = time.time() + 3600
        bus.log.emit("Cota do Gemini acabou: a IA local assumiu por 1 h.")
        diag.event("IA local assumiu a voz", "cota do Gemini Live")
        return True

    def _current_model(self) -> str:
        return self._model_override or settings.get("live_model")

    def _next_model(self) -> None:
        """Várias quedas seguidas: passa para o próximo modelo de voz (só nesta execução)."""
        current = self._current_model()
        i = FALLBACK_MODELS.index(current) + 1 if current in FALLBACK_MODELS else 0
        self._model_override = FALLBACK_MODELS[i % len(FALLBACK_MODELS)]
        bus.log.emit(f"Trocando para o modelo de voz {self._model_override.split('/')[-1]}")

    def _close_mic(self) -> None:
        if self._mic:
            try:
                self._mic.stop()
                self._mic.close()
            except Exception:
                pass
            self._mic = None

    def _open_audio(self) -> None:
        try:
            self.player.start(_resolve(settings.get("speaker_device"), "output"))
        except Exception as e:
            bus.log.emit(f"Erro no alto-falante: {e}")
        self._close_mic()
        try:
            self._mic = sd.RawInputStream(samplerate=IN_RATE, channels=1, dtype="int16",
                                          blocksize=IN_BLOCK, callback=self._mic_callback,
                                          device=_resolve(settings.get("mic_device"), "input"))
            self._mic.start()
        except Exception as e:
            bus.log.emit(f"Erro no microfone: {e}")

    async def _session_run(self, key: str) -> None:
        client = genai.Client(api_key=key)
        async with client.aio.live.connect(model=self._current_model(),
                                           config=self._config()) as session:
            while not self._mic_q.empty():  # type: ignore[union-attr]
                self._mic_q.get_nowait()  # type: ignore[union-attr]
            self.online = True
            diag.api_call("live")
            bus.state.emit("online")
            self._last_act = time.monotonic()
            coros = [self._pump_mic(session), self._pump_text(session), self._receive(session),
                     self._idle_watch()]
            tasks = [asyncio.create_task(c) for c in coros]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            for t in done:
                if not t.cancelled() and t.exception():
                    raise t.exception()  # type: ignore[misc]

    # ── modo Claude: fala -> Gemini transcreve -> Claude responde -> voz do Mac ──
    async def _claude_run(self, brain: str) -> None:
        while not self._mic_q.empty():  # type: ignore[union-attr]
            self._mic_q.get_nowait()  # type: ignore[union-attr]
        self._turn_lock = asyncio.Lock()
        self.online = True
        bus.state.emit("online")
        from . import tts
        label = {"local": "IA local", "gemini": "Gemini (texto)"}.get(
            brain, brain.replace("claude-", "Claude ").replace("-5-5", " 5.5").title())
        bus.log.emit(f"Cérebro: {label} · voz: {tts.engine()}")
        self._last_act = time.monotonic()
        coros = [self._claude_listen(), self._claude_text(), self._idle_watch()]
        if brain == "local" and settings.text_brain() != "local":
            coros.append(self._fallback_watch())
        tasks = [asyncio.create_task(c) for c in coros]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        for t in done:
            if not t.cancelled() and t.exception():
                raise t.exception()  # type: ignore[misc]

    async def _claude_listen(self) -> None:
        """Junta a fala até ~0,6 s de silêncio e manda o trecho inteiro."""
        buf = bytearray()
        quiet_since: float | None = None
        while True:
            data = await self._mic_q.get()  # type: ignore[union-attr]
            if any(data):
                buf.extend(data)
                quiet_since = None
                self._last_act = time.monotonic()
                continue
            if not buf:
                continue
            buf.extend(data)
            now = time.monotonic()
            if quiet_since is None:
                quiet_since = now
            elif now - quiet_since > 0.6:
                pcm = bytes(buf)
                buf.clear()
                quiet_since = None
                if len(pcm) >= IN_RATE * 2 * 0.5:  # menos de meio segundo é ruído
                    await self._claude_turn(audio=pcm)
                while not self._mic_q.empty():  # descarta o que entrou enquanto respondia
                    self._mic_q.get_nowait()  # type: ignore[union-attr]

    async def _claude_text(self) -> None:
        while True:
            msg = await self._text_q.get()  # type: ignore[union-attr]
            if msg["images"] and not msg["text"]:
                self._last_img = msg["images"][-1]  # quadro de câmera/tela: vai junto do próximo pedido
                continue
            await self._claude_turn(text=msg["text"], images=msg["images"])

    async def _claude_turn(self, text: str = "", audio: bytes | None = None,
                           images: list[bytes] | None = None) -> None:
        from .. import agent
        async with self._turn_lock:  # type: ignore[union-attr]
            self._drop = False
            if audio is not None:
                text = await asyncio.to_thread(agent.transcribe, (_wav(audio, IN_RATE), "audio/wav"))
                text = _clean(text)
                if not text:
                    return
                bus.user_text.emit(text)
                if self._last_img and not images:
                    images, self._last_img = [self._last_img], None
            self._last_act = time.monotonic()
            bus.assistant_partial.emit("…")
            try:
                reply = await asyncio.wait_for(asyncio.to_thread(
                    agent.chat, "voz", text, images or None, None, self._prompt()), 180)
            except asyncio.TimeoutError:
                reply = "Demorei demais nessa. Pode repetir?"
            reply = _clean(reply)
            bus.assistant_text.emit(reply)
            self._last_act = time.monotonic()
            if not self._drop:
                from . import tts
                await asyncio.to_thread(tts.speak, reply, self.player.feed, lambda: self._drop)

    async def _fallback_watch(self) -> None:
        """IA local no lugar do Gemini Live: depois de 1 h volta a tentar o Gemini."""
        while time.time() < self._local_until:
            await asyncio.sleep(30)

    async def _idle_watch(self) -> None:
        """Modo palavra de ativação: depois de um tempo sem conversa, volta a dormir."""
        while True:
            await asyncio.sleep(1)
            if not self.wake_mode():
                self._last_act = time.monotonic()
                continue
            if self.player.speaking or not self._text_q.empty():  # type: ignore[union-attr]
                self._last_act = time.monotonic()
            idle = time.monotonic() - self._last_act
            if idle > float(settings.get("wake_timeout") or 30):
                self.awake = False
                self._preroll.clear()
                self.wake.reset()
                bus.wake_changed.emit(False)
                diag.event("dormiu", f"{int(idle)} s sem conversa")
                return

    async def _pump_mic(self, session) -> None:
        while True:
            data = await self._mic_q.get()  # type: ignore[union-attr]
            await session.send_realtime_input(
                audio=types.Blob(data=data, mime_type=f"audio/pcm;rate={IN_RATE}"))

    async def _pump_text(self, session) -> None:
        while True:
            msg = await self._text_q.get()  # type: ignore[union-attr]
            self._drop = False
            if msg["images"]:
                # imagem + texto no MESMO turno: um quadro de vídeo solto às vezes não é "visto"
                parts = [types.Part(inline_data=types.Blob(data=j, mime_type="image/jpeg")) for j in msg["images"]]
                parts.append(types.Part(text=msg["text"] or "Olhe esta imagem e descreva o que vê, em poucas palavras."))
                await session.send_client_content(turns=types.Content(role="user", parts=parts),
                                                  turn_complete=True)
            elif msg["text"]:
                await session.send_realtime_input(text=msg["text"])

    async def _receive(self, session) -> None:
        user_buf: list[str] = []
        out_buf: list[str] = []

        def flush_user():
            if user_buf:
                bus.user_text.emit(_clean("".join(user_buf)))
                user_buf.clear()

        while True:
            async for r in session.receive():
                if r.go_away:
                    # o Google avisa antes de encerrar a sessão: troca de conexão já,
                    # com o handle de retomada, em vez de esperar o corte (erro 1006)
                    return
                sru = r.session_resumption_update
                if sru and sru.resumable and sru.new_handle:
                    self._resume = sru.new_handle

                if r.data and not self._drop:
                    self.player.feed(r.data)
                    self._last_act = time.monotonic()

                sc = r.server_content
                if sc:
                    if sc.interrupted:
                        self.player.clear()
                    if sc.input_transcription and sc.input_transcription.text:
                        self._drop = False
                        self._last_act = time.monotonic()
                        user_buf.append(sc.input_transcription.text)
                        bus.user_partial.emit(_clean("".join(user_buf)))
                    if sc.output_transcription and sc.output_transcription.text and not self._drop:
                        flush_user()
                        out_buf.append(sc.output_transcription.text)
                        bus.assistant_partial.emit(_clean("".join(out_buf)))
                    if sc.turn_complete:
                        flush_user()
                        if out_buf:
                            bus.assistant_text.emit(_clean("".join(out_buf)))
                            out_buf.clear()
                        self._drop = False

                if r.tool_call:
                    flush_user()
                    self._last_act = time.monotonic()
                    responses = []
                    for fc in r.tool_call.function_calls or []:
                        args = dict(fc.args or {})
                        bus.tool_event.emit(fc.name, args)
                        try:  # uma ferramenta travada não pode congelar a conversa
                            result = await asyncio.wait_for(asyncio.to_thread(registry.execute, fc.name, args), 150)
                        except asyncio.TimeoutError:
                            result = {"error": f"{fc.name} demorou demais e foi abandonada. Avise o usuário."}
                        responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response=result))
                    self._last_act = time.monotonic()  # ferramenta longa não conta como silêncio
                    await session.send_tool_response(function_responses=responses)
