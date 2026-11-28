import datetime
import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from app.database import DataRepository, get_db_connection
from app.security import get_current_student

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/community", tags=["Campus Community & Services"])


def _resolve_actor_roll(current_student: Dict[str, Any], claimed_student_id: Optional[str]) -> str:
    """Enforce JWT student identity; block IDOR spoofing when a mismatched student_id is supplied."""
    roll = (current_student.get("roll_no") or "").strip()
    sid = (current_student.get("student_id") or "").strip()
    uid = (current_student.get("user_id") or "").strip()
    allowed = {v.lower() for v in (roll, sid, uid) if v}
    if claimed_student_id and claimed_student_id.strip().lower() not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: cannot perform actions or view records for another student.",
        )
    return roll or sid


# -------------------------------------------------------------
# Pydantic Schemas
# -------------------------------------------------------------
class LostAndFoundReport(BaseModel):
    student_id: Optional[str] = Field(None, max_length=64)
    type: str = Field(..., pattern="^(?i)(lost|found)$", description="'lost' or 'found'")
    title: str = Field(..., min_length=2, max_length=150)
    description: str = Field(..., min_length=2, max_length=2000)
    tags: Optional[str] = Field("", max_length=200)
    contact_info: str = Field(..., min_length=2, max_length=200)
    image_url: Optional[str] = Field(None, max_length=500000)


class LostAndFoundClaim(BaseModel):
    student_id: Optional[str] = Field(None, max_length=64)


class MarketplaceListingCreate(BaseModel):
    student_id: Optional[str] = Field(None, max_length=64)
    title: str = Field(..., min_length=2, max_length=150)
    category: str = Field(..., min_length=2, max_length=64)
    price: float = Field(..., ge=0.0, le=1000000.0)


class BookingCreate(BaseModel):
    facility_id: int = Field(..., ge=1)
    student_id: Optional[str] = Field(None, max_length=64)
    date: str = Field(..., min_length=4, max_length=32)
    start_time: str = Field(..., min_length=3, max_length=16)
    end_time: str = Field(..., min_length=3, max_length=16)
    purpose: str = Field(..., min_length=2, max_length=500)


class EventRegistrationCreate(BaseModel):
    student_id: Optional[str] = Field(None, max_length=64)
    event_name: str = Field(..., min_length=2, max_length=200)


class HostelRequestCreate(BaseModel):
    student_id: Optional[str] = Field(None, max_length=64)
    type: str = Field(..., min_length=2, max_length=64)
    details: str = Field(..., min_length=2, max_length=2000)


# -------------------------------------------------------------
# Helper for safe insert returning
# -------------------------------------------------------------
def _execute_insert_and_commit(query: str, params: tuple = ()) -> List[Dict[str, Any]]:
    import sqlite3
    with get_db_connection() as conn:
        if isinstance(conn, sqlite3.Connection):
            cur = conn.execute(query, params)
            res = []
            if "RETURNING" in query.upper():
                res = [dict(row) for row in cur.fetchall()]
            conn.commit()
            return res
        else:
            query_pg = query.replace("?", "%s")
            with conn.cursor() as cur:
                cur.execute(query_pg, params)
                res = []
                if "RETURNING" in query.upper():
                    res = [dict(row) for row in cur.fetchall()]
            conn.commit()
            return res


