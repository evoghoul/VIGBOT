import logging
import sys
import time
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from typing import List, Dict, Any, Optional
from fastapi import FastAPI, Depends, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.config import Settings, settings
from app.middleware.security_middleware import (
    SecurityMiddleware,
    configure_correlation_logging,
    request_id_ctx,
)
from app.api import (
    auth_router,
    conversations_router,
    services_router,
    analytics_router,
    community_router,
    admin_router
)

configure_correlation_logging()
logger = logging.getLogger(__name__)

def create_app(cfg: Settings = settings) -> FastAPI:
    application = FastAPI(
        title=cfg.APP_NAME,
        version=cfg.APP_VERSION,
        description=(
            "Backend service for **VIGBOT**.\n\n"
            "Provides authenticated, row-level secured access to student profiles, attendance, "
            "timetable, marks, examination schedules, fee demands, institutional policies, "
            "and administrative service requests with mid-conversation distress routing to Emergency Counseling."
        ),
        docs_url=None if cfg.IS_PRODUCTION else "/docs",
        redoc_url=None if cfg.IS_PRODUCTION else "/redoc",
        openapi_url=None if cfg.IS_PRODUCTION else "/api/v1/openapi.json"
    )

    def _req_id(req: Request) -> str:
        rid = getattr(getattr(req, "state", None), "request_id", None) or request_id_ctx.get()
        if rid and rid != "-":
            return rid
        hdr = (req.headers.get("x-request-id") or "").strip()
        return hdr if hdr else "-"

    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        rid = _req_id(request)
        headers = dict(getattr(exc, "headers", None) or {})
        headers.setdefault("X-Request-ID", rid)
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": exc.detail,
                "error_code": f"HTTP_{exc.status_code}",
                "request_id": rid,
            },
            headers=headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        rid = _req_id(request)
        return JSONResponse(
            status_code=422,
            content={
                "detail": "Invalid request payload or query parameters.",
                "errors": [
                    {
                        "loc": err.get("loc"),
                        "msg": err.get("msg"),
                        "type": err.get("type"),
                    }
                    for err in exc.errors()
                ],
                "error_code": "VALIDATION_ERROR",
                "request_id": rid,
            },
            headers={"X-Request-ID": rid},
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        rid = _req_id(request)
        logger.exception("Unhandled exception on %s %s [request_id=%s]", request.method, request.url.path, rid)
        return JSONResponse(
            status_code=500,
            content={
                "detail": "An internal server error occurred. Please retry later.",
                "error_code": "INTERNAL_ERROR",
                "request_id": rid,
            },
            headers={"X-Request-ID": rid},
        )

    return application


app = create_app(settings)

@app.on_event("startup")
def on_startup():
    try:
        from app.db_init import init_postgres_schema
        init_postgres_schema()
    except Exception as e:
        logger.warning("db_init startup error (non-fatal): %s", type(e).__name__)
    try:
        from app.database import DataRepository, _init_pg_pool
        _init_pg_pool()
        DataRepository.warm_cache()
    except Exception as e:
        logger.warning("Pool/cache pre-warming notice: %s", type(e).__name__)


# Security headers, correlation IDs, rate limits & body-size guard
app.add_middleware(SecurityMiddleware)

# CORS configuration (exact explicit origins only; never allow wildcard subdomains with credentials)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.FRONTEND_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)

# Register versioned routers
app.include_router(auth_router, prefix=settings.API_V1_PREFIX)
app.include_router(conversations_router, prefix=settings.API_V1_PREFIX)
app.include_router(services_router, prefix=settings.API_V1_PREFIX)
app.include_router(analytics_router, prefix=settings.API_V1_PREFIX)
app.include_router(community_router, prefix=settings.API_V1_PREFIX)
app.include_router(admin_router, prefix=settings.API_V1_PREFIX)

from app.models.schemas import StudentProfile
from app.database import DataRepository, DatabaseSession
from app.security import get_current_student, get_current_admin
from fastapi import Depends, HTTPException

@app.get("/api/v1/me", response_model=StudentProfile, tags=["Authentication"])
def get_my_profile_v1(current_student: dict = Depends(get_current_student)):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])
    profile = DataRepository.get_student_profile(session)
    if not profile:
        raise HTTPException(status_code=404, detail="Student profile not found")
    return StudentProfile(**profile)

