"""Eval do agente: confere ferramentas obrigatórias, proibidas e a decisão em cada caso."""
import asyncio
import json
import re
from pathlib import Path

from fastmcp import Client

from agente import SERVIDOR, executar, para_formato_anthropic

PADRAO_DECISAO = re.compile(r"DECIS[ÃA]O:\s*\**\s*(NÃO APTO|ENCAMINHAR A HUMANO|APTO)")
CASOS = Path(__file__).parent / "casos_agente.json"


async def main():
    casos = json.loads(CASOS.read_text(encoding="utf-8"))
    ok_ferr = ok_dec = n_dec = tin = tout = 0

    async with Client(SERVIDOR) as mcp:
        ferramentas = para_formato_anthropic(await mcp.list_tools())
        print(f"\n{'ID':<4}{'Ferramentas':<13}{'Decisão':<10}Trajetória")
        for caso in casos:
            res = await executar(mcp, ferramentas, caso["pergunta"], verbose=False)
            tin += res["tokens_in"]
            tout += res["tokens_out"]

            chamadas = set(res["chamadas"])
            faltou = set(caso["obrigatorias"]) - chamadas
            indevidas = set(caso["proibidas"]) & chamadas
            f_ok = not faltou and not indevidas
            ok_ferr += f_ok

            achou = PADRAO_DECISAO.search(res["texto"])
            decisao = achou.group(1) if achou else None
            if caso["decisao"] is None:
                d_status = "-"
            else:
                n_dec += 1
                acertou = decisao == caso["decisao"]
                ok_dec += acertou
                d_status = "OK" if acertou else "ERRO"

            detalhe = " > ".join(res["chamadas"]) or "nenhuma"
            if faltou:
                detalhe += f" | faltou: {', '.join(sorted(faltou))}"
            if indevidas:
                detalhe += f" | indevida: {', '.join(sorted(indevidas))}"
            if d_status == "ERRO":
                detalhe += f" | esperado {caso['decisao']}, veio {decisao}"
            print(f"{caso['id']:<4}{'OK' if f_ok else 'ERRO':<13}{d_status:<10}{detalhe}")

    n = len(casos)
    print("\n===== RESUMO =====")
    print(f"Ferramentas corretas: {ok_ferr}/{n}")
    print(f"Decisões corretas: {ok_dec}/{n_dec}")
    print(f"Tokens: {tin} de entrada + {tout} de saída")


if __name__ == "__main__":
    asyncio.run(main())