# -------------------------------------------------------------
# Lost & Found Endpoints
# -------------------------------------------------------------
@router.get("/lost-and-found")
def get_lost_and_found(
    filter_type: str = Query("all", pattern="^(all|lost|found)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    """
    Fetch open Lost & Found items from Neon PostgreSQL.
    Publicly accessible campus-wide so all students see reported items.
    """
    try:
        if filter_type in ("lost", "found"):
            query = "SELECT * FROM lost_and_found WHERE status = 'open' AND type = ? ORDER BY date_posted DESC LIMIT ? OFFSET ?"
            items = DataRepository._execute_query(query, (filter_type, limit, offset))
        else:
            query = "SELECT * FROM lost_and_found WHERE status = 'open' ORDER BY date_posted DESC LIMIT ? OFFSET ?"
            items = DataRepository._execute_query(query, (limit, offset))
        return {"success": True, "items": items}
    except Exception:
        logger.exception("Failed to fetch lost and found")
        return {"success": False, "error": "Unable to load Lost & Found items.", "items": []}


@router.post("/lost-and-found")
def report_lost_and_found(
    item: LostAndFoundReport,
    current_student: Dict[str, Any] = Depends(get_current_student),
):
    """
    Report a new Lost or Found item directly to Neon PostgreSQL.
    Immediately visible to all students across the university.
    """
    actor_id = _resolve_actor_roll(current_student, item.student_id)
    try:
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        insert_query = """
            INSERT INTO lost_and_found (student_id, type, title, description, tags, contact_info, status, date_posted, image_url)
            VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)
            RETURNING id, student_id, type, title, description, tags, contact_info, status, date_posted, image_url
        """
        rows = _execute_insert_and_commit(
            insert_query,
            (
                actor_id,
                item.type.lower(),
                item.title,
                item.description,
                item.tags or "",
                item.contact_info,
                now_iso,
                item.image_url
            )
        )
        new_id = rows[0]["id"] if rows else None
        return {"success": True, "id": new_id, "item": rows[0] if rows else None}
    except Exception:
        logger.exception("Failed to create lost-and-found report")
        return {"success": False, "error": "Failed to report item."}


@router.post("/lost-and-found/{item_id}/claim")
def claim_lost_and_found(
    item_id: int,
    claim: LostAndFoundClaim,
    current_student: Dict[str, Any] = Depends(get_current_student),
):
    """
    Mark an item as claimed in Neon PostgreSQL.
    """
    actor_id = _resolve_actor_roll(current_student, claim.student_id)
    try:
        items = DataRepository._execute_query("SELECT id, status FROM lost_and_found WHERE id = ?", (item_id,))
        if not items:
            return {"success": False, "error": "Item not found"}

        update_query = "UPDATE lost_and_found SET status = 'claimed' WHERE id = ?"
        _execute_insert_and_commit(update_query, (item_id,))
        return {"success": True, "message": f"Item {item_id} marked as claimed by student {actor_id}"}
    except Exception:
        logger.exception("Failed to claim lost-and-found item %s", item_id)
        return {"success": False, "error": "Failed to claim item."}


# -------------------------------------------------------------
# Marketplace Endpoints
# -------------------------------------------------------------
@router.get("/marketplace")
def get_marketplace(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    """
    Fetch all active marketplace listings from Neon PostgreSQL.
    """
    try:
        listings = DataRepository._execute_query(
            "SELECT * FROM marketplace_listings ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {"success": True, "data": listings}
    except Exception:
        logger.exception("Failed to fetch marketplace listings")
        return {"success": False, "error": "Unable to load marketplace listings.", "data": []}


@router.post("/marketplace")
def create_marketplace_listing(
    listing: MarketplaceListingCreate,
    current_student: Dict[str, Any] = Depends(get_current_student),
):
    """
    Add a new marketplace item to Neon PostgreSQL so any student can purchase/view.
    """
    actor_id = _resolve_actor_roll(current_student, listing.student_id)
    try:
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        insert_query = """
            INSERT INTO marketplace_listings (student_id, title, category, price, status, created_at)
            VALUES (?, ?, ?, ?, 'Available', ?)
            RETURNING id
        """
        rows = _execute_insert_and_commit(
            insert_query,
            (actor_id, listing.title, listing.category, listing.price, now_iso)
        )
        new_id = rows[0]["id"] if rows else None
        return {"success": True, "id": new_id}
    except Exception:
        logger.exception("Failed to create marketplace listing")
        return {"success": False, "error": "Failed to create listing."}


# -------------------------------------------------------------
# Facilities & Bookings Endpoints
# -------------------------------------------------------------
@router.get("/facilities")
def get_facilities(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    try:
        facilities = DataRepository._execute_query(
            "SELECT * FROM facilities ORDER BY id ASC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {"success": True, "facilities": facilities}
    except Exception:
        logger.exception("Failed to fetch facilities")
        return {"success": False, "error": "Unable to load facilities.", "facilities": []}


@router.get("/bookings")
def get_bookings(
    facility_id: Optional[int] = None,
    date: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    try:
        if facility_id and date:
            bookings = DataRepository._execute_query(
                "SELECT * FROM bookings WHERE facility_id = ? AND date = ? AND status = 'confirmed' LIMIT ? OFFSET ?",
                (facility_id, date, limit, offset)
            )
        else:
            bookings = DataRepository._execute_query(
                "SELECT * FROM bookings WHERE status = 'confirmed' ORDER BY date ASC LIMIT ? OFFSET ?",
                (limit, offset),
            )
        return {"success": True, "bookings": bookings}
    except Exception:
        logger.exception("Failed to fetch bookings")
        return {"success": False, "error": "Unable to load bookings.", "bookings": []}


@router.post("/bookings")
def create_facility_booking(
    booking: BookingCreate,
    current_student: Dict[str, Any] = Depends(get_current_student),
):
    actor_id = _resolve_actor_roll(current_student, booking.student_id)
    try:
        insert_query = """
            INSERT INTO bookings (facility_id, student_id, date, start_time, end_time, purpose, status)
            VALUES (?, ?, ?, ?, ?, ?, 'confirmed')
            RETURNING id
        """
        rows = _execute_insert_and_commit(
            insert_query,
            (booking.facility_id, actor_id, booking.date, booking.start_time, booking.end_time, booking.purpose)
        )
        new_id = rows[0]["id"] if rows else None
        return {"success": True, "id": new_id}
    except Exception:
        logger.exception("Failed to create booking")
        return {"success": False, "error": "Failed to create booking."}


# -------------------------------------------------------------
# Campus Polls Endpoints
# -------------------------------------------------------------
@router.get("/polls")
def get_polls(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    try:
        polls = DataRepository._execute_query(
            "SELECT * FROM campus_polls WHERE is_active = 1 OR is_active = true ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {"success": True, "polls": polls}
    except Exception:
        logger.exception("Failed to fetch polls")
        return {"success": False, "error": "Unable to load polls.", "polls": []}


# -------------------------------------------------------------
# Campus Broadcasts & Alerts
# -------------------------------------------------------------
@router.get("/broadcasts")
def get_broadcasts(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    try:
        broadcasts = DataRepository._execute_query(
            "SELECT * FROM broadcast_alerts WHERE is_active = 1 OR is_active = true ORDER BY timestamp DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {"success": True, "broadcasts": broadcasts}
    except Exception:
        logger.exception("Failed to fetch broadcasts")
        return {"success": False, "error": "Unable to load broadcasts.", "broadcasts": []}


# -------------------------------------------------------------
# Campus Locations & Transportation
# -------------------------------------------------------------
@router.get("/locations")
def get_locations(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    try:
        locations = DataRepository._execute_query(
            "SELECT * FROM campus_locations LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {"success": True, "locations": locations}
    except Exception:
        logger.exception("Failed to fetch campus locations")
        return {"success": False, "error": "Unable to load locations.", "locations": []}


@router.get("/transport")
def get_transport(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    try:
        routes = DataRepository._execute_query(
            "SELECT * FROM transportation_routes LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {"success": True, "routes": routes}
    except Exception:
        logger.exception("Failed to fetch transportation routes")
        return {"success": False, "error": "Unable to load transport routes.", "routes": []}


# -------------------------------------------------------------
# Wellness & Alumni
# -------------------------------------------------------------
@router.get("/wellness")
def get_wellness(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    try:
        resources = DataRepository._execute_query(
            "SELECT * FROM wellness_resources LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {"success": True, "resources": resources}
    except Exception:
        logger.exception("Failed to fetch wellness resources")
        return {"success": False, "error": "Unable to load wellness resources.", "resources": []}


@router.get("/alumni")
def get_alumni(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    try:
        mentors = DataRepository._execute_query(
            "SELECT * FROM alumni_mentors LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {"success": True, "mentors": mentors}
    except Exception:
        logger.exception("Failed to fetch alumni mentors")
        return {"success": False, "error": "Unable to load alumni mentors.", "mentors": []}


@router.get("/library")
def get_library(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    try:
        resources = DataRepository._execute_query(
            "SELECT * FROM library_resources LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {"success": True, "resources": resources}
    except Exception:
        logger.exception("Failed to fetch library resources")
        return {"success": False, "error": "Unable to load library resources.", "resources": []}


# -------------------------------------------------------------
# Events Registration
# -------------------------------------------------------------
@router.get("/events")
def get_events(
    student_id: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_student: Dict[str, Any] = Depends(get_current_student),
):
    actor_id = _resolve_actor_roll(current_student, student_id)
    sid = current_student.get("student_id") or actor_id
    try:
        events = DataRepository._execute_query(
            "SELECT * FROM event_registrations WHERE LOWER(student_id) IN (LOWER(?), LOWER(?)) LIMIT ? OFFSET ?",
            (actor_id, sid, limit, offset),
        )
        return {"success": True, "events": events}
    except Exception:
        logger.exception("Failed to fetch events")
        return {"success": False, "error": "Unable to load events.", "events": []}


@router.post("/events/register")
def register_event(
    reg: EventRegistrationCreate,
    current_student: Dict[str, Any] = Depends(get_current_student),
):
    actor_id = _resolve_actor_roll(current_student, reg.student_id)
    try:
        qr = f"QR-{actor_id}-{int(datetime.datetime.now().timestamp())}"
        rows = _execute_insert_and_commit(
            "INSERT INTO event_registrations (student_id, event_name, qr_code, status) VALUES (?, ?, ?, 'Registered') RETURNING id",
            (actor_id, reg.event_name, qr)
        )
        return {"success": True, "id": rows[0]["id"] if rows else None}
    except Exception:
        logger.exception("Failed to register event")
        return {"success": False, "error": "Failed to register event."}


# -------------------------------------------------------------
# Hostel Management
# -------------------------------------------------------------
@router.get("/hostel")
def get_hostel_requests(
    student_id: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_student: Dict[str, Any] = Depends(get_current_student),
):
    actor_id = _resolve_actor_roll(current_student, student_id)
    sid = current_student.get("student_id") or actor_id
    try:
        requests = DataRepository._execute_query(
            "SELECT * FROM hostel_requests WHERE LOWER(student_id) IN (LOWER(?), LOWER(?)) ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (actor_id, sid, limit, offset),
        )
        return {"success": True, "requests": requests}
    except Exception:
        logger.exception("Failed to fetch hostel requests")
        return {"success": False, "error": "Unable to fetch hostel requests.", "requests": []}


@router.post("/hostel")
def create_hostel_request(
    req: HostelRequestCreate,
    current_student: Dict[str, Any] = Depends(get_current_student),
):
    actor_id = _resolve_actor_roll(current_student, req.student_id)
    try:
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        rows = _execute_insert_and_commit(
            "INSERT INTO hostel_requests (student_id, type, details, status, created_at) VALUES (?, ?, ?, 'Pending', ?) RETURNING id",
            (actor_id, req.type, req.details, now_iso)
        )
        return {"success": True, "id": rows[0]["id"] if rows else None}
    except Exception:
        logger.exception("Failed to create hostel request")
        return {"success": False, "error": "Failed to create hostel request."}
