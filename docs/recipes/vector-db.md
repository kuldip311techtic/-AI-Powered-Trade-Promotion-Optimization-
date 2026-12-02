# Recipe: vector search

Default: **pgvector inside the existing local PostgreSQL**. One database, no extra service, no Docker.
Use Qdrant or Pinecone only if the scope names it, and record the reason in `poc/poc_brief.md`.

## Default: pgvector
- Enable once per database: `CREATE EXTENSION IF NOT EXISTS vector;` (run it at startup in `app/main.py`).
  If it fails because the extension is missing, ask an admin to install the `postgresql` pgvector package once.
- Python: add `pgvector` to `requirements.txt`; use `pgvector.sqlalchemy.Vector(dim)` columns.
- Query with cosine distance (`Model.embedding.cosine_distance(query_vec)`). Add an HNSW or IVFFlat index
  only if the data set is large enough to need one.
- SQLite does not support vectors: run tests that touch embeddings with `TEST_DATABASE_URL` pointing at
  Postgres.

## Alternative: Qdrant or Pinecone (only if the scope names it)
Use a hosted URL and API key from `.env`, never a local container. Add to `.env.example`:
```
QDRANT_URL=
QDRANT_API_KEY=
QDRANT_COLLECTION=poc
```
(or `PINECONE_API_KEY` and `PINECONE_INDEX`). Add `qdrant-client` or `pinecone` to `requirements.txt` and keep
embedding and retrieval code behind one small module so the store can be swapped. Real client data goes to a
hosted service only after the security blocker is closed.
