"""A review session: one import, a human's decisions on it, an audit log, and undo.

The UI, the API and the MCP server all drive imports through this class, so every surface gets
the same guarantees: every decision is recorded, every decision can be undone, nothing is exported
that the reviewer did not see.
"""
from __future__ import annotations

import copy
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from .calibrate import Calibrator
from .cards import FixCard
from .export import dbt_bundle
from .mapper import MapConfig, Mapping
from .memory import MappingMemory
from .pipeline import ImportResult, build_output, learn, map_table, run_import
from .transforms import to_display

# Click-count model for the "time saved" estimate (seconds). Clearly an estimate, not a measurement:
# see scripts/time_study.py for how to replace it with a measured number.
MANUAL_SECONDS = {"map_column": 40, "transform_column": 75, "structure_fix": 30, "validation_issue": 20}
REVIEW_SECONDS = {"auto": 0.5, "review": 4.0, "manual": 12.0}


@dataclass
class ReviewSession:
    result: ImportResult
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    audit: list[dict] = field(default_factory=list)
    trace: list[dict] = field(default_factory=list)
    created: float = field(default_factory=time.time)
    _undo: list[dict] = field(default_factory=list)

    # ------------------------------------------------------------------ creation
    @classmethod
    def start(cls, path: str | Path, schema: str, *, customer: str | None = None, cfg: MapConfig | None = None,
              memory: MappingMemory | None = None, calibrator: Calibrator | None = None) -> "ReviewSession":
        res = run_import(path, schema, customer=customer, cfg=cfg, memory=memory, calibrator=calibrator)
        s = cls(res)
        s.trace = build_trace(res)
        return s

    # ------------------------------------------------------------------ helpers
    def _card(self, card_id: str) -> FixCard:
        for c in self.result.cards:
            if c.id == card_id:
                return c
        raise KeyError(card_id)

    def _mapping_for(self, card: FixCard) -> Mapping | None:
        if card.kind != "mapping":
            return None
        idx = self.result.mapping_cards().index(card)
        return self.result.mappings[idx]

    def _snapshot(self) -> dict:
        return {"cards": copy.deepcopy(self.result.cards), "mappings": copy.deepcopy(self.result.mappings),
                "table": self.result.table, "profiles": self.result.profiles}

    def _log(self, action: str, card: FixCard | None, **extra) -> None:
        self.audit.append({"ts": time.time(), "action": action, "card": card.id if card else None,
                           "title": card.title if card else None, **extra})

    # ------------------------------------------------------------------ decisions
    def decide(self, card_id: str, action: str, targets: list[str] | None = None, actor: str = "reviewer") -> FixCard:
        """approve | reject | reset | edit (with new targets; [] means ignore the column)."""
        card = self._card(card_id)
        self._undo.append(self._snapshot())
        before = {"status": card.status, "targets": (card.op or {}).get("targets")}
        if action == "approve":
            card.status = "approved"
        elif action == "reject":
            card.status = "rejected"
        elif action == "reset":
            card.status = "pending"
        elif action == "edit":
            mp = self._mapping_for(card)
            if mp is None:
                raise ValueError("only mapping cards can be edited")
            names = set(self.result.schema.names)
            targets = [t for t in (targets or []) if t in names]
            for other in self.result.mappings:  # a field can only be fed by one column
                if other is not mp and set(other.targets) & set(targets):
                    other.targets = [t for t in other.targets if t not in targets]
                    other_card = self.result.mapping_cards()[self.result.mappings.index(other)]
                    other_card.title = f"'{other.source}' → " + (" + ".join(other.targets) or "NONE")
                    other_card.op = {**(other_card.op or {}), "targets": other.targets}
            mp.targets = targets
            mp.relation = "NONE" if not targets else ("1:N" if len(targets) > 1 else "1:1")
            if mp.transform and len(targets) < 2:
                mp.transform = None
            mp.origin = "human"
            mp.probability = 1.0
            card.title = f"'{mp.source}' → " + " + ".join(targets) if targets else f"Leave out '{mp.source}'"
            card.status = "approved"
            card.op = {**(card.op or {}), "targets": targets, "origin": "human"}
        else:
            raise ValueError(f"unknown action {action}")
        self._log(action, card, actor=actor, before=before, after={"status": card.status, "targets": (card.op or {}).get("targets")})
        return card

    def approve_all(self, min_probability: float = 0.0) -> int:
        self._undo.append(self._snapshot())
        n = 0
        for c in self.result.cards:
            if c.status == "pending" and (c.confidence or 0) >= min_probability:
                c.status = "approved"
                n += 1
        self._log("approve_all", None, count=n, min_probability=min_probability)
        return n

    def undo(self) -> bool:
        if not self._undo:
            return False
        snap = self._undo.pop()
        self.result.cards = snap["cards"]
        self.result.mappings = snap["mappings"]
        self.result.table = snap["table"]
        self.result.profiles = snap["profiles"]
        self._log("undo", None)
        return True

    def select_table(self, index: int, **kw) -> None:
        """Re-map using a different detected table (e.g. the reviewer says the summary table is the real one)."""
        self._undo.append(self._snapshot())
        table = self.result.tables[index]
        structure = [c for c in self.result.cards if c.kind == "structure"]
        res = map_table(self.result.file, table, self.result.tables, structure, self.result.schema,
                        customer=self.result.customer, **kw)
        self.result = res
        self.trace = build_trace(res)
        self._log("select_table", None, table=table.name)

    def remember(self, memory: MappingMemory) -> int:
        if not self.result.customer:
            return 0
        n = learn(self.result, memory, self.result.customer)
        self._log("remember", None, count=n)
        return n

    # ------------------------------------------------------------------ outputs
    def output(self) -> tuple[pl.DataFrame, list[FixCard]]:
        return build_output(self.result, accept_pending=True)

    def export_bytes(self, fmt: str) -> tuple[bytes, str, str]:
        df, _ = self.output()
        name = Path(self.result.file).stem + "_clean"
        if fmt == "csv":
            return df.write_csv().encode(), f"{name}.csv", "text/csv"
        if fmt == "parquet":
            import io

            buf = io.BytesIO()
            df.write_parquet(buf)
            return buf.getvalue(), f"{name}.parquet", "application/octet-stream"
        if fmt == "dbt":
            accepted = self.result.decisions(accept_pending=True)
            return dbt_bundle(self.result, df, accepted, self.audit), f"{name}_dbt.zip", "application/zip"
        raise ValueError(fmt)

    def preview(self, limit: int = 120) -> dict:
        """Clean output next to the raw values, with per-cell change/invalid flags for the diff grid."""
        df, fix_cards = self.output()
        res = self.result
        src_for: dict[str, int] = {}
        for mp in res.decisions(accept_pending=True):
            for t in mp.targets:
                src_for[t] = mp.source_index
        invalid: dict[str, set] = {}
        for c in fix_cards:
            if c.kind == "validation" and c.before:
                fieldname = c.title.split(":")[0]
                invalid.setdefault(fieldname, set()).update(c.before)
        from .validators import format_inr

        amount_fields = {f.name for f in res.schema.fields if f.type == "amount"}
        rows = []
        for r in range(min(limit, len(df))):
            cells = {}
            for f in res.schema.names:
                v = df[f][r]
                if v is None:
                    shown = None
                elif f in amount_fields:
                    shown = format_inr(v)
                else:
                    shown = to_display(v)
                raw = res.table.rows[r][src_for[f]] if f in src_for else None
                cells[f] = {"v": shown, "raw": raw,
                            "changed": raw is not None and shown is not None and shown != str(raw),
                            "invalid": (shown is not None and shown in invalid.get(f, set())) or (raw is not None and v is None)}
            rows.append(cells)
        return {"columns": res.schema.names, "rows": rows, "total_rows": len(df),
                "fix_cards": [c.model_dump() for c in fix_cards]}

    def readiness(self, df: pl.DataFrame, fix_cards: list[FixCard]) -> dict:
        """How ready the output is: schema coverage and share of filled cells that are valid."""
        fields = self.result.schema.fields
        filled = {f.name for f in fields if df[f.name].null_count() < len(df)}
        required = [f.name for f in fields if f.required]
        cells = sum(len(df) - df[c].null_count() for c in df.columns)
        bad = sum((c.affected_rows or 0) for c in fix_cards if c.kind == "validation" and "invalid" in c.title)
        unparsed = sum(int(c.detail.split(", ")[-1].split()[0]) for c in fix_cards
                       if c.kind == "transform" and "could not be parsed" in c.detail)
        return {"fields_covered": len(filled), "fields_total": len(fields),
                "required_covered": sum(1 for r in required if r in filled), "required_total": len(required),
                "valid_cells": round(1 - (bad + unparsed) / cells, 4) if cells else 0.0, "cells": cells}

    def time_saved(self) -> dict:
        _, fix_cards = self.output()
        manual = (sum(1 for m in self.result.mappings) * MANUAL_SECONDS["map_column"]
                  + sum(1 for c in fix_cards if c.kind == "transform") * MANUAL_SECONDS["transform_column"]
                  + sum(1 for c in self.result.cards if c.kind == "structure") * MANUAL_SECONDS["structure_fix"]
                  + sum((c.affected_rows or 1) for c in fix_cards if c.kind == "validation") * MANUAL_SECONDS["validation_issue"])
        assisted = sum(REVIEW_SECONDS[m.route] for m in self.result.mappings) + \
            sum(REVIEW_SECONDS["review"] for c in fix_cards if c.kind == "validation")
        machine = sum(self.result.stats.get("timings_ms", {}).values()) / 1000
        return {"manual_seconds": round(manual), "assisted_seconds": round(assisted + machine),
                "basis": "estimate from a click-count model (not a measurement)"}

    def state(self, preview_rows: int = 60) -> dict:
        res = self.result
        mp_cards = res.mapping_cards()
        df, fix_cards = self.output()
        return {
            "id": self.id,
            "summary": res.summary(),
            "schema": {"name": res.schema.name, "description": res.schema.description,
                       "fields": [f.model_dump() for f in res.schema.fields]},
            "source": {"header": res.table.header, "rows": res.table.rows[:preview_rows],
                       "tables": [{"name": t.name, "rows": t.shape[0], "cols": t.shape[1], "header": t.header[:6]}
                                  for t in res.tables]},
            "profiles": [{"name": p.name, "index": p.index, "type": p.inferred_type, "null_rate": p.null_rate,
                          "distinct_ratio": p.distinct_ratio, "samples": p.samples[:5],
                          "patterns": {k: round(v, 3) for k, v in p.patterns.items() if v >= 0.5}} for p in res.profiles],
            "mappings": [{"source": m.source, "index": m.source_index, "targets": m.targets, "probability": round(m.probability, 3),
                          "route": m.route, "origin": m.origin, "relation": m.relation, "reason": m.reason,
                          "candidates": m.candidates, "evidence": m.evidence, "card": c.id, "status": c.status}
                         for m, c in zip(res.mappings, mp_cards)],
            "cards": [c.model_dump() for c in res.cards],
            "fix_cards": [c.model_dump() for c in fix_cards],
            "quality": self.readiness(df, fix_cards),
            "time": self.time_saved(),
            "trace": self.trace,
            "audit": self.audit[-50:],
            "can_undo": bool(self._undo),
        }


