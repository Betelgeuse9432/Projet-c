from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from .envelopes import MessageEnvelope
from .router import MessageRouter

DeliveryHandler = Callable[[MessageEnvelope, datetime], dict[str, Any]]


class MessageScheduler:
    """Livre une enveloppe aux handlers enregistrés, sans connaître leur implémentation.

    La Poste vérifie la preuve de routage avant d'appeler le destinataire. Le moteur causal
    ne reçoit donc qu'un message déjà validé par le transport.
    """

    def __init__(self, router: MessageRouter):
        self.router = router
        self._handlers: dict[str, DeliveryHandler] = {}

    @property
    def recipients(self) -> tuple[str, ...]:
        return tuple(sorted(self._handlers))

    def register_recipient(self, recipient_id: str, handler: DeliveryHandler) -> None:
        recipient_id = str(recipient_id).strip()
        if not recipient_id:
            raise ValueError("recipient_id ne peut pas être vide.")
        if recipient_id in self._handlers and self._handlers[recipient_id] is not handler:
            raise ValueError(f"Destinataire déjà enregistré : {recipient_id}")
        self._handlers[recipient_id] = handler

    def dispatch_to(
        self,
        envelope: MessageEnvelope,
        recipient_id: str,
        at: datetime,
    ) -> dict[str, Any] | None:
        """Livre à un seul destinataire.

        Cette primitive permet à chaque boucle d'entité de posséder son propre ordre causal,
        notamment dans un canal communautaire partagé par plusieurs entités.
        """
        recipient_id = str(recipient_id).strip()
        if recipient_id not in envelope.recipient_ids:
            return None
        if recipient_id not in self.router.pending_recipients(envelope.message_id):
            return None
        handler = self._handlers.get(recipient_id)
        if handler is None:
            return None
        if not self.router.verify_delivery(envelope, recipient_id):
            raise PermissionError(f"Routage refusé vers {recipient_id}.")
        try:
            result = handler(envelope, at)
            self.router.mark_delivery(
                envelope.message_id,
                recipient_id,
                status="delivered",
                at=at,
                result=result,
            )
            return {"recipient_id": recipient_id, "status": "delivered", **result}
        except Exception as error:
            self.router.mark_delivery(
                envelope.message_id,
                recipient_id,
                status="failed",
                at=at,
                error=str(error),
            )
            return {"recipient_id": recipient_id, "status": "failed", "error": str(error)}

    def dispatch(self, envelope: MessageEnvelope, at: datetime) -> list[dict[str, Any]]:
        deliveries: list[dict[str, Any]] = []
        for recipient_id in envelope.recipient_ids:
            result = self.dispatch_to(envelope, recipient_id, at)
            if result is not None:
                deliveries.append(result)
        return deliveries
