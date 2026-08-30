from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.migrations.project_n_084_to_project_c import sqlite_backup
from tests.fixtures.legacy_harness import Config, build_engine

ROOT = Path(__file__).resolve().parents[2]
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _counts_and_state(path: Path):
    con = sqlite3.connect(path)
    try:
        metadata = dict(con.execute("SELECT key,value FROM metadata").fetchall())
        latent = list(con.execute("SELECT variable_id, latent_value FROM variable_state ORDER BY variable_id"))
        events = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        memories = con.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        goals = con.execute("SELECT COUNT(*) FROM goals").fetchone()[0]
        return metadata, latent, events, memories, goals
    finally:
        con.close()


def test_sqlite_path_migration_preserves_identity_latent_state_and_history_counts():
    with TemporaryDirectory() as td:
        root = Path(td)
        legacy = root / "legacy"; target = root / "project-c"
        cfg_path = legacy / "config.json"
        Config(
            database=str(legacy / "data/nora.db"),
            router_database=str(legacy / "data/router.db"),
            model_definition=str(ROOT / "shared/causal_model/model.json"),
            genesis=str(ROOT / "entities/nora/genesis.json"),
            llm_contracts=str(ROOT / "shared/contracts/llm_tasks.json"),
            capabilities_definition=str(ROOT / "shared/capabilities/capabilities.json"),
            llm_outgoing=str(legacy / "runtime/llm/nora/outgoing"),
            llm_incoming=str(legacy / "runtime/llm/nora/incoming"),
            llm_processed=str(legacy / "runtime/llm/nora/processed"),
        ).save(cfg_path)
        engine = build_engine(cfg_path, initialize=True, now=START)
        with engine.storage.transaction():
            event_id = engine.storage.add_event("migration_probe", "test", {"value": 1}, START)
            engine.storage.add_memory("semantic", "probe migration", salience=0.8, valence=0.1, confidence=1.0, tags=["probe"], source_event_id=event_id, at=START)
            engine.state_engine.apply_impulses({"curiosity_activation": 0.123}, START, reason="migration_probe", event_id=event_id)
        source = legacy / "data/nora.db"
        destination = target / "entities/nora/data/entity.db"
        before = _counts_and_state(source)
        sqlite_backup(source, destination)
        after = _counts_and_state(destination)
        assert after == before
        assert before[0]["subject_id"] == "nora"
        assert before[0]["model_id"] == "projet-n.nora.core"
