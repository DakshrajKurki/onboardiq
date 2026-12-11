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

from pydantic import BaseModel, Field, ValidationError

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


# Provider presets. Every one speaks the OpenAI chat-completions format.
PROVIDERS: dict[str, dict[str, str]] = {
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-20b", "key_env": "GROQ_API_KEY"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-3.5-flash-lite",
               "key_env": "GEMINI_API_KEY"},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4.1-mini", "key_env": "OPENAI_API_KEY"},
    "ollama": {"base_url": "http://localhost:11434/v1", "model": "qwen2.5:7b-instruct", "key_env": ""},
}
DATA_NOTES = {
    "groq": "Groq's terms bar training on API data; no retention by default.",
    "gemini": "Gemini FREE tier: Google may use prompts to improve its products and humans may read them. "
              "OnboardIQ sends only column names and masked samples, but use a billed key or Ollama for confidential files.",
    "openai": "OpenAI does not train on API data by default.",
    "ollama": "Runs on this computer: nothing leaves it.",
}
KEY_FILE = Path.home() / ".onboardiq" / ".env"  # outside every repo, readable only by you (chmod 600)


def load_key_file(path: Path | None = None) -> None:
    """Put KEY=value lines from ~/.onboardiq/.env into the environment (real env vars win)."""
    path = path or KEY_FILE
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def save_key(provider: str, key: str, path: Path | None = None) -> Path:
    """Store a key in ~/.onboardiq/.env with owner-only permissions."""
    path = path or KEY_FILE
    env = PROVIDERS[provider]["key_env"]
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    lines = [l for l in (path.read_text().splitlines() if path.exists() else [])
             if not l.startswith(f"{env}=") and not l.startswith("ONBOARDIQ_LLM_PROVIDER=")]
    lines += [f"{env}={key.strip()}", f"ONBOARDIQ_LLM_PROVIDER={provider}"]
    path.write_text("\n".join(lines) + "\n")
    os.chmod(path, 0o600)
    return path


def mask_key(key: str | None) -> str:
    if not key:
        return "(none)"
    return f"{key[:4]}…{key[-4:]}" if len(key) > 12 else "****"


class LLMConfig(BaseModel):
    provider: str = "groq"
    base_url: str = PROVIDERS["groq"]["base_url"]
    api_key: str | None = Field(default=None, repr=False)  # never printed, logged or cached
    model: str = PROVIDERS["groq"]["model"]
    timeout: float = 60.0
    cache_dir: Path = Path.home() / ".onboardiq" / "cache" / "llm"

    @classmethod
    def for_provider(cls, provider: str, api_key: str | None = None, model: str | None = None) -> "LLMConfig":
        p = PROVIDERS[provider]
        return cls(provider=provider, base_url=p["base_url"], api_key=api_key or "ollama", model=model or p["model"])

    @classmethod
    def from_env(cls) -> "LLMConfig | None":
        """Pick a provider from env vars / ~/.onboardiq/.env. None = LLM off (deterministic signals only)."""
        load_key_file()
        env = os.environ
        model = env.get("ONBOARDIQ_LLM_MODEL")
        if env.get("ONBOARDIQ_LLM_BASE_URL"):  # any OpenAI-compatible server
            return cls(provider="custom", base_url=env["ONBOARDIQ_LLM_BASE_URL"].rstrip("/"),
                       api_key=env.get("ONBOARDIQ_LLM_API_KEY") or "ollama", model=model or PROVIDERS["groq"]["model"])
        if env.get("GOOGLE_API_KEY") and not env.get("GEMINI_API_KEY"):
            env["GEMINI_API_KEY"] = env["GOOGLE_API_KEY"]
        chosen = env.get("ONBOARDIQ_LLM_PROVIDER", "").lower()
        order = [chosen] if chosen in PROVIDERS else ["groq", "gemini", "openai"]
        for name in order:
            key_env = PROVIDERS[name]["key_env"]
            key = env.get(key_env) if key_env else "ollama"
            if name == "groq":
                key = key or env.get("ONBOARDIQ_LLM_API_KEY")
            if key:
                return cls.for_provider(name, key, model)
        return None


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
        content = (payload["choices"][0]["message"].get("content") or "").strip()
        if content.startswith("```"):  # some providers wrap JSON in a code fence
            content = content.strip("`").removeprefix("json").strip()
        raw = json.loads(content or "{}")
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
