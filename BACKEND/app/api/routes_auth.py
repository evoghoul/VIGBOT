from typing import Optional
from fastapi import APIRouter, HTTPException, Depends, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings
from app.models.schemas import LoginRequest, RefreshTokenRequest, Token, StudentProfile
from app.database import DataRepository, DatabaseSession
from app.security import (
    verify_password,
    create_access_token,
    create_refresh_token,
    decode_token,
    revoke_token,
    get_current_student,
    check_login_lockout,
    record_login_failure,
    clear_login_failures,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])
optional_bearer = HTTPBearer(auto_error=False)


def _client_key(request: Request, username: str) -> str:
    ip = request.client.host if request.client else "unknown"
    return f"student:{ip}:{username.strip().lower()}"


@router.post("/login", response_model=Token)
async def login(req: LoginRequest, request: Request):
    key = _client_key(request, req.username)
    retry_after = check_login_lockout(key)
    if retry_after:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    student = DataRepository.get_student_by_username(req.username)
    if not student:
        record_login_failure(key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    stored_hash = student.get("password_hash") or ""
    is_valid = verify_password(req.password, stored_hash)

    # Legacy dev-only convenience format firstname@regdnumber (explicitly disabled in production)
    if not is_valid and not settings.IS_PRODUCTION:
        full_name = student.get("full_name") or ""
        first_name = full_name.strip().split()[0] if full_name.strip() else ""
        roll_no = student.get("roll_no") or ""
        expected_pwd = f"{first_name}@{roll_no}".lower()
        if req.password.strip().lower() == expected_pwd:
            is_valid = True

    if not is_valid:
        record_login_failure(key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    clear_login_failures(key)
    token_payload = {
        "sub": student["user_id"],
        "student_id": student["student_id"],
        "roll_no": student["roll_no"],
        "full_name": student["full_name"],
        "programme_code": student["programme_code"],
    }

    access_token = create_access_token(token_payload)
    refresh_token = create_refresh_token(token_payload)
    return Token(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        student_id=student["student_id"],
        roll_no=student["roll_no"],
        full_name=student["full_name"],
        programme_code=student["programme_code"],
    )


@router.post("/refresh", response_model=Token)
async def refresh_access_token(req: RefreshTokenRequest):
    payload = decode_token(req.refresh_token, expected_type="refresh")
    student_id = payload.get("student_id")
    if not student_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    session = DatabaseSession(student_id=student_id, user_id=payload.get("sub", student_id))
    profile = DataRepository.get_student_profile(session)
    if not profile:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Student account not found")

    token_payload = {
        "sub": payload.get("sub") or profile["student_id"],
        "student_id": profile["student_id"],
        "roll_no": profile["roll_no"],
        "full_name": profile["full_name"],
        "programme_code": profile["programme_code"],
    }
    revoke_token(req.refresh_token)
    return Token(
        access_token=create_access_token(token_payload),
        refresh_token=create_refresh_token(token_payload),
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        student_id=profile["student_id"],
        roll_no=profile["roll_no"],
        full_name=profile["full_name"],
        programme_code=profile["programme_code"],
    )


@router.post("/logout")
async def logout(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(optional_bearer),
    body: Optional[RefreshTokenRequest] = None,
):
    if credentials and credentials.credentials:
        revoke_token(credentials.credentials)
    if body and body.refresh_token:
        revoke_token(body.refresh_token)
    return {"status": "logged_out"}


@router.get("/me", response_model=StudentProfile)
async def get_my_profile(current_student: dict = Depends(get_current_student)):
    session = DatabaseSession(student_id=current_student["student_id"], user_id=current_student["user_id"])
    profile = DataRepository.get_student_profile(session)
    if not profile:
        raise HTTPException(status_code=404, detail="Student profile not found")
    return StudentProfile(**profile)
