from __future__ import annotations

from threading import Event, Lock, Thread, Timer
from typing import Any, Callable

from la_poste import PosteEventPublisher, PosteEventSubscription

from .worker import SharedLLMWorker


ResultHandler = Callable[[dict[str, Any]], None]


class EventDrivenLLMService:
    """Service llm_work réveillé exclusivement par La Poste.

    Les jobs et réponses restent persistés dans les mailboxes filesystem. Les événements ne
    transportent qu'un signal de réveil. Une réconciliation unique est effectuée au démarrage,
    puis le service attend de façon bloquante les événements ``codec_job_available``.
    """

    def __init__(
        self,
        worker: SharedLLMWorker,
        publisher: PosteEventPublisher,
        subscription: PosteEventSubscription,
        *,
        result_handler: ResultHandler | None = None,
    ) -> None:
        self.worker = worker
        self.publisher = publisher
        self.subscription = subscription
        self.result_handler = result_handler
        self.last_error: Exception | None = None

        self._stop = Event()
        self._thread: Thread | None = None
        self._timer_lock = Lock()
        self._timers: set[Timer] = set()

        self._subject_by_source_name: dict[str, str] = {}
        for source in worker.sources:
            name = str(source.config.name)
            subject_id = str(source.config.subject_id)
            previous = self._subject_by_source_name.get(name)
            if previous is not None and previous != subject_id:
                raise ValueError(f"Nom de source llm_work ambigu : {name}")
            self._subject_by_source_name[name] = subject_id

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _safe_notify(
        self,
        recipient_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        try:
            self.publisher.notify(recipient_id, event_type, payload)
        except (OSError, ConnectionError, TimeoutError):
            # Le job/résultat reste durablement écrit. Le destinataire le récupérera lors de sa
            # réconciliation de démarrage si le signal a été perdu.
            pass

    def _schedule_retry(
        self,
        subject_id: str,
        job_id: str,
        delay: float,
    ) -> None:
        holder: list[Timer] = []

        def wake() -> None:
            try:
                if not self._stop.is_set():
                    self._safe_notify(
                        "llm_work",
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
            if self.result_handler is not None:
                self.result_handler(item)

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
                continue

            if status == "error" and item.get("retry_in_seconds") is not None:
                self._schedule_retry(
                    subject_id,
                    job_id,
                    float(item["retry_in_seconds"]),
                )

    def process_once(self) -> list[dict[str, Any]]:
        results = self.worker.process_cycle()
        self._publish_cycle_results(results)
        return results

    def run_forever(self, *, max_wakeups: int = 0) -> int:
        """Exécute le service dans le thread courant.

        ``max_wakeups`` vaut 0 pour une exécution continue. La réconciliation initiale compte
        comme un réveil afin de conserver la sémantique historique de ``--cycles``.
        """
        self._stop.clear()
        self.last_error = None
        self.subscription.connect()
        wakeups = 0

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
        # Connexion synchrone : au retour de start(), le service est déjà abonné et ne peut pas
        # perdre le premier toc toc envoyé par une entité juste après son lancement.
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
