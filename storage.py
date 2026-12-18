from __future__ import annotations

import contextlib
import json
import os
from datetime import datetime
from pathlib import Path

from models import AccountConfig, AppSettings


APP_STORAGE_DIR_NAME = "NotLettersHUB"


def get_app_storage_dir() -> Path:
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / APP_STORAGE_DIR_NAME
    return Path.home() / APP_STORAGE_DIR_NAME


def _atomic_write_text(file_path: Path, text: str) -> None:
    file_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = file_path.with_name(file_path.name + ".tmp")
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, file_path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise


def _backup_corrupt_file(file_path: Path) -> Path | None:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = file_path.with_name(f"{file_path.stem}.corrupt-{stamp}{file_path.suffix}")
    counter = 1
    while backup.exists():
        backup = file_path.with_name(f"{file_path.stem}.corrupt-{stamp}-{counter}{file_path.suffix}")
        counter += 1
    try:
        os.replace(file_path, backup)
    except OSError:
        return None
    return backup


def _load_json_object(file_path: Path, display_name: str, fallback_note: str) -> tuple[dict | None, str | None]:
    """Загружает JSON-объект; при отсутствии или повреждении файла возвращает None и предупреждение."""
    if not file_path.exists():
        return None, None

    try:
        raw: str | None = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = None
    except OSError as exc:
        return None, f"Не удалось прочитать {display_name}: {exc}. {fallback_note}"

    payload: object = None
    if raw is not None:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = None

    if not isinstance(payload, dict):
        backup = _backup_corrupt_file(file_path)
        if backup is not None:
            return (
                None,
                f"Файл {display_name} повреждён. Резервная копия сохранена: {backup.name}. {fallback_note}",
            )
        return (
            None,
            f"Файл {display_name} повреждён, но его не удалось переместить в резервную копию. {fallback_note}",
        )

    return payload, None


class AccountsStorage:
    def __init__(self, file_path: Path) -> None:
        self.file_path = file_path
        self.last_load_warning: str | None = None

    def load_accounts(self) -> list[AccountConfig]:
        self.last_load_warning = None
        payload, warning = _load_json_object(
            self.file_path,
            self.file_path.name,
            "Список аккаунтов пуст.",
        )
        self.last_load_warning = warning
        if payload is None:
            return []

        accounts_raw = payload.get("accounts", [])
        if not isinstance(accounts_raw, list):
            return []
        accounts: list[AccountConfig] = []
        for item in accounts_raw:
            if not isinstance(item, dict):
                continue
            account = AccountConfig.from_dict(item)
            if account.email:
                accounts.append(account)
        return accounts

    def save_accounts(self, accounts: list[AccountConfig]) -> None:
        payload = {"accounts": [account.to_dict() for account in accounts]}
        _atomic_write_text(
            self.file_path,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )

    def parse_txt_accounts(
        self,
        file_path: Path,
        common_token: str = "",
        name_prefix: str = "Импорт",
    ) -> list[AccountConfig]:
        content = self._read_accounts_txt(file_path).splitlines()
        accounts: list[AccountConfig] = []
        counter = 1

        for line in content:
            raw_line = line.strip()
            if not raw_line or raw_line.startswith("#"):
                continue

            email, separator, password = raw_line.partition(":")
            if not separator:
                continue

            account = AccountConfig(
                email=email.strip(),
                password=password.strip(),
                bearer_token=common_token.strip(),
                name=f"{name_prefix} {counter}".strip(),
            )
            if account.email and account.password:
                accounts.append(account)
                counter += 1

        return accounts

    @staticmethod
    def _read_accounts_txt(file_path: Path) -> str:
        for encoding in ("utf-8-sig", "utf-8", "cp1251"):
            try:
                return file_path.read_text(encoding=encoding)
            except UnicodeDecodeError:
                continue
        return file_path.read_text(encoding="utf-8", errors="replace")

    @staticmethod
    def merge_accounts(
        existing_accounts: list[AccountConfig],
        imported_accounts: list[AccountConfig],
    ) -> tuple[list[AccountConfig], int, int]:
        existing_map = {account.email.lower(): account for account in existing_accounts}
        added = 0
        updated = 0

        for imported in imported_accounts:
            key = imported.email.lower()
            if key in existing_map:
                current = existing_map[key]
                current.password = imported.password
                if imported.bearer_token:
                    current.bearer_token = imported.bearer_token
                if imported.name:
                    current.name = imported.name
                if imported.category:
                    current.category = imported.category
                updated += 1
                continue

            existing_accounts.append(imported)
            existing_map[key] = imported
            added += 1

        return existing_accounts, added, updated


class AppSettingsStorage:
    def __init__(self, file_path: Path) -> None:
        self.file_path = file_path
        self.last_load_warning: str | None = None

    def load_settings(self) -> AppSettings:
        self.last_load_warning = None
        payload, warning = _load_json_object(
            self.file_path,
            self.file_path.name,
            "Используются настройки по умолчанию.",
        )
        self.last_load_warning = warning
        if payload is None:
            return AppSettings()
        return AppSettings.from_dict(payload)

    def save_settings(self, settings: AppSettings) -> None:
        _atomic_write_text(
            self.file_path,
            json.dumps(settings.to_dict(), ensure_ascii=False, indent=2),
        )
