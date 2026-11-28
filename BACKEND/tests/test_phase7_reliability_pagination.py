"""
Phase 7 Performance & Reliability Tests:
- Health DB readiness check
- Correlation ID header & consistent JSON error handlers (zero stack traces)
- Backward-compatible pagination on list endpoints
- No blocking sync I/O inside async FastAPI route handlers
- N+1 query elimination in DataRepository.get_subject_faculty
"""

import inspect
from unittest.mock import patch

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.config import settings
from app.database import DataRepository, DatabaseSession, invalidate_catalog_cache
from app.main import app, create_app
from app.security import create_access_token, create_admin_token


def test_health_endpoints_include_db_probe_and_classifier_status():
    client = TestClient(app)
    for path in ("/health", "/api/v1/health"):
        resp = client.get(path)
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "healthy"
        assert data["database"] == "ok"
        assert isinstance(data["db_latency_ms"], (int, float))
        assert data["classifier_loaded"] is True
        assert data["rls_guardrail_enforced"] is True
        assert resp.headers.get("X-Request-ID")


def test_correlation_id_and_consistent_error_json_no_stack_trace():
    client = TestClient(app)
    # 1. Echoes valid caller correlation ID on HTTP errors cleanly
    r404 = client.get("/api/v1/nonexistent-route", headers={"X-Request-ID": "trace-abc-123"})
    assert r404.status_code == 404
    assert r404.headers.get("X-Request-ID") == "trace-abc-123"
    body404 = r404.json()
    assert body404["error_code"] == "HTTP_404"
    assert body404["request_id"] == "trace-abc-123"

    # 2. Validation error returns structured error_code without tracebacks
    r422 = client.get("/api/v1/faculty?limit=0")
    assert r422.status_code == 422
    body422 = r422.json()
    assert body422["error_code"] == "VALIDATION_ERROR"
    assert body422["request_id"]

    # 3. Unhandled internal exception returns sanitized 500 JSON with zero traceback leak
    isolated = create_app(settings)
    from app.middleware.security_middleware import SecurityMiddleware
    isolated.add_middleware(SecurityMiddleware)

    @isolated.get("/boom")
    def boom():
        raise RuntimeError("sensitive_db_password_should_never_leak")

    err_client = TestClient(isolated, raise_server_exceptions=False)
    r500 = err_client.get("/boom", headers={"X-Request-ID": "trace-500-check"})
    assert r500.status_code == 500
    body500 = r500.json()
    assert body500["error_code"] == "INTERNAL_ERROR"
    assert body500["request_id"] == "trace-500-check"
    assert "sensitive_db_password" not in r500.text
    assert "Traceback" not in r500.text


def test_sync_io_routes_are_not_blocking_async_event_loop():
    async_api_routes = []
    for route in app.routes:
        if isinstance(route, APIRoute) and inspect.iscoroutinefunction(route.endpoint):
            async_api_routes.append(f"{route.methods} {route.path} -> {route.endpoint.__name__}")
    assert async_api_routes == [], f"Unexpected async route(s) performing blocking I/O: {async_api_routes}"


def test_pagination_parameters_on_unbounded_endpoints():
    student = DataRepository.get_student_by_username("251FA04E13") or DataRepository.get_student_by_username("24CSE001")
    tok = create_access_token({
        "sub": student.get("user_id", student["student_id"]),
        "student_id": student["student_id"],
        "roll_no": student["roll_no"],
        "full_name": student["full_name"],
    })
    admin_tok = create_admin_token({"sub": "admin", "username": "admin"})
    client = TestClient(app)

    r_fac = client.get("/api/v1/faculty?limit=2&offset=0")
    assert r_fac.status_code == 200
    assert len(r_fac.json()) <= 2

    r_stu = client.get("/api/v1/students?limit=3&offset=1", headers={"Authorization": f"Bearer {admin_tok}"})
    assert r_stu.status_code == 200
    assert len(r_stu.json()) <= 3

    r_ana = client.get("/api/v1/analytics/daily?limit=5&offset=0")
    assert r_ana.status_code == 200
    assert len(r_ana.json()) <= 5

    r_convs = client.get("/api/v1/conversations?limit=5&offset=0", headers={"Authorization": f"Bearer {tok}"})
    assert r_convs.status_code == 200
    assert isinstance(r_convs.json(), list)

    r_reqs = client.get("/api/v1/service-requests?limit=5&offset=0", headers={"Authorization": f"Bearer {tok}"})
    assert r_reqs.status_code == 200
    assert isinstance(r_reqs.json(), list)

    r_lnf = client.get("/api/v1/community/lost-and-found?limit=2&offset=0")
    assert r_lnf.status_code == 200
    assert len(r_lnf.json()["items"]) <= 2


def test_get_subject_faculty_avoids_n_plus_1_queries():
    student = DataRepository.get_student_by_username("251FA04E13") or DataRepository.get_student_by_username("24CSE001")
    session = DatabaseSession(student_id=student["student_id"], user_id=student.get("user_id"))
    invalidate_catalog_cache("faculty_directory")

    real_exec = DataRepository._execute_query
    queries_executed = []

    def spy_exec(q, params=()):
        queries_executed.append(q)
        return real_exec(q, params)

    with patch.object(DataRepository, "_execute_query", side_effect=spy_exec):
        res = DataRepository.get_subject_faculty(session)
        assert isinstance(res, list)
        faculty_queries = [q for q in queries_executed if "FROM faculty" in q]
        assert len(faculty_queries) <= 1, f"Expected <= 1 faculty query, saw {len(faculty_queries)}"

        # Second call reuses catalog cache -> 0 faculty queries
        queries_executed.clear()
        DataRepository.get_subject_faculty(session)
        faculty_queries_2 = [q for q in queries_executed if "FROM faculty" in q]
        assert len(faculty_queries_2) == 0
