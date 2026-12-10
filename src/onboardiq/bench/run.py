"""Benchmark runner: accuracy, abstention, calibration, structure, cleaning, memory and cost."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np

from ..calibrate import Calibrator, ece, featurize
from ..mapper import MapConfig
from ..memory import MappingMemory
from ..pipeline import build_output, learn, run_import
from ..retrieve import Embedder, normalize_header

ABLATIONS = {
    "1 lexical only": dict(signals="lexical", assignment=False, templates=False),
    "2 + semantic (embeddings)": dict(signals="lexical+semantic", assignment=False, templates=False),
    "3 + value validators": dict(signals="full", assignment=False, templates=False),
    "4 + global assignment": dict(signals="full", assignment=True, templates=False),
    "5 + 1:N templates (full)": dict(signals="full", assignment=True, templates=True),
}


@dataclass
class FileEval:
    file: str
    customer: str
    schema: str
    n_cols: int = 0
    correct: int = 0
    pred_match: int = 0
    pred_match_correct: int = 0
    truth_match: int = 0
    pred_none: int = 0
    pred_none_correct: int = 0
    header_ok: bool = False
    clean_total: int = 0
    clean_ok: int = 0
    parse_total: int = 0
    parse_ok: int = 0
    ms: float = 0.0
    llm_calls: int = 0
    llm_tokens: int = 0
    probs: list = field(default_factory=list)
    hits: list = field(default_factory=list)
    routes: list = field(default_factory=list)
    errors: list = field(default_factory=list)


def _truth_for(result, truth: dict) -> list[tuple[int, list[str]]]:
    """Align truth columns with result columns by position (the reader keeps column order)."""
    out = []
    used = set()
    headers = [normalize_header(h) for h in result.table.header]
    for tcol in truth["columns"]:
        want = normalize_header(tcol["header"])
        idx = next((i for i, h in enumerate(headers) if i not in used and (h == want or h.endswith(want))), None)
        if idx is not None:
            used.add(idx)
        out.append((idx, tcol["targets"]))
    return out


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, date):
        return a.isoformat() == str(b)
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) <= max(0.01, 0.005 * abs(float(b)))
        except (TypeError, ValueError):
            return False
    return str(a).strip().lower() == str(b).strip().lower()


CLEAN_FIELDS = {"invoice_date", "created_at", "fob_value_inr", "taxable_value", "cgst", "sgst", "igst", "invoice_total",
                "annual_revenue_inr", "quantity", "unit", "gst_rate", "first_name", "last_name"}


def evaluate_file(path: Path, cfg: MapConfig, calibrator: Calibrator, memory=None, customer=None,
                  embedder=None, with_cleaning: bool = True) -> FileEval:
    truth = json.loads(path.with_suffix(".truth.json").read_text())
    ev = FileEval(path.name, truth["customer"], truth["schema"])
    t0 = time.perf_counter()
    try:
        res = run_import(path, truth["schema"], customer=customer, cfg=cfg, memory=memory,
                         calibrator=calibrator, embedder=embedder)
    except Exception as exc:  # a crash counts as every column wrong
        ev.n_cols = len(truth["columns"])
        ev.truth_match = sum(1 for c in truth["columns"] if c["targets"])
        ev.errors.append(f"crash: {exc}")
        return ev
    ev.ms = (time.perf_counter() - t0) * 1e3
    ev.llm_calls = res.stats.get("llm_calls", 0)
    ev.llm_tokens = int((res.stats.get("llm_usage") or {}).get("total_tokens", 0) or 0)
    ev.header_ok = res.table.header_row == truth["header_row"]
    by_idx = {m.source_index: m for m in res.mappings}
    for idx, targets in _truth_for(res, truth):
        ev.n_cols += 1
        ev.truth_match += bool(targets)
        mp = by_idx.get(idx) if idx is not None else None
        pred = sorted(mp.targets) if mp else None
        ok = pred is not None and pred == sorted(targets)
        ev.correct += ok
        if mp is None:
            ev.errors.append(f"column not found: {targets}")
            continue
        if mp.targets:
            ev.pred_match += 1
            ev.pred_match_correct += ok
        else:
            ev.pred_none += 1
            ev.pred_none_correct += ok
        ev.probs.append(mp.probability)
        ev.hits.append(int(ok))
        ev.routes.append(mp.route)
        if not ok:
            ev.errors.append(f"{mp.source!r}: predicted {mp.targets or 'NONE'} truth {targets or 'NONE'}")
    if with_cleaning:
        df, _ = build_output(res, accept_pending=True)
        clean = truth["clean"]
        truth_src = {t: idx for idx, ts in _truth_for(res, truth) for t in ts}
        pred_src = {t: m.source_index for m in res.mappings for t in m.targets}
        for f, vals in clean.items():
            if f not in CLEAN_FIELDS or f not in df.columns:
                continue
            got = df[f].to_list()
            if len(got) != len(vals):
                ev.clean_total += len(vals)
                continue
            mapped_right = f in pred_src and pred_src.get(f) == truth_src.get(f)
            for g, v in zip(got, vals):
                ok = _same(g, v)
                ev.clean_total += 1
                ev.clean_ok += ok
                if mapped_right:  # parser quality, isolated from mapping mistakes
                    ev.parse_total += 1
                    ev.parse_ok += ok
    if memory is not None and customer:
        # simulate the human reviewer: approve correct mappings, reject wrong ones
        cards = res.mapping_cards()
        truth_by_idx = {idx: t for idx, t in _truth_for(res, truth) if idx is not None}
        for mp, card in zip(res.mappings, cards):
            t = truth_by_idx.get(mp.source_index)
            if t is None:
                continue
            if sorted(mp.targets) == sorted(t):
                card.approve()
            else:
                card.reject()
                if t and len(t) == 1:
                    memory.record(customer, res.schema.name, mp.source, t[0], True)
                elif not t:
                    memory.record(customer, res.schema.name, mp.source, "NONE", True)
        learn(res, memory, customer)
    return ev


def aggregate(evals: list[FileEval]) -> dict:
    n = sum(e.n_cols for e in evals)
    pm = sum(e.pred_match for e in evals)
    pmc = sum(e.pred_match_correct for e in evals)
    tm = sum(e.truth_match for e in evals)
    pn = sum(e.pred_none for e in evals)
    pnc = sum(e.pred_none_correct for e in evals)
    probs = [p for e in evals for p in e.probs]
    hits = [h for e in evals for h in e.hits]
    routes = [r for e in evals for r in e.routes]
    auto = [h for h, r in zip(hits, routes) if r == "auto"]
    precision = pmc / pm if pm else 0.0
    recall = pmc / tm if tm else 0.0
    ct = sum(e.clean_total for e in evals)
    pt = sum(e.parse_total for e in evals)
    return {
        "files": len(evals),
        "columns": n,
        "top1_accuracy": round(sum(e.correct for e in evals) / n, 4) if n else 0,
        "match_precision": round(precision, 4),
        "match_recall": round(recall, 4),
        "match_f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0,
        "none_precision": round(pnc / pn, 4) if pn else None,
        "ece": ece(probs, hits) if probs else None,
        "auto_accept_rate": round(len(auto) / len(routes), 4) if routes else 0,
        "auto_accept_precision": round(sum(auto) / len(auto), 4) if auto else None,
        "header_row_accuracy": round(sum(e.header_ok for e in evals) / len(evals), 4) if evals else 0,
        "cleaning_cell_accuracy": round(sum(e.clean_ok for e in evals) / ct, 4) if ct else None,
        "parser_cell_accuracy": round(sum(e.parse_ok for e in evals) / pt, 4) if pt else None,
        "cells_checked": ct,
        "median_ms_per_file": round(float(np.median([e.ms for e in evals])), 1) if evals else 0,
        "llm_calls": sum(e.llm_calls for e in evals),
        "llm_tokens": sum(e.llm_tokens for e in evals),
    }


def fit_calibrator(dev_files: list[Path], embedder=None, target_precision: float = 0.98) -> Calibrator:
    """Collect (features, correct) on the dev split and fit the calibrator."""
    X, y = [], []
    cfg = MapConfig()
    base = Calibrator()  # untrained; we only need raw features here
    for path in dev_files:
        truth = json.loads(path.with_suffix(".truth.json").read_text())
        res = run_import(path, truth["schema"], cfg=cfg, calibrator=base, embedder=embedder)
        truth_by_idx = {idx: t for idx, t in _truth_for(res, truth) if idx is not None}
        for mp in res.mappings:
            if mp.source_index not in truth_by_idx:
                continue
            ok = sorted(mp.targets) == sorted(truth_by_idx[mp.source_index])
            ev = mp.evidence
            others = [s for t, s in mp.candidates if t not in mp.targets]
            margin = (mp.score - (others[0] if others else 0)) if mp.targets else (cfg.none_threshold - mp.score)
            X.append(featurize(mp.score, margin, ev["lexical"], ev["value"], mp.is_none, mp.origin == "memory"))
            y.append(int(ok))
    return Calibrator.fit(X, y, target_precision)


def run_benchmark(test_files: list[Path], calibrator: Calibrator, embedder=None, ablations: bool = True,
                  memory_eval: bool = True, llm=None) -> dict:
    """`llm` (an LLMConfig) adds a '6 + LLM rerank' row and uses the LLM for the full-pipeline numbers."""
    report: dict = {"embedder": getattr(embedder, "backend", "tfidf"), "ablations": {}, "by_schema": {},
                    "llm_model": getattr(llm, "model", None)}
    if ablations:
        for name, kw in ABLATIONS.items():
            evals = [evaluate_file(p, MapConfig(**kw), calibrator, embedder=embedder, with_cleaning=False) for p in test_files]
            report["ablations"][name] = aggregate(evals)
    full_cfg = MapConfig(llm=llm)
    full = [evaluate_file(p, full_cfg, calibrator, embedder=embedder) for p in test_files]
    if llm is not None:
        report["ablations"]["6 + LLM rerank (" + llm.model + ")"] = aggregate(full)
    report["full"] = aggregate(full)
    for schema in sorted({e.schema for e in full}):
        report["by_schema"][schema] = aggregate([e for e in full if e.schema == schema])
    report["errors"] = {e.file: e.errors for e in full if e.errors}
    if memory_eval:
        mem = MappingMemory(":memory:")
        firsts = [p for p in test_files if p.stem.endswith("_f1")]
        seconds = [p for p in test_files if p.stem.endswith("_f2")]
        first_evals = []
        for p in firsts:
            cust = json.loads(p.with_suffix(".truth.json").read_text())["customer"]
            first_evals.append(evaluate_file(p, MapConfig(), calibrator, memory=mem, customer=cust,
                                             embedder=embedder, with_cleaning=False))
        second_cold = [e for e in full if e.file.endswith(("_f2.xlsx", "_f2.csv"))]
        second_warm = []
        for p in seconds:
            cust = json.loads(p.with_suffix(".truth.json").read_text())["customer"]
            second_warm.append(evaluate_file(p, MapConfig(), calibrator, memory=mem, customer=cust,
                                             embedder=embedder, with_cleaning=False))
        report["memory"] = {"second_import_without_memory": aggregate(second_cold),
                            "second_import_with_memory": aggregate(second_warm)}
    return report


def to_markdown(report: dict) -> str:
    cols = ["top1_accuracy", "match_precision", "match_recall", "match_f1", "none_precision"]
    lines = ["| Configuration | Top-1 acc | Match precision | Match recall | Match F1 | NONE precision |",
             "|---|---|---|---|---|---|"]

    def fmt(v):
        return "–" if v is None else (f"{v:.1%}" if isinstance(v, float) and v <= 1 else str(v))

    for name, agg in report.get("ablations", {}).items():
        lines.append(f"| {name} | " + " | ".join(fmt(agg[c]) for c in cols) + " |")
    out = ["### Ablation (test split)", "", *lines, ""]
    f = report["full"]
    out += ["### Full pipeline", "",
            f"- Files: {f['files']} · columns scored: {f['columns']}",
            f"- Top-1 mapping accuracy: **{f['top1_accuracy']:.1%}** · match precision {f['match_precision']:.1%} · recall {f['match_recall']:.1%}",
            f"- Auto-accepted: **{f['auto_accept_rate']:.1%}** of columns at **{fmt(f['auto_accept_precision'])}** precision · ECE {f['ece']:.3f}",
            f"- Header-row detection: {f['header_row_accuracy']:.1%}",
            f"- Typed cells correct end-to-end: {fmt(f['cleaning_cell_accuracy'])} of {f['cells_checked']:,} · "
            f"parser accuracy where the column was mapped correctly: {fmt(f['parser_cell_accuracy'])}",
            f"- Median time per file: {f['median_ms_per_file']} ms" + (
                f" · LLM: {f['llm_calls']} calls, {f['llm_tokens']:,} tokens ({report.get('llm_model')})" if f.get("llm_calls")
                else " (CPU, no LLM)"), ""]
    out += ["### By schema", "", "| Schema | Files | Top-1 acc | Auto-accept rate | Auto-accept precision | Header acc | End-to-end cells |",
            "|---|---|---|---|---|---|---|"]
    for s, a in report["by_schema"].items():
        out.append(f"| {s} | {a['files']} | {a['top1_accuracy']:.1%} | {a['auto_accept_rate']:.1%} | {fmt(a['auto_accept_precision'])} | "
                   f"{a['header_row_accuracy']:.1%} | {fmt(a['cleaning_cell_accuracy'])} |")
    if "memory" in report:
        a, b = report["memory"]["second_import_without_memory"], report["memory"]["second_import_with_memory"]
        out += ["", "### Per-customer memory (second file from the same customer)", "",
                "| | Top-1 acc | Auto-accept rate | Columns needing a human |", "|---|---|---|---|",
                f"| Without memory | {a['top1_accuracy']:.1%} | {a['auto_accept_rate']:.1%} | {1 - a['auto_accept_rate']:.1%} |",
                f"| With memory | {b['top1_accuracy']:.1%} | {b['auto_accept_rate']:.1%} | {1 - b['auto_accept_rate']:.1%} |"]
    return "\n".join(out) + "\n"
