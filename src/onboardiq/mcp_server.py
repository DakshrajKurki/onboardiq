"""MCP server: lets Claude Desktop, Cursor or any MCP client run a human-approved import as tools.

Run: `onboardiq mcp` (stdio). Claude Desktop config:
  {"mcpServers": {"onboardiq": {"command": "onboardiq", "args": ["mcp"]}}}

The agent proposes, the human (in chat) approves: tools never export without the reviewer seeing the
mapping cards first, and every decision goes through the same ReviewSession audit log as the UI.
"""
from __future__ import annotations

from pathlib import Path

from fastmcp import FastMCP

from .ingest import load_main_table
from .memory import MappingMemory
from .profile import profile_table
from .schema import builtin_schemas, load_schema
from .session import ReviewSession

mcp = FastMCP(
    "OnboardIQ",
    instructions=(
        "Import messy CSV/Excel files into a target schema. Call propose_mapping first, show the user the "
        "mapping cards that need review, apply their decisions with decide, then export. Never export a "
        "file the user has not reviewed."
    ),
)
_SESSIONS: dict[str, ReviewSession] = {}
_MEMORY: MappingMemory | None = None


def _memory() -> MappingMemory:
    global _MEMORY
    if _MEMORY is None:
        _MEMORY = MappingMemory()
    return _MEMORY


def _session(session_id: str) -> ReviewSession:
    if session_id not in _SESSIONS:
        raise ValueError(f"unknown session {session_id}; call propose_mapping first")
    return _SESSIONS[session_id]


def _cards_view(s: ReviewSession) -> list[dict]:
    return [{"card_id": m["card"], "source_column": m["source"], "targets": m["targets"] or ["NONE"],
             "confidence": m["probability"], "route": m["route"], "status": m["status"], "why": m["reason"],
             "alternatives": [c[0] for c in m["candidates"][:3]]} for m in s.state(preview_rows=0)["mappings"]]


@mcp.tool
def list_schemas() -> list[dict]:
    """List the target schemas a file can be imported into, with their fields."""
    out = []
    for name in builtin_schemas():
        sc = load_schema(name)
        out.append({"name": sc.name, "description": sc.description,
                    "fields": [{"name": f.name, "type": f.type, "required": f.required} for f in sc.fields]})
    return out


@mcp.tool
def profile_file(path: str) -> dict:
    """Detect the real table inside a messy spreadsheet and profile each column (types, patterns, samples)."""
    table, tables, cards = load_main_table(Path(path).expanduser())
    return {
        "table": {"name": table.name, "rows": table.shape[0], "cols": table.shape[1], "header_row": table.header_row + 1},
        "other_tables": [t.name for t in tables if t is not table],
        "structure_fixes": [c.title for c in cards],
        "columns": [{"name": p.name, "type": p.inferred_type, "null_rate": round(p.null_rate, 3),
                     "patterns": {k: round(v, 2) for k, v in p.patterns.items() if v >= 0.5}, "samples": p.samples[:4]}
                    for p in profile_table(table)],
    }


@mcp.tool
def propose_mapping(path: str, schema: str, customer: str | None = None) -> dict:
    """Map a file onto a schema. Returns a session id and one card per column with confidence and route
    (auto = safe to apply, review = ask the user, manual = the user must decide)."""
    s = ReviewSession.start(Path(path).expanduser(), schema, customer=customer, memory=_memory())
    _SESSIONS[s.id] = s
    st = s.state(preview_rows=0)
    return {"session_id": s.id, "summary": st["summary"], "cards": _cards_view(s),
            "trace": [e["message"] for e in st["trace"]]}


@mcp.tool
def decide(session_id: str, card_id: str, action: str, targets: list[str] | None = None) -> dict:
    """Apply the user's decision to a card: approve | reject | reset | edit (edit needs `targets`, [] = ignore column)."""
    s = _session(session_id)
    s.decide(card_id, action, targets, actor="mcp-client")
    return {"ok": True, "cards": _cards_view(s)}


@mcp.tool
def undo(session_id: str) -> dict:
    """Undo the last decision in a session."""
    s = _session(session_id)
    return {"undone": s.undo(), "cards": _cards_view(s)}


@mcp.tool
def preview(session_id: str, rows: int = 10) -> dict:
    """Show the first clean rows plus the fixes and validation issues the import will apply."""
    p = _session(session_id).preview(rows)
    return {"columns": p["columns"], "rows": [{k: v["v"] for k, v in r.items()} for r in p["rows"]],
            "fixes": [f"{c['kind']}: {c['title']} {c['detail']}".strip() for c in p["fix_cards"]]}


@mcp.tool
def export(session_id: str, out_path: str, fmt: str = "csv") -> dict:
    """Write the clean output: fmt = csv | parquet | dbt (a zipped dbt project + data contract)."""
    s = _session(session_id)
    data, name, _ = s.export_bytes(fmt)
    out = Path(out_path).expanduser()
    if out.is_dir():
        out = out / name
    out.write_bytes(data)
    return {"written": str(out), "bytes": len(data)}


@mcp.tool
def remember(session_id: str) -> dict:
    """Store the approved/rejected mappings for this customer so their next file maps instantly."""
    s = _session(session_id)
    return {"remembered": s.remember(_memory()), "customer": s.result.customer}


if __name__ == "__main__":
    mcp.run()
