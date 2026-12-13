# Policy Eval Pass 4 (ChromaDB RAG) — Report

- **Model**: `google/gemma-4-e4b` + `text-embedding-nomic-embed-text-v1.5` via `http://localhost:1234/v1`
- **RAG Setup**: 10 structured state Markdown dossiers (60 chunks) indexed in persistent ChromaDB (`app/knowledge/chroma_db/`); top-2 chunks per delegate + top-5 chunks for moderator before opening-panel selection (`75/75` delegate retrievals used `chromadb_embedding`).
- **Automated Scores**: Agent **9.84/10**, Moderator **9.30/10** (+0.68 vs Pass 3!), Overall **9.57/10** (+0.28 vs Pass 3, +1.35 vs Pass 1)
  - Selection Precision: `85.0%` (highest across all passes; `100%` on `semiconductor-tariff-act` and `digital-gig-labor-code`)
  - Mandate Specificity: `96.0%` (`1.00` on 4/5 cases, +42.0 pp vs Pass 1!)
  - Tool Errors: `0` · Truncated Speeches: `0` · Core Unassessed: `0.0%`
- **Eval Judge Scores**: Agent **9.65/10**, Moderator **9.50/10** (+0.27 vs Pass 3, +2.45 vs Pass 1!), Overall **9.58/10** (+2.54 vs Pass 1!)
