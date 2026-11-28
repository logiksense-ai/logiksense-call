"""Request signing for the control plane.

Must match ``backend/app/providers/webhook_auth.py::runtime_signature``
byte for byte; ``tests/test_signing.py`` pins the two together.
"""
from __future__ import annotations

import hashlib
import hmac


def runtime_signature(*, secret: str, timestamp: str, method: str, path: str, body: bytes) -> str:
    message = f"{timestamp}.{method.upper()}.{path}.".encode("utf-8") + body
    return "v1=" + hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
