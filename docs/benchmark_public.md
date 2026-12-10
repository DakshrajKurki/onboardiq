### Public benchmark: GDC (10 tasks, 736-column target, embedder: tfidf)

| Configuration | MRR | Recall@1 | Recall@5 | GT pairs |
|---|---|---|---|---|
| lexical only | 0.469 | 40.9% | 50.8% | 193 |
| + semantic | 0.447 | 36.3% | 54.4% | 193 |
| + values (overlap with target examples) | 0.459 | 35.8% | 60.1% | 193 |

Published reference points on the same data (Magneto, PVLDB 2025): best prior non-LLM methods reach at most 0.45 MRR; Magneto zero-shot (MPNet + bipartite rerank) 0.731; with a GPT-4o-mini reranker 0.808; fine-tuned + Llama-3.3-70B 0.860.
