"""Ferramentas básicas: memória, desfazer e desligar."""
import threading

from jarvis import memory, undo as undo_stack
from jarvis.bus import bus
from jarvis.tools import tool


@tool(description="Guarda um fato duradouro sobre o usuário (preferências, pessoas, projetos, "
                  "rotinas, gostos). Use sempre que ele contar algo que valha lembrar no futuro.",
      params={"fact": "string: o fato, numa frase curta e autoexplicativa",
              "category": "string?: pessoal, trabalho, faculdade, preferencia, saude..."})
def save_memory(fact, category="geral"):
    fid = memory.save(fact, category)
    undo_stack.push(f"esquecer “{fact}”", lambda: memory.delete(fid))
    return {"status": "guardado", "id": fid}


@tool(description="Procura nos fatos que você guardou sobre o usuário.",
      params={"query": "string: o que procurar (palavras-chave)"})
def recall_memory(query):
    found = memory.search(query)
    if not found:
        return {"facts": [], "detail": "nada encontrado"}
    return {"facts": [f["text"] for f in found]}


@tool(name="undo", description="Desfaz a última alteração que você (o assistente) fez.")
def undo_last():
    return undo_stack.undo()


@tool(description="Desliga o próprio assistente. Use só quando o usuário pedir para encerrar/desligar você. "
                  "Despeça-se numa frase curta antes.")
def shutdown_jarvis():
    threading.Timer(3.0, bus.quit_requested.emit).start()
    return {"status": "desligando em 3 segundos"}
