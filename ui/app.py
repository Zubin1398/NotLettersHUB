from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import re
import shutil
import sys
import tempfile
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

import flet as ft

from api_client import ApiClientError, NotLettersClient
from email_html import Block, parse_email_html, sanitize_html_for_browser
from models import (
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
    MAX_WINDOW_SIDE,
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    AccountConfig,
    AppSettings,
    Letter,
    LetterFilters,
    format_timestamp,
)
from storage import AccountsStorage, AppSettingsStorage, get_app_storage_dir
from ui.dialogs import AccountDialogForm, ApiSettingsDialogForm, ImportDialogForm
from ui.email_view import PAPER_BG, EmailViewRenderer, build_plain_text_content

APP_VERSION = "2.1.0"
_WINDOW_STATE_SAVE_DELAY = 0.6


def _resolve_runtime_asset(*relative_parts: str) -> str | None:
    roots: list[Path] = []
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        roots.append(Path(bundle_root))
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)
    roots.append(Path(__file__).resolve().parent.parent)

    for root in roots:
        candidate = root.joinpath(*relative_parts)
        if candidate.exists():
            return str(candidate)
    return None


def _border(width: int | float, color: str) -> ft.Border:
    side = ft.BorderSide(width, color)
    return ft.Border(side, side, side, side)


