"""Quadro, arquivos e imagens."""
from pathlib import Path

from jarvis import ai, board, files, runtime
from jarvis.tools import tool


@tool(description="Mostra informações no QUADRO da tela (acima do chat): listas, tabelas, passos, código, "
                  "links, resumos longos, comparações. Use sempre que a resposta tiver detalhes; "
                  "fale só um resumo curto e coloque o detalhe no quadro. Aceita markdown.",
      params={"title": "string: título curto", "content": "string: conteúdo em markdown",
              "image_path": "string?: caminho de uma imagem local para exibir junto"})
def show_on_board(title, content, image_path=None):
    board.show(title, content, image=image_path)
    return {"status": "exibido no quadro"}


@tool(description="Gera uma imagem a partir de uma descrição e mostra no quadro.",
      params={"prompt": "string: descrição detalhada da imagem (de preferência em inglês)"})
def generate_image(prompt):
    path = ai.generate_image(prompt)
    board.show("Imagem gerada", prompt, image=str(path), kind="image")
    return {"status": "imagem gerada e exibida no quadro", "arquivo": str(path)}


@tool(description="Lê/analisa qualquer arquivo ou pasta do Mac pelo caminho (imagem, pdf, word, planilha, "
                  "código, áudio, vídeo, zip). Imagens são enviadas para a sua visão.",
      params={"path": "string: caminho do arquivo (pode usar ~)"})
def read_file(path):
    a = files.analyze(path)
    if a.image and runtime.engine:
        runtime.engine.push_image(a.image)
        board.show(a.name, f"{a.kind} · {a.size_h}", image=a.path, kind="image")
        return {"status": "imagem enviada para sua visão; descreva o que vê", "arquivo": a.path}
    board.show(a.name, f"**{a.kind}** · {a.size_h}\n\n```\n{(a.text or a.note)[:1500]}\n```", kind="file")
    return {"arquivo": a.path, "tipo": a.kind, "conteudo": a.text or a.note}
