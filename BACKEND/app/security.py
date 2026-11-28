from datetime import datetime, timedelta, timezone
from collections import defaultdict, deque
from threading import Lock
from typing import Optional, Dict, Any
import time
import uuid

import bcrypt
import jwt
from jwt import InvalidTokenError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.config import settings

# Bearer security scheme
security_scheme = HTTPBearer()

# ponytail: in-memory single-process JTI blacklist and failure tracker (max 10k JTIs, swap to Redis when scaling multi-worker)
_REVOKED_JTIS: Dict[str, float] = {}
_FAILED_LOGINS: Dict[str, deque] = defaultdict(deque)
_LOCKOUT_UNTIL: Dict[str, float] = {}
_SEC_LOCK = Lock()


def _truncate_bcrypt_bytes(password: str) -> bytes:
    return (password or "").encode("utf-8")[:72]


def get_password_hash(password: str) -> str:
    hashed = bcrypt.hashpw(_truncate_bcrypt_bytes(password), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not plain_password or not hashed_password:
        return False

    if hashed_password.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            return bcrypt.checkpw(_truncate_bcrypt_bytes(plain_password), hashed_password.encode("utf-8"))
        except Exception:
            return False

    # Never accept unhashed / demo shortcuts in production
    if settings.IS_PRODUCTION:
        return False

    p_clean = plain_password.strip().lower().replace("-", "").replace(" ", "")
    h_clean = hashed_password.strip().lower().replace("-", "").replace(" ", "")
    if p_clean == h_clean or p_clean == "student123" or hashed_password == f"mock:{plain_password}":
        return True
    return False


def revoke_token(token: str) -> None:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM], options={"verify_exp": False})
    except InvalidTokenError:
        return
    jti = payload.get("jti")
    exp = float(payload.get("exp") or (time.time() + 86400))
    if not jti:
        return
    now = time.time()
    with _SEC_LOCK:
        if len(_REVOKED_JTIS) > 10000:
            expired = [k for k, v in _REVOKED_JTIS.items() if v <= now]
            for k in expired:
                del _REVOKED_JTIS[k]
        _REVOKED_JTIS[jti] = exp


def is_token_revoked(jti: Optional[str]) -> bool:
    if not jti:
        return False
    now = time.time()
    with _SEC_LOCK:
        exp = _REVOKED_JTIS.get(jti)
        if exp is None:
            return False
        if exp <= now:
            _REVOKED_JTIS.pop(jti, None)
            return False
        return True


def check_login_lockout(key: str) -> Optional[int]:
    now = time.time()
    with _SEC_LOCK:
        until = _LOCKOUT_UNTIL.get(key)
        if until and until > now:
            return max(1, int(until - now))
        if until and until <= now:
            _LOCKOUT_UNTIL.pop(key, None)
            _FAILED_LOGINS.pop(key, None)
    return None


def record_login_failure(key: str) -> Optional[int]:
    now = time.time()
    window = settings.AUTH_LOCKOUT_SECONDS
    with _SEC_LOCK:
        q = _FAILED_LOGINS[key]
        while q and now - q[0] > window:
            q.popleft()
        q.append(now)
        if len(q) >= settings.AUTH_MAX_FAILED_ATTEMPTS:
            until = now + settings.AUTH_LOCKOUT_SECONDS
            _LOCKOUT_UNTIL[key] = until
            return settings.AUTH_LOCKOUT_SECONDS
    return None


def clear_login_failures(key: str) -> None:
    with _SEC_LOCK:
        _FAILED_LOGINS.pop(key, None)
        _LOCKOUT_UNTIL.pop(key, None)


def reset_security_state_for_tests() -> None:
    with _SEC_LOCK:
        _REVOKED_JTIS.clear()
        _FAILED_LOGINS.clear()
        _LOCKOUT_UNTIL.clear()


def _create_jwt(data: dict, token_type: str, expires_delta: timedelta) -> str:
    now = datetime.now(timezone.utc)
    to_encode = data.copy()
    to_encode.update({
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
        "jti": uuid.uuid4().hex,
        "token_type": token_type,
    })
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    delta = expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return _create_jwt(data, "access", delta)


def create_refresh_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    delta = expires_delta or timedelta(minutes=settings.REFRESH_TOKEN_EXPIRE_MINUTES)
    return _create_jwt(data, "refresh", delta)


def create_admin_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    delta = expires_delta or timedelta(hours=8)
    payload = {**data, "role": "admin"}
    return _create_jwt(payload, "admin", delta)


def decode_token(token: str, expected_type: Optional[str] = None) -> Dict[str, Any]:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials or token expired",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except InvalidTokenError:
        raise credentials_exception

    if is_token_revoked(payload.get("jti")):
        raise credentials_exception

    tok_type = payload.get("token_type") or "access"
    if expected_type and tok_type != expected_type:
        raise credentials_exception

    return payload


async def get_current_student(
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme)
) -> Dict[str, Any]:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials or token expired",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_token(credentials.credentials, expected_type="access")
    user_id = payload.get("sub")
    student_id = payload.get("student_id")
    if not user_id or not student_id:
        raise credentials_exception
    return {
        "user_id": user_id,
        "student_id": student_id,
        "roll_no": payload.get("roll_no"),
        "full_name": payload.get("full_name") or "Student",
        "programme_code": payload.get("programme_code") or "UNKNOWN",
        "jti": payload.get("jti"),
    }


async def get_current_admin(
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme)
) -> Dict[str, Any]:
    payload = decode_token(credentials.credentials, expected_type="admin")
    if (payload.get("role") or "").lower() != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required",
        )
    return {
        "id": payload.get("admin_id") or payload.get("sub"),
        "username": payload.get("sub"),
        "name": payload.get("name") or "Administrator",
        "role": payload.get("display_role") or "Admin",
    }
