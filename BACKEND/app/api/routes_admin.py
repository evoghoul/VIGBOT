import datetime
import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from app.config import settings
from app.database import DataRepository, get_db_connection
from app.security import (
    verify_password,
    create_admin_token,
    get_current_admin,
    check_login_lockout,
    record_login_failure,
    clear_login_failures,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["Nodal Office & Administration"])
protected = APIRouter(dependencies=[Depends(get_current_admin)])


class AdminLoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=1, max_length=128)


class StatusUpdateRequest(BaseModel):
    status: str
    remarks: Optional[str] = None


class ServiceRequestAdminCreate(BaseModel):
    student_id: str
    category: str
    title: str
    description: str
    priority: Optional[str] = "NORMAL"
    status: Optional[str] = "SUBMITTED"


# -------------------------------------------------------------
# 1. Nodal Officer Login
# -------------------------------------------------------------
@router.post("/login")
def admin_login(req: AdminLoginRequest, request: Request):
    ip = request.client.host if request.client else "unknown"
    uname = req.username.strip()
    lock_key = f"admin:{ip}:{uname.lower()}"
    retry_after = check_login_lockout(lock_key)
    if retry_after:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    try:
        admins = DataRepository._execute_query(
            "SELECT id, username, name, role, password_hash FROM admins WHERE username = ? LIMIT 1",
            (uname,),
        )
        matched_admin = None
        if admins:
            row = admins[0]
            stored_hash = row.get("password_hash") or ""
            is_hashed = stored_hash.startswith(("$2a$", "$2b$", "$2y$"))
            if is_hashed and verify_password(req.password, stored_hash):
                matched_admin = row
            elif not is_hashed and not settings.IS_PRODUCTION and req.password == stored_hash:
                matched_admin = row

        # Optional env-configured production admin hash
        if not matched_admin and settings.ADMIN_PASSWORD_HASH and uname == settings.ADMIN_USERNAME:
            if verify_password(req.password, settings.ADMIN_PASSWORD_HASH):
                matched_admin = {
                    "id": "ADM_ENV",
                    "username": uname,
                    "name": "Nodal Officer",
                    "role": "Admin",
                }

        # Development-only default fallback (never permitted when ENVIRONMENT=production)
        if not matched_admin and not settings.IS_PRODUCTION and uname == "admin" and req.password.strip() == "admin123":
            matched_admin = {
                "id": "ADM001",
                "username": "admin",
                "name": "Nodal Officer",
                "role": "Chief Nodal Officer",
            }

        if not matched_admin:
            record_login_failure(lock_key)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid administrative credentials.",
            )

        clear_login_failures(lock_key)
        admin_public = {
            "id": matched_admin["id"],
            "username": matched_admin["username"],
            "name": matched_admin["name"],
            "role": matched_admin["role"],
        }
        token = create_admin_token({
            "sub": matched_admin["username"],
            "admin_id": matched_admin["id"],
            "name": matched_admin["name"],
            "display_role": matched_admin["role"],
        })
        return {
            "success": True,
            "token": token,
            "token_type": "bearer",
            "admin": admin_public,
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("Admin login encountered an unexpected error")
        raise HTTPException(status_code=500, detail="Authentication service unavailable.")


# -------------------------------------------------------------
# 2. Complete Services & Requests Overview for Nodal Office
# -------------------------------------------------------------
@protected.get("/overview")
def get_services_overview():
    """
    Returns live university service requests, grievances, club apps,
    facility bookings, lost & found, and hostel requests directly from Neon PostgreSQL.
    """
    try:
        service_requests = DataRepository._execute_query(
            "SELECT * FROM service_requests ORDER BY created_at DESC LIMIT 100"
        )
        grievances = DataRepository._execute_query(
            "SELECT tracking_id as id, description, status, timestamp, withdrawal_reason, student_id FROM studentlife_grievance ORDER BY timestamp DESC LIMIT 100"
        )
        club_apps = DataRepository._execute_query(
            "SELECT id, club_id, student_name, status, timestamp, withdrawal_reason, student_id FROM studentlife_club_application ORDER BY timestamp DESC LIMIT 100"
        )
        bookings = DataRepository._execute_query(
            "SELECT id, facility_id, student_id, date, start_time, end_time, purpose, status FROM bookings ORDER BY date DESC, start_time DESC LIMIT 100"
        )
        lost_and_found = DataRepository._execute_query(
            "SELECT id, student_id, type, title, description, tags, contact_info, status, date_posted, image_url FROM lost_and_found ORDER BY date_posted DESC LIMIT 100"
        )
        hostel_requests = DataRepository._execute_query(
            "SELECT id, student_id, type, details, status, created_at FROM hostel_requests ORDER BY created_at DESC LIMIT 100"
        )

        return {
            "success": True,
            "counts": {
                "service_requests": len(service_requests),
                "grievances": len(grievances),
                "club_applications": len(club_apps),
                "bookings": len(bookings),
                "lost_and_found": len(lost_and_found),
                "hostel_requests": len(hostel_requests),
            },
            "service_requests": service_requests,
            "grievances": grievances,
            "clubApps": club_apps,
            "bookings": bookings,
            "lostAndFound": lost_and_found,
            "hostelRequests": hostel_requests
        }
    except Exception as e:
        return {"success": False, "error": f"Failed to fetch overview: {str(e)}"}


# -------------------------------------------------------------
# 3. Update Status of Any Service Request
# -------------------------------------------------------------
@protected.patch("/service-requests/{request_id}")
def update_service_request_status(request_id: str, req: StatusUpdateRequest):
    try:
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        DataRepository._execute_insert(
            "UPDATE service_requests SET status = ?, updated_at = ? WHERE service_request_id = ? OR request_no = ?",
            (req.status.upper(), now_iso, request_id, request_id)
        )
        return {
            "success": True,
            "message": f"Service request {request_id} updated to {req.status.upper()}."
        }
    except Exception:
        logger.exception("Failed to update service request %s", request_id)
        return {"success": False, "error": "Failed to update service request."}


# -------------------------------------------------------------
# 4. Delete Any Service Request (Permanent Deletion)
# -------------------------------------------------------------
@protected.delete("/service-requests/{request_id}")
def delete_service_request(request_id: str):
    try:
        DataRepository._execute_insert(
            "DELETE FROM service_requests WHERE service_request_id = ? OR request_no = ?",
            (request_id, request_id)
        )
        return {
            "success": True,
            "message": f"Service request {request_id} deleted successfully."
        }
    except Exception:
        logger.exception("Failed to delete service request %s", request_id)
        return {"success": False, "error": "Failed to delete service request."}


# -------------------------------------------------------------
# 5. Generic Ticket Status Update (Grievance, Club, Booking, Lost & Found, Hostel)
# -------------------------------------------------------------
@protected.patch("/tickets/{ticket_type}/{ticket_id}")
def update_generic_ticket_status(ticket_type: str, ticket_id: str, req: StatusUpdateRequest):
    try:
        tt = ticket_type.lower()
        if tt == "grievance":
            DataRepository._execute_insert(
                "UPDATE studentlife_grievance SET status = ? WHERE tracking_id = ?",
                (req.status, ticket_id)
            )
        elif tt == "club":
            DataRepository._execute_insert(
                "UPDATE studentlife_club_application SET status = ? WHERE id = ?",
                (req.status, int(ticket_id))
            )
        elif tt == "booking":
            DataRepository._execute_insert(
                "UPDATE bookings SET status = ? WHERE id = ?",
                (req.status.lower(), int(ticket_id))
            )
        elif tt in ("lost_found", "lostandfound", "lost"):
            DataRepository._execute_insert(
                "UPDATE lost_and_found SET status = ? WHERE id = ?",
                (req.status.lower(), int(ticket_id))
            )
        elif tt == "hostel":
            DataRepository._execute_insert(
                "UPDATE hostel_requests SET status = ? WHERE id = ?",
                (req.status, int(ticket_id))
            )
        else:
            return {"success": False, "error": f"Unsupported ticket type: {ticket_type}"}

        return {
            "success": True,
            "message": f"{ticket_type.capitalize()} {ticket_id} status updated to {req.status}."
        }
    except Exception:
        logger.exception("Failed to update ticket %s/%s", ticket_type, ticket_id)
        return {"success": False, "error": "Failed to update ticket."}


# -------------------------------------------------------------
# 6. Generic Ticket Deletion (Grievance, Club, Booking, Lost & Found, Hostel)
# -------------------------------------------------------------
@protected.delete("/tickets/{ticket_type}/{ticket_id}")
def delete_generic_ticket(ticket_type: str, ticket_id: str):
    try:
        tt = ticket_type.lower()
        if tt == "grievance":
            DataRepository._execute_insert(
                "DELETE FROM studentlife_grievance WHERE tracking_id = ?",
                (ticket_id,)
            )
        elif tt == "club":
            DataRepository._execute_insert(
                "DELETE FROM studentlife_club_application WHERE id = ?",
                (int(ticket_id),)
            )
        elif tt == "booking":
            DataRepository._execute_insert(
                "DELETE FROM bookings WHERE id = ?",
                (int(ticket_id),)
            )
        elif tt in ("lost_found", "lostandfound", "lost"):
            DataRepository._execute_insert(
                "DELETE FROM lost_and_found WHERE id = ?",
                (int(ticket_id),)
            )
        elif tt == "hostel":
            DataRepository._execute_insert(
                "DELETE FROM hostel_requests WHERE id = ?",
                (int(ticket_id),)
            )
        elif tt == "service_request":
            DataRepository._execute_insert(
                "DELETE FROM service_requests WHERE service_request_id = ? OR request_no = ?",
                (ticket_id, ticket_id)
            )
        else:
            return {"success": False, "error": f"Unsupported ticket type: {ticket_type}"}

        return {
            "success": True,
            "message": f"{ticket_type.capitalize()} {ticket_id} deleted permanently."
        }
    except Exception:
        logger.exception("Failed to delete ticket %s/%s", ticket_type, ticket_id)
        return {"success": False, "error": "Failed to delete ticket."}



# -------------------------------------------------------------
# 7. Cognitive Remediations & Disliked Query Audits (Nodal Surveillance)
# -------------------------------------------------------------
class RemediationStatusRequest(BaseModel):
    status: str


class GeminiConfigRequest(BaseModel):
    api_key: Optional[str] = None
    enable_gemini: Optional[bool] = None
    model: Optional[str] = None


@protected.get("/remediations")
def get_cognitive_remediations():
    """
    Retrieves all disliked queries, Gemini audit diagnoses, and instructed
    remediation rules pushed to Neon DB for Nodal Officer surveillance.
    """
    try:
        remediations = DataRepository.get_all_learned_remediations()
        feedback_rows = DataRepository._execute_query("SELECT * FROM message_feedback ORDER BY created_at DESC LIMIT 100")

        active_count = sum(1 for r in remediations if r.get("status") == "ACTIVE" and not r.get("is_expired"))
        policy_count = sum(1 for r in remediations if r.get("status") == "POLICY_PROTECTED")
        inactive_count = sum(1 for r in remediations if r.get("status") == "INACTIVE")
        pending_approval_count = sum(1 for r in remediations if r.get("status") == "PENDING_APPROVAL")
        pending_nodal_count = sum(1 for r in remediations if r.get("status") == "PENDING_NODAL_INPUT" or r.get("data_missing_in_db"))

        return {
            "success": True,
            "summary": {
                "total_audited": len(remediations),
                "active_rules": active_count,
                "policy_protected": policy_count,
                "inactive_rules": inactive_count,
                "pending_approval": pending_approval_count,
                "pending_nodal_input": pending_nodal_count,
                "raw_feedback_count": len(feedback_rows)
            },
            "remediations": remediations,
            "recent_feedback": feedback_rows
        }
    except Exception:
        return {"success": False, "error": "Failed to fetch remediations."}


class ProvideOfficialDataRequest(BaseModel):
    official_information: str


@protected.post("/remediations/{remediation_id}/provide-data")
def provide_remediation_official_data(remediation_id: str, req: ProvideOfficialDataRequest):
    """
    Submits verified institutional facts from the Nodal Officer for a query where facts were missing in DB.
    Grounds the AI with 100% real human-verified information and activates the rule in Neon DB.
    """
    try:
        if not req.official_information.strip():
            return {"success": False, "error": "Official information cannot be empty."}

        success = DataRepository.submit_nodal_remediation_input(remediation_id, req.official_information.strip())
        if not success:
            return {"success": False, "error": "Remediation rule not found."}
        from app.agent.feedback_remediator import FeedbackRemediationService
        FeedbackRemediationService._cache_active_remediations = None
        return {
            "success": success,
            "remediation_id": remediation_id,
            "message": "Official university data successfully recorded and rule activated in Neon DB. Gemini is now grounded with verified factual data for this query."
        }
    except Exception:
        return {"success": False, "error": "Failed to record official information."}


@protected.patch("/remediations/{remediation_id}/status")
def update_remediation_status(remediation_id: str, req: RemediationStatusRequest):
    """Updates a learned remediation status (e.g. ACTIVE, INACTIVE, PENDING_APPROVAL, REJECTED)."""
    try:
        success = DataRepository.update_remediation_status(remediation_id, req.status)
        if not success:
            return {"success": False, "error": "Remediation rule not found."}
        from app.agent.feedback_remediator import FeedbackRemediationService
        FeedbackRemediationService._cache_active_remediations = None
        return {
            "success": success,
            "remediation_id": remediation_id,
            "status": req.status.upper(),
            "message": f"Remediation status updated to {req.status.upper()}."
        }
    except ValueError as ve:
        return {"success": False, "error": str(ve)}
    except Exception:
        return {"success": False, "error": "Failed to update remediation status."}


@protected.delete("/remediations/{remediation_id}")
def delete_remediation_rule(remediation_id: str):
    """Deletes a learned remediation rule permanently from Neon DB."""
    try:
        success = DataRepository.delete_remediation(remediation_id)
        from app.agent.feedback_remediator import FeedbackRemediationService
        FeedbackRemediationService._cache_active_remediations = None
        return {
            "success": success,
            "remediation_id": remediation_id,
            "message": f"Remediation rule {remediation_id} permanently removed."
        }
    except Exception:
        return {"success": False, "error": "Failed to delete remediation rule."}


# -------------------------------------------------------------
# 8. Gemini API Quota, Live Telemetry & Dynamic Key Switcher
# -------------------------------------------------------------
@protected.get("/gemini/status")
def get_gemini_status():
    """
    Returns live Gemini API operational status, key masking, model details,
    and remaining Free Tier quota (15 RPM / 1,500 RPD).
    """
    try:
        from app.config import settings
        from app.agent.feedback_remediator import FeedbackRemediationService

        key = FeedbackRemediationService.get_gemini_api_key()
        enabled = getattr(settings, "ENABLE_GEMINI", False)
        stored_enabled = DataRepository.get_system_setting("ENABLE_GEMINI")
        if stored_enabled is not None:
            enabled = stored_enabled.lower() in ("true", "1", "yes")

        model = DataRepository.get_system_setting("GEMINI_MODEL") or getattr(settings, "GEMINI_MODEL", "gemini-2.5-flash")

        masked_key = ""
        if key:
            if len(key) > 12:
                masked_key = f"{key[:8]}{'*' * 24}{key[-4:]}"
            else:
                masked_key = "********"

        usage = DataRepository.get_gemini_usage_stats()

        return {
            "success": True,
            "enable_gemini": enabled,
            "masked_api_key": masked_key,
            "has_key": bool(key),
            "active_model": model,
            "available_models": [
                "gemini-2.5-flash",
                "gemini-2.5-pro",
                "gemini-2.0-flash",
                "gemini-1.5-flash",
                "gemini-3.5-flash"
            ],
            "quota": usage
        }
    except Exception:
        logger.exception("Failed to fetch Gemini status")
        return {"success": False, "error": "Failed to fetch Gemini status."}


@protected.post("/gemini/config")
def update_gemini_config(req: GeminiConfigRequest):
    """
    Switches or updates the Gemini API key, active model, or enablement status.
    Strictly verifies the key against Google Gemini API before saving to Neon DB.
    """
    import urllib.request
    import urllib.error
    import time
    import os

    try:
        t0 = time.time()

        # If a new API key was submitted, validate via x-goog-api-key header (never URL query params)
        if req.api_key is not None:
            clean_key = req.api_key.strip()
            if clean_key:
                test_url = "https://generativelanguage.googleapis.com/v1beta/models"
                try:
                    req_obj = urllib.request.Request(
                        test_url,
                        headers={"User-Agent": "VIGBOT-Admin/1.0", "x-goog-api-key": clean_key},
                    )
                    with urllib.request.urlopen(req_obj, timeout=12) as resp:
                        latency = int((time.time() - t0) * 1000)
                        DataRepository.log_gemini_call(
                            endpoint="key_verification",
                            model="models_list",
                            status_code=200,
                            latency_ms=latency,
                        )
                except urllib.error.HTTPError as he:
                    latency = int((time.time() - t0) * 1000)
                    DataRepository.log_gemini_call(
                        endpoint="key_verification",
                        model="models_list",
                        status_code=he.code,
                        latency_ms=latency,
                    )
                    if he.code in (400, 403):
                        return {"success": False, "error": "Authentication failed: Gemini rejected the supplied API key."}
                    if he.code == 429:
                        return {"success": False, "error": "Rate limit exceeded (HTTP 429) on supplied Gemini key."}
                    return {"success": False, "error": f"Google Gemini API error (HTTP {he.code})."}
                except Exception:
                    return {"success": False, "error": "Unable to reach Google Gemini API."}

                DataRepository.set_system_setting("GEMINI_API_KEY", clean_key)
                settings.GEMINI_API_KEY = clean_key
                os.environ["GEMINI_API_KEY"] = clean_key

        if req.enable_gemini is not None:
            DataRepository.set_system_setting("ENABLE_GEMINI", "true" if req.enable_gemini else "false")
            settings.ENABLE_GEMINI = req.enable_gemini

        if req.model is not None and req.model.strip():
            clean_model = req.model.strip()
            DataRepository.set_system_setting("GEMINI_MODEL", clean_model)
            settings.GEMINI_MODEL = clean_model

        return {
            "success": True,
            "message": "Gemini configuration verified and updated successfully.",
            "enable_gemini": getattr(settings, "ENABLE_GEMINI", False),
            "active_model": getattr(settings, "GEMINI_MODEL", "gemini-2.5-flash"),
        }
    except Exception:
        logger.exception("Gemini configuration update failed")
        return {"success": False, "error": "Configuration update failed."}


@protected.post("/gemini/ping")
def ping_gemini_connection():
    """Pings Google Gemini API to test current key latency and quota health."""
    import urllib.request
    import urllib.error
    import time
    from app.agent.feedback_remediator import FeedbackRemediationService

    key = FeedbackRemediationService.get_gemini_api_key()
    if not key:
        return {
            "success": False,
            "error": "No Gemini API Key is configured. Please enter and save an API key.",
        }

    t0 = time.time()
    url = "https://generativelanguage.googleapis.com/v1beta/models"
    try:
        req_obj = urllib.request.Request(
            url,
            headers={"User-Agent": "VIGBOT-Admin/1.0", "x-goog-api-key": key},
        )
        with urllib.request.urlopen(req_obj, timeout=10) as resp:
            latency = int((time.time() - t0) * 1000)
            DataRepository.log_gemini_call(
                endpoint="ping",
                model="models_list",
                status_code=200,
                latency_ms=latency,
            )
            return {
                "success": True,
                "status": "Operational",
                "status_code": 200,
                "latency_ms": latency,
                "message": f"Successfully connected to Google Gemini API in {latency}ms.",
            }
    except urllib.error.HTTPError as he:
        latency = int((time.time() - t0) * 1000)
        DataRepository.log_gemini_call(endpoint="ping", model="models_list", status_code=he.code, latency_ms=latency)
        return {
            "success": False,
            "status_code": he.code,
            "latency_ms": latency,
            "error": f"Gemini API returned HTTP {he.code}.",
        }
    except Exception:
        logger.exception("Gemini ping failed")
        return {"success": False, "error": "Failed to reach Gemini API."}


router.include_router(protected)
