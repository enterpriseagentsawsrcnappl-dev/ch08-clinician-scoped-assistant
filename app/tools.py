"""Tools and identity helpers for the clinician-scoped summary agent. Plain Python.

Identity: a signed token (HS256, verified here with the standard library) names the clinician and the
care teams the token claims. Teams are then intersected with the store's membership, so a token cannot
claim a team the clinician does not belong to. In production this verification is Amazon Cognito's JWKS;
the offline check here is the same shape, for tests and the local demo.

Access: check_access allows a read only when the clinician is active, the patient exists and the
patient's care team is one of the clinician's teams. Deny by default. Every decision is audited.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from typing import Any

from app.store import Store

TOOL_PERMISSIONS = {
    "check_access": "access:check",
    "get_visit_notes": "notes:read",
    "write_audit": "audit:write",
}
ALL_SCOPES = frozenset(TOOL_PERMISSIONS.values())
PURPOSES = ("visit_summary",)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE_RE = re.compile(r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b")


class AuthError(ValueError):
    """The token is missing, malformed, badly signed, expired or from another issuer."""


@dataclass(frozen=True)
class Identity:
    clinician_id: str
    teams: frozenset[str]
    groups: frozenset[str]
    expires_at: int


@dataclass(frozen=True)
class AgentRole:
    """The scoped identity the summary agent runs with. Frozen: the agent cannot change it."""
    name: str
    teams: frozenset[str]
    scopes: frozenset[str]


def mask_sensitive(text: str) -> str:
    return PHONE_RE.sub("[phone masked]", EMAIL_RE.sub("[email masked]", text))


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(secret: str, issuer: str, clinician_id: str, teams: list[str], groups: list[str],
                now: int | None = None, ttl_s: int = 3600) -> str:
    """Signs a token for the local demo and tests. Real tokens come from the identity provider."""
    issued = int(time.time()) if now is None else now
    header = _b64e(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = _b64e(json.dumps({"iss": issuer, "sub": clinician_id, "teams": teams, "groups": groups,
                                "iat": issued, "exp": issued + ttl_s}).encode())
    sig = hmac.new(secret.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64e(sig)}"


def verify_token(secret: str, issuer: str, token: str, now: int | None = None) -> Identity:
    try:
        header, payload, signature = token.split(".")
        expected = hmac.new(secret.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64d(signature)):
            raise AuthError("bad signature")
        claims = json.loads(_b64d(payload))
    except (ValueError, json.JSONDecodeError) as exc:
        raise AuthError("malformed token") from exc
    if claims.get("iss") != issuer:
        raise AuthError("wrong issuer")
    current = int(time.time()) if now is None else now
    if int(claims.get("exp", 0)) <= current:
        raise AuthError("token expired")
    return Identity(clinician_id=str(claims["sub"]), teams=frozenset(claims.get("teams", [])),
                    groups=frozenset(claims.get("groups", [])), expires_at=int(claims["exp"]))


def effective_teams(store: Store, identity: Identity) -> frozenset[str]:
    """Token teams intersected with the store's membership: a token cannot add a team."""
    clinician = store.get("clinician", identity.clinician_id)
    if clinician is None or clinician.get("status") != "active":
        return frozenset()
    return identity.teams & frozenset(clinician["teams"])


def check_access(store: Store, identity: Identity, patient_id: str, purpose: str) -> tuple[bool, str]:
    clinician = store.get("clinician", identity.clinician_id)
    if clinician is None or clinician.get("status") != "active":
        return False, "clinician not active"
    if purpose not in PURPOSES:
        return False, "purpose not allowed"
    patient = store.get("patient", patient_id)
    if patient is None:
        return False, "patient not found"
    if patient["care_team"] not in effective_teams(store, identity):
        return False, "outside the care team"
    return True, "care team member"


def role_for(store: Store, identity: Identity, patient_id: str) -> AgentRole:
    teams = effective_teams(store, identity)
    return AgentRole(name=f"summary-agent:{identity.clinician_id}", teams=teams, scopes=frozenset({"notes:read"}))


def get_visit_notes(store: Store, role: AgentRole, patient_id: str) -> list[dict[str, Any]]:
    """Runs with the agent's role. Returns nothing unless the role's team is the patient's care team."""
    if "notes:read" not in role.scopes:
        raise PermissionError("role cannot read notes")
    patient = store.get("patient", patient_id)
    if patient is None or patient["care_team"] not in role.teams:
        return []
    visits = [v for v in store.list("visit") if v["patient_id"] == patient_id]
    return [{**v, "complaint": mask_sensitive(v["complaint"]), "plan": mask_sensitive(v["plan"])}
            for v in sorted(visits, key=lambda v: v["date"])]


def write_audit(store: Store, clinician_id: str, patient_id: str | None, purpose: str, outcome: str, at: str) -> dict[str, Any]:
    """Every access attempt is logged: clinician, patient, purpose and outcome. No note text is stored."""
    count = len(store.list("audit")) + 1
    return store.put("audit", {"id": f"AUD-{count:06d}", "clinician_id": clinician_id, "patient_id": patient_id,
                               "purpose": purpose, "outcome": outcome, "at": at})


def create_session(store: Store, identity: Identity, now: float) -> dict[str, Any]:
    return store.put("session", {"id": f"S-{hashlib.sha256(f'{identity.clinician_id}{now}'.encode()).hexdigest()[:12]}",
                                 "clinician_id": identity.clinician_id, "last_seen": now})


def touch_session(store: Store, session_id: str, clinician_id: str, now: float, idle_minutes: int) -> bool:
    """False when the session is unknown, belongs to someone else, or has been idle past the limit."""
    session = store.get("session", session_id)
    if session is None or session["clinician_id"] != clinician_id:
        return False
    if now - session["last_seen"] > idle_minutes * 60:
        return False
    session["last_seen"] = now
    store.put("session", session)
    return True
