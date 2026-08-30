from __future__ import annotations

import json
import os
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from codec_protocol.mailbox_auth import read_secret, sign_payload, verify_payload


class CodecBridge:
    """Pont filesystem authentifié entre l'état persistant d'une entité et llm_work.

    Les jobs restent stockés dans la DB de l'entité afin de préserver l'atomicité v0.8.4.
    Le bridge ne décide rien : il exporte, authentifie, importe puis délègue l'application
    de la réponse au moteur causal.
    """

    def __init__(self, storage, mailbox_root: Path):
        self.storage = storage
        self.root = mailbox_root.resolve()
        self.outgoing = self.root / "outgoing"
        self.incoming = self.root / "incoming"
        self.processed = self.root / "processed"
        for directory in (self.outgoing, self.incoming, self.processed):
            directory.mkdir(parents=True, exist_ok=True)
        self.secret_path = self.root / ".codec_secret"
        if not self.secret_path.exists():
            try:
                fd = os.open(self.secret_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "w", encoding="ascii") as handle:
                    handle.write(secrets.token_hex(32))
        self._secret = read_secret(self.secret_path)

    @staticmethod
    def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)

    def _signed(self, payload: dict[str, Any]) -> dict[str, Any]:
        signed = dict(payload)
        signed["mailbox_proof"] = sign_payload(signed, self._secret)
        return signed

    def sign_reply(self, reply: dict[str, Any]) -> dict[str, Any]:
        return self._signed(reply)

    def verify_reply(self, reply: dict[str, Any]) -> None:
        if not verify_payload(reply, self._secret):
            raise PermissionError("Réponse llm_work rejetée : preuve de mailbox absente ou invalide.")

    def export_pending(self, now: datetime) -> list[Path]:
        exported: list[Path] = []
        for job in self.storage.jobs(("pending",)):
            path = self.outgoing / f"{job.job_id}.json"
            self._write_atomic(path, self._signed(job.request))
            self.storage.mark_job_exported(job.job_id, now)
            exported.append(path)
        return exported

    def write_reply_for_test(self, reply: dict[str, Any]) -> Path:
        """Point d'injection explicite réservé aux tests locaux déterministes."""
        job_id = str(reply.get("job_id", "invalid"))
        path = self.incoming / f"{job_id}.json"
        self._write_atomic(path, self.sign_reply(reply))
        return path

    def import_replies(
        self,
        handler: Callable[[dict[str, Any], datetime], dict[str, Any]],
        now: datetime,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        paths = list(self.incoming.glob("*.json"))

        def order(path: Path):
            job = self.storage.job(path.stem)
            return (job.causal_seq if job is not None else 10**18, path.name)

        for path in sorted(paths, key=order):
            try:
                reply = json.loads(path.read_text(encoding="utf-8"))
                self.verify_reply(reply)
                result = handler(reply, now)
                destination = self.processed / f"{path.stem}.accepted.json"
                results.append({"file": path.name, "accepted": True, "result": result})
                request_path = self.outgoing / f"{path.stem}.json"
                if request_path.exists():
                    request_path.replace(self.processed / f"{path.stem}.request.json")
            except Exception as error:
                destination = self.processed / f"{path.stem}.rejected.json"
                results.append({"file": path.name, "accepted": False, "error": str(error)})
            path.replace(destination)
        return results
