"""Schema mapping: retrieve -> (memory) -> (LLM rerank) -> global assignment -> templates -> calibrated routing."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

from .calibrate import Calibrator, featurize
from .cards import FixCard
from .memory import MappingMemory
from .profile import ColumnProfile
from .rerank import LLMConfig, rerank
from .retrieve import Embedder, ScoreMatrix, normalize_header, score_matrix, unit_hint
from .schema import TargetSchema

NAME_HEADERS = {"name", "full name", "contact name", "contact person", "person name", "contact", "person"}


@dataclass
class Mapping:
    source: str
    source_index: int
    targets: list[str]  # [] = NONE (column ignored); >1 = 1:N split
    score: float
    probability: float = 0.0
    route: str = "review"  # auto | review | manual
    origin: str = "signals"  # signals | memory | llm | template
    relation: str = "1:1"
    candidates: list[tuple[str, float]] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    transform: str | None = None  # template transform for 1:N (split_number_unit, split_name)
    reason: str = ""

    @property
    def target(self) -> str | None:
        return self.targets[0] if self.targets else None

    @property
    def is_none(self) -> bool:
        return not self.targets


@dataclass
class MapConfig:
    signals: str = "full"  # lexical | lexical+semantic | full
    assignment: bool = True
    templates: bool = True
    none_threshold: float = 0.40
    llm: LLMConfig | None = None
    llm_margin: float = 0.12
    llm_floor: float = 0.80
    mask_pii: bool = True  # mask emails/phones/IDs/person names before they reach an external LLM


def _assign(S: np.ndarray, tau: float, use_hungarian: bool) -> list[int | None]:
    n, m = S.shape
    if not use_hungarian:
        return [int(np.argmax(S[i])) if S[i].max() >= tau else None for i in range(n)]
    profit = np.hstack([S, np.full((n, n), tau)])  # one private "NONE" slot per source column
    rows, cols = linear_sum_assignment(-profit)
    out: list[int | None] = [None] * n
    for r, c in zip(rows, cols):
        out[r] = int(c) if c < m else None
    return out


def map_columns(profiles: list[ColumnProfile], schema: TargetSchema, cfg: MapConfig | None = None,
                calibrator: Calibrator | None = None, memory: MappingMemory | None = None,
                customer: str | None = None, embedder: Embedder | None = None) -> tuple[list[Mapping], list[FixCard], dict]:
    cfg = cfg or MapConfig()
    calibrator = calibrator or Calibrator.load()
    sm: ScoreMatrix = score_matrix(profiles, schema, embedder, cfg.signals)
    S = sm.combined.copy()
    n, m = S.shape
    names = schema.names
    origin = ["signals"] * n
    reasons = [""] * n
    llm_agree = np.zeros(n)
    stats: dict = {"llm_calls": 0, "llm_columns": 0}

    # 1) memory: what this customer approved/rejected before wins over fresh guesses
    if memory and customer:
        for i, p in enumerate(profiles):
            approved, rejected = memory.lookup(customer, schema.name, p.name)
            for t in rejected:
                if t in names:
                    S[i, names.index(t)] = 0.0
            if approved == "NONE":
                S[i, :] = 0.0
                origin[i], reasons[i] = "memory", "ignored last time for this customer"
            elif approved in names:
                S[i, names.index(approved)] = 1.5
                origin[i], reasons[i] = "memory", "approved last time for this customer"

    # 2) one LLM call for the columns the cheap signals could not settle
    if cfg.llm:
        items = []
        for i, p in enumerate(profiles):
            if origin[i] == "memory":
                continue
            order = np.argsort(-S[i])
            top, second = S[i, order[0]], S[i, order[1]] if m > 1 else 0.0
            if top < cfg.llm_floor or top - second < cfg.llm_margin:
                items.append({"source": p.name, "evidence": p.serialize(mask=cfg.mask_pii), "candidates": [names[j] for j in order[:5]]})
        if items:
            try:
                decisions, usage = rerank(schema, items, cfg.llm)
                stats.update(llm_calls=1, llm_columns=len(items), llm_usage=usage)
            except Exception as exc:  # network/model failure must never break an import
                decisions, stats["llm_error"] = [], str(exc)[:200]
            by_src = {p.name: i for i, p in enumerate(profiles)}
            for d in decisions:
                i = by_src[d.source]
                conf = max(0.0, min(1.0, d.confidence))
                if d.target == "NONE":
                    S[i, :] *= 1 - 0.5 * conf
                else:
                    j = names.index(d.target)
                    S[i, j] = min(1.0, S[i, j] + 0.3 * conf)
                    llm_agree[i] = conf
                origin[i], reasons[i] = "llm", d.reason

    # 3) global assignment: each target field gets at most one source column
    chosen = _assign(S, cfg.none_threshold, cfg.assignment)

    mappings: list[Mapping] = []
    for i, p in enumerate(profiles):
        row = S[i]
        order = list(np.argsort(-row))
        cands = [(names[j], round(float(row[j]), 3)) for j in order[:5]]
        j = chosen[i]
        if j is None:
            best = int(order[0])
            score = float(min(row[best], 1.0))
            margin = cfg.none_threshold - score
            x = featurize(score, margin, sm.lexical[i, best], sm.value[i, best], True, origin[i] == "memory")
            mp = Mapping(p.name, i, [], score, candidates=cands, origin=origin[i], relation="NONE",
                         reason=reasons[i] or f"no field scored above {cfg.none_threshold:.2f}")
        else:
            others = [row[k] for k in range(m) if k != j]
            score = float(min(row[j], 1.0))
            margin = score - (max(others) if others else 0.0)
            x = featurize(score, margin, sm.lexical[i, j], sm.value[i, j], False, origin[i] == "memory", llm_agree[i])
            mp = Mapping(p.name, i, [names[j]], score, candidates=cands, origin=origin[i],
                         reason=reasons[i] or _explain(sm, i, j))
        mp.evidence = {"lexical": round(float(sm.lexical[i, mp_j(mp, names, order)]), 3),
                       "semantic": round(float(sm.semantic[i, mp_j(mp, names, order)]), 3),
                       "value": round(float(sm.value[i, mp_j(mp, names, order)]), 3)}
        mp.probability = calibrator.probability(x)
        if origin[i] == "memory":  # a human approved exactly this for this customer before
            mp.probability = max(mp.probability, 0.99)
        mappings.append(mp)

    # explain NONE decisions in reviewer language: "taken by" beats "scored below a threshold"
    holder = {t: mp.source for mp in mappings for t in mp.targets}
    for mp in mappings:
        if mp.is_none and mp.origin == "signals" and mp.candidates:
            best, sc = mp.candidates[0]
            if sc >= cfg.none_threshold and best in holder:
                mp.reason = f"closest field, {best.replace('_', ' ')}, already comes from '{holder[best]}'"
            else:
                mp.reason = f"no field fits well (closest: {best.replace('_', ' ')}, {sc:.2f})"

    # 4) templates for 1:N splits the 1:1 assignment cannot express
    if cfg.templates:
        _apply_templates(mappings, profiles, schema)

    for mp in mappings:
        mp.route = calibrator.route(mp.probability)
    cards = [_card(mp) for mp in mappings]
    return mappings, cards, stats


def mp_j(mp: Mapping, names: list[str], order) -> int:
    return names.index(mp.targets[0]) if mp.targets else int(order[0])


def _explain(sm: ScoreMatrix, i: int, j: int) -> str:
    parts = []
    if sm.lexical[i, j] >= 0.8:
        parts.append("header matches")
    elif sm.lexical[i, j] >= 0.55:
        parts.append("header partly matches")
    if sm.value[i, j] >= 0.9:
        parts.append("values fit the field type")
    elif sm.value[i, j] < 0.5:
        parts.append("values only partly fit")
    return ", ".join(parts) or "best overall score"


def _apply_templates(mappings: list[Mapping], profiles: list[ColumnProfile], schema: TargetSchema) -> None:
    names = set(schema.names)
    used = {t for mp in mappings for t in mp.targets}
    # "25 MT" in one column -> quantity + unit
    if {"quantity", "unit"} <= names:
        for mp in mappings:
            p = profiles[mp.source_index]
            if p.patterns.get("number_unit", 0) >= 0.8 and mp.target == "quantity" and "unit" not in used:
                mp.targets, mp.relation, mp.transform = ["quantity", "unit"], "1:N", "split_number_unit"
                mp.origin = mp.origin if mp.origin == "memory" else "template"
                mp.reason = "values look like '25 MT' — split into quantity and unit"
                used.add("unit")
    # "Full Name" -> first_name + last_name
    if {"first_name", "last_name"} <= names:
        for mp in mappings:
            others = {t for o in mappings if o is not mp for t in o.targets}
            h = normalize_header(mp.source)
            header_ok = h in NAME_HEADERS or any(h.endswith(" " + n) for n in ("full name", "contact name", "contact person", "person name"))
            samples = profiles[mp.source_index].samples
            two_words = sum(len(str(s).split()) >= 2 for s in samples) / max(1, len(samples))
            if header_ok and two_words >= 0.6 and mp.target in (None, "first_name", "last_name") \
                    and not (others & {"first_name", "last_name"}):
                mp.targets, mp.relation, mp.transform = ["first_name", "last_name"], "1:N", "split_name"
                mp.origin = mp.origin if mp.origin == "memory" else "template"
                mp.reason = "single name column — split into first and last name"
                mp.probability = max(mp.probability, 0.8)
                break


def _card(mp: Mapping) -> FixCard:
    if mp.is_none:
        title = f"Leave out '{mp.source}'"
        detail = mp.reason
    else:
        arrow = " + ".join(mp.targets)
        title = f"'{mp.source}' → {arrow}"
        detail = mp.reason
    status = "auto" if mp.route == "auto" else "pending"
    return FixCard(kind="mapping", title=title, detail=detail, confidence=round(mp.probability, 3), status=status,
                   op={"source": mp.source, "targets": mp.targets, "relation": mp.relation, "transform": mp.transform,
                       "origin": mp.origin, "candidates": mp.candidates, "evidence": mp.evidence})


def unit_constant(mappings: list[Mapping], profiles: list[ColumnProfile], schema: TargetSchema) -> str | None:
    """If no column feeds `unit` but the quantity header says e.g. 'Qty (MT)', return that unit."""
    if "unit" not in schema.names or any("unit" in mp.targets for mp in mappings):
        return None
    for mp in mappings:
        if mp.target == "quantity":
            return unit_hint(mp.source)
    return None
