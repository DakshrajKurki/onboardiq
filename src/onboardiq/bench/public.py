"""Public benchmark: the GDC (Genomic Data Commons) data-harmonization tasks used by Magneto (PVLDB 2025).

10 real biomedical source tables, each mapped onto the 736-column GDC target schema by experts.
Data: https://github.com/VIDA-NYU/data-harmonization-benchmark (datasets/GDC_new.tar.gz).

Metric: mean reciprocal rank (MRR) of the ground-truth target among all 736 candidates, as in the
Magneto paper, plus recall@1 and recall@5. No LLM, no fine-tuning, no GDC-specific synonyms.
"""
from __future__ import annotations

import csv
import time
from pathlib import Path

import numpy as np

from ..profile import profile_column
from ..retrieve import Embedder, score_matrix
from ..schema import TargetField, TargetSchema

CONFIGS = {
    "lexical only": "lexical",
    "+ semantic": "lexical+semantic",
    "+ values (overlap with target examples)": "full",
}


def _read_csv(path: Path, max_rows: int = 3000) -> tuple[list[str], list[list[str]]]:
    with open(path, newline="", encoding="utf-8", errors="replace") as fh:
        r = csv.reader(fh)
        header = next(r)
        rows = [row for _, row in zip(range(max_rows), r)]
    return header, rows


def _columns(header, rows):
    cols = []
    for j, _ in enumerate(header):
        vals = [row[j] if j < len(row) and row[j] != "" else None for row in rows]
        cols.append(vals)
    return cols


def load_task(task_dir: Path, target_cache: dict) -> tuple[list, list[list[str]], TargetSchema, list[tuple[str, str]]]:
    src_header, src_rows = _read_csv(task_dir / "source.csv")
    key = (task_dir / "target.csv").stat().st_size
    if key not in target_cache:
        tgt_header, tgt_rows = _read_csv(task_dir / "target.csv", max_rows=5000)
        fields = []
        for name, vals in zip(tgt_header, _columns(tgt_header, tgt_rows)):
            ex = list(dict.fromkeys(v for v in vals if v))[:300]
            fields.append(TargetField(name=name, type="string", examples=ex))
        target_cache[key] = TargetSchema(name="gdc", fields=fields)
    schema = target_cache[key]
    cols = _columns(src_header, src_rows)
    profiles = [profile_column(h, j, c) for j, (h, c) in enumerate(zip(src_header, cols))]
    distinct = [list(dict.fromkeys(v for v in c if v))[:300] for c in cols]
    with open(task_dir / "groundtruth.csv", newline="") as fh:
        gt = [(r["source"], r["target"]) for r in csv.DictReader(fh)]
    return profiles, distinct, schema, gt


def evaluate(root: str | Path, embedder: Embedder | None = None) -> dict:
    root = Path(root)
    tasks = sorted(d for d in root.iterdir() if d.is_dir() and (d / "groundtruth.csv").exists())
    cache: dict = {}
    embedder = embedder or Embedder("tfidf")
    out: dict = {"tasks": len(tasks), "embedder": embedder.backend, "configs": {}}
    loaded = [load_task(t, cache) for t in tasks]
    for label, signals in CONFIGS.items():
        rr, r1, r5, per_task = [], [], [], {}
        t0 = time.perf_counter()
        for task, (profiles, distinct, schema, gt) in zip(tasks, loaded):
            sm = score_matrix(profiles, schema, embedder, signals, distinct_values=distinct)
            names = {p.name: i for i, p in enumerate(profiles)}
            tindex = {n: j for j, n in enumerate(schema.names)}
            task_rr = []
            for src, tgt in gt:
                if src not in names or tgt not in tindex:
                    continue
                row = sm.combined[names[src]]
                rank = int((row > row[tindex[tgt]]).sum()) + 1
                task_rr.append(1 / rank)
                r1.append(rank == 1)
                r5.append(rank <= 5)
            rr.extend(task_rr)
            per_task[task.name] = round(float(np.mean(task_rr)), 3) if task_rr else None
        out["configs"][label] = {"mrr": round(float(np.mean(rr)), 3), "recall@1": round(float(np.mean(r1)), 3),
                                 "recall@5": round(float(np.mean(r5)), 3), "pairs": len(rr),
                                 "seconds": round(time.perf_counter() - t0, 1), "per_task": per_task}
    return out


def to_markdown(rep: dict) -> str:
    lines = [f"### Public benchmark: GDC ({rep['tasks']} tasks, 736-column target, embedder: {rep['embedder']})", "",
             "| Configuration | MRR | Recall@1 | Recall@5 | GT pairs |", "|---|---|---|---|---|"]
    for k, v in rep["configs"].items():
        lines.append(f"| {k} | {v['mrr']:.3f} | {v['recall@1']:.1%} | {v['recall@5']:.1%} | {v['pairs']} |")
    lines += ["", "Published reference points on the same data (Magneto, PVLDB 2025): best prior non-LLM methods "
              "reach at most 0.45 MRR; Magneto zero-shot (MPNet + bipartite rerank) 0.731; with a GPT-4o-mini "
              "reranker 0.808; fine-tuned + Llama-3.3-70B 0.860.", ""]
    return "\n".join(lines)
