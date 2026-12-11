"""HTTP API for the review UI: upload → review cards → export. Run with `onboardiq serve`."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections import OrderedDict
from importlib import resources
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .mapper import MapConfig
from .memory import MappingMemory
from .rerank import LLMConfig
from .schema import builtin_schemas, load_schema
from .session import ReviewSession

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_SESSIONS = 64
DEMO_DIR = resources.files("onboardiq") / "data" / "demo"
DEMOS = {
    "stone-export": ("shree_stone_export_register.xlsx", "export_manifest", "shree-stone"),
    "grouped-header-export": ("export_register_grouped_header.xlsx", "export_manifest", "shree-stone"),
    "marble-gst": ("rajasthan_marble_gst_register.csv", "gst_invoice", "rajasthan-marble"),
    "crm-contacts": ("crm_contacts_export.xlsx", "crm_contacts", "acme-crm"),
}

app = FastAPI(title="OnboardIQ", version=__version__,
              description="Messy spreadsheet → clean target schema, with a human approving each fix.")
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("ONBOARDIQ_CORS", "http://localhost:3000").split(","),
                   allow_methods=["*"], allow_headers=["*"])

SESSIONS: "OrderedDict[str, ReviewSession]" = OrderedDict()
MEMORY = MappingMemory(os.environ.get("ONBOARDIQ_MEMORY_DB") or None)


def _cfg(llm: bool, llm_key: str | None) -> MapConfig:
    llm_cfg = None
    if llm_key:  # bring-your-own-key: used for this request only, never stored or logged
        k = llm_key.strip()
        provider = "gemini" if k.startswith("AIza") else "openai" if k.startswith("sk-") else "groq"
        llm_cfg = LLMConfig.for_provider(provider, k)
    elif llm:
        llm_cfg = LLMConfig.from_env()
    return MapConfig(llm=llm_cfg)


def _store(s: ReviewSession) -> ReviewSession:
    SESSIONS[s.id] = s
    while len(SESSIONS) > MAX_SESSIONS:
        SESSIONS.popitem(last=False)
    return s


def _get(session_id: str) -> ReviewSession:
    s = SESSIONS.get(session_id)
    if not s:
        raise HTTPException(404, "import session not found (sessions are kept in memory; start again)")
    return s


@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__, "llm_configured": LLMConfig.from_env() is not None}


@app.get("/api/schemas")
def schemas():
    out = []
    for name in builtin_schemas():
        s = load_schema(name)
        out.append({"name": s.name, "description": s.description, "fields": [f.model_dump() for f in s.fields]})
    return out


@app.get("/api/demos")
def demos():
    return [{"id": k, "file": v[0], "schema": v[1], "customer": v[2]} for k, v in DEMOS.items()]


@app.post("/api/demos/{demo_id}")
def start_demo(demo_id: str, llm: bool = False):
    if demo_id not in DEMOS:
        raise HTTPException(404, "unknown demo")
    fname, schema, customer = DEMOS[demo_id]
    with resources.as_file(DEMO_DIR / fname) as path:
        s = ReviewSession.start(path, schema, customer=customer, cfg=_cfg(llm, None), memory=MEMORY)
    s.result.file = fname
    return _store(s).state()


@app.post("/api/imports")
async def start_import(file: UploadFile = File(...), target_schema: str = Form("export_manifest", alias="schema"),
                       customer: str | None = Form(None), llm: bool = Form(False), llm_key: str | None = Form(None)):
    schema = target_schema
    if schema not in builtin_schemas():
        raise HTTPException(400, f"unknown schema {schema}")
    suffix = Path(file.filename or "upload.csv").suffix.lower()
    if suffix not in {".csv", ".tsv", ".txt", ".xlsx", ".xlsm"}:
        raise HTTPException(400, "upload a .csv or .xlsx file")
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "file too large for the demo server (15 MB)")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"upload{suffix}"
        path.write_bytes(data)
        try:
            s = ReviewSession.start(path, schema, customer=customer or None, cfg=_cfg(llm, llm_key), memory=MEMORY)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    s.result.file = file.filename or path.name
    return _store(s).state()


@app.get("/api/imports/{session_id}")
def get_import(session_id: str):
    return _get(session_id).state()


class Decision(BaseModel):
    action: str  # approve | reject | reset | edit
    targets: list[str] | None = None


@app.post("/api/imports/{session_id}/cards/{card_id}")
def decide(session_id: str, card_id: str, d: Decision):
    s = _get(session_id)
    try:
        s.decide(card_id, d.action, d.targets)
    except KeyError as exc:
        raise HTTPException(404, f"card {card_id} not found") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return s.state()


@app.post("/api/imports/{session_id}/approve-all")
def approve_all(session_id: str, min_probability: float = 0.0):
    s = _get(session_id)
    s.approve_all(min_probability)
    return s.state()


@app.post("/api/imports/{session_id}/undo")
def undo(session_id: str):
    s = _get(session_id)
    if not s.undo():
        raise HTTPException(409, "nothing to undo")
    return s.state()


@app.post("/api/imports/{session_id}/table/{index}")
def select_table(session_id: str, index: int):
    s = _get(session_id)
    if not 0 <= index < len(s.result.tables):
        raise HTTPException(400, "no such table")
    s.select_table(index, memory=MEMORY)
    return s.state()


@app.post("/api/imports/{session_id}/remember")
def remember(session_id: str):
    s = _get(session_id)
    return {"remembered": s.remember(MEMORY), "customer": s.result.customer}


@app.get("/api/imports/{session_id}/preview")
def preview(session_id: str, limit: int = 120):
    return _get(session_id).preview(min(limit, 1000))


@app.get("/api/imports/{session_id}/export")
def export(session_id: str, fmt: str = "csv"):
    s = _get(session_id)
    try:
        data, name, mime = s.export_bytes(fmt)
    except ValueError as exc:
        raise HTTPException(400, f"unknown format {fmt}") from exc
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/imports/{session_id}/events")
async def events(session_id: str, delay_ms: int = 140):
    """Server-sent events: replay the agent trace step by step for the live log."""
    s = _get(session_id)

    async def gen():
        for ev in s.trace:
            yield f"data: {json.dumps(ev)}\n\n"
            await asyncio.sleep(max(0, min(delay_ms, 1000)) / 1000)
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------------- static UI (Next.js export)
_WEB = Path(os.environ.get("ONBOARDIQ_WEB_DIR", str(resources.files("onboardiq") / "web")))
if (_WEB / "index.html").exists():
    app.mount("/", StaticFiles(directory=_WEB, html=True), name="web")
else:
    @app.get("/")
    def root():
        return {"service": "OnboardIQ API", "docs": "/docs", "ui": "build web/ and copy out/ to src/onboardiq/web"}

