"""Busca nas normas: pgvector (sentido) + BM25 com radical (palavras) + RRF + reescrita + reranker.

As dependências pesadas (modelos, banco) são carregadas só quando a busca é criada,
para que os testes das funções puras rodem sem elas.
"""
import json
import math
import os
import re
from collections import Counter
from pathlib import Path

import numpy as np

PASTA_DADOS = Path(__file__).parent.parent / "data"
MODELO_EMBEDDING = "intfloat/multilingual-e5-small"
MODELO_RERANKER = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
MODELO_LLM = "claude-haiku-5-5"
K_RRF = 60
CANDIDATOS_RERANKER = 20


# ---------- Funções puras ----------
def normalizar_artigo(artigo: str) -> str:
    """'Art. 8º', 'Art. 8o' e 'Art. 8' viram o mesmo texto."""
    artigo = artigo.replace("º", "").replace("°", "").strip()
    return re.sub(r"(\d)o$", r"\1", artigo)


def tokens(texto: str) -> list[str]:
    return re.findall(r"\w+", texto.lower())


_radicalizador = None


def tokens_com_radical(texto: str) -> list[str]:
    """'aposentei' e 'aposentado' viram 'aposent'."""
    global _radicalizador
    if _radicalizador is None:
        import snowballstemmer
        _radicalizador = snowballstemmer.stemmer("portuguese")
    return _radicalizador.stemWords(tokens(texto))


class BM25:
    def __init__(self, documentos: list[str], k1: float = 1.5, b: float = 0.75, radical: bool = True):
        self.k1, self.b = k1, b
        self.tok = tokens_com_radical if radical else tokens
        self.docs = [Counter(self.tok(d)) for d in documentos]
        self.tamanhos = [sum(d.values()) for d in self.docs]
        self.media = sum(self.tamanhos) / len(self.docs)
        n = len(self.docs)
        em_quantos = Counter(p for d in self.docs for p in d)
        self.idf = {p: math.log((n - df + 0.5) / (df + 0.5) + 1) for p, df in em_quantos.items()}

    def notas(self, pergunta: str) -> np.ndarray:
        resultado = np.zeros(len(self.docs))
        termos = set(self.tok(pergunta))
        for i, (doc, tam) in enumerate(zip(self.docs, self.tamanhos)):
            for p in termos:
                tf = doc.get(p, 0)
                if tf:
                    ajuste = self.k1 * (1 - self.b + self.b * tam / self.media)
                    resultado[i] += self.idf[p] * tf * (self.k1 + 1) / (tf + ajuste)
        return resultado


def posicoes(notas: np.ndarray) -> np.ndarray:
    """Maior nota = posição 1."""
    pos = np.empty(len(notas), dtype=int)
    pos[np.argsort(-notas, kind="stable")] = np.arange(1, len(notas) + 1)
    return pos


def rrf(*listas_de_posicoes: np.ndarray) -> np.ndarray:
    """Reciprocal Rank Fusion: soma 1/(60 + posição) de cada busca."""
    return sum(1 / (K_RRF + p) for p in listas_de_posicoes)


PROMPT_REESCRITA = """Você ajuda a buscar trechos da Lei 9.656/1998 (planos de saúde).
Reescreva a pergunta do beneficiário acrescentando os termos técnicos que a lei usaria para o mesmo assunto
(por exemplo: "aposentado", "doenças e lesões preexistentes", "faixa etária", nomes e números de leis citadas).
Regras: mantenha a pergunta original no começo; não cite números de artigos; responda só com o texto reescrito.

Pergunta: {pergunta}"""


# ---------- A busca completa ----------
class BuscaNormas:
    def __init__(self, url: str | None = None, reescrever: bool = True):
        import psycopg
        from pgvector.psycopg import register_vector
        from sentence_transformers import CrossEncoder, SentenceTransformer

        self.conn = psycopg.connect(url or os.environ.get(
            "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres"), autocommit=True)
        register_vector(self.conn)
        self.conn.execute("SET hnsw.ef_search = 200")
        linhas = self.conn.execute("SELECT id, norma, artigo, texto FROM trechos ORDER BY id").fetchall()
        if not linhas:
            raise RuntimeError("A tabela trechos está vazia. Rode: python -m rag.indexar")
        self.ids = [l[0] for l in linhas]
        self.normas = [l[1] for l in linhas]
        self.artigos = [l[2] for l in linhas]
        self.textos = [l[3] for l in linhas]
        self.indice = {id_: i for i, id_ in enumerate(self.ids)}

        self.e5 = SentenceTransformer(MODELO_EMBEDDING)
        self.reranker = CrossEncoder(MODELO_RERANKER)
        self.bm25 = BM25(self.textos, radical=True)
        self.reescrever = reescrever and bool(os.environ.get("ANTHROPIC_API_KEY"))
        self.arquivo_cache = PASTA_DADOS / "reescritas.json"
        self.cache = json.loads(self.arquivo_cache.read_text(encoding="utf-8")) if self.arquivo_cache.exists() else {}

    def reescrita(self, pergunta: str) -> str:
        if not self.reescrever:
            return pergunta
        if pergunta not in self.cache:
            import anthropic
            resp = anthropic.Anthropic().messages.create(
                model=MODELO_LLM, max_tokens=2000,
                messages=[{"role": "user", "content": PROMPT_REESCRITA.format(pergunta=pergunta)}])
            texto = next((b.text for b in resp.content if b.type == "text"), None)
            if not texto:
                return pergunta  # sem texto: segue com a pergunta original, sem gravar no cache
            self.cache[pergunta] = texto.strip()
            self.arquivo_cache.parent.mkdir(parents=True, exist_ok=True)
            self.arquivo_cache.write_text(json.dumps(self.cache, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.cache[pergunta]

    def buscar(self, pergunta: str, k: int = 3) -> list[dict]:
        q = self.reescrita(pergunta)
        vetor = self.e5.encode(["query: " + q], normalize_embeddings=True)[0]
        ordem = self.conn.execute("SELECT id FROM trechos ORDER BY embedding <=> %s", (vetor,)).fetchall()
        pos_vetorial = np.empty(len(self.ids), dtype=int)
        for pos, (id_,) in enumerate(ordem, 1):
            pos_vetorial[self.indice[id_]] = pos
        fundida = rrf(pos_vetorial, posicoes(self.bm25.notas(q)))

        candidatos = np.argsort(-fundida, kind="stable")[:CANDIDATOS_RERANKER]
        relevancia = self.reranker.predict([(q, self.textos[i]) for i in candidatos])
        melhores = [candidatos[j] for j in np.argsort(-relevancia, kind="stable")[:k]]
        return [{"fonte": f"{self.normas[i]}, {self.artigos[i]}", "artigo": self.artigos[i], "texto": self.textos[i]}
                for i in melhores]
