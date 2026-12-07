"""gestures_control: liga/desliga o controle de música por gestos na webcam (jarvis/gestures.py)."""
from jarvis import gestures
from jarvis.tools import tool


@tool(description="Liga, desliga ou consulta o controle por GESTOS da mão na webcam (punho pausa a música, "
                  "abrir a mão volta a tocar, juntar indicador e médio esticados passa para a próxima música, "
                  "dedo do meio faz o Jarvis parar de falar). Use quando o usuário falar em gestos ou "
                  "pedir para soltar/liberar a câmera.",
      params={"action": "string[on|off|status]: ligar, desligar ou ver se está ligado"})
def gestures_control(action="status"):
    if action in ("on", "off"):
        gestures.set_enabled(action == "on")
    on = gestures.enabled()
    return {"gestos": "ligados" if on else "desligados",
            "camera": "em uso pelos gestos" if on else "livre"}
