"""The worker's client for the control plane's runtime API.

Every request is signed (see :mod:`runtime.signing`). Fetching a job is
retried briefly, because a dispatch can reach us while the control plane is
still committing; reports are retried with backoff, because a lost "ended"
would leave a call unsettled — the control plane treats repeats as no-ops.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Mapping, Optional
from urllib.parse import urlsplit

import aiohttp

from runtime.config import Settings
from runtime.signing import runtime_signature

logger = logging.getLogger("runtime.control_plane")

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=10)


class ControlPlaneError(Exception):
    """The control plane refused, or could not be reached."""

    def __init__(self, message: str, *, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class ControlPlane:
    def __init__(self, settings: Settings, *, worker_id: str, session: Optional[aiohttp.ClientSession] = None):
        if not settings.control_plane_url or not settings.runtime_secret:
            raise ControlPlaneError("CONTROL_PLANE_URL and RUNTIME_SHARED_SECRET must be set.")
        self._base = settings.control_plane_url
        self._base_path = urlsplit(self._base).path.rstrip("/")
        self._secret = settings.runtime_secret
        self._worker_id = worker_id
        self._session = session

    async def __aenter__(self) -> "ControlPlane":
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=REQUEST_TIMEOUT)
            self._owns_session = True
        else:
            self._owns_session = False
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()

    # ------------------------------------------------------------ requests
    async def _request(self, method: str, path: str, payload: Optional[Mapping[str, Any]] = None) -> Any:
        assert self._session is not None, "use ControlPlane as an async context manager"
        body = b"" if payload is None else json.dumps(payload, default=str, separators=(",", ":")).encode()
        full_path = f"{self._base_path}/api/v1/runtime{path}"
        timestamp = str(int(time.time()))
        headers = {
            "X-Runtime-Timestamp": timestamp,
            "X-Runtime-Signature": runtime_signature(
                secret=self._secret, timestamp=timestamp, method=method, path=full_path, body=body
            ),
            "X-Runtime-Worker": self._worker_id,
            "Content-Type": "application/json",
        }
        url = f"{self._base}/api/v1/runtime{path}"
        try:
            async with self._session.request(method, url, data=body or None, headers=headers) as response:
                text = await response.text()
                if response.status >= 400:
                    raise ControlPlaneError(
                        f"{method} {path} refused with {response.status}: {text[:300]}",
                        status=response.status,
                    )
                return json.loads(text) if text else None
        except aiohttp.ClientError as exc:
            raise ControlPlaneError(f"{method} {path} failed: {exc}") from exc

    async def _with_retries(self, method: str, path: str, payload=None, *, attempts: int, base_delay: float):
        for attempt in range(1, attempts + 1):
            try:
                return await self._request(method, path, payload)
            except ControlPlaneError as exc:
                # A 4xx is an answer, not an outage: retrying cannot change it.
                if exc.status is not None and 400 <= exc.status < 500 and exc.status != 404:
                    raise
                if attempt == attempts:
                    raise
                await asyncio.sleep(base_delay * (2 ** (attempt - 1)))

    # ------------------------------------------------------------ the API
    async def fetch_session(self, reference: str) -> dict:
        """Claim a session and receive the job."""
        return await self._with_retries("GET", f"/sessions/{reference}", attempts=4, base_delay=0.25)

    async def open_inbound(self, *, called: str, caller: str) -> dict:
        """Ask which agent answers a call the engine received."""
        return await self._with_retries(
            "POST", "/inbound", {"called": called, "caller": caller}, attempts=3, base_delay=0.25
        )

    async def report(self, reference: str, event: Mapping[str, Any]) -> None:
        """Report a lifecycle event. Never raises: a report that cannot be
        delivered is logged, and reconciliation settles the call later."""
        try:
            await self._with_retries("POST", f"/sessions/{reference}/events", dict(event), attempts=5, base_delay=0.5)
        except ControlPlaneError:
            logger.exception("report_undelivered", extra={"reference": reference, "type": event.get("type")})
