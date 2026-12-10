"""Freeze real engine output for the sample files so the UI can run as a static demo (no server).

python scripts/export_demo_data.py web/public/demo
Then build the UI with NEXT_PUBLIC_DEMO=1.
"""
import json
import sys
from importlib import resources
from pathlib import Path

from onboardiq.memory import MappingMemory
from onboardiq.server import DEMOS
from onboardiq.session import ReviewSession

out = Path(sys.argv[1] if len(sys.argv) > 1 else "web/public/demo")
out.mkdir(parents=True, exist_ok=True)
index = []
mem = MappingMemory(":memory:")
for demo_id, (fname, schema, customer) in DEMOS.items():
    with resources.as_file(resources.files("onboardiq") / "data" / "demo" / fname) as path:
        s = ReviewSession.start(path, schema, customer=customer, memory=mem)
    s.result.file = fname
    s.id = demo_id
    state = s.state(preview_rows=60)
    (out / f"{demo_id}.json").write_text(json.dumps({"state": state, "preview": s.preview(120)}, default=str))
    for fmt in ("csv", "dbt"):
        data, name, _ = s.export_bytes(fmt)
        (out / f"{demo_id}_{fmt}{'.zip' if fmt == 'dbt' else '.csv'}").write_bytes(data)
    index.append({"id": demo_id, "file": fname, "schema": schema, "customer": customer})
from onboardiq.schema import builtin_schemas, load_schema  # noqa: E402

(out / "index.json").write_text(json.dumps({
    "demos": index,
    "schemas": [{"name": n, "description": load_schema(n).description,
                 "fields": [f.model_dump() for f in load_schema(n).fields]} for n in builtin_schemas()],
}))
print("wrote", sorted(p.name for p in out.iterdir()))
