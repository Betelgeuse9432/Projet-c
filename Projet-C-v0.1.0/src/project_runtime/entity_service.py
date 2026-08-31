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
from codec_protocol.poste import (
    CONTENT_CAUSAL_CODEC_REPLY,
    CONTENT_CAUSAL_CODEC_REQUEST,
    CONTENT_CAUSAL_STIMULUS,
    CONTENT_HUMAN_LANGUAGE,
    LLM_WORK_ID,
    codec_reply_from_decoded_job,
    dumps_payload,
    loads_payload,
    request_from_job,
    service_channel_id,
)
from la_poste import (
    Channel,
    EventMessageRouter,
    MessageEnvelope,
    PosteEvent,
    PosteEventPublisher,
    PosteEventSubscription,
)
from project_schema import LaPosteConfig

from .runtime import ProjectRuntime, build_runtime


class EntityLifeLoop:
    """Vie causale continue d'une entité.

    L'entité vit en continu. La Poste ne déclenche pas une réaction : elle dépose des causes
    externes dans l'inbox. Le texte humain brut n'entre plus directement dans le moteur actif ;
    llm_work le traduit d'abord en ``causal_stimulus`` et les intentions sortantes traversent le
    chemin inverse sous forme ``causal_codec_request``.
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

    def _discard_deferred(self, message_id: str) -> None:
        self._deferred_set.discard(message_id)

    @staticmethod
    def _codec_request_message_id(job_id: str) -> str:
        return f"msg_codec_request_{str(job_id)}"

    def _publish_codec_jobs(self, now) -> list[str]:
        """Publie les jobs DB de l'entité comme enveloppes causales persistantes La Poste."""
        published: list[str] = []
        for job in self.entity.engine.storage.jobs(("pending", "exported")):
            message_id = self._codec_request_message_id(job.job_id)
            envelope = self.runtime.router.message(message_id)
            if envelope is None:
                request = request_from_job(job.request, causal_seq=job.causal_seq)
                envelope = self.runtime.router.publish(
                    sender_id=self.entity_id,
                    channel_id=service_channel_id(self.entity_id),
                    content=dumps_payload(request),
                    content_type=CONTENT_CAUSAL_CODEC_REQUEST,
                    at=now,
                    message_id=message_id,
                    reset_hops=True,
                )
                published.append(job.job_id)
            if job.status == "pending":
                self.entity.engine.storage.mark_job_exported(job.job_id, now)
            if LLM_WORK_ID in self.runtime.router.pending_recipients(envelope.message_id):
                try:
                    self.publisher.notify(
                        LLM_WORK_ID,
                        "message_available",
                        {
                            "message_id": envelope.message_id,
                            "content_type": CONTENT_CAUSAL_CODEC_REQUEST,
                            "entity_id": self.entity_id,
                        },
                    )
                except (OSError, ConnectionError, TimeoutError):
                    pass
        return published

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
                        dispatch_entities=False,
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
        self._publish_codec_jobs(now)
        self._route_entity_outbound(now)
        # Un encode appliqué peut créer l'observation de sa propre phrase : même chemin causal.
        self._publish_codec_jobs(now)

    def _reconcile_startup(self) -> None:
        now = utc_now()
        # Réponses/stimuli techniques durablement présents mais dont le toc toc a été perdu.
        for envelope in self.runtime.router.pending_messages({self.entity_id}):
            if (
                self.entity_id in envelope.recipient_ids
                and envelope.content_type in {CONTENT_CAUSAL_STIMULUS, CONTENT_CAUSAL_CODEC_REPLY}
            ):
                self._defer_message(envelope.message_id)
        # Jobs causaux créés pendant que llm_work ou La Poste étaient indisponibles.
        self._flush_outputs(now)

    def _handle_poste_event(self, event: PosteEvent, now) -> None:
        if event.event_type != "message_available":
            return
        message_id = str(event.payload.get("message_id", "")).strip()
        if not message_id:
            return
        # Les messages human_language réveillent également leur destinataire logique, mais le
        # moteur ne les consomme plus directement. llm_work publiera le causal_stimulus associé.
        if str(event.payload.get("content_type", "")) == CONTENT_HUMAN_LANGUAGE:
            return
        self._defer_message(message_id)

    def _drain_external_causes(self, now) -> None:
        while True:
            try:
                event = self._incoming_events.get_nowait()
            except Empty:
                return
            self._handle_poste_event(event, now)

    def _mark_technical_delivered(self, envelope: MessageEnvelope, now, result: dict[str, Any]) -> None:
        if self.entity_id in self.runtime.router.pending_recipients(envelope.message_id):
            self.runtime.router.mark_delivery(
                envelope.message_id,
                self.entity_id,
                status="delivered",
                at=now,
                result=result,
            )

    def _integrate_causal_stimulus(self, envelope: MessageEnvelope, now) -> dict[str, Any]:
        payload = loads_payload(envelope.content)
        source_raw = payload.get("source_envelope")
        decoded = payload.get("decoded")
        if not isinstance(source_raw, dict) or not isinstance(decoded, dict):
            raise ValueError("causal_stimulus incomplet.")
        source = MessageEnvelope.from_dict(source_raw)
        if str(payload.get("source_message_id", "")) != source.message_id:
            raise ValueError("causal_stimulus incohérent avec son message source.")
        if self.entity_id not in source.recipient_ids:
            raise PermissionError("Le message source ne vise pas cette entité.")

        delivery = self.runtime.scheduler.dispatch_to(source, self.entity_id, now)
        if delivery is not None and delivery.get("status") != "delivered":
            raise RuntimeError(str(delivery.get("error") or "Échec d'intégration du message source."))
        if delivery is None:
            causal_result = self.entity.engine.storage.inbound_delivery_result(
                source.message_id,
                self.entity_id,
            )
            if causal_result is None:
                raise RuntimeError("Message source non livrable et sans résultat causal mémorisé.")
        else:
            causal_result = delivery

        job_id = str(causal_result.get("llm_job_id", ""))
        job = self.entity.engine.storage.job(job_id)
        if job is None:
            raise RuntimeError("Job decode local introuvable après intégration du stimulus.")
        local_reply = codec_reply_from_decoded_job(
            {**job.request, "causal_seq": job.causal_seq},
            decoded,
        )
        applied = self.entity.engine.process_codec_reply(local_reply, now)
        result = {
            "transport": "la_poste",
            "source_message_id": source.message_id,
            "decode_job_id": job_id,
            "application": applied,
        }
        self._mark_technical_delivered(envelope, now, result)
        return result

    def _integrate_codec_reply(self, envelope: MessageEnvelope, now) -> dict[str, Any]:
        if not self.runtime.router.verify_delivery(envelope, self.entity_id):
            raise PermissionError("Réponse codec rejetée par la preuve de routage La Poste.")
        reply = loads_payload(envelope.content)
        if str(reply.get("subject_id", "")) != self.entity_id:
            raise PermissionError("Réponse codec destinée à une autre entité.")
        applied = self.entity.engine.process_codec_reply(reply, now)
        result = {
            "transport": "la_poste",
            "job_id": str(reply.get("job_id", "")),
            "application": applied,
        }
        self._mark_technical_delivered(envelope, now, result)
        return result

    def _process_pending_codec_replies(self, now) -> bool:
        """Les réponses codec ont priorité : elles peuvent libérer la tête causale courante."""
        progressed = False
        count = len(self._deferred_messages)
        for _ in range(count):
            message_id = self._deferred_messages.popleft()
            envelope = self.runtime.router.message(message_id)
            if envelope is None or self.entity_id not in envelope.recipient_ids:
                self._discard_deferred(message_id)
                continue
            if self.entity_id not in self.runtime.router.pending_recipients(message_id):
                self._discard_deferred(message_id)
                continue
            if envelope.content_type == CONTENT_CAUSAL_CODEC_REPLY:
                self._integrate_codec_reply(envelope, now)
                self._discard_deferred(message_id)
                progressed = True
                self._flush_outputs(now)
                continue
            if envelope.content_type in {CONTENT_CAUSAL_STIMULUS}:
                self._deferred_messages.append(message_id)
                continue
            # Le texte humain brut et les protocoles inconnus ne sont pas des causes déjà décodées.
            self._discard_deferred(message_id)
        return progressed

    def _integrate_deferred_messages(self, now) -> None:
        self._process_pending_codec_replies(now)
        if self.entity.engine.storage.has_open_llm_jobs():
            return

        # Une seule nouvelle cause externe peut ouvrir une tête codec. Les suivantes restent dans
        # l'inbox jusqu'à ce que cette séquence causale soit terminée.
        count = len(self._deferred_messages)
        for _ in range(count):
            message_id = self._deferred_messages.popleft()
            envelope = self.runtime.router.message(message_id)
            if envelope is None or self.entity_id not in envelope.recipient_ids:
                self._discard_deferred(message_id)
                continue
            if self.entity_id not in self.runtime.router.pending_recipients(message_id):
                self._discard_deferred(message_id)
                continue
            if envelope.content_type != CONTENT_CAUSAL_STIMULUS:
                self._discard_deferred(message_id)
                continue

            self._integrate_causal_stimulus(envelope, now)
            self._discard_deferred(message_id)
            self._flush_outputs(now)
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
    """Bootstrap/supervision des vies d'entités actives, sans orchestration comportementale."""

    def __init__(self, project_path: Path) -> None:
        project_path = project_path.resolve()
        runtime = build_runtime(project_path, initialize=False, now=utc_now())

        poste_path = runtime.registry.project.service_path(project_path, "la_poste")
        poste_config = LaPosteConfig.load(poste_path)
        event_host, event_port = poste_config.event_address()
        publisher = PosteEventPublisher(event_host, event_port)

        event_router = EventMessageRouter(
            runtime.router.path,
            publisher,
            processor_routes=poste_config.processor_routes(),
        )
        runtime.router = event_router
        runtime.scheduler.router = event_router

        now = utc_now()
        for entity_id in sorted(runtime.entities):
            event_router.register_channel(
                Channel(
                    channel_id=service_channel_id(entity_id),
                    kind="private",
                    visibility="private",
                    members=(entity_id, LLM_WORK_ID),
                ),
                now,
            )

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
    print("Les entités vivent en continu ; La Poste leur livre des causes déjà traduites par protocole.")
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
