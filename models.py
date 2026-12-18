from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any
from uuid import uuid4

DEFAULT_WINDOW_WIDTH = 1250
DEFAULT_WINDOW_HEIGHT = 800
MIN_WINDOW_WIDTH = 900
MIN_WINDOW_HEIGHT = 620
MAX_WINDOW_SIDE = 10000


def parse_timestamp(value: Any) -> int:
    """Преобразует дату письма в Unix-секунды; некорректные значения возвращают 0."""
    if value is None or isinstance(value, bool):
        return 0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(number) or number <= 0:
        return 0
    if number > 100_000_000_000:
        number /= 1000.0
    return int(number)


def format_timestamp(timestamp: int) -> str:
    if timestamp <= 0:
        return "Неизвестно"
    try:
        return datetime.fromtimestamp(timestamp).strftime("%d.%m.%Y %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return "Неизвестно"


def _to_int(value: Any, default: int) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def _to_float(value: Any, default: float) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _to_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
    return default


@dataclass(slots=True)
class LetterBody:
    text: str = ""
    html: str = ""

    @classmethod
    def from_dict(cls, payload: Any) -> "LetterBody":
        if not isinstance(payload, dict):
            payload = {}
        return cls(
            text=str(payload.get("text") or ""),
            html=str(payload.get("html") or ""),
        )


@dataclass(slots=True)
class Letter:
    id: str
    sender: str
    sender_name: str
    subject: str
    body: LetterBody
    star: bool
    date: int

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "Letter":
        if not isinstance(payload, dict):
            raise ValueError("Письмо должно быть объектом.")

        return cls(
            id=str(payload.get("id") or ""),
            sender=str(payload.get("sender") or ""),
            sender_name=str(payload.get("sender_name") or ""),
            subject=str(payload.get("subject") or "(Без темы)"),
            body=LetterBody.from_dict(payload.get("letter")),
            star=bool(payload.get("star", False)),
            date=parse_timestamp(payload.get("date")),
        )

    @property
    def formatted_date(self) -> str:
        return format_timestamp(self.date)


@dataclass(slots=True)
class AccountConfig:
    email: str
    password: str
    bearer_token: str = ""
    name: str = ""
    category: str = ""
    favorite: bool = False
    id: str = field(default_factory=lambda: str(uuid4()))

    @property
    def display_name(self) -> str:
        return self.name.strip() or self.email

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "AccountConfig":
        return cls(
            id=str(payload.get("id") or uuid4()),
            email=str(payload.get("email") or "").strip(),
            password=str(payload.get("password") or ""),
            bearer_token=str(payload.get("bearer_token") or ""),
            name=str(payload.get("name") or ""),
            category=str(payload.get("category") or ""),
            favorite=bool(payload.get("favorite", False)),
        )


@dataclass(slots=True)
class LetterFilters:
    search: str = ""
    star_only: bool = False

    def to_payload(self) -> dict[str, Any]:
        filters: dict[str, Any] = {}
        if self.search.strip():
            filters["search"] = self.search.strip()
        if self.star_only:
            filters["star"] = True
        return filters


@dataclass(slots=True)
class AppSettings:
    api_key: str = ""
    bulk_refresh_batch_size: int = 10
    bulk_refresh_pause_seconds: float = 2.0
    window_width: int = DEFAULT_WINDOW_WIDTH
    window_height: int = DEFAULT_WINDOW_HEIGHT
    window_maximized: bool = False
    window_full_screen: bool = False

    @classmethod
    def from_dict(cls, payload: dict[str, Any] | None) -> "AppSettings":
        payload = payload or {}
        window_width = min(
            max(_to_int(payload.get("window_width"), DEFAULT_WINDOW_WIDTH), MIN_WINDOW_WIDTH),
            MAX_WINDOW_SIDE,
        )
        window_height = min(
            max(_to_int(payload.get("window_height"), DEFAULT_WINDOW_HEIGHT), MIN_WINDOW_HEIGHT),
            MAX_WINDOW_SIDE,
        )
        return cls(
            api_key=str(payload.get("api_key") or "").strip(),
            bulk_refresh_batch_size=max(1, _to_int(payload.get("bulk_refresh_batch_size"), 10)),
            bulk_refresh_pause_seconds=max(0.0, _to_float(payload.get("bulk_refresh_pause_seconds"), 2.0)),
            window_width=window_width,
            window_height=window_height,
            window_maximized=_to_bool(payload.get("window_maximized"), False),
            window_full_screen=_to_bool(payload.get("window_full_screen"), False),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "api_key": self.api_key,
            "bulk_refresh_batch_size": self.bulk_refresh_batch_size,
            "bulk_refresh_pause_seconds": self.bulk_refresh_pause_seconds,
            "window_width": self.window_width,
            "window_height": self.window_height,
            "window_maximized": self.window_maximized,
            "window_full_screen": self.window_full_screen,
        }
