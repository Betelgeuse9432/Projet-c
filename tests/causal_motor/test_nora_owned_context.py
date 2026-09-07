from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from causal_motor.context_storage import ContextStorage
from causal_motor.definitions import ModelDefinition, load_json


ROOT = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 9, 1, 8, 0, tzinfo=timezone.utc)
CHANNEL = "private:horizon:nora"


def _storage(root: Path) -> ContextStorage:
    storage = ContextStorage(root / "nora.db", default_private_channel=CHANNEL)
    model = ModelDefinition.load(ROOT / "shared/causal_model/model.json")
    genesis = load_json(ROOT / "entities/nora/genesis.json")
    storage.bootstrap(model, genesis, T0)
    return storage


def _message(storage: ContextStorage, at: datetime, message_id: str, text: str) -> int:
    return storage.add_event(
        "message_received",
        "message_router",
        {
            "envelope": {
                "message_id": message_id,
                "channel_id": CHANNEL,
                "sender_id": "horizon",
                "recipient_ids": ["nora"],
                "visibility": "private",
                "content": text,
                "normalized_content": text,
                "created_at": at.isoformat(),
            }
        },
        at,
    )


def test_several_hours_of_dialogue_remain_active_when_each_gap_is_short():
    with TemporaryDirectory() as temporary:
        storage = _storage(Path(temporary))
        _message(storage, T0, "m1", "un")
        _message(storage, T0 + timedelta(minutes=50), "m2", "deux")
        _message(storage, T0 + timedelta(minutes=100), "m3", "trois")
        current = _message(storage, T0 + timedelta(minutes=150), "m4", "quatre")

        active = storage.recent_dialogue(
            "horizon", limit=16, before_event_id=current, channel_id=CHANNEL
        )

        assert [item["message_id"] for item in active] == ["m1", "m2", "m3"]


def test_multi_hour_silence_breaks_active_context_without_deleting_history():
    with TemporaryDirectory() as temporary:
        storage = _storage(Path(temporary))
        old = _message(storage, T0, "m_old", "ancienne conversation")
        current = _message(storage, T0 + timedelta(hours=6), "m_now", "nouvelle conversation")

        active = storage.recent_dialogue(
            "horizon", limit=16, before_event_id=current, channel_id=CHANNEL
        )
        history = storage.recent_events_by_kind("message_received", limit=10)

        assert active == []
        assert {item["event_id"] for item in history} >= {old, current}


def test_old_communicative_decisions_do_not_cross_a_broken_context_segment():
    with TemporaryDirectory() as temporary:
        storage = _storage(Path(temporary))
        _message(storage, T0, "m_old", "ancienne conversation")
        request = {
            "trigger": {"actor_id": "horizon", "channel_id": CHANNEL},
            "decision": {"communicative_intent": {"selected_intention": {"kind": "communicate"}}},
        }
        storage.queue_job("job_old", "encode_message", storage.state_revision(), request, T0 + timedelta(minutes=1))
        storage.complete_job(
            "job_old",
            {"output": {"text": "ancienne réponse"}},
            T0 + timedelta(minutes=2),
        )
        current = _message(storage, T0 + timedelta(hours=6), "m_now", "nouvelle conversation")

        decisions = storage.recent_communicative_decisions(
            "horizon", limit=6, before_event_id=current, channel_id=CHANNEL
        )

        assert decisions == []
