"""Modelo de plugin. Copie este arquivo, tire o "_" do nome e edite.

Arquivos que começam com "_" são ignorados.
Na próxima vez que o Jarvis abrir, ele já sabe usar a função nova.
"""
from jarvis.tools import tool


@tool(
    description="Explique aqui, para a IA, quando usar esta função.",
    params={
        "texto": "string: um parâmetro obrigatório",
        "vezes": "integer?: um parâmetro opcional",
    },
    # confirm="Fazer X com {texto}?",   # descomente para pedir confirmação na tela
)
def minha_funcao(texto, vezes=1):
    return {"resultado": texto * int(vezes)}
