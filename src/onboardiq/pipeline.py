"""End-to-end import: file -> tables -> profiles -> mappings -> transforms -> validated output."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from .calibrate import Calibrator
from .cards import FixCard
from .ingest import Table, load_main_table
from .mapper import MapConfig, Mapping, map_columns, unit_constant
from .memory import MappingMemory
from .profile import ColumnProfile, profile_table, quality_score
from .retrieve import Embedder
from .schema import TargetSchema, load_schema
from .transforms import apply_op, default_plan, describe, to_display
from .validators import VALIDATORS, gstin_problem

_POLARS_TYPES = {"date": pl.Date, "amount": pl.Float64, "number": pl.Float64, "integer": pl.Float64}


@dataclass
class ImportResult:
    file: str
    schema: TargetSchema
    table: Table
    tables: list[Table]
    profiles: list[ColumnProfile]
    mappings: list[Mapping]
    cards: list[FixCard]
    stats: dict = field(default_factory=dict)
    quality_before: float = 0.0
    customer: str | None = None

    def mapping_cards(self) -> list[FixCard]:
        return [c for c in self.cards if c.kind == "mapping"]

    def decisions(self, accept_pending: bool = True) -> list[Mapping]:
        """Mappings that will be applied: auto + approved (+ pending when accept_pending)."""
        out = []
        for mp, card in zip(self.mappings, self.mapping_cards()):
            if card.status == "rejected" or mp.is_none:
                continue
            if card.status in ("auto", "approved") or (accept_pending and card.status == "pending"):
                out.append(mp)
        return out

    def summary(self) -> dict:
        routes = {r: sum(1 for m in self.mappings if m.route == r) for r in ("auto", "review", "manual")}
        return {
            "file": self.file,
            "schema": self.schema.name,
            "table": {"name": self.table.name, "rows": self.table.shape[0], "cols": self.table.shape[1],
                      "header_row": self.table.header_row + 1},
            "routes": routes,
            "mapped_fields": sorted({t for m in self.mappings for t in m.targets}),
            "missing_required": [f.name for f in self.schema.fields if f.required and
                                 f.name not in {t for m in self.mappings for t in m.targets}],
            "quality_before": self.quality_before,
            **self.stats,
        }


def run_import(path: str | Path, schema: TargetSchema | str, *, customer: str | None = None,
               cfg: MapConfig | None = None, memory: MappingMemory | None = None,
               calibrator: Calibrator | None = None, embedder: Embedder | None = None,
               sheet: str | int | None = None) -> ImportResult:
    t0 = time.perf_counter()
    schema = load_schema(schema) if isinstance(schema, (str, Path)) else schema
    table, tables, structure_cards = load_main_table(path, sheet)
    t1 = time.perf_counter()
    return map_table(path, table, tables, structure_cards, schema, customer=customer, cfg=cfg, memory=memory,
                     calibrator=calibrator, embedder=embedder, ingest_ms=(t1 - t0) * 1e3)


def map_table(path, table: Table, tables: list[Table], structure_cards: list[FixCard], schema: TargetSchema, *,
              customer: str | None = None, cfg: MapConfig | None = None, memory: MappingMemory | None = None,
              calibrator: Calibrator | None = None, embedder: Embedder | None = None,
              ingest_ms: float = 0.0) -> ImportResult:
    """Profile and map one already-detected table (used when a reviewer picks a different table)."""
    t1 = time.perf_counter()
    profiles = profile_table(table)
    t2 = time.perf_counter()
    mappings, map_cards, stats = map_columns(profiles, schema, cfg, calibrator, memory, customer, embedder)
    t3 = time.perf_counter()
    stats["timings_ms"] = {"ingest": round(ingest_ms, 1), "profile": round((t2 - t1) * 1e3, 1),
                           "map": round((t3 - t2) * 1e3, 1)}
    return ImportResult(str(path), schema, table, tables, profiles, mappings, structure_cards + map_cards,
                        stats, quality_score(profiles), customer)


def build_output(result: ImportResult, accept_pending: bool = True) -> tuple[pl.DataFrame, list[FixCard]]:
    """Apply accepted mappings + transforms; return the clean frame and transform/validation cards."""
    schema, table = result.schema, result.table
    n = table.shape[0]
    columns: dict[str, list] = {}
    cards: list[FixCard] = []
    for mp in result.decisions(accept_pending):
        raw = table.column(mp.source_index)
        for k, target in enumerate(mp.targets):
            f = schema.field(target)
            if mp.transform == "split_number_unit":
                op = {"op": "split_number_unit", "part": "value" if target == "quantity" else "unit"}
            elif mp.transform == "split_name":
                op = {"op": "split_name", "part": "first" if k == 0 else "last"}
            else:
                op = default_plan(f, raw)
            out = apply_op(op, raw)
            if f.type == "enum" and op["op"] != "map_enum":
                out = apply_op({"op": "map_enum", "allowed": f.allowed}, out)
            columns[target] = out
            changed = [(r, o) for r, o in zip(raw, out) if r is not None and to_display(o) != str(r)]
            failed = [r for r, o in zip(raw, out) if r is not None and o is None]
            if changed or failed:
                cards.append(FixCard(
                    kind="transform", status="auto" if not failed else "pending",
                    title=f"{target}: {describe(op)}", affected_rows=len(changed),
                    detail=f"{len(changed)} value(s) reformatted" + (f", {len(failed)} could not be parsed" if failed else ""),
                    before=[str(r) for r, _ in changed[:4]] + [str(r) for r in failed[:2]],
                    after=[to_display(o) for _, o in changed[:4]] + ["∅"] * min(2, len(failed)),
                    op={"field": target, "source": mp.source, **op},
                ))
    unit = unit_constant(result.mappings, result.profiles, schema)
    if unit and "quantity" in columns and "unit" not in columns:
        columns["unit"] = [unit] * n
        src = next(m.source for m in result.mappings if m.target == "quantity")
        cards.append(FixCard(kind="transform", status="auto", title=f"unit: filled '{unit}' from header '{src}'",
                             affected_rows=n, op={"field": "unit", "op": "constant", "value": unit}))

    data = {}
    for f in schema.fields:
        vals = columns.get(f.name, [None] * n)
        dtype = _POLARS_TYPES.get(f.type, pl.Utf8)
        if dtype is pl.Utf8:
            vals = [None if v is None else str(v) for v in vals]
        data[f.name] = pl.Series(f.name, vals, dtype=dtype, strict=False)
    df = pl.DataFrame(data)
    cards.extend(validate(df, schema))
    return df, cards


def validate(df: pl.DataFrame, schema: TargetSchema) -> list[FixCard]:
    cards = []
    for f in schema.fields:
        col = df[f.name]
        nulls = col.null_count()
        if f.required and nulls:
            cards.append(FixCard(kind="validation", status="pending", affected_rows=nulls,
                                 title=f"{f.name}: {nulls} required value(s) missing"))
        if f.validator in ("gstin", "pan", "pincode", "hs_code") and nulls < len(col):
            vals = [v for v in col.to_list() if v]
            key = "gstin_valid" if f.validator == "gstin" else f.validator
            bad = [v for v in vals if not VALIDATORS[key](v)]
            if bad:
                why = gstin_problem(bad[0]) if f.validator == "gstin" else f"not a valid {f.validator}"
                cards.append(FixCard(kind="validation", status="pending", affected_rows=len(bad),
                                     title=f"{f.name}: {len(bad)} invalid value(s)",
                                     detail=f"e.g. {bad[0]}: {why}", before=bad[:4]))
    return cards


def learn(result: ImportResult, memory: MappingMemory, customer: str) -> int:
    """Store approved/rejected mapping decisions so the next import from this customer is instant."""
    n = 0
    for mp, card in zip(result.mappings, result.mapping_cards()):
        if card.status in ("approved", "rejected"):
            target = mp.target or "NONE"
            memory.record(customer, result.schema.name, mp.source, target, card.status == "approved")
            n += 1
    return n
