"""Indexação: grava os chunks e seus embeddings no PostgreSQL com pgvector.

Uso (com o banco do docker-compose rodando):
    python -m rag.indexar
"""
import json
import os

from rag.busca import MODELO_EMBEDDING
from rag.ingestao import ARQUIVO_CHUNKS

ESQUEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
DROP TABLE IF EXISTS trechos;
CREATE TABLE trechos (
    id        text PRIMARY KEY,
    norma     text NOT NULL,
    artigo    text NOT NULL,
    parte     int  NOT NULL,
    texto     text NOT NULL,
    embedding vector(384) NOT NULL
);
CREATE INDEX trechos_embedding ON trechos USING hnsw (embedding vector_cosine_ops);
"""

if __name__ == "__main__":
    import psycopg
    from pgvector.psycopg import register_vector
    from sentence_transformers import SentenceTransformer

    if not ARQUIVO_CHUNKS.exists():
        raise SystemExit("data/chunks.json não existe. Rode antes: python -m rag.ingestao")
    chunks = json.loads(ARQUIVO_CHUNKS.read_text(encoding="utf-8"))
    vetores = SentenceTransformer(MODELO_EMBEDDING).encode(
        ["passage: " + c["texto"] for c in chunks], normalize_embeddings=True)

    url = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(ESQUEMA)
        register_vector(conn)
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO trechos (id, norma, artigo, parte, texto, embedding) VALUES (%s, %s, %s, %s, %s, %s)",
                [(c["id"], c["norma"], c["artigo"], c["parte"], c["texto"], v) for c, v in zip(chunks, vetores)])
        conn.execute("ANALYZE trechos")  # estatísticas em dia para o planejador de consultas
        total, = conn.execute("SELECT count(*) FROM trechos").fetchone()
    print(f"{total} trechos indexados")
