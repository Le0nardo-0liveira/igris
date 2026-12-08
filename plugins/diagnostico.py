"""Painel de diagnóstico por voz: "mostra o diagnóstico", "deu algum erro?"."""
from igris import board, diag
from igris.tools import tool


@tool(description="Mostra o diagnóstico do Igris: quais ferramentas foram usadas, quanto demoraram, "
                  "erros recentes e chamadas/limite de cota da IA. Use quando o usuário perguntar se deu erro, "
                  "por que algo falhou, ou pedir diagnóstico/status/log.")
def diagnostics():
    text = diag.summary_text()
    board.show("🩺 Diagnóstico", text + "\n\n(painel completo: ⌘D)")
    s = diag.snapshot()
    return {"erros_recentes": [f"{e['nome']}: {e.get('erro', '')}" for e in s["erros"][-5:]],
            "chamadas_ia": s["api"], "sem_cota": s["cota"],
            "ferramentas_mais_usadas": sorted(((k, v["n"]) for k, v in s["ferramentas"].items()),
                                              key=lambda kv: -kv[1])[:5]}
