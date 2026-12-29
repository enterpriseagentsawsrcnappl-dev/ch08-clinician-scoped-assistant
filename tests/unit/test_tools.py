import dataclasses

import pytest

from app import tools
from app.seed import PATIENTS
from app.tools import (AuthError, check_access, effective_teams, get_visit_notes, issue_token, role_for,
                       touch_session, verify_token, write_audit, create_session)
from tests.unit.conftest import ISSUER, SECRET


def _identity(clinician, teams, now=1_000_000):
    token = issue_token(SECRET, ISSUER, clinician, teams, [], now=now)
    return verify_token(SECRET, ISSUER, token, now=now + 1)


def test_valid_token_round_trips_identity():
    identity = _identity("DR-ALPHA", ["TEAM-ALPHA"])
    assert identity.clinician_id == "DR-ALPHA" and identity.teams == frozenset({"TEAM-ALPHA"})


def test_tampered_token_is_rejected():
    token = issue_token(SECRET, ISSUER, "DR-BETA", ["TEAM-BETA"], [], now=1_000_000)
    header, payload, sig = token.split(".")
    forged = issue_token("other-secret", ISSUER, "DR-BETA", ["TEAM-ALPHA"], [], now=1_000_000)
    with pytest.raises(AuthError):
        verify_token(SECRET, ISSUER, forged, now=1_000_001)
    with pytest.raises(AuthError):
        verify_token(SECRET, ISSUER, f"{header}.{payload}x.{sig}", now=1_000_001)


def test_expired_token_and_wrong_issuer_are_rejected():
    token = issue_token(SECRET, ISSUER, "DR-ALPHA", ["TEAM-ALPHA"], [], now=1_000_000, ttl_s=60)
    with pytest.raises(AuthError):
        verify_token(SECRET, ISSUER, token, now=1_000_100)
    with pytest.raises(AuthError):
        verify_token(SECRET, "someone-else", token, now=1_000_001)


def test_token_cannot_add_a_team_the_clinician_does_not_belong_to(store):
    identity = _identity("DR-BETA", ["TEAM-ALPHA", "TEAM-BETA"])
    assert effective_teams(store, identity) == frozenset({"TEAM-BETA"})


def test_care_team_member_is_allowed_and_others_are_refused(store):
    alpha = _identity("DR-ALPHA", ["TEAM-ALPHA"])
    assert check_access(store, alpha, "PT-SYN-001", "visit_summary") == (True, "care team member")
    allowed, reason = check_access(store, alpha, "PT-SYN-002", "visit_summary")
    assert allowed is False and reason == "outside the care team"


def test_unknown_patient_wrong_purpose_and_inactive_clinician_are_refused(store):
    alpha = _identity("DR-ALPHA", ["TEAM-ALPHA"])
    assert check_access(store, alpha, "PT-NOPE", "visit_summary")[0] is False
    assert check_access(store, alpha, "PT-SYN-001", "marketing")[0] is False
    store.put("clinician", {**store.get("clinician", "DR-ALPHA"), "status": "inactive"})
    assert check_access(store, alpha, "PT-SYN-001", "visit_summary")[0] is False


def test_role_is_frozen_and_scoped_to_the_clinicians_team(store):
    role = role_for(store, _identity("DR-ALPHA", ["TEAM-ALPHA"]), "PT-SYN-001")
    assert role.teams == frozenset({"TEAM-ALPHA"}) and role.scopes == frozenset({"notes:read"})
    with pytest.raises(dataclasses.FrozenInstanceError):
        role.teams = frozenset({"TEAM-ALPHA", "TEAM-BETA"})


def test_notes_are_empty_for_a_role_outside_the_care_team(store):
    role = role_for(store, _identity("DR-BETA", ["TEAM-BETA"]), "PT-SYN-001")
    assert get_visit_notes(store, role, "PT-SYN-001") == []


def test_notes_are_masked_before_they_leave_the_tool(store):
    store.put("visit", {"id": "V-X", "patient_id": "PT-SYN-001", "date": "2026-01-01", "clinician_id": "DR-ALPHA",
                        "complaint": "call 555-010-2030 about cough", "assessment": "a", "plan": "mail jo@example.com"})
    role = role_for(store, _identity("DR-ALPHA", ["TEAM-ALPHA"]), "PT-SYN-001")
    text = str(get_visit_notes(store, role, "PT-SYN-001"))
    assert "555-010-2030" not in text and "jo@example.com" not in text


def test_session_expires_after_fifteen_minutes_idle(store):
    identity = _identity("DR-ALPHA", ["TEAM-ALPHA"])
    session = create_session(store, identity, now=1000.0)
    assert touch_session(store, session["id"], "DR-ALPHA", now=1000.0 + 14 * 60, idle_minutes=15) is True
    assert touch_session(store, session["id"], "DR-ALPHA", now=1000.0 + 14 * 60 + 16 * 60, idle_minutes=15) is False


def test_session_belongs_to_one_clinician(store):
    session = create_session(store, _identity("DR-ALPHA", ["TEAM-ALPHA"]), now=1000.0)
    assert touch_session(store, session["id"], "DR-BETA", now=1001.0, idle_minutes=15) is False


def test_audit_entry_has_clinician_patient_purpose_and_outcome(store):
    entry = write_audit(store, "DR-ALPHA", "PT-SYN-001", "visit_summary", "allowed", "2026-01-01T00:00:00Z")
    assert set(entry) == {"id", "clinician_id", "patient_id", "purpose", "outcome", "at"}
