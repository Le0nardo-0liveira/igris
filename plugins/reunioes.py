"""Reuniões: grava (Meet, Zoom, presencial), transcreve, resume e transforma tarefas em lembretes.

- meeting_record(start) começa a gravar do microfone (ou do dispositivo escolhido nos Ajustes,
  ex.: um agregado BlackHole + microfone para pegar também o som das outras pessoas).
- meeting_record(stop) para, manda o áudio para o Gemini e devolve: resumo, decisões, tarefas
  (com responsável e prazo) e a transcrição. Tudo fica em data/reunioes/.
- Tarefas que são do usuário e têm data/hora viram lembretes (dá para desfazer com "desfaz").
- meeting_summarize(path) faz o mesmo com um arquivo de áudio/vídeo que já existe.

Enquanto grava, o Jarvis fica mudo (para não responder à reunião); com a palavra de ativação
ligada ele só dorme. O microfone volta ao normal quando a gravação para.
"""
from __future__ import annotations

import json
import re
import threading
import time
import wave
from datetime import datetime
from pathlib import Path

from jarvis import board, diag, runtime, settings
from jarvis.paths import DATA
from jarvis.tools import tool

FOLDER = DATA / "reunioes"
RATE = 16_000
MAX_HOURS = 4

_rec: dict = {}
_lock = threading.Lock()

PROMPT = """Este é o áudio de uma reunião em português (pode ter outras línguas). Hoje é {hoje}.
Devolva SOMENTE um JSON válido, sem texto fora dele, neste formato:
{{
  "titulo": "assunto principal em poucas palavras",
  "participantes": ["nomes citados ou 'Pessoa 1', 'Pessoa 2'"],
  "resumo": "5 a 10 frases objetivas",
  "decisoes": ["decisão tomada"],
  "tarefas": [{{"tarefa": "o que fazer", "responsavel": "quem (ou 'eu' se for quem gravou)",
               "prazo": "AAAA-MM-DDTHH:MM se foi dito um prazo, senão vazio", "do_usuario": true}}],
  "pendencias": ["dúvidas que ficaram em aberto"],
  "transcricao": "transcrição completa, com 'Pessoa N:' ou o nome no começo de cada fala"
}}
"do_usuario" é true quando a tarefa é de quem gravou ({nome}). Se um prazo só tiver dia,
use 09:00. Converta "amanhã", "sexta" etc. em datas reais a partir de hoje."""


def _device():
    from jarvis.voice.live import _resolve
    name = settings.get("meeting_device") or settings.get("mic_device")
    return _resolve(name, "input")


def _start() -> dict:
    import sounddevice as sd
    with _lock:
        if _rec:
            return {"error": "já estou gravando uma reunião", "desde": _rec["inicio"]}
        FOLDER.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
        path = FOLDER / f"reuniao_{stamp}.wav"
        wf = wave.open(str(path), "wb")
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(RATE)
        state = {"path": path, "wav": wf, "inicio": datetime.now().strftime("%H:%M"), "t0": time.time(),
                 "frames": 0}

        def cb(indata, frames, _t, _s):
            try:
                wf.writeframes(bytes(indata))
                state["frames"] += frames
            except Exception:
                pass
        stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=1600,
                                   callback=cb, device=_device())
        stream.start()
        state["stream"] = stream
        eng = runtime.engine
        state["was_muted"] = bool(eng and eng.muted)
        _rec.update(state)
    # para sozinho depois de MAX_HOURS (esqueceu ligado)
    t = threading.Timer(MAX_HOURS * 3600, lambda: _rec.get("path") == path and _stop_and_process())
    t.daemon = True
    t.start()
    diag.event("reunião gravando", str(path.name))
    board.show("🔴 Gravando reunião", f"Desde {state['inicio']}. Fico quieto enquanto isso. Para parar: digite “para a gravação” "
               "no chat, mande pelo Telegram, ou " + ("diga “hey Jarvis, para a gravação”."
               if settings.get("wake_word") else "aperte F4 (tira o mudo) e diga “para a gravação”."), kind="reuniao")
    return {"status": "gravando", "arquivo": str(path), "detail":
            "Avise em uma frase que está gravando e que vai ficar quieto até ele pedir para parar."}


def _mute_later() -> None:
    """Deixa o Jarvis falar a confirmação e depois silencia o microfone dele."""
    def run():
        eng = runtime.engine
        if eng is None:
            return
        time.sleep(6)
        if not _rec:
            return
        if settings.get("wake_word"):
            eng.go_sleep_now()
        else:
            eng.set_muted(True)
    threading.Thread(target=run, daemon=True).start()


def _stop() -> Path | None:
    with _lock:
        if not _rec:
            return None
        try:
            _rec["stream"].stop(); _rec["stream"].close()
        finally:
            _rec["wav"].close()
        path, secs, was_muted = _rec["path"], _rec["frames"] / RATE, _rec["was_muted"]
        _rec.clear()
    eng = runtime.engine
    if eng is not None and not was_muted:
        eng.set_muted(False)
    diag.event("reunião parada", f"{secs / 60:.1f} min")
    if secs < 5:
        path.unlink(missing_ok=True)
        return None
    return path


def _parse(text: str) -> dict:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                pass
    return {"titulo": "Reunião", "resumo": t[:3000], "transcricao": t}


