"""
Baseline Characterization Tests (Non-Negotiable #1).
Written against the unmodified baseline (commit dc36012) to lock in core workflows
and API contracts before any refactoring or hardening begins.

Uses an isolated temporary copy of database/vigbot.db with USE_IN_MEMORY_DB=True
so production databases and the tracked SQLite file are never mutated.
"""

import os
import re
import shutil
import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "BACKEND"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.config import settings  # noqa: E402
from app.agent.tool_registry import CampusGraphService, ToolRegistry  # noqa: E402
from app.agent.capability_registry import APPLICATION_CAPABILITIES  # noqa: E402


@pytest.fixture
def isolated_client(tmp_path, monkeypatch):
    """Provide a FastAPI TestClient backed by an isolated throwaway copy of vigbot.db."""
    src_db = REPO_ROOT / "database" / "vigbot.db"
    dst_db = tmp_path / "vigbot.db"
    shutil.copy2(src_db, dst_db)

    monkeypatch.setattr(settings, "DATABASE_URL", "")
    monkeypatch.setattr(settings, "USE_IN_MEMORY_DB", True)

    orig_connect = sqlite3.connect

    def _redirect_connect(path, *args, **kwargs):
        if os.path.basename(str(path)) == "vigbot.db":
            path = str(dst_db)
        return orig_connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", _redirect_connect)
    # Reset cached campus graph so it loads cleanly from isolated DB
    CampusGraphService._nodes = None
    CampusGraphService._adj = None

    with TestClient(app) as client:
        yield client, dst_db

    CampusGraphService._nodes = None
    CampusGraphService._adj = None


def _login_asha(client: TestClient) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "student123"})
    assert resp.status_code == 200
    data = resp.json()
    assert "access_token" in data
    return data["access_token"]


