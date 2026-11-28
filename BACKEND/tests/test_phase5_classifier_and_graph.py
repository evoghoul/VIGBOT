"""
Phase 5 Tests: Intent Classifier Determinism/Version/Thresholds & Campus Navigation Reachability.
"""

import json
import os
import sqlite3
import sklearn

from app.agent.intent_classifier import IntentClassifierService
from app.agent.tool_registry import CampusGraphService, ToolRegistry


def test_intent_classifier_loads_deterministically_with_pinned_sklearn():
    backend_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    meta_path = os.path.join(backend_root, "artifacts", "intent_train_metadata.json")
    cfg_path = os.path.join(backend_root, "artifacts", "intent_config.json")

    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    # Exact scikit-learn match between training metadata and runtime container
    assert sklearn.__version__ == meta["scikit_learn_version"] == "1.9.1"

    svc = IntentClassifierService.get_instance()
    assert svc.is_loaded is True
    assert svc.general_threshold == cfg["thresholds"]["general_threshold"] == 0.2
    assert svc.distress_threshold == cfg["thresholds"]["distress_threshold"] == 0.1
    assert svc.out_of_scope_threshold == cfg["thresholds"]["out_of_scope_threshold"] == 0.5

    r1 = svc.classify("what are library hours on sunday?")
    r2 = svc.classify("what are library hours on sunday?")
    assert r1["intent"] == r2["intent"] == "library"
    assert abs(r1["confidence"] - r2["confidence"]) < 1e-9
    assert r1["is_confident"] is True


def test_every_campus_location_is_reachable_from_main_gate():
    CampusGraphService._nodes = None
    CampusGraphService._adj = None
    CampusGraphService._load_graph()

    assert CampusGraphService._nodes is not None
    # Verify all 23 campus_locations in DB resolve & route cleanly from Main Gate (0 crashes)
    for node_id in sorted(CampusGraphService._nodes.keys()):
        route = CampusGraphService.find_shortest_path("NODE_0_MAIN_GATE", node_id)
        assert route is not None, f"Unreachable node {node_id} from NODE_0_MAIN_GATE"
        tool_res = ToolRegistry.get_campus_location_and_navigation(destination=node_id)
        assert tool_res["available"] is True
        assert tool_res["direct_answer"]
        assert isinstance(tool_res["data"]["total_distance_meters"], (int, float))

    # Preserve exact canonical distance for key benchmark landmark N-Block
    n_block_route = CampusGraphService.find_shortest_path("NODE_0_MAIN_GATE", "N_BLOCK")
    assert n_block_route is not None
    assert n_block_route["total_distance_meters"] == 240.0
    assert n_block_route["step_count"] == 6

    # Main Gate self-route works cleanly without KeyError
    gate_res = ToolRegistry.get_campus_location_and_navigation(destination="NODE_0_MAIN_GATE")
    assert gate_res["available"] is True
    assert gate_res["data"]["total_distance_meters"] == 0.0
