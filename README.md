# Igris

![Igris](assets/icon.png)

Assistente pessoal de voz para macOS, feito do zero. Conversa em tempo real com o Gemini Live
(voz Enceladus), interface de vidro roxo com HUD futurista e um avatar de sombra: uma orbe escura
com olhos roxos e fumaça, que também vive na ilha no topo da tela e no mini avatar flutuante.
Acorda com **"hey Igris"**, sem internet.

## Rodar

```bash
git clone <url-do-repositório> igris
cd igris
pip3 install -r requirements.txt
python3 main.py
```

Na primeira vez, o macOS pede permissão de **Microfone** (e de **Acessibilidade** para atalhos
como brilho, bloquear tela e abas) para o Terminal/VS Code de onde você rodar.
Cole a sua chave do Gemini em **Ajustes**. Ela e tudo que é pessoal (configurações, memória, login do
Google, voz cadastrada, logs) ficam em `data/`, que **não vai para o git**. Os modelos de voz são baixados
sozinhos na primeira vez.

## Estrutura

```
main.py                  ponto de entrada
igris/
  app.py                 liga tudo
  settings.py            configurações (data/settings.json)
  memory.py              memória de longo prazo (SQLite)
  google_auth.py         login Google das contas pessoal/faculdade (data/google/)
  undo.py · confirm.py   desfazer e confirmação na tela
  bus.py                 eventos entre voz e interface
  tools/registry.py      @tool + carregamento automático de skills e plugins
  skills/                funções embutidas (memória, desfazer, controle do Mac)
  voice/live.py          motor Gemini Live (mic → IA → alto-falante, ferramentas, reconexão)
  ui/                    janela principal, mini avatar, rosto 3D, tema glass
plugins/                 coloque um .py aqui = função nova (veja _template.py)
docs/                    protótipos da interface
tools/make_app.py        gera o Igris.app para o Dock
ios/                     app companheiro para iPhone (Xcode)
```

## Criar um plugin

```python
from igris.tools import tool

@tool(description="Quando usar isso.", params={"cidade": "string: nome da cidade"},
      confirm="Fazer isso em {cidade}?")   # opcional: pede confirmação na tela
def minha_funcao(cidade):
    return {"ok": True}
```

## Roadmap

- [x] **Fase 1 · Base:** voz Gemini Live, HUD glass, avatar (orbe liquid glass ou rosto holográfico),
  mini avatar (mutar / parar / cadeado / alças de redimensionar), chat, quadro de conteúdo,
  anexar qualquer arquivo (imagem, pdf, word, planilha, pptx, código, áudio, vídeo, zip),
  gerar imagens, memória, desfazer, confirmação, plugins, controle básico do Mac, clima, ajustes completos
- [x] **Fase 2 · Comunicação e agenda:** ✅ Gmail (2 contas) · ✅ Google Agenda (2 contas) · ✅ lembretes com hora · ✅ WhatsApp sem mexer no cursor
- [x] **Fase 3 · Mídia e informação:** Spotify (música/artista/álbum/playlist + controles), YouTube (tocar, buscar, resumir, info, em alta), pesquisa web (normal, notícias, aprofundada, preços), voos (Google Flights), monitor de assuntos, rotinas por frase (data/routines.json)
- [x] **Fase 4 · Controle avançado:** `browser_control` (Chrome/Safari via AppleScript+JS, sem mouse: abrir, ler,
  clicar, preencher, rolar, links, abas), `file_controller` (listar/buscar/criar/mover/copiar/renomear/apagar → Lixeira,
  com desfazer), `desktop_control` (papel de parede por arquivo/URL/descrição, organizar por tipo, limpar → Documentos/Mesa
  arquivada), `screen_process` (tela/webcam → Gemini vision), `computer_control` (mouse/teclado; alvo achado pela visão,
  marcado no quadro e com confirmação quando não é óbvio), alertas do sistema por voz (`system_alerts`, data/alerts.json).
  Permissões: **Acessibilidade** (mouse/teclado), **Gravação de Tela** (ver a tela), **Câmera** (webcam) e, no navegador,
  *Permitir JavaScript de Eventos Apple* (Chrome: Visualizar › Desenvolvedor; Safari: menu Desenvolvedor).
