import asyncio

import pytest

from app import mcp_server
from app.llm import OfflineModel
from app.tools import issue_token
from tests.unit.conftest import ISSUER, SECRET


def _call(name, args):
    return asyncio.run(mcp_server.mcp.call_tool(name, args))


def test_mcp_exposes_summary_and_audit_tools():
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert names == {"visit.summary", "audit.list"}


def test_mcp_summary_runs_for_the_verified_clinician(store, settings):
    mcp_server.bind(store, OfflineModel(), settings)
    token = issue_token(SECRET, ISSUER, "DR-ALPHA", ["TEAM-ALPHA"], [])
    assert "summarised" in str(_call("visit.summary", {"token": token, "patient_id": "PT-SYN-001"}))


def test_mcp_rejects_a_bad_token(store, settings):
    mcp_server.bind(store, OfflineModel(), settings)
    with pytest.raises(Exception):
        _call("visit.summary", {"token": "not-a-token", "patient_id": "PT-SYN-001"})
