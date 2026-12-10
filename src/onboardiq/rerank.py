"""Single-call LLM reranking for ambiguous columns (OpenAI-compatible: Groq, Ollama, OpenAI...).

Design choices (see README):
  * ONE call per file, only for columns the cheap signals could not settle.
  * Explicit NONE option so the model can say "this column has no home".
  * Fixed system prompt (cache-friendly) and an on-disk result cache keyed by the request.
  * Strict JSON output validated with Pydantic; anything malformed is ignored, never trusted.
"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from pathlib import Path

from pydantic import BaseModel, ValidationError

SYSTEM_PROMPT = """You map columns of a customer's messy spreadsheet to fields of a target schema.
Rules:
- Use the column header, inferred type, value patterns and samples as evidence. Values beat headers.
- Pick exactly one target per column from its candidate list, or NONE if no candidate fits.
- Never invent field names. Prefer NONE over a weak guess.
- Return JSON only: {"decisions":[{"source":"<column>","target":"<field or NONE>","confidence":0.0-1.0,"reason":"<12 words max>"}]}"""


class Decision(BaseModel):
    source: str
    target: str
    confidence: float = 0.5
    reason: str = ""


class Decisions(BaseModel):
    decisions: list[Decision]


class LLMConfig(BaseModel):
    base_url: str = "https://api.groq.com/openai/v1"
    api_key: str | None = None
    model: str = "openai/gpt-oss-20b"
    timeout: float = 60.0
    cache_dir: Path = Path.home() / ".onboardiq" / "cache" / "llm"

    @classmethod
    def from_env(cls) -> "LLMConfig | None":
        key = os.environ.get("ONBOARDIQ_LLM_API_KEY") or os.environ.get("GROQ_API_KEY")
        base = os.environ.get("ONBOARDIQ_LLM_BASE_URL")
        if not key and not base:
            return None  # LLM disabled: deterministic signals only
        cfg = cls(api_key=key or "ollama")
        if base:
            cfg.base_url = base.rstrip("/")
        if os.environ.get("ONBOARDIQ_LLM_MODEL"):
            cfg.model = os.environ["ONBOARDIQ_LLM_MODEL"]
        return cfg


def build_prompt(schema, items: list[dict]) -> str:
    lines = ["TARGET FIELDS:"]
    for f in schema.fields:
        lines.append(f"- {f.name} ({f.type}): {f.description}")
    lines.append("\nCOLUMNS TO DECIDE:")
    for it in items:
        lines.append(f"- column: {it['source']}\n  evidence: {it['evidence']}\n  candidates: {', '.join(it['candidates'])}, NONE")
    return "\n".join(lines)


def rerank(schema, items: list[dict], cfg: LLMConfig) -> tuple[list[Decision], dict]:
    """Return (decisions, usage). Items: [{source, evidence, candidates}]."""
    if not items:
        return [], {}
    user = build_prompt(schema, items)
    key = hashlib.sha256(f"{cfg.model}\n{SYSTEM_PROMPT}\n{user}".encode()).hexdigest()[:24]
    cache_file = cfg.cache_dir / f"{key}.json"
    if cache_file.exists():
        raw = json.loads(cache_file.read_text())
        usage = {"cached": True}
    else:
        body = {
            "model": cfg.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}],
        }
        req = urllib.request.Request(
            f"{cfg.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {cfg.api_key}"},
        )
        with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
            payload = json.loads(resp.read())
        raw = json.loads(payload["choices"][0]["message"]["content"])
        usage = payload.get("usage", {})
        cfg.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(raw))
    try:
        parsed = Decisions.model_validate(raw)
    except ValidationError:
        return [], usage
    allowed = {it["source"]: set(it["candidates"]) | {"NONE"} for it in items}
    # guardrail: drop hallucinated sources/targets
    valid = [d for d in parsed.decisions if d.source in allowed and d.target in allowed[d.source]]
    return valid, usage
