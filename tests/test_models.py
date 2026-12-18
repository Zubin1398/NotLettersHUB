from __future__ import annotations

from datetime import datetime

from models import AppSettings, Letter, format_timestamp, parse_timestamp


def test_parse_timestamp_accepts_seconds_and_numeric_strings() -> None:
    assert parse_timestamp(1700000000) == 1700000000
    assert parse_timestamp(1700000000.9) == 1700000000
    assert parse_timestamp("1700000000") == 1700000000


def test_parse_timestamp_normalizes_milliseconds() -> None:
    assert parse_timestamp(1700000000000) == 1700000000
    assert parse_timestamp("1700000000000") == 1700000000


def test_parse_timestamp_rejects_garbage_and_negative_values() -> None:
    assert parse_timestamp(None) == 0
    assert parse_timestamp("not-a-date") == 0
    assert parse_timestamp("") == 0
    assert parse_timestamp(-10) == 0
    assert parse_timestamp(float("nan")) == 0
    assert parse_timestamp(float("inf")) == 0


def test_format_timestamp_matches_local_time_format() -> None:
    expected = datetime.fromtimestamp(1700000000).strftime("%d.%m.%Y %H:%M:%S")
    assert format_timestamp(1700000000) == expected


def test_format_timestamp_handles_empty_and_out_of_range_values() -> None:
    assert format_timestamp(0) == "Неизвестно"
    assert format_timestamp(-1) == "Неизвестно"
    assert format_timestamp(10**20) == "Неизвестно"


def test_letter_from_dict_survives_broken_date() -> None:
    letter = Letter.from_dict(
        {
            "id": "letter-1",
            "sender": "a@example.com",
            "subject": "Тема",
            "letter": {"text": "Привет", "html": ""},
            "date": "oops",
        }
    )

    assert letter.date == 0
    assert letter.formatted_date == "Неизвестно"
    assert letter.body.text == "Привет"


def test_letter_from_dict_normalizes_millisecond_date() -> None:
    letter = Letter.from_dict({"id": "1", "date": 1700000000000})

    assert letter.date == 1700000000


def test_app_settings_falls_back_on_invalid_numbers() -> None:
    settings = AppSettings.from_dict(
        {"api_key": " key ", "bulk_refresh_batch_size": "abc", "bulk_refresh_pause_seconds": "x"}
    )

    assert settings.api_key == "key"
    assert settings.bulk_refresh_batch_size == 10
    assert settings.bulk_refresh_pause_seconds == 2.0


def test_app_settings_clamps_negative_values() -> None:
    settings = AppSettings.from_dict({"bulk_refresh_batch_size": -5, "bulk_refresh_pause_seconds": -1})

    assert settings.bulk_refresh_batch_size == 1
    assert settings.bulk_refresh_pause_seconds == 0.0


def test_app_settings_window_defaults_and_dict_roundtrip() -> None:
    settings = AppSettings()

    assert (settings.window_width, settings.window_height) == (1250, 800)
    assert settings.window_maximized is False
    assert settings.window_full_screen is False

    data = settings.to_dict()
    assert data == {
        "api_key": "",
        "bulk_refresh_batch_size": 10,
        "bulk_refresh_pause_seconds": 2.0,
        "window_width": 1250,
        "window_height": 800,
        "window_maximized": False,
        "window_full_screen": False,
    }
    assert AppSettings.from_dict(data) == settings


def test_app_settings_window_values_are_clamped_and_bools_parsed() -> None:
    settings = AppSettings.from_dict(
        {
            "window_width": 200,
            "window_height": 99999,
            "window_maximized": "false",
            "window_full_screen": "true",
        }
    )

    assert (settings.window_width, settings.window_height) == (900, 10000)
    assert settings.window_maximized is False
    assert settings.window_full_screen is True


def test_app_settings_window_invalid_values_fall_back_to_defaults() -> None:
    settings = AppSettings.from_dict(
        {
            "window_width": "oops",
            "window_height": None,
            "window_maximized": 1,
            "window_full_screen": "0",
        }
    )

    assert (settings.window_width, settings.window_height) == (1250, 800)
    assert settings.window_maximized is True
    assert settings.window_full_screen is False
