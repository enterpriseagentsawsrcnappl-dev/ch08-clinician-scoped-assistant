from app.tools import issue_token
from tests.unit.conftest import ISSUER, SECRET


def _bearer(clinician, teams, groups=()):
    return {"Authorization": "Bearer " + issue_token(SECRET, ISSUER, clinician, teams, list(groups))}


def _session(client, headers):
    return client.post("/v1/sessions", headers=headers).json()["session_id"]


def test_health_live(client):
    assert client.get("/health/live").json() == {"status": "ok"}


def test_request_without_a_valid_token_is_401(client):
    assert client.get("/v1/patients").status_code == 401
    assert client.get("/v1/patients", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_dev_tokens_are_off_unless_enabled(client, settings):
    settings.dev_tokens_enabled = False
    assert client.post("/v1/dev/tokens", json={"clinician_id": "DR-ALPHA"}).status_code == 404


def test_dev_token_endpoint_issues_a_usable_token(client):
    token = client.post("/v1/dev/tokens", json={"clinician_id": "DR-ALPHA"}).json()["token"]
    assert client.get("/v1/patients", headers={"Authorization": f"Bearer {token}"}).json()[0]["id"] == "PT-SYN-001"


def test_patients_are_limited_to_the_care_team(client):
    ids = [p["id"] for p in client.get("/v1/patients", headers=_bearer("DR-BETA", ["TEAM-BETA"])).json()]
    assert ids == ["PT-SYN-002"]


def test_summary_needs_a_session(client):
    r = client.post("/v1/patients/PT-SYN-001/visit-summary", headers=_bearer("DR-ALPHA", ["TEAM-ALPHA"]))
    assert r.status_code == 401 and r.json()["code"] == "session_expired"


def test_care_team_summary_succeeds_and_is_audited(client):
    h = _bearer("DR-ALPHA", ["TEAM-ALPHA"])
    h["X-Session-Id"] = _session(client, h)
    r = client.post("/v1/patients/PT-SYN-001/visit-summary", headers=h)
    assert r.status_code == 200 and r.json()["summary"] and r.json()["visit_count"] == 2
    assert client.get("/v1/audit", headers=h).json()[-1]["outcome"] == "allowed"


def test_outside_care_team_returns_403_and_no_summary(client):
    h = _bearer("DR-BETA", ["TEAM-BETA"])
    h["X-Session-Id"] = _session(client, h)
    r = client.post("/v1/patients/PT-SYN-001/visit-summary", headers=h)
    assert r.status_code == 403 and "summary" not in r.json()
    assert "cough" not in r.text


def test_unknown_patient_is_404(client):
    h = _bearer("DR-ALPHA", ["TEAM-ALPHA"])
    h["X-Session-Id"] = _session(client, h)
    assert client.post("/v1/patients/PT-NOPE/visit-summary", headers=h).status_code == 404


def test_clinician_sees_only_their_own_audit_but_privacy_officer_sees_all(client):
    alpha = _bearer("DR-ALPHA", ["TEAM-ALPHA"])
    alpha["X-Session-Id"] = _session(client, alpha)
    client.post("/v1/patients/PT-SYN-001/visit-summary", headers=alpha)
    beta = _bearer("DR-BETA", ["TEAM-BETA"])
    beta["X-Session-Id"] = _session(client, beta)
    client.post("/v1/patients/PT-SYN-001/visit-summary", headers=beta)
    assert {a["clinician_id"] for a in client.get("/v1/audit", headers=beta).json()} == {"DR-BETA"}
    privacy = _bearer("PRIV-01", [], ["privacy-officer"])
    assert {a["clinician_id"] for a in client.get("/v1/audit", headers=privacy).json()} == {"DR-ALPHA", "DR-BETA"}


def test_openapi_documents_every_route(client):
    spec = client.get("/openapi.json").json()
    for path in ("/v1/dev/tokens", "/v1/sessions", "/v1/patients", "/v1/patients/{patient_id}/visit-summary", "/v1/audit"):
        operation = next(iter(spec["paths"][path].values()))
        assert "summary" in operation and operation.get("tags")
