from fastapi import APIRouter, HTTPException, Depends, Query
from typing import List
from app.models.schemas import ServiceRequestCreate, ServiceRequestResponse
from app.database import DataRepository, DatabaseSession
from app.security import get_current_student

router = APIRouter(prefix="/service-requests", tags=["Service Requests"])

@router.post("", response_model=ServiceRequestResponse)
def create_service_request(
    req: ServiceRequestCreate,
    current_student: dict = Depends(get_current_student)
):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])
    record = DataRepository.create_service_request(session, req.model_dump())
    return ServiceRequestResponse(**record)

@router.get("", response_model=List[ServiceRequestResponse])
def list_my_service_requests(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_student: dict = Depends(get_current_student),
):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])
    requests = DataRepository.list_service_requests(session, limit=limit, offset=offset)
    return [ServiceRequestResponse(**r) for r in requests]