def summarize(path: Path, make_reminders: bool = True) -> dict:
    from jarvis import ai
    nome = settings.get("user_name") or "o usuário"
    raw = ai.describe_file(path, PROMPT.format(hoje=datetime.now().strftime("%A %d/%m/%Y %H:%M"), nome=nome))
    data = _parse(raw)
    criados = []
    if make_reminders:
        try:
            from plugins.lembretes import reminder_create
        except Exception:
            reminder_create = None
        for t in data.get("tarefas") or []:
            prazo = (t.get("prazo") or "").strip()
            if reminder_create and t.get("do_usuario") and prazo:
                try:
                    r = reminder_create(f"{t.get('tarefa', '')} (da reunião “{data.get('titulo', '')}”)", at=prazo)
                    if not r.get("error"):
                        criados.append(f"{t.get('tarefa')} → {prazo.replace('T', ' ')}")
                except Exception as e:
                    diag.error("reunião→lembrete", e)
    md = _markdown(data, path, criados)
    FOLDER.mkdir(exist_ok=True)
    out = FOLDER / f"{path.stem}.md"
    out.write_text(md, encoding="utf-8")
    board.show(f"📝 {data.get('titulo') or 'Reunião'}", _board_text(data, criados) + f"\n\nArquivo: `{out}`",
               kind="reuniao")
    return {"titulo": data.get("titulo"), "resumo": data.get("resumo"), "decisoes": data.get("decisoes"),
            "tarefas": data.get("tarefas"), "lembretes_criados": criados, "arquivo": str(out)}


def _board_text(d: dict, criados: list[str]) -> str:
    parts = [d.get("resumo") or ""]
    if d.get("decisoes"):
        parts.append("**Decisões**\n" + "\n".join(f"- {x}" for x in d["decisoes"]))
    if d.get("tarefas"):
        parts.append("**Tarefas**\n" + "\n".join(
            f"- {t.get('tarefa')} — {t.get('responsavel') or '?'}"
            + (f" · até {t['prazo'].replace('T', ' ')}" if t.get("prazo") else "") for t in d["tarefas"]))
    if criados:
        parts.append("**Lembretes criados**\n" + "\n".join(f"- {c}" for c in criados))
    if d.get("pendencias"):
        parts.append("**Em aberto**\n" + "\n".join(f"- {x}" for x in d["pendencias"]))
    return "\n\n".join(p for p in parts if p)


def _markdown(d: dict, audio: Path, criados: list[str]) -> str:
    head = f"# {d.get('titulo') or 'Reunião'}\n\n{datetime.now():%d/%m/%Y %H:%M} · áudio: {audio.name}\n"
    if d.get("participantes"):
        head += "\nParticipantes: " + ", ".join(d["participantes"]) + "\n"
    return (head + "\n## Resumo\n\n" + _board_text(d, criados)
            + "\n\n## Transcrição\n\n" + (d.get("transcricao") or "(sem transcrição)") + "\n")


def _stop_and_process(announce: bool = True) -> None:
    path = _stop()
    if not path:
        return
    board.show("⏳ Processando reunião", "Transcrevendo e resumindo… (1–3 min por hora de áudio)", kind="reuniao")
    try:
        res = summarize(path)
    except Exception as e:
        diag.error("reunião", e)
        board.show("⚠️ Reunião", f"Gravei em `{path}`, mas o resumo falhou: {e}\n\n"
                   "Peça “resume a reunião” depois para tentar de novo.", kind="reuniao")
        return
    if announce and runtime.engine is not None:
        runtime.engine.send_text(
            "[RESUMO DA REUNIÃO PRONTO, já está no quadro] Conte ao usuário em 2 frases o principal e quantas "
            f"tarefas/lembretes saíram: {json.dumps({k: res[k] for k in ('titulo', 'resumo', 'lembretes_criados')}, ensure_ascii=False)[:1500]}")
    try:
        from jarvis import telegram
        telegram.notify(f"📝 Reunião: {res.get('titulo')}\n\n{(res.get('resumo') or '')[:3000]}")
    except Exception:
        pass


@tool(description="Grava uma reunião (Meet, Zoom, presencial, aula) e no fim gera transcrição, resumo, decisões "
                  "e tarefas; tarefas do usuário com prazo viram lembretes. start: começa; stop: para e resume; "
                  "status: está gravando?",
      params={"action": "string[start|stop|status]: o que fazer"})
def meeting_record(action="status"):
    if action == "start":
        r = _start()
        if not r.get("error"):
            _mute_later()
        return r
    if action == "stop":
        if not _rec:
            return {"error": "não estou gravando nenhuma reunião"}
        mins = _rec["frames"] / RATE / 60
        threading.Thread(target=_stop_and_process, daemon=True).start()
        return {"status": "parado", "minutos": round(mins, 1),
                "detail": "Diga que está processando e que o resumo aparece no quadro em instantes."}
    if _rec:
        return {"gravando": True, "desde": _rec["inicio"], "minutos": round(_rec["frames"] / RATE / 60, 1)}
    recent = sorted(FOLDER.glob("*.md"))[-3:] if FOLDER.exists() else []
    return {"gravando": False, "ultimas": [p.name for p in recent]}


@tool(description="Transcreve e resume uma reunião a partir de um arquivo de áudio ou vídeo que já existe "
                  "(ou da última gravação, se não passar caminho). Tarefas do usuário com prazo viram lembretes.",
      params={"path": "string?: caminho do arquivo (vazio = última reunião gravada)",
              "lembretes": "boolean?: criar lembretes das tarefas (padrão sim)"})
def meeting_summarize(path="", lembretes=True):
    if path:
        p = Path(path).expanduser()
    else:
        wavs = sorted(FOLDER.glob("*.wav")) if FOLDER.exists() else []
        if not wavs:
            return {"error": "nenhuma reunião gravada"}
        p = wavs[-1]
    if not p.exists():
        return {"error": f"arquivo não encontrado: {p}"}
    return summarize(p, bool(lembretes))
