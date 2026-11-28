-- Run ONLY after Suman/Emmanuel choose the embedding model (the vector size must match the model).
-- Example sizes: BGE-M3 = 1024, Qwen3-Embedding-0.6B = 1024 (check the model card).
-- NOTE: not tested yet (pgvector was not installed where this was built); the docker image above includes it.
CREATE EXTENSION IF NOT EXISTS vector;
ALTER TABLE policy_passages ADD COLUMN IF NOT EXISTS embedding vector(1024);
-- after filling embeddings with a script:
-- CREATE INDEX ON policy_passages USING hnsw (embedding vector_cosine_ops);
-- search example:  SELECT section, left(text,80) FROM policy_passages ORDER BY embedding <=> :query_vector LIMIT 5;
