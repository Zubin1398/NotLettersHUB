from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable

import requests
from requests.adapters import HTTPAdapter

from models import AccountConfig, Letter, LetterFilters

logger = logging.getLogger(__name__)

_RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
_ERROR_MESSAGE_LIMIT = 300
_RETRY_AFTER_LIMIT_SECONDS = 10.0


class ApiClientError(Exception):
    """Ошибка обращения к API с текстом для пользователя."""


class NotLettersClient:
    def __init__(
        self,
        base_url: str = "https://api.notletters.com",
        timeout: int = 30,
        max_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, max_retries)
        self._sleep = sleep
        self._local = threading.local()

    def request_budget_seconds(self) -> int:
        """Максимальная длительность запроса с учётом повторов и пауз."""
        return self.timeout * (self.max_retries + 1) + int(_RETRY_AFTER_LIMIT_SECONDS) * self.max_retries + 5

    def _get_session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            adapter = HTTPAdapter(pool_connections=4, pool_maxsize=8)
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            self._local.session = session
        return session

    def fetch_letters(self, account: AccountConfig, filters: LetterFilters, api_key: str = "") -> list[Letter]:
        effective_token = account.bearer_token.strip() or api_key.strip()
        if not effective_token:
            raise ApiClientError("Не указан API-ключ. Добавьте его в настройках API или в аккаунте.")

        url = f"{self.base_url}/v1/letters"
        payload: dict[str, Any] = {
            "email": account.email,
            "password": account.password,
            "filters": filters.to_payload(),
        }
        headers = {
            "Authorization": f"Bearer {effective_token}",
            "Content-Type": "application/json",
        }

        response = self._post(url, payload, headers)

        if response.status_code in {401, 403}:
            raise ApiClientError("Невалидный Bearer token или доступ запрещён.")
        if response.status_code == 429:
            raise ApiClientError("Слишком много запросов к API. Подождите немного и повторите.")
        if response.status_code >= 400:
            message = self._extract_error_message(response)
            raise ApiClientError(f"Ошибка API {response.status_code}: {message}")

        try:
            body = response.json()
        except ValueError as exc:
            raise ApiClientError("API вернул некорректный JSON.") from exc
        if not isinstance(body, dict):
            raise ApiClientError("API вернул JSON неожиданного формата.")

        data = body.get("data")
        if not isinstance(data, dict):
            raise ApiClientError("В ответе API отсутствует поле data.letters.")
        letters_payload = data.get("letters")
        if letters_payload is None:
            raise ApiClientError("В ответе API отсутствует поле data.letters.")
        if not isinstance(letters_payload, list):
            raise ApiClientError("Поле data.letters имеет неожиданный формат.")

        letters: list[Letter] = []
        for item in letters_payload:
            try:
                letters.append(Letter.from_dict(item))
            except (TypeError, ValueError, AttributeError) as exc:
                logger.warning("Пропущено некорректное письмо: %s", exc)
                continue

        letters.sort(key=lambda letter: letter.date, reverse=True)
        return letters

    def _post(self, url: str, payload: dict[str, Any], headers: dict[str, str]) -> requests.Response:
        for attempt in range(self.max_retries + 1):
            can_retry = attempt < self.max_retries
            try:
                response = self._get_session().post(url, json=payload, headers=headers, timeout=self.timeout)
            except requests.ConnectTimeout as exc:
                if can_retry:
                    self._sleep(self._backoff(attempt))
                    continue
                raise ApiClientError("Сервер NotLetters не ответил вовремя.") from exc
            except requests.Timeout as exc:
                raise ApiClientError("Сервер NotLetters не ответил вовремя.") from exc
            except requests.ConnectionError as exc:
                if can_retry:
                    self._sleep(self._backoff(attempt))
                    continue
                raise ApiClientError(f"Сетевая ошибка: {exc}") from exc
            except requests.RequestException as exc:
                raise ApiClientError(f"Сетевая ошибка: {exc}") from exc

            if response.status_code in _RETRYABLE_STATUSES and can_retry:
                self._sleep(self._retry_delay(response, attempt))
                continue
            return response

        raise ApiClientError("Не удалось выполнить запрос к API.")  # pragma: no cover

    @staticmethod
    def _backoff(attempt: int) -> float:
        return 0.5 * (2**attempt)

    def _retry_delay(self, response: requests.Response, attempt: int) -> float:
        retry_after = self._parse_retry_after(getattr(response, "headers", None))
        if retry_after is not None:
            return min(max(retry_after, 0.0), _RETRY_AFTER_LIMIT_SECONDS)
        return self._backoff(attempt)

    @staticmethod
    def _parse_retry_after(headers: Any) -> float | None:
        if not headers:
            return None
        raw = headers.get("Retry-After")
        if raw is None:
            return None
        text = str(raw).strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            pass
        try:
            target = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            return None
        if target is None:
            return None
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        return max(0.0, (target - datetime.now(timezone.utc)).total_seconds())

    @staticmethod
    def _extract_error_message(response: requests.Response) -> str:
        message = ""
        try:
            payload = response.json()
        except ValueError:
            payload = None

        if isinstance(payload, dict):
            for key in ("message", "error", "detail"):
                value = payload.get(key)
                if value:
                    message = str(value)
                    break

        if not message:
            message = response.text or ""

        normalized = " ".join(str(message).split())
        if not normalized:
            normalized = "Неизвестная ошибка"
        return normalized[:_ERROR_MESSAGE_LIMIT]
