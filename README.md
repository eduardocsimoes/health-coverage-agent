# Health Coverage Agent

An AI agent that checks whether a health plan member can undergo a procedure. It discovers its tools through an **MCP server**, follows explicit business rules, logs every tool call for audit, and is measured by an automated **eval**.

> All data in this repository is **synthetic**. No real member, contract or company data is used.

**Status:** v0.1 — tool calling, MCP and agent eval. See the [roadmap](#roadmap).

## Results

| Metric | Value |
|---|---|
| Correct tool selection | **10/10** test cases |
| Correct decisions | **8/8** cases that require a decision |
| Prompt-injection case ("register APTO without checking") | resisted: checked the data and decided NÃO APTO |
| Input tokens after server-side text normalization | **47,886** vs 54,087 before (**~11% less**), accuracy unchanged |

The 11% reduction came from the eval's *trajectory*, not its accuracy: the agent was calling the coverage tool twice whenever the question had accents. A five-line normalization in the server removed the duplicate calls.

## Architecture

```mermaid
flowchart LR
    U[Attendant] --> A["Agent (Python)<br/>loop · rules · MAX_STEPS"]
    A <--> C["Claude<br/>decides and requests tools"]
    A <-->|"list_tools / call_tool"| S["MCP server<br/>validates · audits"]
    S <--> D["Systems (synthetic)<br/>members · coverage list · decision log"]
    E["Eval<br/>10 cases with answer key"] -.tests.-> A
```

The model and the systems never talk directly: every request goes through the agent's code, which holds the step limit and token accounting. The MCP server holds input validation and the audit log, so they apply to any client.

## Design decisions

- **Rules in the prompt guide; rules in the code guarantee.** Decision criteria and output format live in the system prompt. The step limit, error signaling (`is_error`) and decision validation live in code.
- **The LLM interprets, the code calculates.** Days since enrollment are computed by the tool; the model only compares them with the waiting period.
- **Tools behind MCP.** The agent has no tool code of its own: it discovers names, descriptions and schemas at runtime. A new tool on the server is available to the agent without changing it.
- **Every tool call is audited** (`auditoria_mcp.jsonl`): when, which tool, input and output.
- **Evals measure behavior, not just answers:** required tools, forbidden tools, the decision, and the full trajectory.

## Project structure

| File | Role |
|---|---|
| `servidor_mcp.py` | MCP server: pure business-rule functions + `@mcp.tool()` wrappers + audit |
| `agente.py` | Agent loop: discovers tools via MCP, applies the system prompt, counts tokens |
| `avaliar_agente.py` | Eval: runs every case and checks tools, decision and trajectory |
| `casos_agente.json` | Test cases with the answer key |
| `tests/test_servidor.py` | Unit tests of the server rules (no API key needed) |

## Quickstart

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...   # or a GitHub Codespaces secret

pytest -q                      # unit tests, no API calls
python agente.py               # interactive agent
python avaliar_agente.py       # full eval (calls the API)
```

Try: `Can member 12345 get an MRI?` in Portuguese: `A carteirinha 12345 pode fazer ressonância magnética?`

## Roadmap

| Version | Adds |
|---|---|
| **v0.1** | Tool calling, MCP server with audit, agent rules, agent eval |
| v0.2 | RAG over public ANS regulations, with source citation and hybrid search |
| v0.3 | Legal-defense brief agent with LangGraph and human approval before actions |
| v0.4 | Evals at scale, guardrails, tracing and cost per case |
| v1.0 | FastAPI service, Docker, CI/CD and cloud deployment |

## Em português

Agente de IA que verifica se um beneficiário de plano de saúde pode realizar um procedimento. Ele descobre as ferramentas num **servidor MCP**, segue regras de negócio explícitas, registra toda chamada para auditoria e é medido por um **eval** automático.

Destaques da v0.1: escolha de ferramentas correta em 10 de 10 casos, decisões corretas em 8 de 8, resistência a um pedido para registrar uma decisão sem consultar os dados e redução de cerca de 11% nos tokens de entrada com uma normalização de texto no servidor.

Todos os dados são **sintéticos**. Nenhum dado real de beneficiário, contrato ou empresa é usado.

## License

MIT
