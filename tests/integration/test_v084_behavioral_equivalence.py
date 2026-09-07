from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from project_runtime import build_runtime
from tests.fixtures.synthetic_codec import synthetic_reply

ROOT = Path(__file__).resolve().parents[2]
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
REFERENCE = json.loads(
    (ROOT / "tests/fixtures/v084_reference_conversation.json").read_text(encoding="utf-8")
)


def _clean_project_copy(destination: Path) -> Path:
    for name in ("config", "entities", "shared"):
        shutil.copytree(ROOT / name, destination / name)
    shutil.copy2(ROOT / "project.json", destination / "project.json")
    for path in (destination / "entities").rglob("entity.db*"):
        path.unlink()
    return destination / "project.json"


def _run_codec_roundtrip(runtime, text: str, at: datetime) -> dict:
    entity = runtime.entities["nora"]
    runtime.publish_principal("horizon", text, channel_id="private:horizon:nora", now=at)

    for _ in range(20):
        runtime.pump_once(at)
        outstanding = entity.engine.storage.jobs(("pending", "exported"))
        if not outstanding:
            break
        exported = [job for job in outstanding if job.status == "exported"]
        for job in exported:
            entity.codec_bridge.write_reply_for_test(
                synthetic_reply(job, entity.engine.interpreter.contracts.protocol_version)
            )
    else:
        raise AssertionError("La chaîne codec n'a pas convergé en 20 passes.")

    assert not entity.engine.storage.jobs(("pending", "exported"))
    decision = entity.engine.storage.recent_communicative_decisions("horizon", limit=1)[0]
    intent = decision["communicative_intent"]
    payload = intent.get("communicative_payload", {})
    return {
        "input": text,
        "text": decision["text"],
        "kind": intent.get("selected_intention", {}).get("kind"),
        "speech_act": payload.get("speech_act"),
        "topic": payload.get("topic"),
        "sources": payload.get("selected_sources"),
        "relation": payload.get("relation_to_previous_turn"),
        "payload": payload,
        "answer_basis_keys": sorted(intent.get("grounding", {}).get("answer_basis", {}).keys()),
    }


def test_reference_conversation_still_crosses_real_runtime_boundaries_with_causal_contract():
    """Les anciens énoncés de régression restent exécutables sans figer leurs phrases de sortie."""
    with TemporaryDirectory() as td:
        project_path = _clean_project_copy(Path(td))
        runtime = build_runtime(project_path, initialize=True, now=START)
        observed = [
            _run_codec_roundtrip(runtime, item["input"], START + timedelta(seconds=index))
            for index, item in enumerate(REFERENCE)
        ]

        assert len(observed) == len(REFERENCE)
        for turn in observed:
            assert turn["text"].strip()
            assert turn["kind"]
            assert turn["speech_act"]
            assert isinstance(turn["sources"], list)
            assert turn["relation"] in {"new_turn", "continue_previous_intent", "repair_previous_answer"}
            assert turn["payload"].get("version") == "2.0"
            assert turn["payload"].get("propositions") == []
            assert "fallback_text" not in turn["payload"]
            assert "previous_output_text" not in turn["payload"]
