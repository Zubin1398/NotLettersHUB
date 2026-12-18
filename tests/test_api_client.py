from __future__ import annotations

from typing import Any

import threading

import pytest
import requests

from api_client import ApiClientError, NotLettersClient
from models import AccountConfig, LetterFilters


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        payload: Any = None,
        *,
        text: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text if text is not None else ""
        self.headers = headers or {}

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def post(self, url: str, *, json: Any = None, headers: Any = None, timeout: Any = None) -> Any:
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        if not self.responses:
            raise AssertionError("Неожиданный запрос: очередь ответов пуста")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _letters_response(*letters: Any) -> FakeResponse:
    return FakeResponse(200, {"data": {"letters": list(letters)}})


def _letter_payload(letter_id: str = "letter-1", date: int = 1700000000) -> dict[str, Any]:
    return {
        "id": letter_id,
        "sender": "sender@example.com",
        "sender_name": "Отправитель",
        "subject": "Тема",
        "letter": {"text": "Привет", "html": "<p>Привет</p>"},
        "date": date,
    }


def _make_client(session: FakeSession, sleeps: list[float] | None = None) -> NotLettersClient:
    recorded = sleeps if sleeps is not None else []
    client = NotLettersClient(max_retries=2, sleep=recorded.append)
    client._get_session = lambda: session  # type: ignore[method-assign]
    return client


def _account(token: str = "account-token") -> AccountConfig:
    return AccountConfig(email="user@example.com", password="pass", bearer_token=token)


def test_fetch_letters_sends_expected_request_and_sorts_by_date() -> None:
    session = FakeSession(
        [
            _letters_response(
                _letter_payload("older", 1700000000),
                _letter_payload("newer", 1700000100),
            )
        ]
    )
    client = _make_client(session)

    letters = client.fetch_letters(_account(), LetterFilters(search="  код  ", star_only=True), api_key="global-key")

    assert [letter.id for letter in letters] == ["newer", "older"]
    call = session.calls[0]
    assert call["url"] == "https://api.notletters.com/v1/letters"
    assert call["headers"]["Authorization"] == "Bearer account-token"
    assert call["headers"]["Content-Type"] == "application/json"
    assert call["json"] == {
        "email": "user@example.com",
        "password": "pass",
        "filters": {"search": "код", "star": True},
    }
    assert call["timeout"] == 30


def test_global_api_key_is_used_when_account_token_is_empty() -> None:
    session = FakeSession([_letters_response()])
    client = _make_client(session)

    client.fetch_letters(_account(token=""), LetterFilters(), api_key=" global-key ")

    assert session.calls[0]["headers"]["Authorization"] == "Bearer global-key"


def test_missing_token_fails_without_network_call() -> None:
    session = FakeSession([])
    client = _make_client(session)

    with pytest.raises(ApiClientError, match="Не указан API-ключ"):
        client.fetch_letters(_account(token=""), LetterFilters(), api_key="")

    assert session.calls == []


def test_malformed_letters_are_skipped() -> None:
    session = FakeSession(
        [
            _letters_response(
                "not-a-dict",
                123,
                _letter_payload("good"),
            )
        ]
    )
    client = _make_client(session)

    letters = client.fetch_letters(_account(), LetterFilters())

    assert [letter.id for letter in letters] == ["good"]


def test_non_dict_letter_body_becomes_empty() -> None:
    session = FakeSession(
        [
            _letters_response(
                {"id": "bad-body", "letter": "oops", "date": "bad"},
            )
        ]
    )
    client = _make_client(session)

    letters = client.fetch_letters(_account(), LetterFilters())

    assert len(letters) == 1
    assert letters[0].body.text == ""
    assert letters[0].body.html == ""
    assert letters[0].date == 0


def test_retries_429_and_honors_retry_after() -> None:
    session = FakeSession(
        [
            FakeResponse(429, {"message": "slow down"}, headers={"Retry-After": "2"}),
            _letters_response(_letter_payload()),
        ]
    )
    sleeps: list[float] = []
    client = _make_client(session, sleeps)

    letters = client.fetch_letters(_account(), LetterFilters())

    assert [letter.id for letter in letters] == ["letter-1"]
    assert len(session.calls) == 2
    assert sleeps == [2.0]


def test_retry_after_is_capped() -> None:
    session = FakeSession(
        [
            FakeResponse(429, {}, headers={"Retry-After": "100"}),
            FakeResponse(503, {}),
            _letters_response(_letter_payload()),
        ]
    )
    sleeps: list[float] = []
    client = _make_client(session, sleeps)

    client.fetch_letters(_account(), LetterFilters())

    assert sleeps == [10.0, 1.0]


