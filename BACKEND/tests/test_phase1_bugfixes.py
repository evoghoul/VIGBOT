"""Regression tests for Phase 1 discovered bugs."""

import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "BACKEND"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agent.nlu_engine import NLUEngine  # noqa: E402
from app.agent.capability_registry import find_matching_capability  # noqa: E402


def test_hostel_mess_timings_at_vignan_vihar_routes_to_hostel_not_map():
    q = "What are hostel mess dinner timings at Vignan Vihar?"
    cap = find_matching_capability(q)
    assert cap is not None
    assert cap["feature_id"] == "hostel", f"Expected 'hostel', got {cap['feature_id']}"

    res = NLUEngine.classify_and_reason(None, q, [], {})
    assert res["category"] == "HOSTEL"
    assert "7:30" in res["content"] or "dinner" in res["content"].lower()


def test_directional_and_informational_vignan_vihar_still_route_to_map():
    for q in ("Where is Vignan Vihar?", "Where is the mess", "What is N-Block?"):
        cap = find_matching_capability(q)
        assert cap is not None and cap["feature_id"] == "map"


def test_root_pytest_collect_no_import_mismatch():
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, f"Root pytest collection failed:\n{r.stdout}\n{r.stderr}"


def test_docker_compose_db_name_consistent():
    dc = (BACKEND_DIR / "docker-compose.yml").read_text(encoding="utf-8")
    db_match = re.search(r"POSTGRES_DB:\s*(\S+)", dc)
    url_match = re.search(r"DATABASE_URL=postgresql://[^\s/]+/(\S+)", dc)
    assert db_match and url_match
    assert db_match.group(1) == url_match.group(1)
    assert "SECRET_KEY=production-secret-key-vigbot" not in dc


def test_generate_deterministic_fallback_academic_query_no_name_error():
    """Verify generate_deterministic_fallback handles academic query without NameError."""
    res = NLUEngine.generate_deterministic_fallback(
        session=None,
        query="Explain binary search algorithm and time complexity",
        active_subject="Data Structures",
        language="en"
    )
    assert res is not None
    assert isinstance(res, str)
    assert "binary search" in res.lower() or "search" in res.lower() or "algorithm" in res.lower()

