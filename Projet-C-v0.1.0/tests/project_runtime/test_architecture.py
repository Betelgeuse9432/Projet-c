from __future__ import annotations

import ast
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from causal_motor.engine import CausalEngine
from llm_work.config import EngineConfig
from project_runtime import build_runtime
from project_schema import EntityRegistry
from tests.fixtures.synthetic_codec import synthetic_reply

ROOT = Path(__file__).resolve().parents[2]
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _entity(root: Path, entity_id: str, display_name: str, genesis: Path) -> Path:
    path = root / "entities" / entity_id / "entity.json"
    _write(path, {
        "schema_version": "1.0",
        "entity_id": entity_id,
        "display_name": display_name,
        "primary_contact_id": "horizon",
        "interpreter_id": f"project-c.{entity_id}.interpreter",
        "genesis": str(genesis),
        "database": "data/entity.db",
        "causal_timing": {
            "tick_seconds": 30,
            "consolidation_interval_seconds": 86400,
            "integration_step_minutes": 15.0,
            "maximum_elapsed_hours": 8760.0,
            "initiative_cooldown_seconds": 1800,
            "action_threshold": 0.50,
            "expectation_default_min_seconds": 300,
            "expectation_default_max_seconds": 21600,
            "snapshot_memory_limit": 8,
            "dialogue_context_limit": 8,
            "history_recall_limit": 16,
        },
    })
    return path


def make_project(root: Path, *, with_iris: bool = True) -> Path:
    nora_genesis = root / "entities/nora/genesis.json"
    nora_genesis.parent.mkdir(parents=True, exist_ok=True)
    nora_genesis.write_text((ROOT / "entities/nora/genesis.json").read_text(encoding="utf-8"), encoding="utf-8")
    entries = [{"entity_id": "nora", "config": "entities/nora/entity.json", "active": True}]
    _entity(root, "nora", "Nora", nora_genesis)

    if with_iris:
        iris_raw = json.loads(nora_genesis.read_text(encoding="utf-8"))
        iris_raw["subject_id"] = "iris"
        iris_raw["display_name"] = "Iris"
        iris_raw["relationships"] = []
        iris_raw["goals"] = [g for g in iris_raw.get("goals", []) if g.get("goal_id") != "relationship_horizon"]
        iris_genesis = root / "entities/iris/genesis.json"
        _write(iris_genesis, iris_raw)
        _entity(root, "iris", "Iris", iris_genesis)
        entries.append({"entity_id": "iris", "config": "entities/iris/entity.json", "active": True})

    _write(root / "config/causal_motor.json", {
        "model_definition": str(ROOT / "shared/causal_model/model.json"),
        "model_history_directory": str(ROOT / "shared/causal_model/history"),
        "capabilities_definition": str(ROOT / "shared/capabilities/capabilities.json"),
        "llm_contracts": str(ROOT / "shared/contracts/llm_tasks.json"),
    })
    _write(root / "config/la_poste.json", {
        "router_database": "../runtime/la_poste/router.db",
        "community_channel_id": "community:main",
    })
    _write(root / "config/chat_cli.json", {
        "principal_id": "horizon", "default_entity_id": "nora", "default_mode": "private",
        "timeout_seconds": 180.0, "poll_seconds": 0.1,
    })
    _write(root / "config/llm_work.json", {
        "engine_id": "project-c.test-llm", "ollama_url": "http://127.0.0.1:11434", "model": "qwen3:8b",
        "poll_seconds": 0.5, "request_timeout_seconds": 180.0, "keep_alive": "10m", "context_tokens": 16384,
        "max_prompt_characters": 80000, "max_jobs_per_cycle": 8, "max_attempts_per_job": 5,
        "claim_stale_seconds": 900, "errors_directory": "../runtime/llm_work/errors", "project_registry": "../project.json",
    })
    _write(root / "project.json", {
        "schema_version": "1.0", "project_id": "project-c-test", "legacy_source_version": "projet-n/0.8.4",
        "principals": [{"id": "horizon", "display_name": "Horizon", "kind": "human"}],
        "entities": entries,
        "services": {"causal_motor": "config/causal_motor.json", "la_poste": "config/la_poste.json", "llm_work": "config/llm_work.json"},
        "interfaces": {"chat_cli": "config/chat_cli.json"},
    })
    return root / "project.json"


def test_production_runtime_uses_same_engine_class_for_multiple_entities():
    with TemporaryDirectory() as td:
        project = make_project(Path(td))
        runtime = build_runtime(project, initialize=True, now=START)
        assert set(runtime.entities) == {"nora", "iris"}
        assert isinstance(runtime.entities["nora"].engine, CausalEngine)
        assert type(runtime.entities["nora"].engine) is type(runtime.entities["iris"].engine)
        assert runtime.entities["nora"].engine.storage.path != runtime.entities["iris"].engine.storage.path
        assert runtime.entities["nora"].engine.model.fingerprint == runtime.entities["iris"].engine.model.fingerprint
        assert runtime.entities["nora"].codec_bridge.root != runtime.entities["iris"].codec_bridge.root