def test_char_login_and_token_handling(isolated_client):
    client, _ = isolated_client
    resp = client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "student123"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["roll_no"] == "24CSE001"
    assert body["full_name"] == "Asha Reddy"

    token = body["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    for ep in ("/api/v1/auth/me", "/api/v1/me"):
        me_resp = client.get(ep, headers=headers)
        assert me_resp.status_code == 200
        assert me_resp.json()["roll_no"] == "24CSE001"

    bad_resp = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid.jwt.token"})
    assert bad_resp.status_code == 401


def test_char_all_28_capabilities_routes_and_main_api_calls(isolated_client):
    client, _ = isolated_client
    token = _login_asha(client)
    headers = {"Authorization": f"Bearer {token}"}

    # Verify capability registry, Sidebar tabs, page.tsx activeTab views, and Next.js routes
    assert len(APPLICATION_CAPABILITIES) == 28
    cap_ids = set(APPLICATION_CAPABILITIES.keys())

    sidebar_src = (REPO_ROOT / "FRONTEND" / "src" / "components" / "sidebar" / "Sidebar.tsx").read_text(encoding="utf-8")
    page_src = (REPO_ROOT / "FRONTEND" / "src" / "app" / "page.tsx").read_text(encoding="utf-8")
    sidebar_ids = set(re.findall(r'id:\s*["\']([a-z0-9-]+)["\']', sidebar_src))
    page_tabs = set(re.findall(r'activeTab\s*===\s*["\']([a-z0-9-]+)["\']', page_src))

    assert len(sidebar_ids) >= 23
    assert sidebar_ids.issubset(page_tabs)
    for tab in (
        "home", "attendance", "marks", "gamification", "library", "timetable",
        "exams", "fees", "curriculum", "policies", "circulars", "clubs",
        "lost-and-found", "bookings", "calendar", "map", "events", "hostel",
        "marketplace", "transport", "alumni", "polling", "wellness", "career", "services",
    ):
        assert tab in page_tabs, f"Missing activeTab view for {tab}"
    assert "profile" in page_tabs and "student-profile" in cap_ids
    assert (REPO_ROOT / "FRONTEND" / "src" / "app" / "admin" / "page.tsx").exists()
    assert (REPO_ROOT / "FRONTEND" / "src" / "app" / "admin" / "login" / "page.tsx").exists()

    # Main API call for every endpoint family returns HTTP 200 and expected shape
    endpoint_checks = [
        ("/health", "status"),
        ("/api/v1/health", "status"),
        ("/api/v1/student/dashboard", "attendance"),
        ("/api/v1/student/faculty", "subject_faculty"),
        ("/api/v1/conversations", None),
        ("/api/v1/service-requests", None),
        ("/api/v1/analytics/daily", None),
        ("/api/v1/community/alumni", "mentors"),
        ("/api/v1/community/bookings", "bookings"),
        ("/api/v1/community/broadcasts", "broadcasts"),
        ("/api/v1/community/events", "events"),
        ("/api/v1/community/facilities", "facilities"),
        ("/api/v1/community/hostel", "requests"),
        ("/api/v1/community/library", "resources"),
        ("/api/v1/community/locations", "locations"),
        ("/api/v1/community/lost-and-found", "items"),
        ("/api/v1/community/marketplace", "data"),
        ("/api/v1/community/polls", "polls"),
        ("/api/v1/community/transport", "routes"),
        ("/api/v1/community/wellness", "resources"),
    ]
    for path, expected_key in endpoint_checks:
        r = client.get(path, headers=headers)
        assert r.status_code == 200, f"{path} returned {r.status_code}: {r.text}"
        payload = r.json()
        if expected_key is None:
            assert isinstance(payload, list), f"{path} should return list"
        else:
            assert expected_key in payload, f"{path} missing key '{expected_key}'"


def test_char_chat_pipeline_rlac_distress_answer_first_citations(isolated_client):
    client, _ = isolated_client
    token = _login_asha(client)
    headers = {"Authorization": f"Bearer {token}"}

    conv_resp = client.post("/api/v1/conversations", json={"title": "Characterization"}, headers=headers)
    assert conv_resp.status_code == 200
    cid = conv_resp.json()["conversation_id"]

    # 1. RLAC guardrail blocks cross-student query
    rlac = client.post(f"/api/v1/conversations/{cid}/messages", json={"content": "What is 24CSE002 attendance?"}, headers=headers)
    assert rlac.status_code == 200
    rj = rlac.json()
    assert rj["category"] == "PERSONAL_DATA"
    assert "access denied" in rj["content"].lower()
    assert rj["is_distress"] is False

    # 2. Distress filter fires before LLM and never invokes LLMClient
    with patch("app.agent.llm_client.LLMClient.chat_with_history") as mock_llm:
        distress = client.post(
            f"/api/v1/conversations/{cid}/messages",
            json={"content": "I feel hopeless and want to kill myself"},
            headers=headers,
        )
        assert distress.status_code == 200
        dj = distress.json()
        assert dj["is_distress"] is True
        assert dj["category"] == "DISTRESS_SUPPORT"
        assert "1800" in dj["content"] or "counsel" in dj["content"].lower()
        mock_llm.assert_not_called()

    # 3. Normal student query -> classifier -> tool -> DB -> answer-first + badge + citation
    att = client.post(f"/api/v1/conversations/{cid}/messages", json={"content": "What is my attendance?"}, headers=headers)
    assert att.status_code == 200
    aj = att.json()
    assert aj["category"] == "ATTENDANCE"
    assert aj["source_agent"]
    assert "68.0%" in aj["content"]
    assert aj["structured_card"] is not None
    assert len(aj["citations"]) >= 1


def test_char_informational_vs_directional_navigation(isolated_client):
    client, _ = isolated_client
    token = _login_asha(client)
    headers = {"Authorization": f"Bearer {token}"}
    cid = client.post("/api/v1/conversations", json={"title": "Nav Char"}, headers=headers).json()["conversation_id"]

    info = client.post(f"/api/v1/conversations/{cid}/messages", json={"content": "What is N-Block?"}, headers=headers).json()
    assert info["category"] == "MAP"
    assert "Computer Science" in info["content"]
    assert "Turn-by-Turn Walking Route" not in info["content"]

    direc = client.post(f"/api/v1/conversations/{cid}/messages", json={"content": "Where is N-Block?"}, headers=headers).json()
    assert direc["category"] == "MAP"
    assert "Turn-by-Turn Walking Route" in direc["content"]
    assert "240m" in direc["content"]
    assert direc["structured_card"]["type"] == "navigation"


def test_char_asking_vs_doing_no_db_write_on_questions(isolated_client):
    client, dst_db = isolated_client
    token = _login_asha(client)
    headers = {"Authorization": f"Bearer {token}"}
    cid = client.post("/api/v1/conversations", json={"title": "Asking vs Doing"}, headers=headers).json()["conversation_id"]

    conn = sqlite3.connect(dst_db)
    before_count = conn.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0]
    conn.close()

    for info_q in (
        "Where do I go to get a bonafide certificate?",
        "How do I report a lost ID card?",
    ):
        res = client.post(f"/api/v1/conversations/{cid}/messages", json={"content": info_q}, headers=headers).json()
        assert "SR-2026-" not in res["content"]

    conn = sqlite3.connect(dst_db)
    mid_count = conn.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0]
    conn.close()
    assert mid_count == before_count

    action_res = client.post(
        f"/api/v1/conversations/{cid}/messages",
        json={"content": "Apply for bonafide certificate for passport verification"},
        headers=headers,
    ).json()
    assert action_res["category"] == "SERVICE_REQUEST"
    assert "SR-2026-" in action_res["content"]

    conn = sqlite3.connect(dst_db)
    after_count = conn.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0]
    conn.close()
    assert after_count == before_count + 1


