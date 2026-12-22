from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from campaign_controller.system_experiment import (
    Protocol,
    build_sandbox,
    evaluate_checks,
    expand_parameter_matrix,
    run_case,
)

ROOT = Path(__file__).resolve().parents[2]


def _protocol(tmp: Path, *, matrix=None, messages=None, checks=None) -> Protocol:
    path = tmp / "protocol.json"
    path.write_text(json.dumps({
        "experiment_id": "test-full-stack",
        "project_root": str(ROOT),
        "template_entity_id": "nora",
        "artifacts_root": str(tmp / "artifacts"),
        "repetitions": 1,
        "max_runs": 16,
        "timeout_seconds": 5.0,
        "matrix": matrix or {},
        "messages": messages or ["Bonjour."],
        "checks": checks or [{"name": "reply", "path": "responses.count", "op": "eq", "value": 1}],
    }), encoding="utf-8")
    return Protocol.load(path)


def test_parameter_matrix_is_cartesian_and_deterministic():
    matrix = {"b": [10, 20], "a": [1, 2, 3]}
    assert expand_parameter_matrix(matrix) == [
        {"a": 1, "b": 10}, {"a": 1, "b": 20},
        {"a": 2, "b": 10}, {"a": 2, "b": 20},
        {"a": 3, "b": 10}, {"a": 3, "b": 20},
    ]


def test_checks_are_predeclared_machine_readable_properties():
    result = {"delta": {"variables": {"social_need": -0.2}}, "responses": {"count": 2}}
    checks = [
        {"name": "two replies", "path": "responses.count", "op": "eq", "value": 2},
        {"name": "social need down", "path": "delta.variables.social_need", "op": "lt", "value": 0.0},
    ]
    assert all(item["passed"] for item in evaluate_checks(result, checks))


def test_sandbox_applies_parameters_without_touching_live_template_database():
    with TemporaryDirectory() as td:
        tmp = Path(td)
        protocol = _protocol(tmp, matrix={"genesis.initial_values.loneliness": [0.42]})
        sandbox = tmp / "sandbox"
        project, subject = build_sandbox(protocol, protocol.combinations[0], sandbox)
        assert project == sandbox / "project.json"
        assert subject == "experiment_subject"
        entity = json.loads((sandbox / "entities/subject/entity.json").read_text(encoding="utf-8"))
        genesis = json.loads((sandbox / "entities/subject/genesis.json").read_text(encoding="utf-8"))
        assert entity["database"] == "data/entity.db"
        assert genesis["initial_values"]["loneliness"] == 0.42
        assert str(ROOT / "entities/nora/data/entity.db") not in project.read_text(encoding="utf-8")


def test_one_message_runs_through_real_stack_with_deterministic_codec():
    with TemporaryDirectory() as td:
        tmp = Path(td)
        protocol = _protocol(tmp)
        spec = protocol.run_specs()[0]
        result = run_case(protocol, spec, tmp / "artifacts" / "run-00001")
        assert result["status"] == "PASS"
        assert result["responses"]["count"] == 1
        assert [item["task"] for item in result["llm"]["tasks"]][:2] == ["decode_message", "encode_message"]
        assert result["final"]["counts"]["events"] > result["initial"]["counts"]["events"]


def test_rejects_oversized_matrix_before_expansion():
    from campaign_controller.system_experiment import SystemExperimentError
    import pytest
    with TemporaryDirectory() as td, pytest.raises(SystemExperimentError, match="trop grande"):
        _protocol(Path(td), matrix={f"genesis.initial_values.x{i}": [0, 1] for i in range(60)})