def test_connection_error_is_retried_with_backoff() -> None:
    session = FakeSession(
        [
            requests.ConnectionError("network down"),
            _letters_response(_letter_payload()),
        ]
    )
    sleeps: list[float] = []
    client = _make_client(session, sleeps)

    letters = client.fetch_letters(_account(), LetterFilters())

    assert [letter.id for letter in letters] == ["letter-1"]
    assert sleeps == [0.5]


def test_exhausted_429_returns_clear_message() -> None:
    session = FakeSession([FakeResponse(429, {}), FakeResponse(429, {}), FakeResponse(429, {})])
    sleeps: list[float] = []
    client = _make_client(session, sleeps)

    with pytest.raises(ApiClientError, match="Слишком много запросов"):
        client.fetch_letters(_account(), LetterFilters())

    assert len(session.calls) == 3
    assert sleeps == [0.5, 1.0]


def test_timeout_is_not_retried() -> None:
    session = FakeSession([requests.Timeout("slow"), _letters_response(_letter_payload())])
    client = _make_client(session)

    with pytest.raises(ApiClientError, match="не ответил вовремя"):
        client.fetch_letters(_account(), LetterFilters())

    assert len(session.calls) == 1


def test_unauthorized_is_not_retried() -> None:
    session = FakeSession([FakeResponse(401, {"message": "bad token"})])
    client = _make_client(session)

    with pytest.raises(ApiClientError, match="Невалидный Bearer token"):
        client.fetch_letters(_account(), LetterFilters())

    assert len(session.calls) == 1


def test_long_error_message_is_truncated_and_normalized() -> None:
    session = FakeSession([FakeResponse(500, {"message": "  " + ("x" * 1000) + "\n\n tail  "})])
    client = _make_client(session)

    with pytest.raises(ApiClientError) as exc_info:
        client.fetch_letters(_account(), LetterFilters())

    message = str(exc_info.value)
    assert message.startswith("Ошибка API 500: ")
    assert len(message.split(": ", 1)[1]) <= 300
    assert "\n" not in message
    assert len(session.calls) == 1


def test_invalid_letters_shape_is_reported() -> None:
    session = FakeSession([FakeResponse(200, {"data": {"letters": "oops"}})])
    client = _make_client(session)

    with pytest.raises(ApiClientError, match="неожиданный формат"):
        client.fetch_letters(_account(), LetterFilters())


def test_session_is_reused_within_thread() -> None:
    client = NotLettersClient()

    assert client._get_session() is client._get_session()


def test_sessions_are_isolated_between_threads() -> None:
    client = NotLettersClient()
    main_session = client._get_session()
    other_sessions: list[requests.Session] = []
    thread = threading.Thread(target=lambda: other_sessions.append(client._get_session()))
    thread.start()
    thread.join()

    assert len(other_sessions) == 1
    assert other_sessions[0] is not main_session
    assert client._get_session() is main_session


def test_connect_timeout_is_retried() -> None:
    session = FakeSession(
        [
            requests.ConnectTimeout("connect timed out"),
            _letters_response(_letter_payload()),
        ]
    )
    sleeps: list[float] = []
    client = _make_client(session, sleeps)

    letters = client.fetch_letters(_account(), LetterFilters())

    assert [letter.id for letter in letters] == ["letter-1"]
    assert sleeps == [0.5]
    assert len(session.calls) == 2


def test_retry_after_is_honored_for_503() -> None:
    session = FakeSession(
        [
            FakeResponse(503, {}, headers={"Retry-After": "3"}),
            _letters_response(_letter_payload()),
        ]
    )
    sleeps: list[float] = []
    client = _make_client(session, sleeps)

    client.fetch_letters(_account(), LetterFilters())

    assert sleeps == [3.0]


def test_non_object_json_response_is_reported_as_api_error() -> None:
    session = FakeSession([FakeResponse(200, [])])
    client = _make_client(session)

    with pytest.raises(ApiClientError, match="неожиданного формата"):
        client.fetch_letters(_account(), LetterFilters())


def test_missing_data_object_is_reported_as_api_error() -> None:
    session = FakeSession([FakeResponse(200, {"data": None})])
    client = _make_client(session)

    with pytest.raises(ApiClientError, match="отсутствует поле data.letters"):
        client.fetch_letters(_account(), LetterFilters())


def test_request_budget_covers_all_retries_and_pauses() -> None:
    client = NotLettersClient(timeout=30, max_retries=2)

    assert client.request_budget_seconds() == 30 * 3 + 10 * 2 + 5
