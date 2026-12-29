# Request flow: a visit summary request

This sequence follows one `POST /v1/patients/{id}/visit-summary` request from token and session checks through the care-team access check to the masked summary and the audit entry. The clinician identity comes only from the verified token, and a patient outside the care team gets a denial with no note content. Every attempt, allowed or denied, is written to the audit log.

```mermaid
sequenceDiagram
  participant C as Clinician
  participant API as app/main.py
  participant T as app/tools.py
  participant A as app/agent.py SummaryAgent
  participant M as app/llm.py SummaryModel
  participant S as app/store.py Store
  C->>API: POST visit-summary with Authorization Bearer and X-Session-Id
  API->>T: verify_token(secret, issuer, token)
  alt token invalid or expired
    API-->>C: 401 or 403
  else token valid
    API->>T: touch_session, 15 minute idle check
    alt session expired
      API-->>C: 401 session_expired
    else session active
      API->>A: summarise(identity, patient_id, visit_summary, at)
      A->>T: check_access(identity, patient_id, purpose)
      T->>S: read clinician, patient and care team
      alt not on care team
        A->>T: write_audit denied
        A-->>API: denied, no note content
        API-->>C: 403 or 404
      else on care team
        A->>T: role_for, get_visit_notes with frozen role
        T->>S: read visit notes for the role
        A->>M: summarise(visits)
        A->>A: mask_sensitive
        A->>T: write_audit allowed
        A-->>API: summarised with visit count
        API-->>C: SummaryOut
      end
    end
  end
```