- [x] **Gestos pela webcam** (`igris/gestures.py`, MediaPipe Hand Landmarker em `assets/hand_landmarker.task`):
  punho pausa o Spotify, abrir a mão volta a tocar, indicador + médio juntos passam
  para a próxima música, dedo do meio faz o Igris parar de falar. Botão **✋ GESTOS** no HUD, opção em Ajustes › Sistema
  ou por voz ("desliga os gestos"). Desligado, a câmera é solta. Precisa da permissão de **Câmera**.
- [x] **Ideias do GitHub (dez/2026):**
  - **Diagnóstico** (`igris/diag.py`, ⌘D ou "mostra o diagnóstico"): cada ferramenta usada (tempo, erro, canal),
    chamadas à IA por tipo e erros 429 de cota. Log em `data/diag.jsonl`.
  - **"Hey Igris" offline** (`igris/voice/listen.py`, detector de palavras do sherpa-onnx; "hey Jarvis" do openWakeWord fica de reserva): Ajustes › Ouvido. Dormindo, não conecta ao
    Gemini (não gasta cota); acorda com "hey Igris" ou texto digitado e volta a dormir após N s sem conversa.
  - **Só obedecer à sua voz** (sherpa-onnx + modelo wespeaker CAM++ em `data/models/`): Ajustes › Ouvido ›
    *Cadastrar minha voz* (lê 3 frases, ~20 s). Cada fala é conferida no começo (~1 s); voz de outra pessoa/TV é
    ignorada. "Rigor da voz" ajusta o limiar. Perfil em `data/voice/owner.npy`.
  - **Telegram** (`igris/telegram.py` + `igris/agent.py`): crie um bot no @BotFather, cole o token em Ajustes ›
    Celular, ligue, mande `/start` e aprove na tela do Mac. Texto, áudio, foto e arquivo; ações sensíveis pedem
    botão no celular; lembretes chegam lá também. `/print`, `/status`, `/nova`, `/ajuda`.
  - **Reuniões** (`plugins/reunioes.py`): "grava a reunião" / "para a gravação" → transcrição, resumo, decisões e
    tarefas em `data/reunioes/`; suas tarefas com prazo viram lembretes. Para pegar o som dos outros sem fone,
    use um dispositivo agregado (BlackHole + mic) em Ajustes › Reuniões.
- [ ] **Fase 5 · Arquivos e código:** converter arquivos (pdf→word, imagens), code_helper, dev_agent
- [x] **Fase 6 · Extras:**
  - **Painel web na rede** (`igris/web.py` + `igris/web_static/`): Ajustes › Painel web (ou "mostra o painel web")
    → QR code no quadro. Abre no celular/tablet/outro PC do mesmo Wi-Fi: chat (responde ali ou fala no Mac),
    quadro ao vivo, confirmações com botão, atalhos (mic, parar fala, print, Spotify, rotinas, proativo).
    "Adicionar à Tela de Início" vira app. Só IPs da rede local + token secreto (cookie); "Trocar token" desconecta todos.
  - **Modo proativo** (`plugins/proativo.py`): resumo do dia de manhã, aviso X min antes dos compromissos (com link),
    sugestão de pausa, boa noite. Horário silencioso. Longe do Mac → Telegram; sem Telegram → conta quando você volta.
  - **Voz ElevenLabs** (`igris/voice/tts.py`): Ajustes › Voz e áudio › Motor da fala (Gemini ao vivo · voz do Mac ·
    ElevenLabs). Mac/ElevenLabs = ouve, pensa em texto e fala com a voz escolhida (streaming). Sem crédito → voz do Mac.
  - **IA local** (`igris/agent_local.py`, Ollama/LM Studio pela API compatível com OpenAI): cérebro "IA local" ou
    plano B automático quando a cota do Gemini acaba (voz, Telegram, painel e pesquisas). Ollama:
    `brew install ollama && ollama pull qwen3:8b`. Use um modelo com tool calling (qwen3, llama3.1…).

## Créditos

- Malha do rosto do holograma: modelo canônico do MediaPipe (`assets/face_model.obj`),
  © The MediaPipe Authors, licença Apache 2.0.

## App (abrir com um clique)

`python3 tools/make_app.py` cria `/Applications/Igris.app` (app do Automator com o ícone de eclipse). Ele abre o Igris
em segundo plano (log em `data/igris.log`) e não abre duas cópias. Rode de novo se mudar a pasta do projeto.
Na primeira vez o macOS pede o Microfone para o app **Igris**; Acessibilidade e Gravação de Tela também precisam
ser dadas ao **Igris** (não mais ao Terminal) quando abrir por ele.