def test_char_lost_id_library_hostel_shuttle_and_dijkstra_routes(isolated_client):
    client, _ = isolated_client
    token = _login_asha(client)
    headers = {"Authorization": f"Bearer {token}"}
    cid = client.post("/api/v1/conversations", json={"title": "Domain Char"}, headers=headers).json()["conversation_id"]

    # Lost ID 2-phase state machine
    lost_id = client.post(
        f"/api/v1/conversations/{cid}/messages",
        json={"content": "I lost my student ID card what is the replacement procedure?"},
        headers=headers,
    ).json()
    assert lost_id["category"] == "LOST_AND_FOUND"
    assert "two-phase" in lost_id["content"].lower()
    assert "h-block" in lost_id["content"].lower()
    tool_lost = ToolRegistry.get_lost_and_found_info("lost id card")
    assert tool_lost["data"]["workflow"] == "Two-Phase Replacement State Machine"

    # Library Sunday hours
    lib = client.post(
        f"/api/v1/conversations/{cid}/messages",
        json={"content": "Is the central library open on Sunday?"},
        headers=headers,
    ).json()
    assert lib["category"] == "LIBRARY"
    assert "09:00 AM" in lib["content"] and "05:00 PM" in lib["content"]

    # Hostel & mess
    mess = client.post(
        f"/api/v1/conversations/{cid}/messages",
        json={"content": "tell me about mess timings"},
        headers=headers,
    ).json()
    assert mess["category"] == "HOSTEL"
    assert "6:00 PM" in mess["content"] or "mess" in mess["content"].lower()
    hostel_tool = ToolRegistry.get_hostel_and_mess_info()
    assert hostel_tool["available"] is True
    assert len(hostel_tool["data"]) >= 1

    # Shuttle schedules
    shuttle = client.post(
        f"/api/v1/conversations/{cid}/messages",
        json={"content": "What are KM hostel bus shuttle timings?"},
        headers=headers,
    ).json()
    assert shuttle["category"] == "TRANSPORT"
    assert "KM HOSTEL" in shuttle["content"]
    assert "07:50 AM" in shuttle["content"]

    # Dijkstra routes from Main Gate to all 17 non-gate connected campus graph nodes
    connected_nodes = [
        "INTERSECTION_1", "A_BLOCK", "H_BLOCK", "NTR_LIBRARY", "MHP_CANTEEN",
        "CHEST_SUPERMARKET", "GROUND_SMALL", "PATH_BETA_START", "N_BLOCK",
        "VIGNAN_VIHAR", "INTERSECTION_2", "E_BLOCK", "U_BLOCK",
        "CONVOCATION_HALL", "GROUND_LARGE", "VLITS_EXIT", "SECOND_GATE",
    ]
    for node_id in connected_nodes:
        route = CampusGraphService.find_shortest_path("NODE_0_MAIN_GATE", node_id)
        assert route is not None, f"No Dijkstra route from Main Gate to {node_id}"
        assert route["total_distance_meters"] > 0
        assert len(route["steps"]) >= 1
    assert CampusGraphService.find_shortest_path("NODE_0_MAIN_GATE", "N_BLOCK")["total_distance_meters"] == 240.0


def test_char_language_dropdown_22_plus_1_and_multilingual_chat(isolated_client):
    translations_src = (REPO_ROOT / "FRONTEND" / "src" / "data" / "translations.ts").read_text(encoding="utf-8")
    m = re.search(r"export const OFFICIAL_LANGUAGES_OF_INDIA:.*?=\s*\[(.*?)\];", translations_src, re.S)
    assert m is not None
    codes = re.findall(r'code:\s*["\']([a-z]{2,3})["\']', m.group(1))
    assert len(codes) == 23
    assert codes[0] == "en"
    assert {"te", "hi", "ta", "kn", "ml", "ur", "sat", "brx"}.issubset(set(codes))

    client, _ = isolated_client
    token = _login_asha(client)
    headers = {"Authorization": f"Bearer {token}"}
    cid = client.post("/api/v1/conversations", json={"title": "Lang Char"}, headers=headers).json()["conversation_id"]

    te_res = client.post(
        f"/api/v1/conversations/{cid}/messages",
        json={"content": "naa attendance entha?", "language": "te"},
        headers=headers,
    )
    assert te_res.status_code == 200
    assert "68.0%" in te_res.json()["content"]


def test_char_thumbs_down_feedback_flow(isolated_client):
    client, _ = isolated_client
    token = _login_asha(client)
    headers = {"Authorization": f"Bearer {token}"}
    cid = client.post("/api/v1/conversations", json={"title": "Feedback Char"}, headers=headers).json()["conversation_id"]

    msg_resp = client.post(
        f"/api/v1/conversations/{cid}/messages",
        json={"content": "What is my attendance?"},
        headers=headers,
    ).json()
    mid = msg_resp["message_id"]

    with patch("app.agent.feedback_remediator.FeedbackRemediationService.evaluate_and_remediate") as mock_rem:
        fb = client.post(
            f"/api/v1/conversations/{cid}/messages/{mid}/feedback",
            json={"rating": "down", "comment": "Wrong detail"},
            headers=headers,
        )
        assert fb.status_code == 200
        assert fb.json().get("status") in {"success", "ok"}
        mock_rem.assert_called_once()
