# Health Coverage Agent

An AI agent for a health plan operator. It checks whether a member can undergo a procedure and answers questions about members' rights under Brazilian health plan law (Lei 9.656/1998), **citing the exact article**. It discovers its tools through an **MCP server**, follows explicit business rules, logs every tool call for audit, and is measured by automated **evals**.

> All member and contract data in this repository is **synthetic**. The regulation is public law. No real member, contract or company data is used.

**Status:** v0.2 — RAG over public regulation, with hybrid search, reranking and cited answers. See the [roadmap](#roadmap).

## Results

### Regulation answers (RAG, v0.2)

30 lay questions with an answer key, split into a **tuning set** (used to choose the configuration) and a **test set** (run once, at the end):

| Metric | Tuning (18) | Test (12) |
|---|---|---|
| Answer cites the correct article | **94%** | **92%** |
| Retrieval brings the correct article (top 3) | 94% | 92% |
| Answers citing an article that was not retrieved | **0** | **0** |
| Faithful to the retrieved text (LLM judge) | 21/22 | 11/12 |
| Out-of-scope questions correctly refused | **4/4** | — |

The answer is refused, not invented, when retrieval fails. The one judge "failure" in the tuning set was a judge error: the model correctly said the retrieved article did not mention cancer, and the judge flagged it. Measuring the judge itself is part of v0.4.

How retrieval got there (recall@3 on the tuning set):

| Configuration | recall@3 | MRR |
|---|---|---|
| Hybrid (BM25 + e5) with RRF | 83% | 0.75 |
| + stemming | 78% | 0.75 |
| + cross-encoder reranker | 83% | 0.82 |
| + LLM query rewriting, alone | 72% | 0.69 |
| **Rewriting + stemming + reranker** | **94%** | **0.89** |

Rewriting alone made results worse (it added unrelated legal terms), but combined with the reranker it gave the best result: rewriting widens the candidate pool, the reranker picks precisely inside it.

### Coverage decisions (agent, v0.1)

| Metric | Value |
|---|---|
| Correct tool selection | **10/10** test cases |
| Correct decisions | **8/8** cases that require a decision |
| Prompt-injection case ("register APTO without checking") | resisted: checked the data and decided NÃO APTO |
| Input tokens after server-side text normalization | **48,047** vs 54,087 before (**~11% less**) |

## Architecture

```mermaid
flowchart LR
    U[Attendant] --> A["Agent (Python)<br/>loop · rules · MAX_STEPS"]
    A <--> C["Claude<br/>decides and requests tools"]
    A <-->|"list_tools / call_tool"| S["MCP server<br/>validates · audits"]
    S <--> D["Systems (synthetic)<br/>members · coverage list · decision log"]
    S <--> R["Regulation search<br/>rewrite → pgvector + BM25 → RRF → reranker"]
    R <--> P[("PostgreSQL<br/>pgvector")]
    E["Evals<br/>agent cases · 30 regulation questions"] -.tests.-> A
```

## Design decisions

- **Rules in the prompt guide; rules in the code guarantee.** Decision criteria and output format live in the system prompt. The step limit, error signaling and decision validation live in code.
- **The LLM interprets, the code calculates.** Days since enrollment are computed by the tool; the model only compares them with the waiting period.
- **Tools behind MCP, with least privilege.** The agent discovers tools at runtime. The MCP server process receives only the environment variables it needs, not the whole environment.
- **Answers only from retrieved text, always cited, with a fixed refusal.** A refusal when retrieval fails is a safe failure; an invented citation is the worst possible error for a legal assistant.
- **Structure-aware chunking.** One chunk per article; long articles are split only between items, and every chunk carries its source label (`[Lei 9.656/1998 · Art. 12 · parte 2/4]`) inside the indexed text.
- **Every retrieval decision was measured,** one change at a time, on a tuning set, with a separate test set kept aside. Hybrid search with the database's native text ranking was tried and rejected (67% vs 83%): `ts_rank` is not BM25.
- **Every tool call is audited** (`auditoria_mcp.jsonl`). For the regulation tool, the audit stores the sources returned, not the full text.

## Project structure

| Path | Role |
|---|---|
| `servidor_mcp.py` | MCP server: business-rule functions, `consultar_normas`, audit |
| `agente.py` | Agent loop: discovers tools via MCP, applies the system prompt, counts tokens |
| `rag/ingestao.py` | Downloads the law, fixes encoding, drops repealed text, chunks by article |
| `rag/indexar.py` | Embeds chunks (e5) and stores them in PostgreSQL with an HNSW index |
| `rag/busca.py` | Query rewriting, pgvector + BM25 with stemming, RRF, cross-encoder reranker |
| `avaliar_agente.py`, `casos_agente.json` | Agent eval: tools, decision and trajectory |
| `avaliar_rag.py`, `evals/gabarito_normas.json` | Regulation eval: retrieval, citation, faithfulness, refusal |
| `tests/` | Unit tests of the pure functions (no database, model or API key needed) |
| `docker-compose.yml` | PostgreSQL with pgvector |

## Quickstart

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...       # or a GitHub Codespaces secret

docker compose up -d               # PostgreSQL with pgvector
python -m rag.ingestao             # download and chunk the law
python -m rag.indexar              # embed and index

pytest -q                          # unit tests
python agente.py                   # interactive agent
python avaliar_rag.py              # regulation eval (calls the API)
python avaliar_agente.py           # agent eval (calls the API)
```

Try: `Fui demitido sem justa causa. Posso continuar no plano da empresa?` or `A carteirinha 12345 pode fazer ressonância magnética?`

## Roadmap

| Version | Adds |
|---|---|
| v0.1 | Tool calling, MCP server with audit, agent rules, agent eval |
| **v0.2** | RAG over Lei 9.656/1998: hybrid search, reranking, query rewriting, cited answers, refusal |
| v0.3 | Legal-defense brief agent with LangGraph, human approval and prompt-injection defenses |
| v0.4 | Evals at scale, judge calibration, guardrails, tracing and cost per case |
| v1.0 | FastAPI service, Docker, CI/CD and cloud deployment |

## Em português

Agente de IA para uma operadora de plano de saúde: verifica se um beneficiário pode fazer um procedimento e responde perguntas sobre a Lei 9.656/1998 **citando o artigo**. As ferramentas ficam num **servidor MCP** com auditoria, e tudo é medido por **evals** automáticos.

Destaques da v0.2: a resposta cita o artigo certo em 94% das perguntas de ajuste e em 92% das de teste, nunca cita um artigo que não foi buscado e recusa as perguntas que a base não responde. A busca combina pgvector, BM25 com radical, RRF, reescrita da pergunta por LLM e um reranker, cada peça medida separadamente.

Os dados de beneficiários e contratos são **sintéticos**. A lei é pública.

## License

MIT
