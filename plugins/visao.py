"""screen_process: o Jarvis olha a tela ou a webcam e responde sobre o que vê (Gemini vision)."""
from __future__ import annotations

from jarvis import ai, board, screen
from jarvis.tools import tool

_DEFAULT = {
    "screen": "Esta é a tela do Mac do usuário. Diga em português, de forma curta, o que está aberto e o que "
              "parece importante (app, página, erros ou avisos visíveis).",
    "webcam": "Esta é a imagem da webcam do usuário. Descreva em português, de forma curta e gentil, o que você vê.",
}


@tool(description="Olha a TELA do Mac ou a WEBCAM. Use SÓ quando o usuário pedir explicitamente para olhar "
                  "a tela ('olha minha tela', 'lê esse erro na tela') ou a câmera ('me vê pela câmera'). NUNCA use "
                  "em cumprimentos, conversa normal ou por iniciativa própria. Webcam só se ele falar em câmera/webcam.",
      params={"source": "string[screen|webcam]?: tela (padrão) ou webcam",
              "question": "string?: o que o usuário quer saber sobre a imagem",
              "display": "integer?: número da tela, se houver mais de um monitor (1 = principal)"})
def screen_process(source="screen", question="", display=None):
    if source == "webcam":
        img, path = screen.webcam()
    else:
        if not screen.screen_recording_ok():
            screen.request_screen_recording()
            return {"error": screen.SCREEN_HELP}
        img, path = screen.capture(display)
    prompt = _DEFAULT["webcam" if source == "webcam" else "screen"]
    if question:
        prompt += f"\n\nPergunta do usuário: {question}\nResponda direto ao ponto."
    answer = ai.vision([screen.to_jpeg(img)], prompt)
    board.show("👁️ Webcam" if source == "webcam" else "👁️ Tela", answer, image=str(path), kind="image")
    return {"o_que_vejo": answer, "imagem": str(path)}
