from __future__ import annotations

import argparse
import json
import time
from collections import deque
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from typing import Any

from causal_motor.models import utc_now
from la_poste import (
    EventMessageRouter,
    PosteEvent,
    PosteEventPublisher,
    PosteEventSubscription,
)
from project_schema import LaPosteConfig

from .runtime import ProjectRuntime, build_runtime


class EntityLifeLoop:
    """Vie causale continue d'une entité.

    Contrairement aux services autour d'elle, l'entité possède sa propre dynamique temporelle.
    Les notifications de La Poste n'appellent jamais directement une réaction : elles sont placées
    dans l'inbox de l'entité, puis intégrées par sa boucle causale parmi ses autres causes.
    """

    def __init__(
        self,
        runtime: ProjectRuntime,
        entity_id: str,
        *,
        publisher: PosteEventPublisher,
        subscription: PosteEventSubscription,
    ) -> None:
        if entity_id not in runtime.entities:
            raise ValueError(f"Entité inactive ou inconnue : {entity_id}")
        self.runtime = runtime
        self.entity_id = entity_id
        self.entity = runtime.entities[entity_id]
        self.publisher = publisher
        self.subscription = subscription

        self._incoming_events: Queue[PosteEvent] = Queue()
        self._deferred_messages: deque[str] = deque()
        self._deferred_set: set[str] = set()
        self._wake = Event()
        self._stop = Event()
        self._listener: Thread | None = None
        self._life_thread: Thread | None = None
        self.last_error: Exception | None = None

    @property
    def running(self) -> bool:
        return bool(self._life_thread and self._life_thread.is_alive())

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self.last_error = None
        self.subscription.connect()
        self._listener = Thread(
            target=self._listen_to_poste,
            name=f"project-c-{self.entity_id}-poste-listener",
            daemon=True,
        )
        self._listener.start()
        self._life_thread = Thread(
            target=self._live,
            name=f"project-c-{self.entity_id}-life",
            daemon=True,
        )
        self._life_thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self.subscription.close()
        if self._listener:
            self._listener.join(timeout=2.0)
            self._listener = None
        if self._life_thread:
            self._life_thread.join(timeout=max(2.0, self.entity.engine.config.tick_seconds + 1.0))
            self._life_thread = None

    def _listen_to_poste(self) -> None:
        try:
            while not self._stop.is_set():
                event = self.subscription.receive()
                if self._stop.is_set():
                    return
                self._incoming_events.put(event)
                self._wake.set()
        except (ConnectionError, OSError) as error:
            if not self._stop.is_set():
                self.last_error = error
                self._wake.set()

    def _defer_message(self, message_id: str) -> None:
        message_id = str(message_id).strip()
        if not message_id or message_id in self._deferred_set:
            return
        self._deferred_set.add(message_id)
        self._deferred_messages.append(message_id)

    def _pop_deferred(self) -> str:
        message_id = self._deferred_messages.popleft()
        self._deferred_set.discard(message_id)
        return message_id

    def _notify_codec_job(self, job_id: str) -> None:
        self.publisher.notify(
            "llm_work",
            "codec_job_available",
            {"entity_id": self.entity_id, "job_id": str(job_id)},
        )

    def _export_new_codec_jobs(self, now) -> list[str]:
        job_ids: list[str] = []
        for path in self.entity.codec_bridge.export_pending(now):
            job_ids.append(path.stem)
            try:
                self._notify_codec_job(path.stem)
            except (OSError, ConnectionError, TimeoutError):
                # Le fichier et le job DB restent persistants. llm_work les réconcilie au démarrage.
                pass
        return job_ids

    def _signal_existing_codec_jobs(self) -> None:
        for path in sorted(self.entity.codec_bridge.outgoing.glob("job_*.json")):
            try:
                self._notify_codec_job(path.stem)
            except (OSError, ConnectionError, TimeoutError):
                return

    def _route_entity_outbound(self, now) -> list[dict[str, Any]]:
        routed: list[dict[str, Any]] = []
        for entity, message in self.runtime.pending_entity_messages():
            if entity.entity_id != self.entity_id:
                continue
            try:
                routed.append(
                    self.runtime.route_entity_outbound(
                        entity,
                        str(message["message_id"]),
                        now,
                    )
                )
            except RuntimeError as error:
                routed.append(
                    {
                        "blocked": True,
                        "entity_id": self.entity_id,
                        "message_id": str(message["message_id"]),
                        "error": str(error),
                    }
                )
        return routed

    def _flush_outputs(self, now) -> None:
        self._export_new_codec_jobs(now)
        self._route_entity_outbound(now)
        # Une livraison sortante ou l'application d'un codec peut avoir créé un nouveau job.
        self._export_new_codec_jobs(now)

    def _reconcile_startup(self) -> None:
        now = utc_now()

        # Réponses produites pendant que l'entité était arrêtée.
        self.entity.codec_bridge.import_replies(
            self.entity.engine.process_codec_reply,
            now,
        )
        self._flush_outputs(now)

        # Jobs déjà exportés pendant que llm_work était absent.
        self._signal_existing_codec_jobs()

        # Messages durablement présents dans La Poste mais dont le signal a pu être manqué.
        for envelope in self.runtime.router.pending_messages({self.entity_id}):
            if self.entity_id in envelope.recipient_ids:
                self._defer_message(envelope.message_id)

    def _handle_poste_event(self, event: PosteEvent, now) -> None:
        if event.event_type == "message_available":
            self._defer_message(str(event.payload.get("message_id", "")))
            return

        if event.event_type == "codec_reply_available":
            job_id = str(event.payload.get("job_id", "")).strip()
            if not job_id:
                return
            self.entity.codec_bridge.import_reply(
                job_id,
                self.entity.engine.process_codec_reply,
                now,
            )
            return

    def _drain_external_causes(self, now) -> None:
        while True:
            try:
                event = self._incoming_events.get_nowait()
            except Empty:
                return
            self._handle_poste_event(event, now)

    def _integrate_deferred_messages(self, now) -> None:
        # Un job linguistique ouvert constitue une tête causale indivisible. Les nouveaux messages
        # restent dans l'inbox, sans être perdus ni transformer leur arrivée en réaction forcée.
        while self._deferred_messages and not self.entity.engine.storage.has_open_llm_jobs():
            message_id = self._deferred_messages[0]
            envelope = self.runtime.router.message(message_id)
            if envelope is None or self.entity_id not in envelope.recipient_ids:
                self._pop_deferred()
                continue
            if self.entity_id not in self.runtime.router.pending_recipients(message_id):
                self._pop_deferred()
                continue

            deliveries = self.runtime.scheduler.dispatch(envelope, now)
            delivered = any(
                item.get("recipient_id") == self.entity_id and item.get("status") == "delivered"
                for item in deliveries
            )
            if delivered:
                self._pop_deferred()
                self._flush_outputs(now)
                continue

            # Une erreur transitoire reste pending/failed dans La Poste. On la retentera lors
            # d'un prochain cycle interne, sans boucle de retry agressive.
            return

    def _life_iteration(self, *, internal_tick_due: bool) -> None:
        now = utc_now()
        self._drain_external_causes(now)
        self._integrate_deferred_messages(now)

        if internal_tick_due:
            self.entity.engine.tick(now)

        self._flush_outputs(now)
        # Un codec reply traité ci-dessus peut avoir libéré la tête causale.
        self._integrate_deferred_messages(now)

    def _live(self) -> None:
        try:
            self._reconcile_startup()
            tick_seconds = max(0.05, float(self.entity.engine.config.tick_seconds))
            next_tick = time.monotonic()

            while not self._stop.is_set():
                remaining = max(0.0, next_tick - time.monotonic())
                self._wake.wait(timeout=remaining)
                self._wake.clear()
                if self._stop.is_set():
                    return

                current = time.monotonic()
                tick_due = current >= next_tick
                self._life_iteration(internal_tick_due=tick_due)
                if tick_due:
                    next_tick = current + tick_seconds
        except Exception as error:
            self.last_error = error
            self._stop.set()


