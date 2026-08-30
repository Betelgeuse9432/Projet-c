from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any


def canonical_payload(payload: dict[str, Any]) -> bytes:
    unsigned = {key: value for key, value in payload.items() if key != "mailbox_proof"}
    return json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_payload(payload: dict[str, Any], secret: bytes) -> str:
    return hmac.new(secret, canonical_payload(payload), hashlib.sha256).hexdigest()


def verify_payload(payload: dict[str, Any], secret: bytes) -> bool:
    proof = str(payload.get("mailbox_proof", ""))
    return bool(proof) and hmac.compare_digest(sign_payload(payload, secret), proof)


def read_secret(path: Path) -> bytes:
    raw = path.read_text(encoding="ascii").strip()
    if len(raw) < 32:
        raise ValueError("Secret de mailbox invalide.")
    return raw.encode("ascii")
