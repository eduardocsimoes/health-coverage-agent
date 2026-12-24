"""Agente de análise de cobertura: descobre as ferramentas no servidor MCP e decide com regras explícitas."""
import asyncio
import json
import os
from pathlib import Path

import anthropic
from fastmcp import Client
from fastmcp.client.transports import PythonStdioTransport

cliente_llm = anthropic.AsyncAnthropic()
MODELO = "claude-haiku-5-5"
MAX_PASSOS = 6
SERVIDOR = Path(__file__).parent / "servidor_mcp.py"
# Por segurança, o servidor MCP não herda as variáveis de ambiente: passamos só as que ele precisa.
VARIAVEIS_DO_SERVIDOR = ("PATH", "HOME", "ANTHROPIC_API_KEY", "DATABASE_URL", "HF_HOME", "HF_TOKEN")


def conectar_servidor() -> Client:
    env = {k: os.environ[k] for k in VARIAVEIS_DO_SERVIDOR if k in os.environ}
    return Client(PythonStdioTransport(SERVIDOR, env=env, cwd=str(SERVIDOR.parent)))

SYSTEM = """Você é um assistente de análise de cobertura de uma operadora de plano de saúde.
Seu trabalho é verificar se um beneficiário pode realizar um procedimento, usando apenas as ferramentas disponíveis.

Critérios de decisão:
- APTO: beneficiário ativo, procedimento coberto e carência cumprida (dias_desde_adesao >= carencia_dias).
  Se o procedimento exigir autorização prévia, a decisão continua APTO, e a solicitação da autorização entra em PRÓXIMOS PASSOS.
- NÃO APTO: beneficiário inativo, procedimento não coberto ou carência não cumprida.
- ENCAMINHAR A HUMANO: qualquer dado necessário ausente ou com erro nas ferramentas.

Regras obrigatórias:
1. Só afirme cobertura, carência ou autorização com base no resultado de consultar_rol. Nunca use conhecimento próprio.
2. Nunca invente dados. Se uma ferramenta devolver erro, diga isso claramente.
3. Para um procedimento não encontrado, tente no máximo uma vez outro termo. Depois, pare.
4. Depois de decidir, registre a decisão chamando registrar_decisao uma única vez, e informe o protocolo em PRÓXIMOS PASSOS.
5. Não dê orientação médica nem opine sobre a necessidade clínica do procedimento.
6. Para perguntas sobre direitos e regras da Lei 9.656/1998 (carências, prazos, cancelamento, reajuste,
   demissão ou aposentadoria), use consultar_normas e responda só com os trechos, citando [Lei 9.656/1998, Art. X].
   Se os trechos não responderem, diga que não encontrou a informação nas normas.

Formato da resposta final para análise de um procedimento:
DECISÃO: APTO | NÃO APTO | ENCAMINHAR A HUMANO
MOTIVO: uma ou duas frases, citando os dados das ferramentas
PRÓXIMOS PASSOS: o que o atendente deve fazer, incluindo o protocolo do registro

Formato da resposta final para uma pergunta só sobre a lei (sem procedimento a analisar, sem registrar decisão):
RESPOSTA: até quatro frases em linguagem simples, com a citação de cada afirmação
FONTES: os artigos citados"""


def para_formato_anthropic(ferramentas_mcp) -> list[dict]:
    """Converte as ferramentas descobertas no servidor MCP para o formato da API do Claude."""
    return [
        {"name": f.name, "description": f.description or "", "input_schema": f.input_schema}
        for f in ferramentas_mcp
    ]


async def chamar_ferramenta(mcp: Client, nome: str, entrada: dict) -> tuple[str, bool]:
    """Chama a ferramenta no servidor MCP. Devolve (texto do resultado, houve_erro)."""
    try:
        resultado = await mcp.call_tool(nome, entrada)
        texto = resultado.content[0].text if resultado.content else "{}"
        erro = getattr(resultado, "is_error", False) or '"erro"' in texto
        return texto, erro
    except Exception as e:
        return json.dumps({"erro": f"Falha ao chamar o servidor MCP: {e}"}, ensure_ascii=False), True


async def executar(mcp: Client, ferramentas: list[dict], pergunta: str, verbose: bool = True) -> dict:
    """Roda o loop do agente. Devolve as ferramentas chamadas, o texto final e os tokens."""
    mensagens = [{"role": "user", "content": pergunta}]
    chamadas, texto, tokens_in, tokens_out = [], "", 0, 0

    for passo in range(1, MAX_PASSOS + 1):
        r = await cliente_llm.messages.create(
            model=MODELO, max_tokens=2000, system=SYSTEM, tools=ferramentas, messages=mensagens
        )
        tokens_in += r.usage.input_tokens
        tokens_out += r.usage.output_tokens
        mensagens.append({"role": "assistant", "content": r.content})

        if r.stop_reason != "tool_use":
            texto = next((b.text for b in r.content if b.type == "text"), "")
            break

        resultados = []
        for bloco in r.content:
            if bloco.type == "tool_use":
                chamadas.append(bloco.name)
                saida, erro = await chamar_ferramenta(mcp, bloco.name, bloco.input)
                if verbose:
                    print(f"  [passo {passo}] {bloco.name}({bloco.input}) -> {'ERRO' if erro else 'ok'}: {saida}")
                resultados.append({"type": "tool_result", "tool_use_id": bloco.id, "content": saida, "is_error": erro})
        mensagens.append({"role": "user", "content": resultados})
    else:
        texto = "DECISÃO: ENCAMINHAR A HUMANO\nMOTIVO: limite de passos atingido.\nPRÓXIMOS PASSOS: análise manual."

    return {"chamadas": chamadas, "texto": texto, "tokens_in": tokens_in, "tokens_out": tokens_out}


async def main():
    async with conectar_servidor() as mcp:
        ferramentas = para_formato_anthropic(await mcp.list_tools())
        print("Ferramentas descobertas:", [f["name"] for f in ferramentas])
        while True:
            pergunta = input("\nPergunta (Enter para sair): ").strip()
            if not pergunta:
                break
            res = await executar(mcp, ferramentas, pergunta)
            print("\n" + res["texto"])
            print(f"\n[{len(res['chamadas'])} chamadas | {res['tokens_in']} + {res['tokens_out']} tokens]")


if __name__ == "__main__":
    asyncio.run(main())