def test_private_transport_isolated_before_cognition():
    with TemporaryDirectory() as td:
        runtime = build_runtime(make_project(Path(td)), initialize=True, now=START)
        result = runtime.publish_principal("horizon", "privé Iris", channel_id="private:horizon:iris", now=START)
        assert result["envelope"]["recipient_ids"] == ["iris"]
        assert len(runtime.entities["iris"].engine.storage.jobs()) == 1
        assert len(runtime.entities["nora"].engine.storage.jobs()) == 0


def test_community_delivery_reaches_each_entity_independently():
    with TemporaryDirectory() as td:
        runtime = build_runtime(make_project(Path(td)), initialize=True, now=START)
        result = runtime.publish_principal("horizon", "bonjour communauté", channel_id="community:main", now=START)
        assert set(result["envelope"]["recipient_ids"]) == {"nora", "iris"}
        assert len(runtime.entities["nora"].engine.storage.jobs()) == 1
        assert len(runtime.entities["iris"].engine.storage.jobs()) == 1


def test_codec_bridge_is_runtime_owned_and_preserves_two_stage_codec_cycle():
    with TemporaryDirectory() as td:
        runtime = build_runtime(make_project(Path(td), with_iris=False), initialize=True, now=START)
        item = runtime.entities["nora"]
        runtime.publish_principal("horizon", "Bonjour", channel_id="private:horizon:nora", now=START)
        exported = item.codec_bridge.export_pending(START)
        assert len(exported) == 1
        decode = item.engine.storage.jobs(("exported",))[0]
        item.codec_bridge.write_reply_for_test(synthetic_reply(decode, item.engine.interpreter.contracts.protocol_version))
        imported = item.codec_bridge.import_replies(item.engine.process_codec_reply, START)
        assert imported[0]["accepted"]
        exported2 = item.codec_bridge.export_pending(START)
        assert len(exported2) == 1
        encode = item.engine.storage.jobs(("exported",))[0]
        item.codec_bridge.write_reply_for_test(synthetic_reply(encode, item.engine.interpreter.contracts.protocol_version))
        imported2 = item.codec_bridge.import_replies(item.engine.process_codec_reply, START)
        assert imported2[0]["accepted"]
        pending = item.engine.storage.outbound_messages(undelivered_only=True)
        assert len(pending) == 1
        assert "Bonjour" in pending[0]["text"]
        routed = runtime.route_all_pending(START)
        assert routed
        assert any(m.sender_id == "nora" for m in runtime.router.history("private:horizon:nora", principal_id="horizon"))


def test_llm_work_sources_are_derived_only_from_active_entity_registry():
    with TemporaryDirectory() as td:
        root = Path(td); project = make_project(root)
        cfg = EngineConfig.load(root / "config/llm_work.json")
        assert {s.subject_id for s in cfg.sources} == {"nora", "iris"}
        assert len({Path(s.outgoing).parent for s in cfg.sources}) == 2


