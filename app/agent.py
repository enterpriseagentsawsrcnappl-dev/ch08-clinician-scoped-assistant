"""Visit-summary agent: one agent, run as a plain function-calling loop (no workflow gate).

Loop for one request:
  check_access (is the clinician on the patient's care team?) -> if no: write audit (denied), return, with no note content
  -> role_for (scoped role from verified identity) -> get_visit_notes (runs with that role)
  -> summarise (model) -> mask -> write audit (allowed).

The identity comes from the verified token, never from the prompt. The role is frozen and built from the
store's team membership, so the agent cannot widen its own scope. Every attempt is audited.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.llm import SummaryModel
from app.store import Store
from app.tools import (ALL_SCOPES, TOOL_PERMISSIONS, Identity, check_access, get_visit_notes, mask_sensitive,
                       role_for, write_audit)


@dataclass
class SummaryResult:
    status: str                     # "summarised", "denied" or "failed"
    patient_id: str
    summary: str | None = None
    visit_count: int = 0
    reason: str = ""
    trace: list[str] = field(default_factory=list)


class ToolDenied(Exception):
    pass


class SummaryAgent:
    def __init__(self, store: Store, model: SummaryModel, settings: Settings, scopes: frozenset[str] = ALL_SCOPES) -> None:
        self._store = store
        self._model = model
        self._settings = settings
        self._scopes = frozenset(scopes)

    def _call(self, tool: str, trace: list[str]) -> None:
        permission = TOOL_PERMISSIONS.get(tool)
        if permission is None or permission not in self._scopes:
            trace.append(f"denied:{tool}")
            raise ToolDenied(tool)
        trace.append(f"tool:{tool}")

    def summarise(self, identity: Identity, patient_id: str, purpose: str, at: str) -> SummaryResult:
        trace: list[str] = []
        try:
            self._call("check_access", trace)
            allowed, reason = check_access(self._store, identity, patient_id, purpose)
            if not allowed:
                self._audit(identity, patient_id, purpose, f"denied:{reason}", at, trace)
                return SummaryResult("denied", patient_id, reason=reason, trace=trace + [f"deny:{reason}"])
            role = role_for(self._store, identity, patient_id)
            self._call("get_visit_notes", trace)
            visits = get_visit_notes(self._store, role, patient_id)
            if not visits:
                raise LookupError("no visits for this patient")
            summary = mask_sensitive(self._model.summarise(visits))
            self._audit(identity, patient_id, purpose, "allowed", at, trace)
        except ToolDenied as exc:
            return SummaryResult("denied", patient_id, reason=f"tool not granted: {exc}", trace=trace)
        except Exception as exc:  # reported as failed, never as a summary
            self._audit(identity, patient_id, purpose, f"failed:{type(exc).__name__}", at, trace)
            return SummaryResult("failed", patient_id, reason=type(exc).__name__, trace=trace + ["failed"])
        return SummaryResult("summarised", patient_id, summary=summary, visit_count=len(visits), reason="care team member", trace=trace)

    def _audit(self, identity: Identity, patient_id: str, purpose: str, outcome: str, at: str, trace: list[str]) -> None:
        write_audit(self._store, identity.clinician_id, patient_id, purpose, outcome, at)
        trace.append("audit:written")
