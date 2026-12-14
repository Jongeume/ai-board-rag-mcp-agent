import httpx2
import psycopg
import pytest
from google.genai.errors import ClientError, ServerError

from app.llm import LLMError
from app.rag.retry import Failure, backoff_delay, classify_error, next_step, server_retry_delay


def _wrap(cause):
    try:
        raise LLMError("임베딩 실패") from cause
    except LLMError as error:
        return error


@pytest.mark.parametrize(
    "error",
    [
        ClientError(429, {}),
        ServerError(500, {}),
        ServerError(503, {}),
        ServerError(599, {}),
        ClientError(408, {}),
        TimeoutError(),
        httpx2.ReadTimeout("x"),
        httpx2.ConnectError("x"),
        ConnectionError("x"),
        psycopg.OperationalError("x"),
    ],
)
def test_429_and_5xx_and_timeouts_are_transient(error):
    assert classify_error(_wrap(error)).transient is True


@pytest.mark.parametrize("error_name", ["ReadTimeout", "ConnectError"])
def test_httpx_errors_are_transient(error_name):
    httpx = pytest.importorskip("httpx")
    error = getattr(httpx, error_name)("x")
    assert classify_error(_wrap(error)).transient is True


def test_missing_key_and_bad_request_are_permanent():
    missing_key = classify_error(LLMError("GEMINI_API_KEY가 설정되지 않았습니다"))
    assert missing_key.transient is False
    assert "GEMINI_API_KEY" in missing_key.message

    for error in (ClientError(400, {}), ClientError(403, {}), ValueError("차원")):
        assert classify_error(_wrap(error)).transient is False


def test_exception_context_and_outer_message():
    try:
        try:
            raise TimeoutError("내부 오류")
        except TimeoutError:
            raise ValueError("가" * 205)
    except ValueError as error:
        assert classify_error(error) == Failure(True, "가" * 200)

    assert classify_error(ValueError()) == Failure(False, "ValueError")


@pytest.mark.parametrize(
    ("retry_delay", "expected"),
    [("17s", 17.0), ("1.5s", 1.5), (None, None), ("abc", None), ("-1s", None)],
)
def test_server_retry_delay_from_retry_info(retry_delay, expected):
    details = []
    if retry_delay is not None:
        details.append(
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay}
        )
    payload = {
        "error": {
            "code": 429,
            "status": "RESOURCE_EXHAUSTED",
            "message": "quota",
            "details": details,
        }
    }

    error = ClientError(429, payload)
    assert server_retry_delay(error) == expected
    assert classify_error(_wrap(error)).retry_after == expected


@pytest.mark.parametrize(
    ("retry_delay", "header", "expected"),
    [
        ("17s", "4", 17.0),
        ("abc", "4", 4.0),
        ("-1s", "4", 4.0),
        ("0s", "4", 0.0),
        ("abc", "1.5", 1.5),
        ("abc", "-1", None),
        ("abc", "Wed, 21 Oct 2015 07:28:00 GMT", None),
        ("abc", "inf", None),
    ],
)
def test_retry_after_header_is_fallback(retry_delay, header, expected):
    payload = {
        "error": {
            "details": [
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay}
            ]
        }
    }
    response = httpx2.Response(429, headers={"retry-after": header})
    assert server_retry_delay(ClientError(429, payload, response)) == expected


@pytest.mark.parametrize(
    ("retry_delay", "headers", "expected"),
    [
        pytest.param("3600s", {}, 300.0, id="retry-info-capped"),
        pytest.param(None, {"Retry-After": "900"}, 300.0, id="retry-after-capped"),
        pytest.param("17s", {}, 17.0, id="short-delay-unchanged"),
        pytest.param("300s", {}, 300.0, id="retry-info-at-cap"),
        pytest.param("300.5s", {}, 300.0, id="retry-info-just-over-cap"),
        pytest.param(None, {"Retry-After": "299"}, 299.0, id="retry-after-just-below-cap"),
    ],
)
def test_server_retry_delay_is_capped(retry_delay, headers, expected):
    details = []
    if retry_delay is not None:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay})
    response = httpx2.Response(429, headers=headers)
    error = ClientError(429, {"error": {"details": details}}, response)

    assert next_step(classify_error(_wrap(error)), 1, lambda: 0.0) == expected
    assert server_retry_delay(error) == expected


def test_backoff_schedule_with_jitter():
    schedule = [2, 4, 8, 16, 32]
    assert [backoff_delay(n, lambda: 0.0) for n in range(1, 6)] == schedule
    for n, base in enumerate(schedule, start=1):
        delay = backoff_delay(n, lambda: 0.999)
        assert base < delay < base + 1
        assert delay == pytest.approx(base + 0.999)


def test_next_step_limits():
    transient = Failure(True, "일시 오류")
    for attempt, delay in enumerate([2, 4, 8, 16, 32], start=1):
        assert next_step(transient, attempt, lambda: 0.0) == delay

    def unexpected_jitter():
        pytest.fail("지터를 계산하면 안 됩니다")

    assert next_step(transient, 6, unexpected_jitter) is None
    assert next_step(Failure(False, "영구 오류"), 1, unexpected_jitter) is None
    assert next_step(Failure(True, "서버 지연", 17.0), 1, unexpected_jitter) == 17.0
    assert next_step(Failure(True, "즉시 재시도", 0.0), 1, unexpected_jitter) == 0.0
    assert next_step(Failure(True, "서버 지연", 17.0), 6, unexpected_jitter) is None
