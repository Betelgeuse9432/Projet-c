from __future__ import annotations

import threading
from typing import Any, Callable

from causal_motor.models import utc_now


class RuntimeLoop:
    """
    Boucle événementielle de Projet C indépendante de l'interface.

    Elle :
    - fait avancer ProjectRuntime ;
    - traite les ticks des entités ;
    - importe/exporte les jobs codec ;
    - route les messages ;
    - détecte les nouveaux messages visibles par le principal.

    L'interface n'a donc jamais besoin de "faire avancer" Nora.
    """

    def __init__(
        self,
        runtime,
        *,
        principal_id: str,
        poll_seconds: float = 0.25,
        on_visible_message: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.runtime = runtime
        self.principal_id = principal_id
        self.poll_seconds = max(0.05, float(poll_seconds))
        self.on_visible_message = on_visible_message

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._seen_visible: set[str] = set()

        self.last_error: Exception | None = None

    @property
    def running(self) -> bool:
        return bool(
            self._thread
            and self._thread.is_alive()
            and not self._stop_event.is_set()
        )

    def _channel_ids(self) -> list[str]:
        """
        Retourne tous les canaux que le principal peut observer.
        """

        private_channels: list[str] = []

        for entity_id in sorted(self.runtime.entities):
            channel_id = (
                f"private:{self.principal_id}:{entity_id}"
            )

            try:
                channel = self.runtime.router.channel(
                    channel_id
                )
            except Exception:
                continue

            if self.principal_id in channel.members:
                private_channels.append(channel_id)

        return [
            *private_channels,
            self.runtime.community_channel_id,
        ]

    def _prime_seen(self) -> None:
        """
        Au démarrage, considère l'historique existant comme déjà vu.

        Cela évite que toute la conversation ressorte comme une avalanche
        de nouveaux messages à l'ouverture du chat.
        """

        for channel_id in self._channel_ids():
            try:
                history = self.runtime.router.history(
                    channel_id,
                    limit=500,
                    principal_id=self.principal_id,
                )
            except Exception:
                continue

            for item in history:
                self._seen_visible.add(
                    item.message_id
                )

    def _emit_visible(self) -> None:
        if self.on_visible_message is None:
            return

        for channel_id in self._channel_ids():
            try:
                history = self.runtime.router.history(
                    channel_id,
                    limit=100,
                    principal_id=self.principal_id,
                )
            except Exception:
                continue

            for item in history:
                if item.message_id in self._seen_visible:
                    continue

                self._seen_visible.add(
                    item.message_id
                )

                # On ne renvoie pas au principal son propre message.
                if item.sender_id == self.principal_id:
                    continue

                # Le message doit réellement être destiné au principal.
                if (
                    self.principal_id
                    not in item.recipient_ids
                ):
                    continue

                payload = item.to_dict()

                self.runtime.acknowledge_principal_delivery(
                    self.principal_id,
                    item.message_id,
                    utc_now(),
                    surface="chat-ui",
                )

                self.on_visible_message(payload)

    def start(self) -> None:
        if self.running:
            return

        self._stop_event.clear()
        self.last_error = None

        self._prime_seen()

        self._thread = threading.Thread(
            target=self._run,
            name="project-c-runtime-loop",
            daemon=True,
        )

        self._thread.start()

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.runtime.pump_once(
                    utc_now(),
                    run_ticks=True,
                )

                self._emit_visible()

                self.last_error = None

            except Exception as error:
                self.last_error = error

            self._stop_event.wait(
                self.poll_seconds
            )

    def stop(self) -> None:
        self._stop_event.set()

        if self._thread:
            self._thread.join(
                timeout=max(
                    1.0,
                    self.poll_seconds * 4,
                )
            )

        self._thread = None