class MailDesktopApp:
    def __init__(self, page: ft.Page) -> None:
        self.page = page
        data_dir = get_app_storage_dir()
        self.storage = AccountsStorage(data_dir / "accounts.json")
        self.settings_storage = AppSettingsStorage(data_dir / "app_settings.json")
        self.api_client = NotLettersClient()

        self.accounts: list[AccountConfig] = []
        self.settings = AppSettings()
        self.letters_cache: dict[str, list[Letter]] = {}
        self.account_latest_dates: dict[str, int] = {}
        self.account_has_unread: dict[str, bool] = {}
        self.current_letters: list[Letter] = []
        self.selected_account_id: str | None = None
        self.selected_letter_id: str | None = None
        self.bulk_refresh_batch_size = 10
        self.bulk_refresh_pause_seconds = 2.0
        self.request_counter = 0
        self.is_bulk_refreshing = False
        self.is_closing = False
        self.accounts_panel_visible = True
        self.detail_panel_visible = True
        self.account_tools_visible = False
        self._window_configured = False
        self._window_normal_width = DEFAULT_WINDOW_WIDTH
        self._window_normal_height = DEFAULT_WINDOW_HEIGHT
        self._window_maximized = False
        self._window_full_screen = False
        self._window_save_scheduled = False
        self._last_saved_window_state: tuple[int, int, bool, bool] | None = None
        self.email_renderer = EmailViewRenderer(self._schedule_open_url)
        self.body_view_mode = "html"
        self.html_blocks_cache: dict[tuple[str, int], list[Block]] = {}
        self.selected_letter: Letter | None = None
        self.has_html_body = False
        self.has_text_body = False
        self._letter_cards: dict[str, ft.Container] = {}
        self._letter_card_icons: dict[str, ft.Icon] = {}

        self._build_page()
        self._build_controls()

    def start(self) -> None:
        self.accounts = self.storage.load_accounts()
        self.settings = self.settings_storage.load_settings()
        warnings = [
            warning
            for warning in (self.storage.last_load_warning, self.settings_storage.last_load_warning)
            if warning
        ]
        self.bulk_refresh_batch_size = self.settings.bulk_refresh_batch_size
        self.bulk_refresh_pause_seconds = self.settings.bulk_refresh_pause_seconds
        self._configure_window()
        self.page.add(self.layout)
        self._set_loading(False)
        self._render_accounts()
        self._render_letters()
        self._show_empty_letter()

        if self.accounts:
            filtered_accounts = self._get_filtered_accounts()
            self.select_account((filtered_accounts or self.accounts)[0].id)
        else:
            self._set_status("Добавьте аккаунт или импортируйте список из TXT.")

        if warnings:
            self._show_storage_warnings(warnings)

    def _show_storage_warnings(self, warnings: list[str]) -> None:
        def on_close(_: ft.ControlEvent) -> None:
            self._close_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Повреждены файлы данных"),
            content=ft.Container(
                width=520,
                content=ft.Text("\n\n".join(warnings), selectable=True),
            ),
            actions=[ft.FilledButton("Понятно", on_click=on_close)],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self._show_dialog(dialog)

    def _build_page(self) -> None:
        self.page.title = "NotLettersHUB"
        self.page.padding = 20
        self.page.spacing = 0
        self.page.theme_mode = ft.ThemeMode.DARK
        self.page.bgcolor = "#0B1220"
        self.page.dark_theme = ft.Theme(
            color_scheme_seed=ft.Colors.CYAN,
            visual_density=ft.VisualDensity.COMFORTABLE,
            scaffold_bgcolor="#0B1220",
            card_bgcolor="#121A2B",
        )
        self.page.on_close = self._on_page_closed
        self.page.on_disconnect = self._on_page_closed

    def _configure_window(self) -> None:
        window = getattr(self.page, "window", None)
        if window is None:
            return

        try:
            window.min_width = MIN_WINDOW_WIDTH
            window.min_height = MIN_WINDOW_HEIGHT
            self._window_normal_width = min(
                max(self.settings.window_width, MIN_WINDOW_WIDTH), MAX_WINDOW_SIDE
            )
            self._window_normal_height = min(
                max(self.settings.window_height, MIN_WINDOW_HEIGHT), MAX_WINDOW_SIDE
            )
            self._window_maximized = bool(self.settings.window_maximized)
            self._window_full_screen = bool(self.settings.window_full_screen)
            if self._window_full_screen:
                self._window_maximized = False

            window.width = self._window_normal_width
            window.height = self._window_normal_height
            window.maximized = self._window_maximized
            window.full_screen = self._window_full_screen

            icon_path = _resolve_runtime_asset("Logo", "logo (1).ico")
            if icon_path:
                window.icon = icon_path
            if hasattr(window, "on_event"):
                window.on_event = self._on_window_event

            self._window_configured = True
            if not self._window_maximized and not self._window_full_screen:
                self.page.run_task(self._center_window)
        except (AttributeError, RuntimeError, TypeError):
            return

    async def _center_window(self) -> None:
        window = getattr(self.page, "window", None)
        if window is None:
            return

        try:
            result = window.center()
            if inspect.isawaitable(result):
                await result
        except (AttributeError, RuntimeError):
            return

    def _on_window_event(self, event: ft.WindowEvent) -> None:
        event_type = getattr(event, "type", None)
        window = getattr(self.page, "window", None)

        if event_type == ft.WindowEventType.CLOSE:
            self._save_window_state()
            return
        if event_type == ft.WindowEventType.MAXIMIZE:
            self._window_maximized = True
        elif event_type == ft.WindowEventType.UNMAXIMIZE:
            self._window_maximized = False
            self._remember_normal_window_size()
        elif event_type == ft.WindowEventType.ENTER_FULL_SCREEN:
            self._window_full_screen = True
            self._window_maximized = False
        elif event_type == ft.WindowEventType.LEAVE_FULL_SCREEN:
            self._window_full_screen = False
            self._remember_normal_window_size()
        elif event_type in {ft.WindowEventType.RESIZE, ft.WindowEventType.RESIZED}:
            if window is not None:
                if getattr(window, "maximized", False):
                    self._window_maximized = True
                if getattr(window, "full_screen", False):
                    self._window_full_screen = True
            if not self._window_maximized and not self._window_full_screen:
                self._remember_normal_window_size()
        elif event_type == ft.WindowEventType.RESTORE:
            self._remember_normal_window_size()
        else:
            return

        self._schedule_window_state_save()

    def _remember_normal_window_size(self) -> None:
        window = getattr(self.page, "window", None)
        if window is None:
            return
        if (
            self._window_maximized
            or self._window_full_screen
            or getattr(window, "maximized", False)
            or getattr(window, "full_screen", False)
        ):
            return
        try:
            width = int(window.width) if window.width is not None else 0
            height = int(window.height) if window.height is not None else 0
        except (TypeError, ValueError):
            return
        if width <= 0 or height <= 0:
            return
        self._window_normal_width = min(max(width, MIN_WINDOW_WIDTH), MAX_WINDOW_SIDE)
        self._window_normal_height = min(max(height, MIN_WINDOW_HEIGHT), MAX_WINDOW_SIDE)

    def _schedule_window_state_save(self) -> None:
        if not self._window_configured or self.is_closing or self._window_save_scheduled:
            return
        try:
            self._window_save_scheduled = True
            self.page.run_task(self._delayed_window_state_save)
        except (AttributeError, RuntimeError, TypeError):
            self._window_save_scheduled = False

    async def _delayed_window_state_save(self) -> None:
        try:
            await asyncio.sleep(_WINDOW_STATE_SAVE_DELAY)
        finally:
            self._window_save_scheduled = False
        if not self.is_closing:
            self._save_window_state()

    def _save_window_state(self) -> None:
        if not self._window_configured:
            return
        width = min(max(self._window_normal_width, MIN_WINDOW_WIDTH), MAX_WINDOW_SIDE)
        height = min(max(self._window_normal_height, MIN_WINDOW_HEIGHT), MAX_WINDOW_SIDE)
        state = (width, height, self._window_maximized, self._window_full_screen)
        if state == self._last_saved_window_state:
            return
        self.settings.window_width = width
        self.settings.window_height = height
        self.settings.window_maximized = self._window_maximized
        self.settings.window_full_screen = self._window_full_screen
        try:
            self.settings_storage.save_settings(self.settings)
        except OSError:
            return
        self._last_saved_window_state = state

    def _build_controls(self) -> None:
        self.account_favorites_switch = ft.Switch(
            label="Только избранные",
            value=False,
            on_change=lambda _: self._render_accounts(),
        )
        self.account_sort_dropdown = ft.Dropdown(
            width=180,
            label="Сортировка почт",
            value="messages",
            options=[
                ft.dropdown.Option("messages", "По сообщениям"),
                ft.dropdown.Option("number", "По нумерации"),
                ft.dropdown.Option("alpha", "По алфавиту"),
            ],
            on_select=lambda _: self._render_accounts(),
        )
        self.search_field = ft.TextField(
            hint_text="Поиск по письмам",
            prefix_icon=ft.Icons.SEARCH,
            expand=True,
            bgcolor="#121A2B",
            border_radius=14,
            content_padding=ft.Padding(16, 14, 16, 14),
            on_submit=lambda _: self.page.run_task(self.refresh_letters, True, False),
        )
        self.toggle_account_tools_button = ft.TextButton(
            "Фильтры",
            icon=ft.Icons.TUNE,
            on_click=self._toggle_account_tools,
        )
        self.toggle_accounts_left_button = ft.IconButton(
            icon=ft.Icons.CHEVRON_LEFT,
            tooltip="Скрыть список аккаунтов",
            on_click=self._toggle_accounts_panel,
        )
        self.toggle_accounts_toolbar_button = ft.IconButton(
            icon=ft.Icons.VIEW_SIDEBAR_OUTLINED,
            tooltip="Скрыть список аккаунтов",
            on_click=self._toggle_accounts_panel,
        )
        self.toggle_detail_toolbar_button = ft.IconButton(
            icon=ft.Icons.CHEVRON_RIGHT,
            tooltip="Скрыть просмотр письма",
            on_click=self._toggle_detail_panel,
        )
        self.loading_ring = ft.ProgressRing(width=18, height=18, visible=False)
        self.refresh_button = ft.FilledButton(
            "Обновить",
            icon=ft.Icons.REFRESH,
            on_click=lambda _: self.page.run_task(self.refresh_letters, True, True),
        )
        self.refresh_all_button = ft.OutlinedButton(
            "Обновить всё",
            icon=ft.Icons.SYNC,
            height=38,
            on_click=lambda _: self.page.run_task(self.refresh_all_accounts, True, True),
        )
        self.top_api_settings_button = ft.OutlinedButton(
            "Настройки API",
            icon=ft.Icons.KEY,
            height=38,
            on_click=self._open_api_settings_dialog,
        )
        self.accounts_list = ft.ListView(
            expand=True,
            spacing=10,
            padding=ft.Padding(0, 8, 0, 0),
            build_controls_on_demand=True,
        )
        self.letters_list = ft.ListView(
            expand=True,
            spacing=10,
            padding=ft.Padding(0, 8, 0, 0),
            build_controls_on_demand=True,
        )

        self.accounts_overview = ft.Text("Аккаунтов: 0", color=ft.Colors.WHITE_70, size=12)
        self.account_summary = ft.Text("Аккаунт не выбран", size=15, weight=ft.FontWeight.W_600)
        self.account_summary.max_lines = 2
        self.account_summary_action = ft.Container(
            content=self.account_summary,
            ink=True,
            border_radius=8,
            padding=ft.Padding(8, 4, 8, 4),
            tooltip="Нажмите, чтобы скопировать email выбранного аккаунта",
            on_click=lambda _: self.page.run_task(self._copy_selected_account_email),
        )
        self.letters_summary = ft.Text("Писем: 0", color=ft.Colors.WHITE_70)
        self.account_tools_panel = ft.Container(
            visible=False,
            content=ft.Column(
                controls=[
                    self.account_favorites_switch,
                    self.account_sort_dropdown,
                ],
                spacing=8,
                tight=True,
            ),
        )

        self.detail_subject = ft.Text(
            "Выберите письмо",
            size=17,
            weight=ft.FontWeight.BOLD,
            max_lines=3,
            overflow=ft.TextOverflow.ELLIPSIS,
            selectable=True,
        )
        self.detail_sender = ft.Text("", selectable=True, color=ft.Colors.WHITE_70)
        self.detail_date = ft.Text("", color=ft.Colors.WHITE_70)
        self.detail_star = ft.Text("", color=ft.Colors.AMBER_300)
        self.detail_body = ft.Container(expand=True)
        self.body_mode_switch = ft.SegmentedButton(
            segments=[
                ft.Segment(value="html", label="HTML"),
                ft.Segment(value="text", label="Текст"),
            ],
            selected=["html"],
            allow_empty_selection=False,
            allow_multiple_selection=False,
            show_selected_icon=False,
            visible=False,
            on_change=self._on_body_mode_change,
        )
        self.open_in_browser_button = ft.TextButton(
            "Открыть в браузере",
            icon=ft.Icons.OPEN_IN_BROWSER,
            on_click=self._on_open_in_browser_click,
            visible=False,
        )

        self.status_text = ft.Text("Готово к работе.", color=ft.Colors.WHITE_70)

        account_counter = ft.Container(
            padding=ft.Padding(10, 8, 10, 8),
            border_radius=8,
            bgcolor="#0D2238",
            border=_border(1, "#1E3956"),
            content=ft.Row(
                controls=[
                    ft.Icon(ft.Icons.ACCOUNT_CIRCLE_OUTLINED, size=16, color=ft.Colors.CYAN_200),
                    self.accounts_overview,
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        left_panel = ft.Container(
            width=280,
            padding=10,
            border_radius=10,
            bgcolor="#10192B",
            border=_border(1, "#1B2A40"),
            content=ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Text("Аккаунты", size=16, weight=ft.FontWeight.BOLD),
                            ft.Container(expand=True),
                            self.toggle_accounts_left_button,
                        ],
                        alignment=ft.MainAxisAlignment.START,
                    ),
                    ft.Row(
                        controls=[
                            ft.FilledButton("Новый", icon=ft.Icons.ADD, expand=True, on_click=self._open_add_account_dialog),
                            ft.OutlinedButton("TXT", icon=ft.Icons.UPLOAD_FILE, expand=True, on_click=self._open_import_dialog),
                        ],
                        spacing=8,
                    ),
                    self.toggle_account_tools_button,
                    self.account_tools_panel,
                    ft.Divider(color="#25314A"),
                    self.accounts_list,
                ],
                spacing=8,
                expand=True,
            ),
        )

        center_panel = ft.Container(
            expand=2,
            padding=12,
            border_radius=10,
            bgcolor="#10192B",
            border=_border(1, "#1B2A40"),
            content=ft.Column(
                controls=[
                    ft.Container(
                        padding=ft.Padding(12, 10, 12, 10),
                        border_radius=8,
                        bgcolor="#0D2238",
                        border=_border(1, "#1E3956"),
                        content=ft.Row(
                            controls=[
                                self.toggle_accounts_toolbar_button,
                                ft.Text("Письма", size=16, weight=ft.FontWeight.BOLD, expand=True),
                                self.loading_ring,
                                self.refresh_button,
                                self.toggle_detail_toolbar_button,
                            ],
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                    ),
                    ft.Row(
                        controls=[
                            self.search_field,
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=12,
                    ),
                    ft.Row(
                        controls=[self.account_summary_action, ft.Container(expand=True), self.letters_summary],
                        alignment=ft.MainAxisAlignment.START,
                    ),
                    ft.Divider(color="#25314A"),
                    self.letters_list,
                ],
                spacing=10,
                expand=True,
            ),
        )

        detail_panel = ft.Container(
            expand=2,
            padding=12,
            border_radius=10,
            bgcolor="#10192B",
            border=_border(1, "#1B2A40"),
            content=ft.Column(
                controls=[
                    ft.Container(
                        padding=ft.Padding(12, 8, 12, 10),
                        border_radius=8,
                        bgcolor="#0D2238",
                        border=_border(1, "#1E3956"),
                        content=ft.Column(
                            controls=[
                                ft.Container(
                                    content=self.detail_subject,
                                    width=float("inf"),
                                ),
                                self.detail_sender,
                                ft.Row(
                                    controls=[self.detail_date, self.detail_star],
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                ),
                            ],
                            spacing=5,
                            tight=True,
                        ),
                    ),
                    ft.Divider(color="#25314A"),
                    ft.Row(
                        controls=[
                            ft.Text("Содержимое письма", size=15, weight=ft.FontWeight.W_600),
                            self.body_mode_switch,
                            ft.Container(expand=True),
                            self.open_in_browser_button,
                        ],
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    self.detail_body,
                ],
                spacing=10,
                expand=True,
            ),
        )

        top_toolbar = ft.Container(
            margin=ft.Margin(0, 0, 0, 10),
            padding=ft.Padding(12, 10, 12, 10),
            border_radius=10,
            bgcolor="#10192B",
            border=_border(1, "#1B2A40"),
            content=ft.Row(
                controls=[
                    self.top_api_settings_button,
                    self.refresh_all_button,
                    ft.Container(expand=True),
                    account_counter,
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        status_bar = ft.Container(
            margin=ft.Margin(0, 16, 0, 0),
            padding=ft.Padding(14, 12, 14, 12),
            border_radius=16,
            bgcolor="#10192B",
            border=_border(1, "#1B2A40"),
            content=ft.Row(
                controls=[
                    ft.Icon(ft.Icons.INFO_OUTLINE, size=18, color=ft.Colors.CYAN_300),
                    self.status_text,
                    ft.Container(expand=True),
                    ft.Text(f"NotLettersHUB v{APP_VERSION}", size=12, color=ft.Colors.WHITE_54),
                ]
            ),
        )

        self.left_panel = left_panel
        self.detail_panel = detail_panel
        self.content_row = ft.Row(
            expand=True,
            spacing=10,
            controls=[self.left_panel, center_panel, self.detail_panel],
        )

        self.layout = ft.Column(
            expand=True,
            controls=[
                top_toolbar,
                self.content_row,
                status_bar,
            ],
        )

    def _render_accounts(self) -> None:
        self.accounts_list.controls = [
            self._build_account_card(index + 1, account)
            for index, account in enumerate(self._get_filtered_accounts())
        ]
        self.accounts_overview.value = f"Аккаунтов: {len(self.accounts)}"
        self._safe_update(self.accounts_list, self.accounts_overview)

    def _build_account_card(self, index: int, account: AccountConfig) -> ft.Control:
        is_selected = account.id == self.selected_account_id
        latest_date = self.account_latest_dates.get(account.id, 0)
        has_unread = self.account_has_unread.get(account.id, False)
        latest_text = ""
        if latest_date > 0:
            latest_text = f"Последнее: {self._format_timestamp(latest_date)}"

        header_controls: list[ft.Control] = [
            ft.Text(f"{index}.", width=24, color=ft.Colors.WHITE_60, size=12),
            ft.Text(
                account.display_name,
                weight=ft.FontWeight.W_600,
                color=ft.Colors.GREEN_300 if has_unread else ft.Colors.WHITE,
                expand=True,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
        ]
        if account.category:
            header_controls.append(
                ft.Container(
                    padding=ft.Padding(8, 4, 8, 4),
                    border_radius=12,
                    bgcolor="#17314E",
                    content=ft.Text(account.category, size=11, color=ft.Colors.CYAN_100),
                )
            )
        header_controls.extend(
            [
                ft.IconButton(
                    icon=ft.Icons.STAR if account.favorite else ft.Icons.STAR_BORDER_ROUNDED,
                    icon_color=ft.Colors.AMBER_300 if account.favorite else ft.Colors.WHITE_54,
                    tooltip="Избранная почта" if account.favorite else "Добавить почту в избранное",
                    on_click=lambda _, account_id=account.id: self._toggle_account_favorite(account_id),
                ),
                ft.Icon(self._account_status_icon(account), color=self._account_status_color(account), size=18),
                ft.PopupMenuButton(
                    icon=ft.Icons.MORE_VERT,
                    items=[
                        ft.PopupMenuItem(
                            content="Копировать email",
                            icon=ft.Icons.CONTENT_COPY,
                            on_click=lambda _, email=account.email: self.page.run_task(self._copy_email, email),
                        ),
                        ft.PopupMenuItem(
                            content="Редактировать",
                            icon=ft.Icons.EDIT,
                            on_click=lambda _, account_id=account.id: self._open_edit_account_by_id(account_id),
                        ),
                        ft.PopupMenuItem(
                            content="Удалить",
                            icon=ft.Icons.DELETE_OUTLINE,
                            on_click=lambda _, account_id=account.id: self._delete_account_by_id(account_id),
                        ),
                    ],
                ),
            ]
        )

        return ft.Container(
            border_radius=8,
            bgcolor="#193150" if is_selected else "#121A2B",
            border=_border(1, "#2A527A" if is_selected else "#1C2940"),
            padding=10,
            ink=True,
            on_click=lambda _, account_id=account.id: self.select_account(account_id),
            content=ft.Column(
                controls=[
                    ft.Row(controls=header_controls, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.ALTERNATE_EMAIL, size=13, color=ft.Colors.WHITE_54),
                            ft.Text(account.email, color=ft.Colors.WHITE_70, size=12, expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                        ],
                        spacing=4,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Text(latest_text or ("Есть новые письма" if has_unread else "Новых писем нет"), color=ft.Colors.GREEN_300 if has_unread else ft.Colors.WHITE_54, size=11),
                ],
                spacing=4,
            ),
        )

    def _render_letters(self) -> None:
        cards: list[ft.Control] = []
        self._letter_cards.clear()
        self._letter_card_icons.clear()
        for letter in self.current_letters:
            card, icon = self._build_letter_card(letter)
            cards.append(card)
            self._letter_cards[letter.id] = card
            self._letter_card_icons[letter.id] = icon
        self.letters_list.controls = cards
        self.letters_summary.value = f"Писем: {len(self.current_letters)}"
        self._safe_update(self.letters_list, self.letters_summary)

    def _build_letter_card(self, letter: Letter) -> tuple[ft.Container, ft.Icon]:
        is_selected = letter.id == self.selected_letter_id
        sender_title = letter.sender_name or letter.sender or "Неизвестный отправитель"
        icon = ft.Icon(
            ft.Icons.MARK_EMAIL_UNREAD_ROUNDED if is_selected else ft.Icons.MAIL_OUTLINE,
            color=ft.Colors.CYAN_200 if is_selected else ft.Colors.WHITE_54,
            size=18,
        )
        card = ft.Container(
            border_radius=16,
            bgcolor="#193150" if is_selected else "#121A2B",
            border=_border(1, "#2A527A" if is_selected else "#1C2940"),
            padding=14,
            ink=True,
            on_click=lambda _, letter_id=letter.id: self.select_letter(letter_id),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        controls=[
                            ft.Text(sender_title, weight=ft.FontWeight.W_600, expand=True),
                            icon,
                        ]
                    ),
                    ft.Text(letter.sender or "Отправитель не указан", color=ft.Colors.WHITE_70, size=12),
                    ft.Text(letter.subject or "(Без темы)", max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                    ft.Text(letter.formatted_date, color=ft.Colors.WHITE_60, size=12),
                ],
            ),
        )
        return card, icon

    def _update_letter_card_selection(self, letter_id: str | None, selected: bool) -> None:
        if not letter_id:
            return
        card = self._letter_cards.get(letter_id)
        if card is not None:
            card.bgcolor = "#193150" if selected else "#121A2B"
            card.border = _border(1, "#2A527A" if selected else "#1C2940")
        icon = self._letter_card_icons.get(letter_id)
        if icon is not None:
            icon.icon = ft.Icons.MARK_EMAIL_UNREAD_ROUNDED if selected else ft.Icons.MAIL_OUTLINE
            icon.color = ft.Colors.CYAN_200 if selected else ft.Colors.WHITE_54

    def select_account(self, account_id: str) -> None:
        if account_id == self.selected_account_id:
            return
        self._set_loading(False)
        self.selected_account_id = account_id
        self.selected_letter_id = None
        self.account_has_unread[account_id] = False

        account = self._get_selected_account()
        if account is None:
            self.current_letters = []
            self._render_accounts()
            self._render_letters()
            self._show_empty_letter()
            return

        self.account_summary.value = f"{account.display_name} · {account.email}"
        self._safe_update(self.account_summary)
        self._render_accounts()

        cached_letters = self.letters_cache.get(account.id, [])
        if cached_letters and not self.search_field.value.strip():
            self.current_letters = cached_letters
            self.selected_letter_id = cached_letters[0].id
            self._render_letters()
            self.select_letter(cached_letters[0].id)
        else:
            self.current_letters = []
            self._render_letters()
            self._show_empty_letter("Загружаем письма выбранного аккаунта...")

        self.page.run_task(self.refresh_letters, False, False)

    def select_letter(self, letter_id: str, mark_read: bool = True) -> None:
        selected_letter = next((item for item in self.current_letters if item.id == letter_id), None)
        if selected_letter is None:
            self._show_empty_letter()
            return

        previous_letter_id = self.selected_letter_id
        self.selected_letter_id = letter_id
        if not self.detail_panel_visible:
            self._toggle_detail_panel()

        accounts_changed = False
        if self.selected_account_id and mark_read:
            if self.account_has_unread.get(self.selected_account_id, False):
                accounts_changed = True
            self.account_has_unread[self.selected_account_id] = False

        account = self._get_selected_account()
        badges: list[str] = []
        if account and account.favorite:
            badges.append("Избранная почта")
        if selected_letter.star:
            badges.append("API star")
        self.detail_subject.value = selected_letter.subject or "(Без темы)"
        self.detail_sender.value = (
            f"Отправитель: {selected_letter.sender_name or 'Без имени'} <{selected_letter.sender or 'не указан'}>"
        )
        self.detail_date.value = f"Дата: {selected_letter.formatted_date}"
        self.detail_star.value = " | ".join(badges)
        self.selected_letter = selected_letter
        self._show_letter_body(selected_letter)

        if previous_letter_id != letter_id:
            self._update_letter_card_selection(previous_letter_id, False)
            self._update_letter_card_selection(letter_id, True)
        if accounts_changed:
            self._render_accounts()
        self._safe_update()

    def _show_letter_body(self, letter: Letter) -> None:
        html = letter.body.html or ""
        text = letter.body.text or ""
        blocks = self._get_html_blocks(letter) if html.strip() else []
        self.has_html_body = bool(blocks)
        self.has_text_body = bool(text.strip())
        self.body_mode_switch.visible = self.has_html_body and self.has_text_body
        self.open_in_browser_button.visible = bool(html.strip())

        if self.body_view_mode == "html":
            render_mode = "html" if self.has_html_body else ("text" if self.has_text_body else "empty")
        else:
            render_mode = "text" if self.has_text_body else ("html" if self.has_html_body else "empty")

        self.body_mode_switch.selected = [render_mode] if self.body_mode_switch.visible else ["html"]

        if render_mode == "html":
            self.detail_body.content = self.email_renderer.build_content(blocks)
        elif render_mode == "text":
            self.detail_body.content = build_plain_text_content(text)
        else:
            self.detail_body.content = self._build_placeholder_body("Письмо не содержит текста.")

    def _build_placeholder_body(self, message: str) -> ft.Control:
        return ft.Container(
            expand=True,
            bgcolor=PAPER_BG,
            border_radius=8,
            padding=ft.Padding(16, 14, 16, 16),
            content=ft.Text(message, color="#5B6472", size=14, selectable=True),
        )

    def _get_html_blocks(self, letter: Letter) -> list[Block]:
        html = letter.body.html or ""
        if not html.strip():
            return []
        key = (letter.id, hash(html))
        cached = self.html_blocks_cache.get(key)
        if cached is not None:
            return cached
        blocks = parse_email_html(html)
        if len(self.html_blocks_cache) >= 100:
            self.html_blocks_cache.pop(next(iter(self.html_blocks_cache)))
        self.html_blocks_cache[key] = blocks
        return blocks

    def _on_body_mode_change(self, event: ft.ControlEvent) -> None:
        selected = getattr(event.control, "selected", None) or []
        if not selected:
            return
        mode = selected[0]
        if mode not in {"html", "text"} or mode == self.body_view_mode:
            return
        self.body_view_mode = mode
        if self.selected_letter is not None:
            self._show_letter_body(self.selected_letter)
            self._safe_update()

    def _on_open_in_browser_click(self, _: ft.ControlEvent) -> None:
        letter = self.selected_letter
        if letter is None or not (letter.body.html or "").strip():
            self._notify("У письма нет HTML-версии.", error=True)
            return
        try:
            folder = Path(tempfile.gettempdir()) / "NotLettersHUB" / "letters"
            folder.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256(letter.body.html.encode("utf-8", "replace")).hexdigest()[:16]
            target = folder / f"letter-{digest}.html"
            target.write_text(sanitize_html_for_browser(letter.body.html), encoding="utf-8-sig")
            if not webbrowser.open(target.as_uri()):
                self._notify(f"Не удалось открыть браузер. Файл сохранён: {target}", error=True)
                return
        except OSError as exc:
            self._notify(f"Не удалось открыть письмо в браузере: {exc}", error=True)
            return
        self._set_status("Письмо открыто в браузере.")

    def _schedule_open_url(self, url: str) -> None:
        self.page.run_task(self._open_external_url, url)

    async def _open_external_url(self, url: str) -> None:
        try:
            parsed = urlsplit(url)
        except ValueError:
            parsed = None
        scheme = parsed.scheme.lower() if parsed is not None else ""
        valid = parsed is not None and (
            (scheme in {"http", "https"} and bool(parsed.netloc)) or scheme in {"mailto", "tel"}
        )
        if not valid:
            self._notify("Ссылка заблокирована.", error=True)
            return
        try:
            await ft.UrlLauncher().launch_url(url)
        except Exception as exc:
            self._notify(f"Не удалось открыть ссылку: {exc}", error=True)
            return
        self._set_status("Ссылка открыта в браузере.")

    async def refresh_letters(self, user_initiated: bool = False, show_notifications: bool = True) -> None:
        account = self._get_selected_account()
        if account is None:
            if show_notifications:
                self._notify("Сначала выберите аккаунт.", error=True)
            return

        filters = LetterFilters(search=self.search_field.value or "", star_only=False)
        self.request_counter += 1
        request_id = self.request_counter
        previous_letters = self.letters_cache.get(account.id, [])
        previous_ids = {letter.id for letter in previous_letters}
        show_loading = user_initiated

        if show_loading:
            self._set_loading(True)
        self._set_status(f"Загружаем письма для {account.display_name}...")

        def is_current_request() -> bool:
            return request_id == self.request_counter and account.id == self.selected_account_id

        try:
            letters = await asyncio.wait_for(
                asyncio.to_thread(self.api_client.fetch_letters, account, filters, self.settings.api_key),
                timeout=self.api_client.request_budget_seconds(),
            )
        except asyncio.CancelledError:
            return
        except asyncio.TimeoutError:
            if not is_current_request():
                return
            self._handle_refresh_failure(
                account,
                "Загрузка писем заняла слишком много времени. Попробуйте обновить аккаунт вручную позже.",
                show_notifications,
            )
        except ApiClientError as exc:
            if not is_current_request():
                return
            self._handle_refresh_failure(account, str(exc), show_notifications)
        except Exception as exc:  # pragma: no cover
            if not is_current_request():
                return
            self._handle_refresh_failure(account, f"Непредвиденная ошибка: {exc}", show_notifications)
        else:
            if not is_current_request():
                return

            has_new_letters = bool(previous_ids) and any(letter.id not in previous_ids for letter in letters)
            self._apply_account_refresh_result(
                account=account,
                letters=letters,
                previous_ids=previous_ids,
                allow_mark_unread=True,
            )
            self.current_letters = letters
            self._render_accounts()
            self._render_letters()

            if letters:
                keep_letter_id = self.selected_letter_id if any(letter.id == self.selected_letter_id for letter in letters) else letters[0].id
                self.select_letter(keep_letter_id, mark_read=not has_new_letters)
                self._set_status(f"Загружено писем: {len(letters)}.")
                if user_initiated and show_notifications:
                    self._notify("Письма успешно обновлены.")
            else:
                self.selected_letter_id = None
                self._show_empty_letter("Список писем пуст.")
                self._set_status("Список писем пуст.")
                if show_notifications:
                    self._notify("Писем по заданным фильтрам не найдено.")
        finally:
            if (
                show_loading
                and request_id == self.request_counter
                and not self.is_bulk_refreshing
                and not self.is_closing
            ):
                self._set_loading(False)

    def _handle_refresh_failure(self, account: AccountConfig, message: str, show_notifications: bool) -> None:
        cached_letters = self.letters_cache.get(account.id, [])
        if cached_letters and self.current_letters is cached_letters:
            self._set_status(message)
            if show_notifications:
                self._notify(message, error=True)
            return

        self.current_letters = []
        self._render_letters()
        self._show_empty_letter("Не удалось получить письма.")
        self._set_status(message)
        if show_notifications:
            self._notify(message, error=True)

    async def refresh_all_accounts(self, user_initiated: bool = False, show_notifications: bool = True) -> None:
        if not self.accounts:
            if show_notifications:
                self._notify("Список аккаунтов пуст.", error=True)
            return

        if self.is_bulk_refreshing:
            if show_notifications:
                self._notify("Обновление всех аккаунтов уже выполняется.")
            return

        self.is_bulk_refreshing = True
        self._set_loading(True)
        self._set_status("Обновляем все аккаунты...")

        errors: list[str] = []
        selected_account = self._get_selected_account()
        selected_search = self.search_field.value or ""

        try:
            total_accounts = len(self.accounts)
            for batch_index, batch_start in enumerate(range(0, total_accounts, self.bulk_refresh_batch_size), start=1):
                if self.is_closing:
                    return
                batch_accounts = self.accounts[batch_start : batch_start + self.bulk_refresh_batch_size]
                batch_end = min(batch_start + len(batch_accounts), total_accounts)
                self._set_status(
                    f"Обновляем аккаунты {batch_start + 1}-{batch_end} из {total_accounts}..."
                )

                batch_results = await asyncio.gather(
                    *[
                        self._fetch_account_for_bulk_refresh(account)
                        for account in batch_accounts
                    ],
                    return_exceptions=True,
                )

                for account, result in zip(batch_accounts, batch_results):
                    if isinstance(result, asyncio.CancelledError):
                        return
                    if isinstance(result, Exception):
                        errors.append(f"{account.display_name}: {result}")
                        continue

                    letters, previous_ids = result
                    self._apply_account_refresh_result(
                        account=account,
                        letters=letters,
                        previous_ids=previous_ids,
                        allow_mark_unread=True,
                    )

                self._render_accounts()
                if batch_end < total_accounts:
                    await asyncio.sleep(self.bulk_refresh_pause_seconds)

            if selected_account:
                if selected_search.strip():
                    try:
                        filtered_letters = await asyncio.to_thread(
                            self.api_client.fetch_letters,
                            selected_account,
                            LetterFilters(search=selected_search, star_only=False),
                            self.settings.api_key,
                        )
                    except Exception:  # pragma: no cover
                        filtered_letters = self.letters_cache.get(selected_account.id, [])
                else:
                    filtered_letters = self.letters_cache.get(selected_account.id, [])

                self.current_letters = filtered_letters
                self._render_letters()
                if filtered_letters:
                    keep_letter_id = (
                        self.selected_letter_id
                        if any(letter.id == self.selected_letter_id for letter in filtered_letters)
                        else filtered_letters[0].id
                    )
                    self.select_letter(keep_letter_id, mark_read=False)
                else:
                    self.selected_letter_id = None
                    self._show_empty_letter("Список писем пуст.")
            self._render_accounts()

            if errors:
                self._set_status(f"Обновление завершено с ошибками: {len(errors)}.")
                if show_notifications:
                    self._notify(f"Обновление завершено. Ошибок: {len(errors)}.", error=True)
            else:
                self._set_status("Все аккаунты обновлены.")
                if show_notifications:
                    self._notify("Все аккаунты успешно обновлены.")
        finally:
            self.is_bulk_refreshing = False
            if not self.is_closing:
                self._set_loading(False)

    def _open_add_account_dialog(self, _: ft.ControlEvent) -> None:
        form = AccountDialogForm()

        def on_cancel(_: ft.ControlEvent) -> None:
            self._close_dialog()

        def on_save(_: ft.ControlEvent) -> None:
            values = form.values()
            validation_error = self._validate_account_values(values.email, values.password, values.bearer_token)
            if validation_error:
                self._notify(validation_error, error=True)
                return
            if self._email_exists(values.email):
                self._notify("Аккаунт с таким email уже существует.", error=True)
                return

            account = AccountConfig(
                email=values.email,
                password=values.password,
                bearer_token=values.bearer_token,
                name=values.name,
                category=values.category,
            )
            self.accounts.append(account)
            self.storage.save_accounts(self.accounts)
            self._close_dialog()
            self._render_accounts()
            self.select_account(account.id)
            self._notify("Аккаунт добавлен.")

        dialog = form.build("Добавить аккаунт", on_save=on_save, on_cancel=on_cancel)
        self._show_dialog(dialog)

    def _open_edit_account_dialog(self, _: ft.ControlEvent) -> None:
        if self.selected_account_id is None:
            self._notify("Для редактирования сначала выберите аккаунт.", error=True)
            return
        self._open_edit_account_by_id(self.selected_account_id)

    def _open_edit_account_by_id(self, account_id: str) -> None:
        account = self._get_account_by_id(account_id)
        if account is None:
            self._notify("Аккаунт не найден.", error=True)
            return

        form = AccountDialogForm(account)

        def on_cancel(_: ft.ControlEvent) -> None:
            self._close_dialog()

        def on_save(_: ft.ControlEvent) -> None:
            values = form.values()
            validation_error = self._validate_account_values(values.email, values.password, values.bearer_token)
            if validation_error:
                self._notify(validation_error, error=True)
                return
            if self._email_exists(values.email, exclude_id=account.id):
                self._notify("Аккаунт с таким email уже существует.", error=True)
                return

            account.email = values.email
            account.password = values.password
            account.bearer_token = values.bearer_token
            account.name = values.name
            account.category = values.category
            self.storage.save_accounts(self.accounts)
            self._close_dialog()
            self._render_accounts()
            if self.selected_account_id == account.id:
                self.account_summary.value = f"{account.display_name} · {account.email}"
                self._safe_update(self.account_summary)
            self._notify("Аккаунт обновлён.")

        dialog = form.build("Редактировать аккаунт", on_save=on_save, on_cancel=on_cancel)
        self._show_dialog(dialog)

    def _delete_selected_account(self, _: ft.ControlEvent) -> None:
        if self.selected_account_id is None:
            self._notify("Сначала выберите аккаунт для удаления.", error=True)
            return
        self._delete_account_by_id(self.selected_account_id)

    def _delete_account_by_id(self, account_id: str) -> None:
        account = self._get_account_by_id(account_id)
        if account is None:
            self._notify("Аккаунт не найден.", error=True)
            return

        def on_cancel(_: ft.ControlEvent) -> None:
            self._close_dialog()

        def on_confirm(_: ft.ControlEvent) -> None:
            self._close_dialog()
            self.accounts = [item for item in self.accounts if item.id != account.id]
            self.letters_cache.pop(account.id, None)
            self.account_latest_dates.pop(account.id, None)
            self.account_has_unread.pop(account.id, None)
            if self.selected_account_id == account.id:
                self.selected_account_id = None
                self.selected_letter_id = None
            self.storage.save_accounts(self.accounts)
            self._render_accounts()
            if self.accounts:
                filtered_accounts = self._get_filtered_accounts()
                self.select_account((filtered_accounts or self.accounts)[0].id)
            else:
                self.current_letters = []
                self._render_letters()
                self._show_empty_letter()
                self.account_summary.value = "Аккаунт не выбран"
                self._safe_update(self.account_summary)
                self._set_status("Список аккаунтов пуст.")
            self._notify("Аккаунт удалён.")

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Удалить аккаунт"),
            content=ft.Text(f"Удалить аккаунт {account.display_name}?"),
            actions=[
                ft.TextButton("Отмена", on_click=on_cancel),
                ft.FilledButton("Удалить", icon=ft.Icons.DELETE_FOREVER, on_click=on_confirm),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self._show_dialog(dialog)

    def _open_import_dialog(self, _: ft.ControlEvent) -> None:
        form = ImportDialogForm()

        def on_cancel(_: ft.ControlEvent) -> None:
            self._close_dialog()

        def on_pick(_: ft.ControlEvent) -> None:
            self.page.run_task(self._pick_import_file, form)

        dialog = form.build(on_pick_file=on_pick, on_cancel=on_cancel)
        self._show_dialog(dialog)

    async def _pick_import_file(self, form: ImportDialogForm) -> None:
        self._close_dialog()
        selected_path = await asyncio.to_thread(self._open_txt_file_dialog)
        if not selected_path:
            return

        file_path = Path(selected_path)
        try:
            imported_accounts = self.storage.parse_txt_accounts(
                file_path=file_path,
                common_token=form.common_token.value or "",
                name_prefix=form.name_prefix.value or "Импорт",
            )
        except OSError as exc:
            self._notify(f"Не удалось прочитать файл: {exc}", error=True)
            return

        if not imported_accounts:
            self._notify("В TXT-файле не найдено валидных записей вида email:password.", error=True)
            return

        self.accounts, added, updated = self.storage.merge_accounts(self.accounts, imported_accounts)
        self.storage.save_accounts(self.accounts)
        self._render_accounts()

        if self.accounts and not self.selected_account_id:
            filtered_accounts = self._get_filtered_accounts()
            self.select_account((filtered_accounts or self.accounts)[0].id)

        suffix = ""
        if not form.common_token.value.strip():
            suffix = " Общий Bearer token не был указан, поэтому будет использован глобальный API-ключ."

        self._notify(f"Импорт завершён. Добавлено: {added}, обновлено: {updated}.{suffix}")

    @staticmethod
    def _open_txt_file_dialog() -> str:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            return filedialog.askopenfilename(
                title="Выберите TXT-файл со списком аккаунтов",
                filetypes=(("TXT файлы", "*.txt"), ("Все файлы", "*.*")),
            )
        finally:
            root.destroy()

    def _toggle_account_tools(self, _: ft.ControlEvent | None = None) -> None:
        self.account_tools_visible = not self.account_tools_visible
        self.account_tools_panel.visible = self.account_tools_visible
        self.toggle_account_tools_button.icon = ft.Icons.EXPAND_LESS if self.account_tools_visible else ft.Icons.TUNE
        self.toggle_account_tools_button.content = "Скрыть фильтры" if self.account_tools_visible else "Фильтры"
        self._safe_update()

    def _toggle_accounts_panel(self, _: ft.ControlEvent | None = None) -> None:
        self.accounts_panel_visible = not self.accounts_panel_visible
        self.left_panel.visible = self.accounts_panel_visible
        icon = ft.Icons.CHEVRON_LEFT if self.accounts_panel_visible else ft.Icons.VIEW_SIDEBAR_OUTLINED
        tooltip = "Скрыть список аккаунтов" if self.accounts_panel_visible else "Показать список аккаунтов"
        for button in (self.toggle_accounts_left_button, self.toggle_accounts_toolbar_button):
            button.icon = icon
            button.tooltip = tooltip
        self._safe_update(self.left_panel, self.toggle_accounts_left_button, self.toggle_accounts_toolbar_button)

    def _toggle_detail_panel(self, _: ft.ControlEvent | None = None) -> None:
        self.detail_panel_visible = not self.detail_panel_visible
        self.detail_panel.visible = self.detail_panel_visible
        icon = ft.Icons.CHEVRON_RIGHT if self.detail_panel_visible else ft.Icons.VIEW_SIDEBAR_OUTLINED
        tooltip = "Скрыть просмотр письма" if self.detail_panel_visible else "Показать просмотр письма"
        self.toggle_detail_toolbar_button.icon = icon
        self.toggle_detail_toolbar_button.tooltip = tooltip
        self._safe_update(self.detail_panel, self.toggle_detail_toolbar_button)

    async def _copy_selected_account_email(self) -> None:
        account = self._get_selected_account()
        if account is None:
            self._notify("Сначала выберите аккаунт.", error=True)
            return
        await self._copy_email(account.email)

    async def _copy_email(self, email: str) -> None:
        if not email:
            self._notify("Email не найден.", error=True)
            return
        try:
            result = self.page.clipboard.set(email)
            if inspect.isawaitable(result):
                await result
        except RuntimeError:
            self._notify("Не удалось скопировать email.", error=True)
            return
        self._notify(f"Email скопирован: {email}")

    def _validate_account_values(self, email: str, password: str, token: str) -> str | None:
        if not email:
            return "Email не может быть пустым."
        if not password:
            return "Пароль не может быть пустым."
        if not token and not self.settings.api_key.strip():
            return "Укажите Bearer token у аккаунта или сохраните глобальный API-ключ в настройках API."
        return None

    def _toggle_account_favorite(self, account_id: str) -> None:
        account = self._get_account_by_id(account_id)
        if account is None:
            return
        account.favorite = not account.favorite
        self.storage.save_accounts(self.accounts)
        self._render_accounts()
        self._notify("Избранное обновлено.")

    def _email_exists(self, email: str, exclude_id: str | None = None) -> bool:
        normalized = email.lower()
        for account in self.accounts:
            if exclude_id and account.id == exclude_id:
                continue
            if account.email.lower() == normalized:
                return True
        return False

    def _get_selected_account(self) -> AccountConfig | None:
        return self._get_account_by_id(self.selected_account_id)

    def _get_account_by_id(self, account_id: str | None) -> AccountConfig | None:
        if not account_id:
            return None
        return next((account for account in self.accounts if account.id == account_id), None)

    def _show_empty_letter(self, message: str = "Выберите письмо для просмотра.") -> None:
        self.selected_letter = None
        self.has_html_body = False
        self.has_text_body = False
        self.detail_subject.value = message
        self.detail_sender.value = ""
        self.detail_date.value = ""
        self.detail_star.value = ""
        self.body_mode_switch.visible = False
        self.open_in_browser_button.visible = False
        self.detail_body.content = self._build_placeholder_body(message)
        self._safe_update()

    def _set_loading(self, state: bool) -> None:
        self.loading_ring.visible = state
        self.refresh_button.disabled = state
        self.refresh_all_button.disabled = state
        self._safe_update()

    def _set_status(self, text: str) -> None:
        self.status_text.value = text
        self.status_text.color = ft.Colors.WHITE_70
        self._safe_update(self.status_text)

    async def _fetch_account_for_bulk_refresh(self, account: AccountConfig) -> tuple[list[Letter], set[str]]:
        previous_letters = self.letters_cache.get(account.id, [])
        previous_ids = {letter.id for letter in previous_letters}
        letters = await asyncio.to_thread(
            self.api_client.fetch_letters,
            account,
            LetterFilters(search="", star_only=False),
            self.settings.api_key,
        )
        return letters, previous_ids

    def _apply_account_refresh_result(
        self,
        account: AccountConfig,
        letters: list[Letter],
        previous_ids: set[str],
        allow_mark_unread: bool,
    ) -> None:
        self.letters_cache[account.id] = letters
        self.account_latest_dates[account.id] = letters[0].date if letters else 0
        has_new_letters = bool(previous_ids) and any(letter.id not in previous_ids for letter in letters)
        if allow_mark_unread and has_new_letters and self.selected_letter_id != (letters[0].id if letters else None):
            self.account_has_unread[account.id] = True

    def _open_api_settings_dialog(self, _: ft.ControlEvent) -> None:
        form = ApiSettingsDialogForm(self.settings)

        def on_cancel(_: ft.ControlEvent) -> None:
            self._close_dialog()

        def on_save(_: ft.ControlEvent) -> None:
            try:
                batch_size = max(1, int(form.batch_size.value.strip() or "10"))
            except ValueError:
                self._notify("Размер пачки должен быть целым числом.", error=True)
                return
            try:
                pause_seconds = max(0.0, float(form.pause_seconds.value.strip().replace(",", ".") or "2"))
            except ValueError:
                self._notify("Пауза между пачками должна быть числом.", error=True)
                return

            self.settings.api_key = form.api_key.value.strip()
            self.settings.bulk_refresh_batch_size = batch_size
            self.settings.bulk_refresh_pause_seconds = pause_seconds
            self.bulk_refresh_batch_size = batch_size
            self.bulk_refresh_pause_seconds = pause_seconds
            self.settings_storage.save_settings(self.settings)
            self._close_dialog()
            self._render_accounts()
            self._set_status(
                f"Настройки сохранены. Пачка: {self.bulk_refresh_batch_size}, пауза: {self.bulk_refresh_pause_seconds} сек."
            )
            self._notify("Настройки API и пакетного обновления сохранены.")

        dialog = form.build(on_save=on_save, on_cancel=on_cancel)
        self._show_dialog(dialog)

    def _account_status_icon(self, account: AccountConfig) -> str:
        if account.bearer_token.strip():
            return ft.Icons.KEY_OUTLINED
        if self.settings.api_key.strip():
            return ft.Icons.VPN_KEY_OUTLINED
        return ft.Icons.WARNING_AMBER_ROUNDED

    def _account_status_color(self, account: AccountConfig) -> str:
        if account.bearer_token.strip():
            return ft.Colors.CYAN_200
        if self.settings.api_key.strip():
            return ft.Colors.GREEN_300
        return ft.Colors.AMBER_300

    def _notify(self, message: str, error: bool = False) -> None:
        self.status_text.value = message
        self.status_text.color = ft.Colors.RED_300 if error else ft.Colors.GREEN_300
        self._safe_update(self.status_text)

    def _show_dialog(self, dialog: ft.Control) -> None:
        if not self._page_alive():
            return
        try:
            self.page.show_dialog(dialog)
            self.page.update()
        except RuntimeError as exc:
            self.status_text.value = f"Не удалось открыть окно: {exc}"
            self.status_text.color = ft.Colors.RED_300
            with contextlib.suppress(RuntimeError):
                self.page.update()

    def _close_dialog(self) -> None:
        if not self._page_alive():
            return
        try:
            self.page.pop_dialog()
            self.page.update()
        except RuntimeError as exc:
            if "destroyed session" in str(exc).lower():
                self.is_closing = True

    def _safe_update(self, *controls: ft.Control) -> None:
        if not self._page_alive():
            return
        try:
            if controls:
                self.page.update(*controls)
            else:
                self.page.update()
        except RuntimeError as exc:
            if "destroyed session" in str(exc).lower():
                self.is_closing = True

    def _page_alive(self) -> bool:
        return not self.is_closing

    def _on_page_closed(self, _: ft.ControlEvent) -> None:
        self._save_window_state()
        self.is_closing = True
        self._cleanup_temp_letters()

    @staticmethod
    def _cleanup_temp_letters() -> None:
        letters_dir = Path(tempfile.gettempdir()) / "NotLettersHUB" / "letters"
        with contextlib.suppress(OSError):
            shutil.rmtree(letters_dir, ignore_errors=True)

    def _get_filtered_accounts(self) -> list[AccountConfig]:
        accounts = list(self.accounts)
        if self.account_favorites_switch.value:
            accounts = [account for account in accounts if account.favorite]

        sort_mode = self.account_sort_dropdown.value or "messages"
        if sort_mode == "alpha":
            accounts.sort(
                key=lambda account: (
                    not self.account_has_unread.get(account.id, False),
                    not account.favorite,
                    self._alpha_sort_key(account),
                )
            )
        elif sort_mode == "number":
            accounts.sort(
                key=lambda account: (
                    not self.account_has_unread.get(account.id, False),
                    not account.favorite,
                    self._natural_sort_key(account.display_name),
                )
            )
        else:
            accounts.sort(
                key=lambda account: (
                    not self.account_has_unread.get(account.id, False),
                    not account.favorite,
                    -self.account_latest_dates.get(account.id, 0),
                    self._alpha_sort_key(account),
                )
            )
        return accounts

    def _natural_sort_key(self, value: str) -> list[object]:
        parts = re.split(r"(\d+)", value.casefold())
        return [int(part) if part.isdigit() else part for part in parts]

    def _alpha_sort_key(self, account: AccountConfig) -> tuple[str, str]:
        return (account.display_name.casefold(), account.email.casefold())

    def _format_timestamp(self, timestamp: int) -> str:
        if timestamp <= 0:
            return "неизвестно"
        return format_timestamp(timestamp)
