# Retrieval evaluation (synthetic)

Dataset: `backend/eval_dataset.json` — 12 synthetic navigation queries, each with one
expected document in the 12-document synthetic approved KB. Runner:
`backend/eval_retrieval.py` (local BM25 + TF-IDF hybrid, term-coverage gate).

Result (2026-12-22): **Recall@1 1.000 · Recall@5 1.000 · MRR 1.000** (12/12).

Caveats: tiny synthetic set, queries written against the same KB, no clinical
review, no faithfulness/citation-correctness human grading yet. This measures that
the retrieval plumbing ranks the intended synthetic source first — nothing more.
Next: larger adversarial set (paraphrases, typos, out-of-scope queries that must
return insufficient-evidence), plus human-reviewed answer quality per PRD §11.
