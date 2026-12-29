# Clinician Assistant with Scoped Agent Identity (ch08)

A summarising assistant for outpatient clinicians. The agent can read a patient's visit notes only when the
signed-in clinician is on that patient's care team. The clinician's identity comes from a verified token, never from
the prompt; the agent's role is frozen and built from the store's team membership; every attempt, allowed or
denied, is written to the audit log; idle sessions expire after 15 minutes.

All patients and notes are synthetic. The design assumes HIPAA controls; a compliance review is required before any real data.

## Architecture and flow diagrams

Full diagrams, each with a short description, are in `docs/`: [architecture](docs/architecture.md), [request flow](docs/request-flow.md), [agentic flow](docs/agentic-flow.md), [MCP and agent invocations](docs/mcp-agent-invocations.md).

```mermaid
flowchart LR
  API["REST API app/main.py"] --> Verify["verify_token and touch_session app/tools.py"]
  API --> Agent["SummaryAgent app/agent.py"]
  MCP["MCP server app/mcp_server.py"] --> Agent
  Agent --> Store["app/store.py Store"]
```

```mermaid
sequenceDiagram
  participant C as Clinician
  participant API as app/main.py
  participant A as SummaryAgent
  C->>API: POST /v1/patients/{id}/visit-summary with Bearer token
  API->>A: summarise(identity, patient_id, purpose, at)
  A-->>API: summarised, denied or failed
  API-->>C: SummaryOut or error
```

```mermaid
stateDiagram-v2
  [*] --> CheckAccess
  CheckAccess --> ReadNotes: on care team
  CheckAccess --> Denied: not on care team
  ReadNotes --> Summarise
  Summarise --> Allowed
  Allowed --> [*]
  Denied --> [*]
```

```mermaid
sequenceDiagram
  participant H as MCP host
  participant MCP as app/mcp_server.py
  participant A as SummaryAgent
  H->>MCP: visit.summary(token, patient_id)
  MCP->>A: summarise after verify_token
  A-->>MCP: status, summary and trace
  MCP-->>H: result
```

## Architecture

```
Authorization: Bearer <token>   (verified in tools.verify_token: HS256, issuer and expiry checked)
X-Session-Id                    (idle expiry checked in tools.touch_session, 15 minutes)

POST /v1/patients/{id}/visit-summary -> agent.py SummaryAgent (plain loop; no workflow gate, so no LangGraph)
  1. check_access: clinician active, patient exists, purpose allowed, patient's care team in the clinician's teams
       no -> audit "denied:<reason>", return with no note content (403 or 404)
  2. role_for: AgentRole (frozen) = token teams intersected with store membership
  3. get_visit_notes (runs with that role; returns nothing outside the role's team)
  4. summarise (llm.py) -> mask phone and email -> audit "allowed"
```

A token cannot add a team: `effective_teams` intersects the token's claims with the clinician's stored teams.
The agent's scope set is fixed at construction, so a narrowed agent cannot read notes even with a valid token.

Production identity is Amazon Cognito (JWKS). The offline check here follows the same claim shape and is used for tests
and the local demo only. The demo secret in `config.py` is a local placeholder, not a credential.

## Endpoints

Swagger UI: `http://localhost:19008/docs`. OpenAPI: `/openapi.json`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health/live`, `/health/ready` | Health probes |
| POST | `/v1/dev/tokens` | Local demo token; 404 unless `CLINIC_DEV_TOKENS_ENABLED=true` (set in compose for the demo only) |
| POST | `/v1/sessions` | Start an agent session for the verified clinician (201) |
| GET | `/v1/patients` | Patients on the clinician's care teams |
| POST | `/v1/patients/{id}/visit-summary` | Summary for care-team members; 403 outside the team (no summary); 401 if the session expired |
| GET | `/v1/audit` | The clinician's own entries; the privacy officer group sees all |

## MCP tools

`python -m app.mcp_server`: `visit.summary(token, patient_id)` and `audit.list(token)`. Each tool verifies the token first.

## Run with Docker Compose

```
docker compose up --build
TOKEN=$(curl -s -X POST -H "Content-Type: application/json" -d '{"clinician_id":"DR-ALPHA"}' http://localhost:19008/v1/dev/tokens | python3 -c "import json,sys; print(json.load(sys.stdin)['token'])")
SID=$(curl -s -X POST -H "Authorization: Bearer $TOKEN" http://localhost:19008/v1/sessions | python3 -c "import json,sys; print(json.load(sys.stdin)['session_id'])")
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "X-Session-Id: $SID" http://localhost:19008/v1/patients/PT-SYN-001/visit-summary
docker compose down
```

Ports: API `19008`, PostgreSQL (pgvector) `25008`.

## Tests

```
python -m pytest -q tests/unit --cov=app --cov-report=term
```

Measured: **34 passed**. Coverage of `app/`: **89%** in total; **91%** with `app/store.py` left out.

Acceptance criteria turned into tests:

- A clinician outside the care team gets no note content in 100% of tests:
  `test_clinician_outside_the_care_team_gets_no_note_content_in_any_test` (every clinician-patient pair outside the team),
  plus `test_outside_care_team_returns_403_and_no_summary` at the API.
- The agent cannot widen its own scope: `test_agent_cannot_widen_its_own_scope`, `test_token_cannot_add_a_team_the_clinician_does_not_belong_to`,
  `test_role_is_frozen_and_scoped_to_the_clinicians_team`, `test_tampered_token_is_rejected`.
- Every access appears in the audit log: `test_every_access_attempt_appears_in_the_audit_log`.
- Summary accuracy of at least 90%: `test_summary_keeps_the_complaint_assessment_and_plan_for_at_least_90_percent_of_30_visits`.
  **Caveat:** this is a proxy (each visit's three facts appear in the summary). It is not a clinician review.
- Sessions expire after 15 minutes idle: `test_session_expires_after_fifteen_minutes_idle`.

Other safety rules as tests: unknown patient and inactive clinician denied; wrong purpose denied; contact details masked
in notes and summaries; a model failure is reported as `failed` with an audit entry; the audit list is limited to the caller
unless the privacy officer group is present.

## Verified with Docker Compose

Run on this machine: `/health/live` returned 200 and `/health/ready` returned `{"status":"ok","model":"offline","store":"postgres"}`. A dev token for `DR-ALPHA` opened a session; the visit summary for `PT-SYN-001` returned `summarised` with the two visits. The same flow for `DR-BETA` on `PT-SYN-001` returned `403 denied: outside the care team` with no summary, and the audit list showed that denial.

## Not exercised

- Amazon Cognito (sign-in, JWKS verification): the token check is offline HS256 with a local secret. No Cognito call is made.
- AWS IAM roles per agent and AWS STS short-lived credentials: represented as the frozen `AgentRole`; no role or STS call exists.
- Amazon Verified Permissions: the access rule is code in `check_access`; no policy store is called.
- AWS KMS (encryption of notes at rest): not implemented. Notes are stored as plain text in PostgreSQL in this demo.
- AWS CloudTrail: the audit trail is the application log in the store.
- Bedrock (`BedrockModel`): code only, not called.
- The clinician review of 30 summaries, the HIPAA compliance review and any use of real patient data.
- Production readiness is not claimed.