def test_causal_motor_has_no_transport_llm_or_ui_imports():
    forbidden = {"la_poste", "llm_work", "project_runtime", "chat_cli"}
    offenders = []
    for path in (ROOT / "src/causal_motor").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in forbidden:
                        offenders.append((path.name, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in forbidden:
                    offenders.append((path.name, node.module))
    assert offenders == []


def test_la_poste_has_no_causal_or_llm_dependency():
    forbidden = {"causal_motor", "llm_work", "project_runtime", "chat_cli"}
    offenders = []
    for path in (ROOT / "src/la_poste").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in forbidden:
                offenders.append((path.name, node.module))
            if isinstance(node, ast.Import):
                offenders.extend((path.name, a.name) for a in node.names if a.name.split(".")[0] in forbidden)
    assert offenders == []


def test_production_entity_directories_contain_no_python_code():
    assert not list((ROOT / "entities").rglob("*.py"))


def test_entity_registry_rejects_shared_database_between_entities():
    with TemporaryDirectory() as td:
        root = Path(td); project = make_project(root)
        iris_path = root / "entities/iris/entity.json"
        raw = json.loads(iris_path.read_text(encoding="utf-8"))
        raw["database"] = str((root / "entities/nora/data/entity.db").resolve())
        _write(iris_path, raw)
        with pytest.raises(ValueError, match="partagent la même DB"):
            EntityRegistry.load(project)


def test_project_distribution_does_not_define_a_production_iris_by_copying_nora():
    assert not (ROOT / "entities/iris/entity.json").exists()
    assert not (ROOT / "entities/iris/genesis.json").exists()
    assert (ROOT / "entities/iris/README.md").exists()


def test_llm_work_never_imports_causal_motor():
    offenders = []
    for path in (ROOT / "src/llm_work").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "causal_motor":
                offenders.append((path.name, node.module))
            if isinstance(node, ast.Import):
                offenders.extend((path.name, a.name) for a in node.names if a.name.split(".")[0] == "causal_motor")
    assert offenders == []


def test_causal_motor_public_defaults_do_not_encode_nora_or_horizon_identity():
    forbidden = {"nora", "horizon"}
    offenders = []
    for path in (ROOT / "src/causal_motor").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defaults = [*node.args.defaults, *[x for x in node.args.kw_defaults if x is not None]]
                for default in defaults:
                    if isinstance(default, ast.Constant) and isinstance(default.value, str) and default.value.casefold() in forbidden:
                        offenders.append((path.name, node.name, default.value))
    assert offenders == []


def test_inactive_entity_is_removed_from_runtime_and_llm_sources_without_code_change():
    with TemporaryDirectory() as td:
        root = Path(td); project = make_project(root)
        raw = json.loads(project.read_text(encoding="utf-8"))
        raw["entities"][1]["active"] = False
        _write(project, raw)
        runtime = build_runtime(project, initialize=True, now=START)
        cfg = EngineConfig.load(root / "config/llm_work.json")
        assert set(runtime.entities) == {"nora"}
        assert {source.subject_id for source in cfg.sources} == {"nora"}
        assert set(runtime.router.channel("community:main").members) == {"horizon", "nora"}


def test_registry_rejects_entity_id_mismatch():
    with TemporaryDirectory() as td:
        root = Path(td); project = make_project(root)
        p = root / "entities/iris/entity.json"
        raw = json.loads(p.read_text(encoding="utf-8")); raw["entity_id"] = "nora"; _write(p, raw)
        with pytest.raises(ValueError, match="Incohérence entity_id"):
            EntityRegistry.load(project)


def test_registry_rejects_duplicate_entity_id():
    with TemporaryDirectory() as td:
        root = Path(td); project = make_project(root)
        raw = json.loads(project.read_text(encoding="utf-8"))
        raw["entities"].append({"entity_id": "nora", "config": "entities/iris/entity.json", "active": True})
        _write(project, raw)
        with pytest.raises(ValueError, match="entity_id dupliqué"):
            EntityRegistry.load(project)


def test_registry_rejects_unknown_primary_contact():
    with TemporaryDirectory() as td:
        root = Path(td); project = make_project(root, with_iris=False)
        p = root / "entities/nora/entity.json"
        raw = json.loads(p.read_text(encoding="utf-8")); raw["primary_contact_id"] = "ghost"; _write(p, raw)
        with pytest.raises(ValueError, match="primary_contact_id inconnu"):
            EntityRegistry.load(project)


def test_chat_configuration_rejects_unknown_principal_and_inactive_default_entity():
    from project_schema import ChatConfig, validate_chat_config
    with TemporaryDirectory() as td:
        root = Path(td); project = make_project(root)
        registry = EntityRegistry.load(project)
        with pytest.raises(ValueError, match="principal_id du chat inconnu"):
            validate_chat_config(registry, ChatConfig("ghost", "nora", "private", 10.0, 0.1))
        raw = json.loads(project.read_text(encoding="utf-8")); raw["entities"][1]["active"] = False; _write(project, raw)
        registry = EntityRegistry.load(project)
        with pytest.raises(ValueError, match="default_entity_id du chat inactif"):
            validate_chat_config(registry, ChatConfig("horizon", "iris", "private", 10.0, 0.1))


def test_runtime_rejects_two_entities_sharing_same_codec_mailbox_root():
    from project_runtime import EntityRuntime, ProjectRuntime
    from project_runtime.codec_bridge import CodecBridge
    from la_poste import MessageRouter
    with TemporaryDirectory() as td:
        root = Path(td); project = make_project(root)
        source = build_runtime(project, initialize=True, now=START)
        registry = source.registry
        runtime = ProjectRuntime(registry=registry, router=MessageRouter(root / "collision-router.db"), community_channel_id="community:main")
        nora = source.entities["nora"]
        iris = source.entities["iris"]
        runtime.register_entity(nora)
        colliding = EntityRuntime(iris.entity_config, iris.engine, CodecBridge(iris.engine.storage, nora.codec_bridge.root))
        with pytest.raises(ValueError, match="Collision de mailbox"):
            runtime.register_entity(colliding)


def test_codec_reply_signed_with_another_entity_secret_is_rejected():
    with TemporaryDirectory() as td:
        runtime = build_runtime(make_project(Path(td)), initialize=True, now=START)
        nora = runtime.entities["nora"]
        iris = runtime.entities["iris"]
        runtime.publish_principal("horizon", "Bonjour Nora", channel_id="private:horizon:nora", now=START)
        nora.codec_bridge.export_pending(START)
        job = nora.engine.storage.jobs(("exported",))[0]
        wrong = iris.codec_bridge.sign_reply(synthetic_reply(job, nora.engine.interpreter.contracts.protocol_version))
        with pytest.raises(PermissionError, match="preuve de mailbox"):
            nora.codec_bridge.verify_reply(wrong)
