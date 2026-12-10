import io
import json

from onboardiq import load_schema
from onboardiq.mapper import MapConfig, map_columns
from onboardiq.profile import profile_column
from onboardiq.rerank import LLMConfig


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_llm_rerank_applies_valid_decisions_and_drops_hallucinations(monkeypatch, tmp_path):
    schema = load_schema("gst_invoice")
    profiles = [
        profile_column("Debtor", 0, ["Patel Interiors", "Kumar Builders", "Arihant Infra"] * 5),
        profile_column("Particulars", 1, ["Being goods sold", "Sale of marble"] * 5),
    ]
    reply = {"decisions": [
        {"source": "Debtor", "target": "customer_name", "confidence": 0.95, "reason": "debtor = who owes = customer"},
        {"source": "Particulars", "target": "made_up_field", "confidence": 0.9, "reason": "hallucinated"},
        {"source": "Ghost", "target": "invoice_no", "confidence": 0.9, "reason": "not a real column"},
    ]}
    calls = []

    def fake_urlopen(req, timeout=0):
        calls.append(json.loads(req.data))
        return FakeResponse(json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}],
                                        "usage": {"total_tokens": 321}}).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    cfg = MapConfig(llm=LLMConfig(api_key="x", cache_dir=tmp_path))
    mappings, cards, stats = map_columns(profiles, schema, cfg)
    assert len(calls) == 1  # one call per file
    assert stats["llm_calls"] == 1
    by = {m.source: m for m in mappings}
    assert by["Debtor"].targets == ["customer_name"] and by["Debtor"].origin == "llm"
    assert by["Particulars"].origin != "llm"  # hallucinated target ignored
    # second run is served from the on-disk cache, no network
    map_columns(profiles, schema, cfg)
    assert len(calls) == 1
