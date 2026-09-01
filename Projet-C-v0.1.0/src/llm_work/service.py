from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from threading import Event, Lock, Thread, Timer
from typing import Any, Callable

from codec_protocol.poste import (
    CONTENT_CAUSAL_CODEC_REPLY,
    CONTENT_CAUSAL_CODEC_REQUEST,
    LLM_WORK_ID,
    dumps_payload,
    loads_payload,
    service_channel_id,
)
from la_poste import MessageRouter, PosteEventPublisher, PosteEventSubscription

from .poste_processor import PosteCodecProcessor
from .worker import SharedLLMWorker


ResultHandler = Callable[[dict[str, Any]], None]
UTC = timezone.utc


class EventDrivenLLMService:
    """Service d'exécution LLM événementiel.

    En mode La Poste, llm_work n'écoute que les jobs explicitement adressés à ``llm_work``. Il ne
    lit pas les messages humains, ne construit pas de prompts et ne possède aucun contexte.
    """

    def __init__(
        self,
        worker: SharedLLMWorker | None,
        publisher: PosteEventPublisher,
        subscription: PosteEventSubscription,
        *,
        router: MessageRouter | None = None,
        processor: PosteCodecProcessor | None = None,
        result_handler: ResultHandler | None = None,
    ) -> None:
        if (router is None) != (processor is None):
            raise ValueError("router et processor doivent être fournis ensemble.")
        if router is None and worker is None:
            raise ValueError("Le mode historique nécessite un SharedLLMWorker.")

        self.worker = worker
        self.router = router
        self.processor = processor
        self.publisher = publisher
        self.subscription = subscription
        self.result_handler = result_handler
        self.last_error: Exception | None = None

        self._stop = Event()
        self._thread: Thread | None = None
        self._timer_lock = Lock()
        self._timers: set[Timer] = set()
        self._failures: dict[str, int] = {}

        self._subject_by_source_name: dict[str, str] = {}
        if worker is not None:
            for source in worker.sources:
                name = str(source.config.name)
                subject_id = str(source.config.subject_id)
                previous = self._subject_by_source_name.get(name)
                if previous is not None and previous != subject_id:
                    raise ValueError(f"Nom de source llm_work ambigu : {name}")
                self._subject_by_source_name[name] = subject_id

    @property
    def poste_mode(self) -> bool:
        return self.router is not None and self.processor is not None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @staticmethod
    def _now() -> datetime:
        return datetime.now(UTC)

    def _emit_result(self, item: dict[str, Any]) -> None:
        if self.result_handler is not None:
            self.result_handler(item)

    def _safe_notify(self, recipient_id: str, event_type: str, payload: dict[str, Any]) -> None:
        try:
            self.publisher.notify(recipient_id, event_type, payload)
        except (OSError, ConnectionError, TimeoutError):
            pass

    # Compatibilité mailbox historique -------------------------------------------------
    def _legacy_schedule_retry(self, subject_id: str, job_id: str, delay: float) -> None:
        holder: list[Timer] = []

        def wake() -> None:
            try:
                if not self._stop.is_set():
                    self._safe_notify(
                        LLM_WORK_ID,
                        "codec_job_available",
                        {"entity_id": subject_id, "job_id": job_id, "retry": True},
                    )
            finally:
                if holder:
                    with self._timer_lock:
                        self._timers.discard(holder[0])

        timer = Timer(max(0.05, float(delay)), wake)
        holder.append(timer)
        timer.daemon = True
        with self._timer_lock:
            self._timers.add(timer)
        timer.start()

    def _publish_cycle_results(self, results: list[dict[str, Any]]) -> None:
        for item in results:
            self._emit_result(item)
            source_name = str(item.get("source", ""))
            subject_id = self._subject_by_source_name.get(source_name)
            job_id = str(item.get("job_id", "")).strip()
            status = str(item.get("status", "")).strip()
            if not subject_id or not job_id:
                continue
            if status in {"answered", "already_answered", "dead_letter"}:
                self._safe_notify(
                    subject_id,
                    "codec_reply_available",
                    {"entity_id": subject_id, "job_id": job_id, "status": status},
                )
            elif status == "error" and item.get("retry_in_seconds") is not None:
                self._legacy_schedule_retry(subject_id, job_id, float(item["retry_in_seconds"]))

    def process_once(self) -> list[dict[str, Any]]:
        if self.worker is None:
            return self.reconcile_once()
        results = self.worker.process_cycle()
        self._publish_cycle_results(results)
        return results

    # Transport La Poste ----------------------------------------------------------------
    def _stable_id(self, prefix: str, *parts: str) -> str:
        digest = hashlib.sha256("\0".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:24]
        return f"msg_{prefix}_{digest}"

    def _schedule_poste_retry(self, message_id: str) -> None:
        if self.processor is None:
            return
        attempt = self._failures.get(message_id, 0) + 1
        self._failures[message_id] = attempt
        if attempt >= self.processor.config.max_attempts_per_job:
            self._emit_result({
                "message_id": message_id,
                "status": "error",
                "transport": "la_poste",
                "attempt": attempt,
                "retry_exhausted": True,
            })
            return
        delay = min(30.0, 0.5 * (2 ** (attempt - 1)))
        holder: list[Timer] = []

        def wake() -> None:
            try:
                if not self._stop.is_set():
                    self._safe_notify(
                        LLM_WORK_ID,
                        "message_available",
                        {"message_id": message_id, "retry": True},
                    )
            finally:
                if holder:
                    with self._timer_lock:
                        self._timers.discard(holder[0])

        timer = Timer(delay, wake)
        holder.append(timer)
        timer.daemon = True
        with self._timer_lock:
            self._timers.add(timer)
        timer.start()

    def _process_codec_request(self, envelope) -> None:
        assert self.router is not None and self.processor is not None
        if LLM_WORK_ID not in envelope.recipient_ids:
            return
        if not self.router.verify_delivery(envelope, LLM_WORK_ID):
            raise PermissionError("Job LLM rejeté par la preuve de routage La Poste.")
        request = loads_payload(envelope.content)
        reply_message_id = self._stable_id(
            "codec_reply",
            str(request.get("job_id", "")),
            str(request.get("subject_id", "")),
        )
        if self.router.message(reply_message_id) is None:
            processed = self.processor.process(request)
            subject_id = str(request["subject_id"])
            self.router.publish(
                sender_id=LLM_WORK_ID,
                channel_id=service_channel_id(subject_id),
                content=dumps_payload(processed.reply),
                content_type=CONTENT_CAUSAL_CODEC_REPLY,
                at=self._now(),
                reply_to=envelope.message_id,
                message_id=reply_message_id,
            )
            self._emit_result({
                **processed.log,
                "message_id": envelope.message_id,
                "produced_content_type": CONTENT_CAUSAL_CODEC_REPLY,
            })
        if LLM_WORK_ID in self.router.pending_recipients(envelope.message_id):
            self.router.mark_delivery(
                envelope.message_id,
                LLM_WORK_ID,
                status="delivered",
                at=self._now(),
                result={"service": LLM_WORK_ID, "transport": "la_poste"},
            )
        self._failures.pop(envelope.message_id, None)

    def _process_poste_message(self, message_id: str) -> None:
        assert self.router is not None
        envelope = self.router.message(str(message_id))
        if envelope is None:
            return
        if envelope.content_type == CONTENT_CAUSAL_CODEC_REQUEST:
            self._process_codec_request(envelope)

    def reconcile_once(self) -> list[dict[str, Any]]:
        if not self.poste_mode:
            return []
        assert self.router is not None
        results: list[dict[str, Any]] = []
        for envelope in self.router.pending_messages({LLM_WORK_ID}):
            if envelope.content_type != CONTENT_CAUSAL_CODEC_REQUEST:
                continue
            try:
                self._process_poste_message(envelope.message_id)
            except Exception as error:
                item = {
                    "message_id": envelope.message_id,
                    "status": "error",
                    "transport": "la_poste",
                    "error": str(error),
                }
                results.append(item)
                self._emit_result(item)
        return results

    def run_forever(self, *, max_wakeups: int = 0) -> int:
        self._stop.clear()
        self.last_error = None
        self.subscription.connect()
        wakeups = 0

        if self.poste_mode:
            self.reconcile_once()
        else:
            self.process_once()
        wakeups += 1
        if max_wakeups and wakeups >= max_wakeups:
            return wakeups

        while not self._stop.is_set():
            try:
                event = self.subscription.receive()
            except (ConnectionError, OSError):
                if self._stop.is_set():
                    break
                raise

            if self.poste_mode:
                if event.event_type != "message_available":
                    continue
                message_id = str(event.payload.get("message_id", "")).strip()
                if not message_id:
                    continue
                try:
                    self._process_poste_message(message_id)
                except Exception as error:
                    self._emit_result({
                        "message_id": message_id,
                        "status": "error",
                        "transport": "la_poste",
                        "error": str(error),
                    })
                    self._schedule_poste_retry(message_id)
            else:
                if event.event_type != "codec_job_available":
                    continue
                self.process_once()

            wakeups += 1
            if max_wakeups and wakeups >= max_wakeups:
                break
        return wakeups

    def _thread_main(self) -> None:
        try:
            self.run_forever()
        except Exception as error:
            if not self._stop.is_set():
                self.last_error = error

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self.last_error = None
        self.subscription.connect()
        self._thread = Thread(
            target=self._thread_main,
            name="project-c-llm-work-events",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.subscription.close()
        with self._timer_lock:
            timers = tuple(self._timers)
            self._timers.clear()
        for timer in timers:
            timer.cancel()
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None
