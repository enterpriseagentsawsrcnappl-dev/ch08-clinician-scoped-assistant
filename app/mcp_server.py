"""MCP server for the clinician-scoped assistant (Model Context Protocol, FastMCP).

Run over stdio for an MCP client:  python -m app.mcp_server
Every tool takes the clinician's bearer token and verifies it first. Nothing here widens access: the same
check_access and audit path as the REST API is used.
"""

from __future__ import annotations

import time
from typing import Any

from mcp.server.fastmcp import FastMCP

from app import tools as clinic_tools
from app.agent import SummaryAgent
from app.config import Settings, get_settings
from app.llm import SummaryModel, build_model
from app.store import Store, build_store

mcp = FastMCP("clinician-scoped-assistant")
_ctx: dict[str, Any] = {}


def bind(store: Store, model: SummaryModel, settings: Settings) -> None:
    _ctx.update(store=store, model=model, settings=settings)


def _ensure() -> None:
    if "store" not in _ctx:
        settings = get_settings()
        bind(build_store(settings.database_url), build_model(settings), settings)


def _identity(token: str) -> clinic_tools.Identity:
    _ensure()
    s = _ctx["settings"]
    return clinic_tools.verify_token(s.token_secret, s.token_issuer, token)


@mcp.tool(name="visit.summary")
def visit_summary(token: str, patient_id: str) -> dict[str, Any]:
    """Summarise a patient's visit notes for the clinician in the token, if on the care team."""
    identity = _identity(token)
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result = SummaryAgent(_ctx["store"], _ctx["model"], _ctx["settings"]).summarise(identity, patient_id, "visit_summary", at)
    return {"status": result.status, "summary": result.summary, "reason": result.reason, "trace": result.trace}


@mcp.tool(name="audit.list")
def audit_list(token: str) -> list[dict[str, Any]]:
    """The audit entries the token may see: its own, or all for the privacy officer group."""
    identity = _identity(token)
    entries = _ctx["store"].list("audit")
    if "privacy-officer" in identity.groups:
        return entries
    return [e for e in entries if e["clinician_id"] == identity.clinician_id]


if __name__ == "__main__":
    mcp.run()
