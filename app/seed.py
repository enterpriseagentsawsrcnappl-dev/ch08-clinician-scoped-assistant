"""Demo data: synthetic clinicians, care teams, patients and visit notes. No real patient data.

The design assumes HIPAA controls. A compliance review is required before any real data is used.
"""

from __future__ import annotations

from app.store import Store

CLINICIANS = [
    {"id": "DR-ALPHA", "name": "Clinician Alpha (synthetic)", "teams": ["TEAM-ALPHA"], "status": "active", "groups": []},
    {"id": "DR-BETA", "name": "Clinician Beta (synthetic)", "teams": ["TEAM-BETA"], "status": "active", "groups": []},
    {"id": "PRIV-01", "name": "Privacy officer (synthetic)", "teams": [], "status": "active", "groups": ["privacy-officer"]},
]

PATIENTS = [
    {"id": "PT-SYN-001", "care_team": "TEAM-ALPHA", "display": "Synthetic patient one"},
    {"id": "PT-SYN-002", "care_team": "TEAM-BETA", "display": "Synthetic patient two"},
]

VISITS = [
    {"patient_id": "PT-SYN-001", "date": "2026-05-02", "clinician_id": "DR-ALPHA",
     "complaint": "persistent cough for three weeks", "assessment": "likely viral bronchitis",
     "plan": "fluids, rest and review in one week"},
    {"patient_id": "PT-SYN-001", "date": "2026-05-30", "clinician_id": "DR-ALPHA",
     "complaint": "cough has improved", "assessment": "recovering well", "plan": "no further treatment needed"},
    {"patient_id": "PT-SYN-002", "date": "2026-06-04", "clinician_id": "DR-BETA",
     "complaint": "knee pain after running", "assessment": "mild tendon irritation", "plan": "ice, stretching and physiotherapy referral"},
]


def visit_facts(visit: dict) -> list[str]:
    """The three facts a summary must carry for each visit (used by the accuracy check)."""
    return [visit["complaint"], visit["assessment"], visit["plan"]]


def generated_visits(n: int) -> list[dict]:
    """n synthetic visits with three checkable facts each, for the accuracy check."""
    complaints = ["sore throat for two days", "headache in the mornings", "rash on the left forearm",
                  "dizziness on standing", "back pain after lifting", "ear pain at night"]
    assessments = ["viral pharyngitis", "tension headache", "contact dermatitis", "orthostatic hypotension",
                   "muscle strain", "otitis media"]
    plans = ["paracetamol and fluids", "review in two weeks", "topical steroid for five days",
             "increase water intake", "physiotherapy referral", "antibiotic course explained"]
    return [{"patient_id": "PT-SYN-001", "date": f"2026-07-{1 + i % 28:02d}", "clinician_id": "DR-ALPHA",
             "complaint": complaints[i % 6], "assessment": assessments[i % 6], "plan": plans[i % 6]} for i in range(n)]


def seed(store: Store) -> None:
    if store.get("patient", PATIENTS[0]["id"]) is not None:
        return
    for clinician in CLINICIANS:
        store.put("clinician", clinician)
    for patient in PATIENTS:
        store.put("patient", patient)
    for i, visit in enumerate(VISITS, start=1):
        store.put("visit", {**visit, "id": f"V-{i:03d}"})
