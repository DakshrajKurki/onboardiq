import io
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from onboardiq import server  # noqa: E402
from onboardiq.memory import MappingMemory  # noqa: E402

EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(server, "MEMORY", MappingMemory(":memory:"))
    return TestClient(server.app)


def test_demo_flow_review_undo_export(client):
    st = client.post("/api/demos/stone-export").json()
    sid = st["id"]
    assert st["summary"]["table"]["rows"] > 0
    assert st["trace"] and st["mappings"]
    pending = [m for m in st["mappings"] if m["status"] == "pending"]
    first = st["mappings"][0]
    # edit, then undo
    st2 = client.post(f"/api/imports/{sid}/cards/{first['card']}", json={"action": "edit", "targets": ["port_of_loading"]}).json()
    assert st2["mappings"][0]["targets"] == ["port_of_loading"]
    st3 = client.post(f"/api/imports/{sid}/undo").json()
    assert st3["mappings"][0]["targets"] == first["targets"]
    if pending:
        st4 = client.post(f"/api/imports/{sid}/cards/{pending[0]['card']}", json={"action": "approve"}).json()
        assert any(a["action"] == "approve" for a in st4["audit"])
    prev = client.get(f"/api/imports/{sid}/preview?limit=5").json()
    assert len(prev["rows"]) == 5 and "invoice_date" in prev["columns"]
    csv = client.get(f"/api/imports/{sid}/export?fmt=csv")
    assert csv.status_code == 200 and csv.text.startswith("invoice_no")
    dbt = client.get(f"/api/imports/{sid}/export?fmt=dbt")
    names = zipfile.ZipFile(io.BytesIO(dbt.content)).namelist()
    assert "models/staging/schema.yml" in names and any(n.startswith("contracts/") for n in names)


def test_upload_and_events(client):
    with open(EXAMPLES / "gst_sales_register.csv", "rb") as fh:
        st = client.post("/api/imports", files={"file": ("gst.csv", fh, "text/csv")},
                         data={"schema": "gst_invoice", "customer": "rajasthan-marble"}).json()
    assert st["schema"]["name"] == "gst_invoice"
    with client.stream("GET", f"/api/imports/{st['id']}/events?delay_ms=0") as r:
        body = "".join(r.iter_text())
    assert "event: done" in body and "Profiled" in body


def test_rejects_bad_uploads(client):
    r = client.post("/api/imports", files={"file": ("x.exe", b"MZ", "application/octet-stream")}, data={"schema": "gst_invoice"})
    assert r.status_code == 400
    assert client.get("/api/imports/nope").status_code == 404