class EntityHost:
    """Bootstrap/supervision des vies d'entités actives, sans boucle comportementale centrale."""

    def __init__(self, project_path: Path) -> None:
        project_path = project_path.resolve()
        runtime = build_runtime(project_path, initialize=False, now=utc_now())

        poste_path = runtime.registry.project.service_path(project_path, "la_poste")
        poste_config = LaPosteConfig.load(poste_path)
        event_host, event_port = poste_config.event_address()
        publisher = PosteEventPublisher(event_host, event_port)

        # Même DB, même contrat, mais les publications de l'entité produisent désormais un
        # signal après persistance. MessageScheduler conserve ses handlers enregistrés.
        event_router = EventMessageRouter(runtime.router.path, publisher)
        runtime.router = event_router
        runtime.scheduler.router = event_router

        self.runtime = runtime
        self.publisher = publisher
        self.event_host = event_host
        self.event_port = event_port
        self.loops: dict[str, EntityLifeLoop] = {
            entity_id: EntityLifeLoop(
                runtime,
                entity_id,
                publisher=publisher,
                subscription=PosteEventSubscription(event_host, event_port, entity_id),
            )
            for entity_id in sorted(runtime.entities)
        }

    def start(self) -> None:
        for loop in self.loops.values():
            loop.start()

    def stop(self) -> None:
        for loop in reversed(tuple(self.loops.values())):
            loop.stop()

    def status(self) -> dict[str, Any]:
        return {
            entity_id: {
                "running": loop.running,
                "last_error": str(loop.last_error) if loop.last_error else None,
            }
            for entity_id, loop in self.loops.items()
        }


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="project-c-entities",
        description="Processus de vie continue des entités de Projet C.",
    )
    parser.add_argument("--project", type=Path, default=Path("project.json"))
    args = parser.parse_args()

    host = EntityHost(args.project)
    host.start()
    print("Entités Projet C actives :")
    print(json.dumps(host.status(), ensure_ascii=False, indent=2))
    print("Les entités vivent en continu ; La Poste ne fait que leur signaler les causes externes.")
    print("Ctrl+C pour arrêter.\n")

    blocker = Event()
    try:
        blocker.wait()
    except KeyboardInterrupt:
        print("\nArrêt des entités.")
    finally:
        host.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
