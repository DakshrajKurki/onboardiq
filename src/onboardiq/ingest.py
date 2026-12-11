"""Read messy CSV/Excel files and recover the real table(s) inside them.

Heuristic structure detection (no model needed):
  * split a sheet into blocks on blank rows and blank columns (multi-table sheets)
  * score candidate header rows, merge multi-row (grouped) headers
  * drop title blocks, totals rows, footer notes, repeated headers and blank rows
Every structural decision is emitted as a FixCard so a human can see it.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .cards import FixCard
from .validators import VALIDATORS, parse_amount, parse_date

Grid = list[list[str | None]]

_TOTAL_RE = re.compile(r"^\s*(grand\s*|sub[\s-]*|net\s*)?total(s)?\b|^\s*(kul|jod)\b|^\s*सकल", re.I)


@dataclass
class Table:
    name: str
    header: list[str]
    rows: list[list[str | None]]
    header_row: int  # 0-based row index of the (last) header row in the sheet
    first_row: int
    last_row: int
    first_col: int
    last_col: int
    cards: list[FixCard] = field(default_factory=list)

    @property
    def shape(self) -> tuple[int, int]:
        return len(self.rows), len(self.header)

    def column(self, j: int) -> list[str | None]:
        return [r[j] for r in self.rows]

    def to_polars(self):
        import polars as pl

        return pl.DataFrame({h: self.column(j) for j, h in enumerate(self.header)}, schema={h: pl.Utf8 for h in self.header})


# ---------------------------------------------------------------- readers

def _cell_to_str(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    s = str(v).strip()
    return s or None


def read_grid(path: str | Path, sheet: str | int | None = None) -> dict[str, Grid]:
    """Return {sheet_name: grid of strings}. CSV files yield one sheet."""
    path = Path(path)
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        import openpyxl

        wb = openpyxl.load_workbook(path, data_only=True)
        out = {}
        sheets = wb.worksheets if sheet is None else [wb[sheet] if isinstance(sheet, str) else wb.worksheets[sheet]]
        for ws in sheets:
            grid: Grid = [[_cell_to_str(c) for c in row] for row in ws.iter_rows(values_only=True)]
            for rng in ws.merged_cells.ranges:  # fill merged ranges with their top-left value
                top = grid[rng.min_row - 1][rng.min_col - 1] if rng.min_row - 1 < len(grid) else None
                for r in range(rng.min_row - 1, min(rng.max_row, len(grid))):
                    for c in range(rng.min_col - 1, min(rng.max_col, len(grid[r]))):
                        grid[r][c] = top
            out[ws.title] = _rectangular(grid)
        return out
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    return {path.stem: _rectangular([[(c.strip() or None) for c in r] for r in rows])}


def _rectangular(grid: Grid) -> Grid:
    width = max((len(r) for r in grid), default=0)
    return [list(r) + [None] * (width - len(r)) for r in grid]


# ---------------------------------------------------------------- cell typing

def _datalike(v: str | None) -> bool:
    """True for values that are clearly data, not header text (numbers, dates, IDs, amounts)."""
    if v is None:
        return False
    s = str(v)
    if parse_amount(s) is not None or parse_date(s) is not None:
        return True
    if any(VALIDATORS[k](s) for k in ("gstin", "pan", "email", "phone_in", "number_unit")):
        return True
    return bool(re.search(r"\d", s)) and len(re.sub(r"\D", "", s)) >= len(s) * 0.5


def _textlike(v: str | None) -> bool:
    return v is not None and not _datalike(v) and bool(re.search(r"[A-Za-zऀ-ॿ]", v))


# ---------------------------------------------------------------- block splitting

def _row_empty(row) -> bool:
    return all(c is None for c in row)


def _split_rows(grid: Grid) -> list[tuple[int, int]]:
    blocks, start = [], None
    for i, row in enumerate(grid):
        if _row_empty(row):
            if start is not None:
                blocks.append((start, i - 1))
                start = None
        elif start is None:
            start = i
    if start is not None:
        blocks.append((start, len(grid) - 1))
    return blocks


def _split_cols(grid: Grid, r0: int, r1: int) -> list[tuple[int, int]]:
    width = len(grid[0]) if grid else 0
    used = [any(grid[r][c] is not None for r in range(r0, r1 + 1)) for c in range(width)]
    spans, start = [], None
    for c, u in enumerate(used + [False]):
        if u and start is None:
            start = c
        elif not u and start is not None:
            spans.append((start, c - 1))
            start = None
    # only treat a blank column as a table separator when both sides are >= 2 columns wide
    merged: list[tuple[int, int]] = []
    for s in spans:
        if merged and ((s[1] - s[0] < 1) or (merged[-1][1] - merged[-1][0] < 1)):
            merged[-1] = (merged[-1][0], s[1])
        else:
            merged.append(s)
    return merged


# ---------------------------------------------------------------- header detection

def _header_score(rows: Grid, i: int) -> float:
    row = rows[i]
    cells = [c for c in row if c is not None]
    if not cells:
        return -1.0
    width = len(row)
    nonempty = len(cells) / width
    text = sum(_textlike(c) for c in cells) / len(cells)
    unique = len({c.lower() for c in cells}) / len(cells)
    below = rows[i + 1 : i + 6]
    if not below:
        return nonempty * 0.3 + text * 0.4
    contrast_hits = cols = 0
    for j in range(width):
        col_below = [r[j] for r in below if r[j] is not None]
        if not col_below:
            continue
        cols += 1
        below_data = sum(_datalike(v) for v in col_below) / len(col_below)
        if row[j] is not None and _textlike(row[j]) and below_data >= 0.6:
            contrast_hits += 1
    contrast = contrast_hits / cols if cols else 0.0
    below_text = sum(_textlike(c) for r in below for c in r if c is not None) / max(
        1, sum(1 for r in below for c in r if c is not None))
    return nonempty * 0.25 + text * 0.3 + unique * 0.15 + contrast * 0.3 - (0.1 if below_text > 0.9 and text > 0.9 and i == 0 and len(rows) < 3 else 0)


def _dedupe(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        key = n.lower()
        if key in seen:
            seen[key] += 1
            out.append(f"{n}_{seen[key]}")
        else:
            seen[key] = 1
            out.append(n)
    return out


def _forward_fill(row: list[str | None]) -> list[str | None]:
    out, last = [], None
    for c in row:
        last = c if c is not None else last
        out.append(last)
    return out


def _build_table(name: str, grid: Grid, r0: int, r1: int, c0: int, c1: int) -> Table | None:
    rows = [grid[r][c0 : c1 + 1] for r in range(r0, r1 + 1)]
    if len(rows) < 2 or c1 - c0 < 1:
        return None
    cards: list[FixCard] = []
    limit = min(len(rows) - 1, 10)
    scores = [_header_score(rows, i) for i in range(limit)]
    h = max(range(len(scores)), key=lambda i: (scores[i], -i))
    header_cells = list(rows[h])

    # Multi-row (grouped) header: a sparse/merged text row directly above the header row.
    title_rows = list(range(h))
    if h >= 1:
        above = rows[h - 1]
        above_cells = [c for c in above if c is not None]
        n_header = len([c for c in header_cells if c])
        is_group_row = (
            len(set(above_cells)) >= 2
            and all(_textlike(c) for c in above_cells)
            and (len(above_cells) < n_header or len(set(above_cells)) < len(above_cells))
        )
        if is_group_row:
            # xlsx merged cells are already filled (adjacent repeats); CSV leaves blanks -> forward fill
            already_filled = any(a is not None and a == b for a, b in zip(above, above[1:]))
            filled = list(above) if already_filled else _forward_fill(above)
            merged = []
            for g, s in zip(filled, header_cells):
                if g and s and g.lower() != s.lower():
                    merged.append(f"{g} {s}")
                else:
                    merged.append(s or g)
            cards.append(FixCard(kind="structure", status="auto", confidence=0.8,
                                 title=f"Merged 2-row header (rows {r0 + h} and {r0 + h + 1})",
                                 detail="A group-label row sat above the column names; labels were combined.",
                                 before=[c or "" for c in header_cells[:4]], after=[m or "" for m in merged[:4]]))
            header_cells = merged
            title_rows = list(range(h - 1))
    if title_rows:
        text = " / ".join(c for i in title_rows for c in rows[i] if c)
        cards.append(FixCard(kind="structure", status="auto", confidence=0.9,
                             title=f"Skipped {len(title_rows)} title row(s) above the table",
                             detail=text[:200], before=[text[:80]]))

    # a row number in the header's first cell (a pandas index column) is not a column name
    if header_cells and header_cells[0] and re.fullmatch(r"\d+", str(header_cells[0]).strip()) and len(rows) > h + 1 \
            and str(rows[h + 1][0] or "").strip() == str(int(header_cells[0]) + 1):
        header_cells[0] = "index"
    header = _dedupe([(c or f"column_{j + 1}").strip() for j, c in enumerate(header_cells)])
    norm_header = [c.lower() for c in header]
    data, dropped_totals, dropped_notes, dropped_repeat = [], [], [], 0
    body = rows[h + 1 :]
    for k, row in enumerate(body):
        if _row_empty(row):
            continue
        firsts = [c for c in row if c is not None][:3]
        if any(_TOTAL_RE.search(c) for c in firsts if isinstance(c, str)):
            dropped_totals.append(" | ".join(c for c in row if c)[:80])
            continue
        if [((c or "").lower()) for c in row] == norm_header:
            dropped_repeat += 1
            continue
        nonempty = sum(c is not None for c in row)
        trailing = all(sum(c is not None for c in r) <= 1 for r in body[k:] if not _row_empty(r))
        if nonempty == 1 and len(header) > 2 and trailing:
            dropped_notes.append(next(c for c in row if c)[:80])
            continue
        data.append(list(row))
    if dropped_totals:
        cards.append(FixCard(kind="structure", status="auto", confidence=0.95, affected_rows=len(dropped_totals),
                             title=f"Removed {len(dropped_totals)} totals row(s)", before=dropped_totals[:3]))
    if dropped_notes:
        cards.append(FixCard(kind="structure", status="auto", confidence=0.85, affected_rows=len(dropped_notes),
                             title=f"Removed {len(dropped_notes)} footer note row(s)", before=dropped_notes[:3]))
    if dropped_repeat:
        cards.append(FixCard(kind="structure", status="auto", confidence=0.95, affected_rows=dropped_repeat,
                             title=f"Removed {dropped_repeat} repeated header row(s)"))
    if not data:
        return None
    # drop columns that are entirely empty
    keep = [j for j in range(len(header)) if any(r[j] is not None for r in data) or not header[j].startswith("column_")]
    if len(keep) < len(header):
        header = [header[j] for j in keep]
        data = [[r[j] for j in keep] for r in data]
    return Table(name=name, header=header, rows=data, header_row=r0 + h, first_row=r0, last_row=r1,
                 first_col=c0, last_col=c1, cards=cards)


def _looks_like_continuation(grid: Grid, prev: tuple[int, int], block: tuple[int, int], c0: int, c1: int) -> bool:
    """A block after a blank row that has no header of its own continues the previous table."""
    first = grid[block[0]][c0 : c1 + 1]
    cells = [c for c in first if c is not None]
    if not cells:
        return False
    if any(_TOTAL_RE.search(str(c)) for c in cells[:3]):
        return True
    if len(cells) < 0.6 * (c1 - c0 + 1):
        return False

    def signature(row):
        return ["-" if c is None else ("d" if _datalike(c) else "t") for c in row]

    # Same per-column type pattern as the previous block's last data row -> same table, just a blank row between.
    last = grid[prev[1]][c0 : c1 + 1]
    a, b = signature(first), signature(last)
    agree = sum(x == y for x, y in zip(a, b) if x != "-" or y != "-") / max(1, sum(1 for x, y in zip(a, b) if x != "-" or y != "-"))
    has_data = "d" in a
    return has_data and agree >= 0.8


def _split_by_shape(grid: Grid, r0: int, r1: int, c0: int, c1: int, run: int = 5) -> list[tuple[int, int]]:
    """Split a block where a different table starts with no blank row in between.

    Real exports do this: a sales list, then a stock list in the first two columns, then the sales list
    again with its columns in another order. A new segment starts when `run` consecutive rows use a
    clearly different set of columns (Jaccard distance > 0.5) AND either add columns the current segment
    never uses or put a different kind of value (text vs data) in the columns they share. Rows that are
    merely sparse (optional cells left empty) keep their column types, so they never split a table.
    """
    width = c1 - c0 + 1
    occ = [[grid[r][c] is not None for c in range(c0, c1 + 1)] for r in range(r0, r1 + 1)]
    def k(v):  # coarse value kind; product codes like "JNE3826" count as text, not data
        if v is None:
            return "-"
        if parse_date(v) is not None:
            return "date"
        return "num" if parse_amount(v) is not None else "text"

    kind = [[k(grid[r][c]) for c in range(c0, c1 + 1)] for r in range(r0, r1 + 1)]
    n = len(occ)
    if n < 3 * run:
        return [(r0, r1)]
    cuts, seg_start = [], 0
    used = [0] * width
    kinds: list[dict[str, int]] = [{} for _ in range(width)]
    rows_in_seg = 0

    def typical() -> set[int]:
        return {j for j in range(width) if rows_in_seg and used[j] / rows_in_seg >= 0.3}

    def differs(i: int, t: set[int]) -> bool:
        row = {j for j in range(width) if occ[i][j]}
        if not row or not t:
            return False
        if 1 - len(row & t) / len(row | t) <= 0.5:
            return False
        if row - t:
            return True
        # same or fewer columns: only a split if the shared columns now hold a different kind of value
        flips = sum(1 for j in row & t if kinds[j] and kind[i][j] != max(kinds[j], key=kinds[j].get))
        return flips >= max(1, len(row & t) // 2)

    i = 0
    while i < n:
        if rows_in_seg >= run and i + run <= n:
            t = typical()
            if all(differs(k, t) for k in range(i, i + run)):
                cuts.append(i)
                used, kinds, rows_in_seg = [0] * width, [{} for _ in range(width)], 0
        for j in range(width):
            if occ[i][j]:
                used[j] += 1
                kinds[j][kind[i][j]] = kinds[j].get(kind[i][j], 0) + 1
        rows_in_seg += 1
        i += 1
    if not cuts:
        return [(r0, r1)]
    bounds = [0, *cuts, n]  # a new table's header row is itself the first "different" row, so it opens the segment
    return [(r0 + a, r0 + b - 1) for a, b in zip(bounds, bounds[1:])]


def detect_tables(grid: Grid, sheet_name: str = "sheet") -> tuple[list[Table], list[FixCard]]:
    cards: list[FixCard] = []
    blocks = _split_rows(grid)
    # glue blocks separated only by stray blank rows
    glued: list[tuple[int, int]] = []
    for b in blocks:
        if glued:
            spans = _split_cols(grid, glued[-1][0], glued[-1][1])
            c0, c1 = max(spans, key=lambda s: s[1] - s[0]) if spans else (0, 0)
            prev_rows = glued[-1][1] - glued[-1][0] + 1
            if prev_rows >= 2 and _looks_like_continuation(grid, glued[-1], b, c0, c1):
                glued[-1] = (glued[-1][0], b[1])
                continue
        glued.append(b)
    tables: list[Table] = []
    title_text = []
    for r0, r1 in glued:
        spans = _split_cols(grid, r0, r1)
        for c0, c1 in spans:
            block_rows = [grid[r][c0 : c1 + 1] for r in range(r0, r1 + 1)]
            max_cells = max(sum(c is not None for c in row) for row in block_rows)
            if max_cells <= 1:
                title_text.extend(c for row in block_rows for c in row if c)
                continue
            for s0, s1 in _split_by_shape(grid, r0, r1, c0, c1):
                t = _build_table(f"{sheet_name}!T{len(tables) + 1}", grid, s0, s1, c0, c1)
                if t:
                    tables.append(t)
    if title_text:
        cards.append(FixCard(kind="structure", status="auto", confidence=0.9,
                             title=f"Ignored {len(title_text)} title/note line(s) outside the table",
                             before=[t[:80] for t in title_text[:3]]))
    if len(tables) > 1:
        cards.append(FixCard(kind="structure", status="pending", confidence=0.7,
                             title=f"Found {len(tables)} tables on '{sheet_name}'",
                             detail="Using the largest table. Pick another if it is the wrong one.",
                             before=[f"{t.name}: {t.shape[0]}x{t.shape[1]}, cols {t.header[:3]}" for t in tables]))
    return tables, cards


def load_main_table(path: str | Path, sheet: str | int | None = None) -> tuple[Table, list[Table], list[FixCard]]:
    """Read a file and return (main_table, all_tables, sheet-level cards)."""
    all_tables: list[Table] = []
    cards: list[FixCard] = []
    for name, grid in read_grid(path, sheet).items():
        ts, cs = detect_tables(grid, name)
        all_tables.extend(ts)
        cards.extend(cs)
    if not all_tables:
        raise ValueError(f"No table found in {path}")
    main = max(all_tables, key=lambda t: t.shape[0] * t.shape[1])
    return main, all_tables, cards + main.cards