def build_trace(res: ImportResult) -> list[dict]:
    """A human-readable account of what the agent did, streamed to the UI step by step."""
    t = res.stats.get("timings_ms", {})
    ev: list[dict] = []

    def add(stage: str, msg: str, level: str = "info", ms: float | None = None):
        ev.append({"stage": stage, "message": msg, "level": level, "ms": ms})

    add("read", f"Read {Path(res.file).name}: {len(res.tables)} table(s) found, using {res.table.name} "
                f"({res.table.shape[0]} rows × {res.table.shape[1]} cols)", ms=t.get("ingest"))
    for c in res.cards:
        if c.kind == "structure":
            add("structure", c.title, "fix")
    add("profile", f"Profiled {len(res.profiles)} columns", ms=t.get("profile"))
    for p in res.profiles:
        strong = [(k, v) for k, v in p.patterns.items() if v >= 0.8 and k in ("gstin", "pan", "email", "phone_in", "pincode", "date", "number_unit", "in_state", "in_city", "sequence")]
        if strong:
            k, v = max(strong, key=lambda kv: kv[1])
            label = {"phone_in": "Indian phone", "number_unit": "quantity+unit", "in_state": "Indian state",
                     "in_city": "Indian city", "sequence": "row counter"}.get(k, k.upper() if k in ("gstin", "pan") else k)
            add("profile", f"'{p.name}': {v:.0%} look like {label}", "detail")
    n_mem = sum(1 for m in res.mappings if m.origin == "memory")
    if n_mem:
        add("memory", f"Recalled {n_mem} mapping(s) this customer approved before", "good")
    if res.stats.get("llm_calls"):
        add("llm", f"Asked the LLM about {res.stats['llm_columns']} ambiguous column(s) in 1 call", "info")
    elif res.stats.get("llm_error"):
        add("llm", f"LLM unavailable ({res.stats['llm_error'][:60]}); kept deterministic scores", "warn")
    add("map", f"Scored {len(res.profiles)}×{len(res.schema.fields)} column-field pairs and solved the assignment",
        ms=t.get("map"))
    for m in res.mappings:
        if m.relation == "1:N":
            add("map", f"Split '{m.source}' → {' + '.join(m.targets)}", "fix")
    routes = {r: sum(1 for m in res.mappings if m.route == r) for r in ("auto", "review", "manual")}
    add("route", f"{routes['auto']} auto-applied · {routes['review']} to review · {routes['manual']} need you", "good")
    missing = res.summary()["missing_required"]
    if missing:
        add("route", f"Required field(s) with no column yet: {', '.join(missing)}", "warn")
    return ev
