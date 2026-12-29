"""HTTP API for the clinician-scoped assistant. Swagger UI at /docs, OpenAPI at /openapi.json.

Every request carries a bearer token from the identity provider (Cognito in production). The clinician
is taken from the verified token, never from the body. Sessions expire after 15 minutes idle.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import mcp_server
from app import tools as clinic_tools
from app.agent import SummaryAgent
from app.config import Settings, get_settings
from app.llm import build_model
from app.seed import seed
from app.store import Store, build_store

app = FastAPI(
    title="Clinician Assistant with Scoped Agent Identity (ch08)",
    version="0.1.0",
    description="Summarises visit notes for a clinician only when the clinician is on the patient's care team. "
                "Identity comes from a verified token; every access is audited; sessions expire after 15 minutes "
                "idle. Synthetic data only. PRD: PRD-CH08-CLINICIAN-SCOPED-ASSISTANT.",
)


class ErrorOut(BaseModel):
    code: str
    message: str


class DevTokenIn(BaseModel):
    clinician_id: str = Field(min_length=1, max_length=40, examples=["DR-ALPHA"])


class DevTokenOut(BaseModel):
    token: str
    note: str


class SessionOut(BaseModel):
    session_id: str
    idle_limit_minutes: int


class VisitOut(BaseModel):
    id: str
    date: str
    complaint: str
    assessment: str
    plan: str


class SummaryOut(BaseModel):
    status: str
    patient_id: str
    summary: str | None = Field(description="Only present when the clinician is on the care team.")
    visit_count: int
    reason: str
    trace: list[str]


class PatientOut(BaseModel):
    id: str
    display: str


class AuditOut(BaseModel):
    id: str
    clinician_id: str
    patient_id: str | None
    purpose: str
    outcome: str
    at: str


_state: dict[str, Any] = {}


def get_store() -> Store:
    return _state["store"]


def get_settings_dep() -> Settings:
    return _state["settings"]


def get_identity(request: Request) -> clinic_tools.Identity:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail={"code": "unauthenticated", "message": "bearer token required"})
    s = get_settings_dep()
    try:
        identity = clinic_tools.verify_token(s.token_secret, s.token_issuer, header[len("Bearer "):])
    except clinic_tools.AuthError as exc:
        raise HTTPException(status_code=401, detail={"code": "unauthenticated", "message": str(exc)})
    if not clinic_tools.effective_teams(get_store(), identity) and "privacy-officer" not in identity.groups:
        raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "clinician is not active"})
    return identity


@app.on_event("startup")
def startup() -> None:
    settings: Settings = get_settings()
    store = build_store(settings.database_url)
    seed(store)
    model = build_model(settings)
    _state.update(store=store, settings=settings, model=model)
    mcp_server.bind(store, model, settings)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content=detail)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"code": "validation_error", "message": "request body is invalid"})


@app.get("/health/live", tags=["health"], summary="Liveness probe")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"], summary="Readiness probe")
def ready() -> dict[str, Any]:
    settings = get_settings()
    return {"status": "ok", "model": settings.model_provider, "store": "postgres" if settings.database_url else "memory"}


@app.post("/v1/dev/tokens", response_model=DevTokenOut, tags=["identity"],
          summary="Issue a local demo token (only when CLINIC_DEV_TOKENS_ENABLED=true)",
          responses={404: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def dev_token(body: DevTokenIn) -> DevTokenOut:
    s = get_settings_dep()
    if not s.dev_tokens_enabled:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "not found"})
    clinician = get_store().get("clinician", body.clinician_id)
    if clinician is None:
        raise HTTPException(status_code=422, detail={"code": "unknown_clinician", "message": "no such clinician"})
    token = clinic_tools.issue_token(s.token_secret, s.token_issuer, clinician["id"], clinician["teams"], clinician["groups"])
    return DevTokenOut(token=token, note="Local demo token. Not a credential; disabled outside the demo.")


@app.post("/v1/sessions", response_model=SessionOut, status_code=201, tags=["identity"],
          summary="Start an agent session for the verified clinician", responses={401: {"model": ErrorOut}})
def start_session(identity: clinic_tools.Identity = Depends(get_identity)) -> SessionOut:
    session = clinic_tools.create_session(get_store(), identity, time.time())
    return SessionOut(session_id=session["id"], idle_limit_minutes=get_settings_dep().session_idle_minutes)


@app.get("/v1/patients", response_model=list[PatientOut], tags=["patients"],
         summary="Patients on the verified clinician's care teams", responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def patients(identity: clinic_tools.Identity = Depends(get_identity)) -> list[PatientOut]:
    teams = clinic_tools.effective_teams(get_store(), identity)
    return [PatientOut(id=p["id"], display=p["display"]) for p in get_store().list("patient") if p["care_team"] in teams]


@app.post("/v1/patients/{patient_id}/visit-summary", response_model=SummaryOut, tags=["summaries"],
          summary="Summarise a patient's visit notes (care team members only; every attempt is audited)",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut}})
def visit_summary(patient_id: str, request: Request, identity: clinic_tools.Identity = Depends(get_identity)) -> SummaryOut:
    session_id = request.headers.get("X-Session-Id", "")
    s = get_settings_dep()
    if not clinic_tools.touch_session(get_store(), session_id, identity.clinician_id, time.time(), s.session_idle_minutes):
        raise HTTPException(status_code=401, detail={"code": "session_expired", "message": "start a new session"})
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result = SummaryAgent(get_store(), _state["model"], s).summarise(identity, patient_id, "visit_summary", at)
    if result.status == "denied":
        code = 404 if result.reason == "patient not found" else 403
        raise HTTPException(status_code=code, detail={"code": "denied", "message": result.reason})
    if result.status == "failed":
        raise HTTPException(status_code=500, detail={"code": "summary_failed", "message": result.reason})
    return SummaryOut(status=result.status, patient_id=patient_id, summary=result.summary, visit_count=result.visit_count,
                      reason=result.reason, trace=result.trace)


@app.get("/v1/audit", response_model=list[AuditOut], tags=["audit"],
         summary="Audit entries: your own, or all for the privacy officer", responses={401: {"model": ErrorOut}})
def audit(identity: clinic_tools.Identity = Depends(get_identity)) -> list[AuditOut]:
    entries = get_store().list("audit")
    if "privacy-officer" not in identity.groups:
        entries = [e for e in entries if e["clinician_id"] == identity.clinician_id]
    return [AuditOut(**{k: e[k] for k in AuditOut.model_fields}) for e in entries]
