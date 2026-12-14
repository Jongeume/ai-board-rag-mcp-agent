import math
from collections.abc import Callable
from dataclasses import dataclass

import httpx2
import psycopg
from google.genai.errors import APIError

try:
    import httpx
except ImportError:
    httpx = None


MAX_RETRIES = 5
MAX_SERVER_DELAY = 300.0
BASE_DELAY = 2.0
JITTER = 1.0
_RETRY_INFO_TYPE = "type.googleapis.com/google.rpc.RetryInfo"
_TRANSIENT_ERRORS = (TimeoutError, ConnectionError, httpx2.TransportError, psycopg.Error)
if httpx is not None:
    _TRANSIENT_ERRORS += (httpx.TimeoutException, httpx.TransportError)


@dataclass(frozen=True)
class Failure:
    transient: bool
    message: str
    retry_after: float | None = None


def classify_error(exc: BaseException) -> Failure:
    message = str(exc)[:200] or type(exc).__name__
    error: BaseException | None = exc
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, APIError):
            code = error.code
            if isinstance(code, int) and (code in (429, 408) or 500 <= code <= 599):
                return Failure(True, message, server_retry_delay(error))
            return Failure(False, message)
        if isinstance(error, _TRANSIENT_ERRORS):
            return Failure(True, message)

        error = error.__cause__ if error.__cause__ is not None else error.__context__

    return Failure(False, message)


def _parse_seconds(value: str | None) -> float | None:
    try:
        seconds = float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
    if seconds is not None and math.isfinite(seconds) and seconds >= 0:
        return seconds
    return None


def server_retry_delay(error: APIError) -> float | None:
    payload = error.details
    body = payload.get("error") if isinstance(payload, dict) else None
    details = body.get("details") if isinstance(body, dict) else None
    if isinstance(details, list):
        for detail in details:
            if not isinstance(detail, dict) or detail.get("@type") != _RETRY_INFO_TYPE:
                continue
            delay = detail.get("retryDelay")
            if isinstance(delay, str) and delay.endswith("s"):
                seconds = _parse_seconds(delay[:-1])
                if seconds is not None:
                    return min(seconds, MAX_SERVER_DELAY)

    headers = getattr(error.response, "headers", None)
    if headers is None:
        return None
    seconds = _parse_seconds(headers.get("Retry-After"))
    return min(seconds, MAX_SERVER_DELAY) if seconds is not None else None


def backoff_delay(retry_number: int, rand: Callable[[], float]) -> float:
    return BASE_DELAY ** retry_number + rand() * JITTER


def next_step(failure: Failure, attempts: int, rand: Callable[[], float]) -> float | None:
    if not failure.transient or attempts > MAX_RETRIES:
        return None
    if failure.retry_after is not None:
        return failure.retry_after
    return backoff_delay(attempts, rand)
