from __future__ import annotations

import json
from pathlib import Path

import pytest

import storage
from models import AccountConfig, AppSettings
from storage import AccountsStorage, AppSettingsStorage


def _account(email: str = "user@example.com", password: str = "secret") -> AccountConfig:
    return AccountConfig(email=email, password=password, bearer_token="token", name="Тест")


def test_save_accounts_roundtrips_and_leaves_no_temp_files(tmp_path: Path) -> None:
    file_path = tmp_path / "accounts.json"
    store = AccountsStorage(file_path)

    store.save_accounts([_account()])

    loaded = store.load_accounts()
    assert [item.email for item in loaded] == ["user@example.com"]
    assert loaded[0].password == "secret"
    assert store.last_load_warning is None
    assert list(tmp_path.glob("*.tmp")) == []


def test_failed_replace_keeps_original_accounts_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file_path = tmp_path / "accounts.json"
    store = AccountsStorage(file_path)
    store.save_accounts([_account(password="old")])
    original_content = file_path.read_text(encoding="utf-8")

    def broken_replace(src: object, dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(storage.os, "replace", broken_replace)

    with pytest.raises(OSError):
        store.save_accounts([_account(password="new")])

    assert file_path.read_text(encoding="utf-8") == original_content
    assert list(tmp_path.glob("*.tmp")) == []


def test_corrupt_accounts_file_is_backed_up_with_warning(tmp_path: Path) -> None:
    file_path = tmp_path / "accounts.json"
    file_path.write_text("{ broken json", encoding="utf-8")
    store = AccountsStorage(file_path)

    assert store.load_accounts() == []

    backups = list(tmp_path.glob("accounts.corrupt-*.json"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{ broken json"
    assert not file_path.exists()
    assert store.last_load_warning is not None
    assert "повреждён" in store.last_load_warning
    assert backups[0].name in store.last_load_warning

    store.save_accounts([_account()])
    assert [item.email for item in store.load_accounts()] == ["user@example.com"]
    assert store.last_load_warning is None


def test_wrong_top_level_json_shape_is_treated_as_corrupt(tmp_path: Path) -> None:
    file_path = tmp_path / "accounts.json"
    file_path.write_text("[]", encoding="utf-8")
    store = AccountsStorage(file_path)

    assert store.load_accounts() == []
    assert len(list(tmp_path.glob("accounts.corrupt-*.json"))) == 1
    assert store.last_load_warning is not None


def test_corrupt_settings_file_is_backed_up_with_warning(tmp_path: Path) -> None:
    file_path = tmp_path / "app_settings.json"
    file_path.write_text("not json", encoding="utf-8")
    store = AppSettingsStorage(file_path)

    settings = store.load_settings()

    assert settings.api_key == ""
    assert settings.bulk_refresh_batch_size == 10
    assert settings.bulk_refresh_pause_seconds == 2.0
    backups = list(tmp_path.glob("app_settings.corrupt-*.json"))
    assert len(backups) == 1
    assert store.last_load_warning is not None
    assert "повреждён" in store.last_load_warning
    assert backups[0].name in store.last_load_warning


def test_settings_roundtrip_and_invalid_values_fallback(tmp_path: Path) -> None:
    file_path = tmp_path / "app_settings.json"
    store = AppSettingsStorage(file_path)
    store.save_settings(AppSettings(api_key="key", bulk_refresh_batch_size=3, bulk_refresh_pause_seconds=0.5))
    assert store.load_settings().to_dict() == {
        "api_key": "key",
        "bulk_refresh_batch_size": 3,
        "bulk_refresh_pause_seconds": 0.5,
        "window_width": 1250,
        "window_height": 800,
        "window_maximized": False,
        "window_full_screen": False,
    }
    assert list(tmp_path.glob("*.tmp")) == []

    file_path.write_text(json.dumps({"bulk_refresh_batch_size": "oops", "bulk_refresh_pause_seconds": []}), encoding="utf-8")
    loaded = store.load_settings()
    assert loaded.bulk_refresh_batch_size == 10
    assert loaded.bulk_refresh_pause_seconds == 2.0
    assert store.last_load_warning is None


def test_invalid_utf8_accounts_file_is_backed_up_with_warning(tmp_path: Path) -> None:
    file_path = tmp_path / "accounts.json"
    file_path.write_bytes(b'{"accounts": [{"email": "a@b.c", "name": "\xd0\x98\xd0"}')
    store = AccountsStorage(file_path)

    assert store.load_accounts() == []

    backups = list(tmp_path.glob("accounts.corrupt-*.json"))
    assert len(backups) == 1
    assert not file_path.exists()
    assert store.last_load_warning is not None
    assert "повреждён" in store.last_load_warning
    assert backups[0].name in store.last_load_warning


def test_invalid_utf8_settings_file_is_backed_up_with_warning(tmp_path: Path) -> None:
    file_path = tmp_path / "app_settings.json"
    file_path.write_bytes(b'{"api_key": "\xff\xfe"}')
    store = AppSettingsStorage(file_path)

    assert store.load_settings() == AppSettings()
    assert len(list(tmp_path.glob("app_settings.corrupt-*.json"))) == 1
    assert store.last_load_warning is not None and "повреждён" in store.last_load_warning


def test_old_settings_without_window_fields_load_defaults(tmp_path: Path) -> None:
    file_path = tmp_path / "app_settings.json"
    file_path.write_text(
        json.dumps({"api_key": "old", "bulk_refresh_batch_size": 5}),
        encoding="utf-8",
    )
    store = AppSettingsStorage(file_path)

    loaded = store.load_settings()

    assert loaded.api_key == "old"
    assert loaded.bulk_refresh_batch_size == 5
    assert (loaded.window_width, loaded.window_height) == (1250, 800)
    assert loaded.window_maximized is False
    assert loaded.window_full_screen is False
    assert store.last_load_warning is None


def test_window_state_is_saved_and_loaded(tmp_path: Path) -> None:
    file_path = tmp_path / "app_settings.json"
    store = AppSettingsStorage(file_path)
    store.save_settings(
        AppSettings(
            window_width=1440,
            window_height=900,
            window_maximized=True,
            window_full_screen=False,
        )
    )

    loaded = store.load_settings()

    assert (loaded.window_width, loaded.window_height) == (1440, 900)
    assert loaded.window_maximized is True
    assert loaded.window_full_screen is False


def test_missing_files_produce_no_warning(tmp_path: Path) -> None:
    accounts_store = AccountsStorage(tmp_path / "accounts.json")
    settings_store = AppSettingsStorage(tmp_path / "app_settings.json")

    assert accounts_store.load_accounts() == []
    assert accounts_store.last_load_warning is None
    assert settings_store.load_settings() == AppSettings()
    assert settings_store.last_load_warning is None