@app.get("/api/v1/student/dashboard", tags=["Student"])
def get_student_dashboard(current_student: dict = Depends(get_current_student)):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])
    profile = DataRepository.get_student_profile(session)
    if not profile:
        raise HTTPException(status_code=404, detail="Student profile not found")
    attendance = DataRepository.get_attendance(session)
    marks = DataRepository.get_marks(session)
    fees = DataRepository.get_fees(session)
    timetable = DataRepository.get_timetable(session)
    exams = DataRepository.get_exams(session)
    advisors = DataRepository.get_student_advisors(session)
    subject_faculty = DataRepository.get_subject_faculty(session)
    return {
        "profile": profile,
        "advisors": advisors,
        "faculty": subject_faculty,
        "attendance": attendance,
        "marks": marks,
        "fees": fees,
        "timetable": timetable,
        "exams": exams
    }

@app.get("/api/v1/student/faculty", response_model=dict, tags=["Student"])
def get_my_faculty(current_student: dict = Depends(get_current_student)):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])
    advisors = DataRepository.get_student_advisors(session)
    if not advisors:
        raise HTTPException(status_code=404, detail="Student record not found")
    subject_faculty = DataRepository.get_subject_faculty(session)
    return {
        "student_id": current_student["student_id"],
        "roll_no": current_student.get("roll_no"),
        "advisors": advisors,
        "subject_faculty": subject_faculty
    }

@app.get("/api/v1/faculty", response_model=List[dict], tags=["Faculty Directory"])
def list_faculty_directory(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    rows = DataRepository.get_faculty_directory()
    return rows[offset: offset + limit]

@app.get("/api/v1/students", tags=["Student"])
def list_students(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_admin: dict = Depends(get_current_admin),
):
    rows = DataRepository._execute_query(
        "SELECT roll_no, full_name, cgpa, overall_attendance_pct, backlog_count, fee_outstanding, status FROM students ORDER BY roll_no ASC LIMIT ? OFFSET ?",
        (limit, offset),
    )
    return rows

@app.get("/", include_in_schema=False)
def root():
    if settings.IS_PRODUCTION:
        return {"service": settings.APP_NAME, "status": "ok"}
    return RedirectResponse(url="/docs")

@app.get("/health", tags=["Health"])
@app.get("/api/v1/health", tags=["Health"])
def health_check():
    def _usable_secret(secret: str) -> bool:
        return bool(secret and str(secret).strip() and not str(secret).startswith("YOUR_"))

    t0 = time.perf_counter()
    db_status = "ok"
    try:
        DataRepository._execute_query("SELECT 1 AS ok")
    except Exception:
        db_status = "degraded"
    db_latency_ms = round((time.perf_counter() - t0) * 1000, 2)

    try:
        from app.agent.intent_classifier import IntentClassifierService
        classifier_loaded = bool(IntentClassifierService.get_instance().is_loaded)
    except Exception:
        classifier_loaded = False

    gemini_key = getattr(settings, "GEMINI_API_KEY", "")
    groq_key = getattr(settings, "GROQ_API_KEY", "")
    cloud_key = getattr(settings, "CLOUD_API_KEY", "")

    gemini_active = bool(getattr(settings, "ENABLE_GEMINI", False) and _usable_secret(gemini_key))
    groq_active = bool(getattr(settings, "ENABLE_GROQ", False) and (_usable_secret(groq_key) or _usable_secret(cloud_key) or _usable_secret(gemini_key)))

    provider = "gemini" if gemini_active else ("groq" if groq_active else "local")

    return {
        "status": "healthy" if db_status == "ok" else "degraded",
        "database": db_status,
        "db_latency_ms": db_latency_ms,
        "classifier_loaded": classifier_loaded,
        "agent": "VIGBOT (VIGBOT Agent)",
        "version": settings.APP_VERSION,
        "llm_provider": provider,
        "gemini_configured": gemini_active,
        "gemini_model": settings.GEMINI_MODEL,
        "groq_configured": groq_active,
        "rls_guardrail_enforced": True
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
