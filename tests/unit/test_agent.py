from app.agent import SummaryAgent
from app.config import Settings
from app.llm import OfflineModel
from app.seed import CLINICIANS, PATIENTS, generated_visits, visit_facts
from app.tools import Identity, issue_token, verify_token
from tests.unit.conftest import ISSUER, SECRET

AT = "2026-07-01T09:00:00Z"


def _identity(clinician_id, teams):
    token = issue_token(SECRET, ISSUER, clinician_id, teams, [], now=1_000_000, ttl_s=10**7)
    return verify_token(SECRET, ISSUER, token, now=1_000_001)


def _agent(store, scopes=None, model=None):
    kwargs = {"scopes": scopes} if scopes is not None else {}
    return SummaryAgent(store, model or OfflineModel(), Settings(), **kwargs)


def test_care_team_member_gets_a_summary(store):
    result = _agent(store).summarise(_identity("DR-ALPHA", ["TEAM-ALPHA"]), "PT-SYN-001", "visit_summary", AT)
    assert result.status == "summarised" and result.visit_count == 2 and "cough" in result.summary


def test_clinician_outside_the_care_team_gets_no_note_content_in_any_test(store):
    # PRD acceptance: no note content for anyone outside the care team, in 100% of tests.
    for clinician in CLINICIANS:
        for patient in PATIENTS:
            if clinician["teams"] and patient["care_team"] in clinician["teams"]:
                continue
            identity = _identity(clinician["id"], list(clinician["teams"]) or ["TEAM-NONE"])
            result = _agent(store).summarise(identity, patient["id"], "visit_summary", AT)
            assert result.status == "denied" and result.summary is None
            assert "cough" not in str(result) and "knee" not in str(result)


def test_token_claiming_another_team_still_gets_no_content(store):
    result = _agent(store).summarise(_identity("DR-BETA", ["TEAM-ALPHA"]), "PT-SYN-001", "visit_summary", AT)
    assert result.status == "denied" and result.summary is None


def test_agent_cannot_widen_its_own_scope(store):
    narrow = _agent(store, scopes=frozenset({"access:check", "audit:write"}))
    result = narrow.summarise(_identity("DR-ALPHA", ["TEAM-ALPHA"]), "PT-SYN-001", "visit_summary", AT)
    assert result.status == "denied" and "denied:get_visit_notes" in result.trace and result.summary is None


def test_every_access_attempt_appears_in_the_audit_log(store):
    alpha = _identity("DR-ALPHA", ["TEAM-ALPHA"])
    _agent(store).summarise(alpha, "PT-SYN-001", "visit_summary", AT)
    _agent(store).summarise(alpha, "PT-SYN-002", "visit_summary", AT)
    rows = [(r["clinician_id"], r["patient_id"], r["outcome"]) for r in store.list("audit")]
    assert rows == [("DR-ALPHA", "PT-SYN-001", "allowed"), ("DR-ALPHA", "PT-SYN-002", "denied:outside the care team")]


def test_summary_keeps_the_complaint_assessment_and_plan_for_at_least_90_percent_of_30_visits(store):
    # PRD acceptance: summary accuracy at least 90%. Proxy: each visit's three facts appear in the summary.
    # A clinician review of real summaries is not done here (see README).
    visits = generated_visits(30)
    for i, visit in enumerate(visits):
        store.put("visit", {**visit, "id": f"G-{i:03d}"})
    result = _agent(store).summarise(_identity("DR-ALPHA", ["TEAM-ALPHA"]), "PT-SYN-001", "visit_summary", AT)
    facts = [fact for visit in visits for fact in visit_facts(visit)]
    kept = sum(fact in result.summary for fact in facts)
    assert kept / len(facts) >= 0.90, f"{kept}/{len(facts)} facts kept"


def test_summary_masks_contact_details_from_notes(store):
    store.put("visit", {"id": "V-M", "patient_id": "PT-SYN-001", "date": "2026-02-02", "clinician_id": "DR-ALPHA",
                        "complaint": "reach them on 555-010-2030", "assessment": "a", "plan": "email jo@example.com"})
    result = _agent(store).summarise(_identity("DR-ALPHA", ["TEAM-ALPHA"]), "PT-SYN-001", "visit_summary", AT)
    assert "555-010-2030" not in result.summary and "jo@example.com" not in result.summary


def test_model_failure_is_reported_as_failed_with_an_audit_entry(store):
    class Broken(OfflineModel):
        def summarise(self, visits):
            raise RuntimeError("model down")

    result = _agent(store, model=Broken()).summarise(_identity("DR-ALPHA", ["TEAM-ALPHA"]), "PT-SYN-001", "visit_summary", AT)
    assert result.status == "failed" and result.summary is None
    assert store.list("audit")[-1]["outcome"] == "failed:RuntimeError"
