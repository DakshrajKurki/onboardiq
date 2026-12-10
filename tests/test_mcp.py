import asyncio
import json
from pathlib import Path

import pytest

pytest.importorskip("fastmcp")
from fastmcp import Client  # noqa: E402

from onboardiq import mcp_server  # noqa: E402
from onboardiq.memory import MappingMemory  # noqa: E402

EXAMPLE = str(Path(__file__).parent.parent / "examples" / "export_register_titles_totals.xlsx")


def _data(result):
    if getattr(result, "data", None) is not None:
        return result.data
    return json.loads(result.content[0].text)


def test_mcp_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "_MEMORY", MappingMemory(":memory:"))

    async def run():
        async with Client(mcp_server.mcp) as c:
            names = {t.name for t in await c.list_tools()}
            assert {"propose_mapping", "decide", "export", "profile_file"} <= names
            prof = _data(await c.call_tool("profile_file", {"path": EXAMPLE}))
            assert prof["table"]["rows"] > 100
            prop = _data(await c.call_tool("propose_mapping", {"path": EXAMPLE, "schema": "export_manifest", "customer": "ss"}))
            sid = prop["session_id"]
            card = prop["cards"][0]["card_id"]
            _data(await c.call_tool("decide", {"session_id": sid, "card_id": card, "action": "approve"}))
            out = _data(await c.call_tool("export", {"session_id": sid, "out_path": str(tmp_path), "fmt": "dbt"}))
            assert Path(out["written"]).exists()

    asyncio.run(run())
