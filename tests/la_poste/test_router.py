from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from la_poste import Channel, MessageRouter

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _router(root: Path) -> MessageRouter:
    router = MessageRouter(root / "router.db")
    router.register_channel(
        Channel("private:horizon:nora", "private", "private", ("horizon", "nora")), NOW
    )
    router.register_channel(
        Channel("community:main", "community", "community", ("horizon", "nora", "iris")), NOW
    )
    return router


def test_private_channel_rejects_non_member_sender():
    with TemporaryDirectory() as td:
        router = _router(Path(td))
        with pytest.raises(PermissionError, match="n'est pas membre"):
            router.publish(sender_id="iris", channel_id="private:horizon:nora", content="intrusion", at=NOW)


def test_reply_cannot_cross_channel_boundary():
    with TemporaryDirectory() as td:
        router = _router(Path(td))
        parent = router.publish(sender_id="horizon", channel_id="private:horizon:nora", content="privé", at=NOW)
        with pytest.raises(PermissionError, match="changer de canal"):
            router.publish(sender_id="horizon", channel_id="community:main", content="déplacé", at=NOW, reply_to=parent.message_id)


def test_route_proof_detects_mutated_envelope_before_delivery():
    with TemporaryDirectory() as td:
        router = _router(Path(td))
        envelope = router.publish(sender_id="horizon", channel_id="private:horizon:nora", content="original", at=NOW)
        assert router.verify_delivery(envelope, "nora")
        forged = replace(envelope, content="contenu modifié")
        assert not router.verify_delivery(forged, "nora")
