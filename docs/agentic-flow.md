# Agentic flow: one visit-summary run

This state diagram shows one run of `SummaryAgent.summarise` in `app/agent.py`, from the access check to the outcome. The agent reads notes only after the care-team check passes and only with the role built from the store's team membership. Every path that reaches a decision writes an audit entry, and a model or storage failure is reported as failed rather than as a summary.

```mermaid
stateDiagram-v2
  [*] --> CheckAccess
  CheckAccess --> Denied: not on care team, or inactive clinician, or wrong purpose
  CheckAccess --> BuildRole: access allowed
  BuildRole --> ReadNotes: role_for frozen from team membership
  ReadNotes --> Summarise: visits found
  ReadNotes --> Failed: no visits for this patient
  Summarise --> Mask: model summary returned
  Mask --> Allowed: mask_sensitive, audit allowed
  Summarise --> Failed: model error
  CheckAccess --> Denied: audit scope missing
  ReadNotes --> Denied: notes scope missing
  Denied --> [*]: audit denied written
  Allowed --> [*]
  Failed --> [*]: audit failed written
```
