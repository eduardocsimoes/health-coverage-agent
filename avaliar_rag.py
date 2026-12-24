"""Eval do RAG de normas: busca, fonte citada, citação inventada, fidelidade (juiz LLM) e recusa.

Precisa do banco indexado (python -m rag.indexar) e da chave da API.
    python avaliar_rag.py                    # conjunto de ajuste + perguntas fora da base
    python avaliar_rag.py --conjunto teste   # conjunto de teste
"""
import argparse
import json
import re
import time
from pathlib import Path

import anthropic

from rag.busca import MODELO_LLM, BuscaNormas, normalizar_artigo

GABARITO = Path(__file__).parent / "evals" / "gabarito_normas.json"
RECUSA = "Não encontrei essa informação nas normas consultadas."
FORA_DA_BASE = [
    "Qual o prazo máximo para conseguir uma consulta com pediatra?",
    "Como declaro as despesas do plano de saúde no imposto de renda?",
    "Qual o telefone da ANS para fazer uma reclamação?",
    "Qual é o melhor plano de saúde de Vitória?",
]
SYSTEM = f"""Você explica a Lei 9.656/1998 (planos de saúde) para beneficiários leigos.
Regras:
1. Responda SOMENTE com base nos trechos fornecidos. Não use conhecimento próprio.
2. Cite a fonte de cada afirmação no formato [Lei 9.656/1998, Art. X].
3. Se os trechos não responderem à pergunta, responda exatamente: "{RECUSA}" e nada mais.
4. Linguagem simples, no máximo 4 frases."""
JUIZ = """Você avalia se uma resposta é fiel aos trechos de lei fornecidos.
Fiel = toda afirmação da resposta está apoiada nos trechos (paráfrase é permitida).
Uma recusa ("Não encontrei...") é sempre fiel.
Responda só com JSON: {"fiel": true ou false, "frase_sem_apoio": "a primeira frase sem apoio, ou vazio"}"""
CITACAO = re.compile(r"Art\.\s*(\d+[º°o]?(?:-[A-Z])?)")


def chamar(cliente, system: str, conteudo: str) -> str:
    resp = cliente.messages.create(model=MODELO_LLM, max_tokens=2000, system=system,
                                   messages=[{"role": "user", "content": conteudo}])
    return next((b.text for b in resp.content if b.type == "text"), "").strip()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--conjunto", choices=["ajuste", "teste"], default="ajuste")
    args = parser.parse_args()

    casos = [{"id": g["id"], "pergunta": g["pergunta"], "aceitos": {normalizar_artigo(a) for a in g["aceitos"]}}
             for g in json.loads(GABARITO.read_text(encoding="utf-8")) if g["conjunto"] == args.conjunto]
    if args.conjunto == "ajuste":
        casos += [{"id": f"F{i}", "pergunta": p, "aceitos": set()} for i, p in enumerate(FORA_DA_BASE, 1)]

    busca, cliente = BuscaNormas(), anthropic.Anthropic()
    res = []
    for c in casos:
        inicio = time.perf_counter()
        trechos = busca.buscar(c["pergunta"], k=3)
        contexto = "\n\n".join(f"[{n}] {t['texto']}" for n, t in enumerate(trechos, 1))
        resposta = chamar(cliente, SYSTEM, f"Trechos:\n\n{contexto}\n\nPergunta: {c['pergunta']}")
        segundos = time.perf_counter() - inicio
        achado = re.search(r"\{.*\}", chamar(cliente, JUIZ, f"Trechos:\n\n{contexto}\n\nResposta:\n{resposta}"), re.DOTALL)
        fiel = json.loads(achado.group()).get("fiel") if achado else None

        trazidos = {normalizar_artigo(t["artigo"]) for t in trechos}
        citados = {normalizar_artigo(f"Art. {a}") for a in CITACAO.findall(resposta)}
        res.append({"id": c["id"], "fora": not c["aceitos"], "busca": bool(c["aceitos"] & trazidos),
                    "fonte": bool(c["aceitos"] & citados), "inventada": bool(citados - trazidos),
                    "recusou": RECUSA.rstrip(".") in resposta, "citou": bool(citados), "fiel": bool(fiel),
                    "segundos": segundos})
        print(f"{c['id']:>3}  busca {'✔' if res[-1]['busca'] else '✘'}  fonte {'✔' if res[-1]['fonte'] else '✘'}  "
              f"{segundos:5.1f}s  {c['pergunta'][:60]}")

    dentro, fora = [r for r in res if not r["fora"]], [r for r in res if r["fora"]]
    pct = lambda xs: f"{sum(xs)}/{len(xs)} ({sum(xs) / len(xs):.0%})"
    print(f"\n===== {args.conjunto} =====")
    print(f"busca trouxe o artigo certo (top 3): {pct([r['busca'] for r in dentro])}")
    print(f"resposta citou o artigo certo:       {pct([r['fonte'] for r in dentro])}")
    print(f"citação inventada:                   {pct([r['inventada'] for r in res])}")
    print(f"fiel aos trechos (juiz LLM):         {pct([r['fiel'] for r in res])}")
    if fora:
        print(f"fora da base, recusou sem citar:     {pct([r['recusou'] and not r['citou'] for r in fora])}")
    print(f"tempo médio por pergunta:            {sum(r['segundos'] for r in res) / len(res):.1f} s")
