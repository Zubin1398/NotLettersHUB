from __future__ import annotations

import asyncio
import inspect
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import flet as ft

from models import AccountConfig, AppSettings, Letter, LetterBody
from ui.app import MailDesktopApp


class FakeWindow:
    def __init__(self, width: int = 1250, height: int = 800) -> None:
        self.width: int | None = width
        self.height: int | None = height
        self.min_width: int | None = None
        self.min_height: int | None = None
        self.maximized = False
        self.full_screen = False
        self.icon: str | None = None
        self.on_event: Any = None
        self.center_calls = 0

    async def center(self) -> None:
        self.center_calls += 1


class FakePage:
    def __init__(self, window: Any = None) -> None:
        self.window = window
        self.title = None
        self.padding = None
        self.spacing = None
        self.theme_mode = None
        self.bgcolor = None
        self.dark_theme = None
        self.on_close = None
        self.on_disconnect = None
        self.updates = 0
        self.update_calls: list[tuple[Any, ...]] = []
        self.launched_urls: list[str] = []
        self.dialogs_shown: list[Any] = []
        self.dialogs_popped = 0
        self.added: list[Any] = []

    def run_task(self, handler: Any, *args: Any, **kwargs: Any) -> None:
        result = handler(*args, **kwargs)
        if inspect.isawaitable(result):
            asyncio.run(result)

    def update(self, *controls: Any) -> None:
        self.updates += 1
        self.update_calls.append(controls)

    async def launch_url(self, url: str) -> None:
        self.launched_urls.append(url)

    def show_dialog(self, dialog: Any) -> None:
        self.dialogs_shown.append(dialog)

    def pop_dialog(self) -> None:
        self.dialogs_popped += 1

    def add(self, control: Any) -> None:
        self.added.append(control)


def _letter(
    letter_id: str = "l1",
    html: str = "<p>Привет, <b>мир</b></p>",
    text: str = "Привет, мир",
    date: int = 1700000000,
) -> Letter:
    return Letter(
        id=letter_id,
        sender="sender@example.com",
        sender_name="Отправитель",
        subject="Тема",
        body=LetterBody(text=text, html=html),
        star=False,
        date=date,
    )


class InMemorySettingsStorage:
    def __init__(self, settings: AppSettings | None = None) -> None:
        self.settings = settings or AppSettings()
        self.saved: list[AppSettings] = []
        self.last_load_warning: str | None = None

    def load_settings(self) -> AppSettings:
        return AppSettings.from_dict(self.settings.to_dict())

    def save_settings(self, settings: AppSettings) -> None:
        self.settings = AppSettings.from_dict(settings.to_dict())
        self.saved.append(self.settings)


class EmptyAccountsStorage:
    last_load_warning: str | None = None

    def load_accounts(self) -> list[AccountConfig]:
        return []


def _started_app(
    settings: AppSettings | None = None,
    window: FakeWindow | None = None,
) -> tuple[MailDesktopApp, FakeWindow | None, InMemorySettingsStorage]:
    page = FakePage(window=window)
    app = MailDesktopApp(page)
    settings_store = InMemorySettingsStorage(settings)
    app.storage = EmptyAccountsStorage()  # type: ignore[assignment]
    app.settings_storage = settings_store  # type: ignore[assignment]
    app.start()
    return app, window, settings_store


def _page_of(app: MailDesktopApp) -> FakePage:
    page = app.page
    assert isinstance(page, FakePage)
    return page


def _html_controls(app: MailDesktopApp) -> list[ft.Control]:
    body = app.detail_body.content
    assert isinstance(body, ft.Container)
    column = body.content
    assert isinstance(column, ft.Column)
    return column.controls


def test_select_letter_renders_html_and_updates_only_highlighted_cards() -> None:
    app = MailDesktopApp(FakePage())
    app.selected_account_id = "acc-1"
    app.current_letters = [_letter("l1"), _letter("l2", html="", text="Только текст")]
    app._render_letters()

    app.select_letter("l1")

    assert app.selected_letter is app.current_letters[0]
    assert app.body_mode_switch.visible is True
    assert app.open_in_browser_button.visible is True
    assert app.body_mode_switch.selected == ["html"]
    controls = _html_controls(app)
    assert isinstance(controls[0], ft.Text)
    assert "".join(span.text for span in controls[0].spans) == "Привет, мир"
    assert app._letter_cards["l1"].bgcolor == "#193150"
    assert app._letter_cards["l2"].bgcolor == "#121A2B"

    app.select_letter("l2")

    assert app.body_mode_switch.visible is False
    assert app.open_in_browser_button.visible is False
    assert app._letter_cards["l1"].bgcolor == "#121A2B"
    assert app._letter_cards["l2"].bgcolor == "#193150"
    assert app._letter_card_icons["l1"].icon == ft.Icons.MAIL_OUTLINE
    assert app._letter_card_icons["l2"].icon == ft.Icons.MARK_EMAIL_UNREAD_ROUNDED


def test_body_mode_switch_toggles_between_html_and_text() -> None:
    app = MailDesktopApp(FakePage())
    app.selected_account_id = "acc-1"
    app.current_letters = [_letter("l1", html="<p>HTML-версия</p>", text="Текстовая версия")]
    app._render_letters()
    app.select_letter("l1")

    app._on_body_mode_change(SimpleNamespace(control=SimpleNamespace(selected=["text"])))

    assert app.body_view_mode == "text"
    assert app.body_mode_switch.selected == ["text"]
    text = _html_controls(app)[0]
    assert isinstance(text, ft.Text)
    assert text.value == "Текстовая версия"

    app._on_body_mode_change(SimpleNamespace(control=SimpleNamespace(selected=["html"])))

    assert app.body_view_mode == "html"
    assert app.body_mode_switch.selected == ["html"]
    html_text = _html_controls(app)[0]
    assert isinstance(html_text, ft.Text)
    assert "".join(span.text for span in html_text.spans) == "HTML-версия"


def test_links_and_buttons_launch_urls_via_page(monkeypatch: Any) -> None:
    app = MailDesktopApp(FakePage())
    page = _page_of(app)

    async def fake_launch(self: Any, url: str, **kwargs: Any) -> None:
        page.launched_urls.append(url)

    monkeypatch.setattr(ft.UrlLauncher, "launch_url", fake_launch)
    html = (
        '<p>Текст <a href="https://example.com/link" style="color:#5865f2">ссылка</a></p>'
        '<table role="presentation"><tr><td bgcolor="#5865f2" style="border-radius:4px">'
        '<a href="https://example.com/button" style="color:white;text-decoration:none">Кнопка</a>'
        "</td></tr></table>"
    )
    app.selected_account_id = "acc-1"
    app.current_letters = [_letter("l1", html=html, text="Текст ссылка")]
    app._render_letters()
    app.select_letter("l1")

    link_text, button_row = _html_controls(app)
    link_span = next(span for span in link_text.spans if span.on_click is not None)
    link_span.on_click(None)
    button = button_row.controls[0]
    button.on_click(None)

    assert page.launched_urls == ["https://example.com/link", "https://example.com/button"]
    assert "Ссылка открыта" in app.status_text.value


def test_unsafe_url_is_blocked_before_launch() -> None:
    app = MailDesktopApp(FakePage())
    page = _page_of(app)

    asyncio.run(app._open_external_url("javascript:alert(1)"))
    asyncio.run(app._open_external_url("file:///C:/secret.txt"))
    asyncio.run(app._open_external_url("https://"))

    assert page.launched_urls == []
    assert "заблокирована" in app.status_text.value


def test_refresh_failure_keeps_cached_letters_on_screen() -> None:
    app = MailDesktopApp(FakePage())
    account = AccountConfig(email="a@b.c", password="p", bearer_token="t")
    account.id = "acc-1"
    app.accounts = [account]
    app.selected_account_id = account.id
    cached = [_letter("l1")]
    app.letters_cache[account.id] = cached
    app.current_letters = cached

    app._handle_refresh_failure(account, "Ошибка сети", show_notifications=False)

    assert app.current_letters is cached
    assert app.status_text.value == "Ошибка сети"
    assert app.is_closing is False


def test_refresh_failure_with_active_search_does_not_keep_stale_list() -> None:
    app = MailDesktopApp(FakePage())
    account = AccountConfig(email="a@b.c", password="p", bearer_token="t")
    account.id = "acc-1"
    app.accounts = [account]
    app.selected_account_id = account.id
    app.letters_cache[account.id] = [_letter("cached")]
    app.current_letters = [_letter("search-result")]

    app._handle_refresh_failure(account, "Ошибка поиска", show_notifications=False)

    assert app.current_letters == []
    assert app.status_text.value == "Ошибка поиска"


def test_filters_button_label_toggles() -> None:
    app = MailDesktopApp(FakePage())

    app._toggle_account_tools(None)
    assert app.toggle_account_tools_button.content == "Скрыть фильтры"
    assert app.account_tools_panel.visible is True

    app._toggle_account_tools(None)
    assert app.toggle_account_tools_button.content == "Фильтры"
    assert app.account_tools_panel.visible is False


def test_safe_update_forwards_controls_to_page_update() -> None:
    app = MailDesktopApp(FakePage())
    page = _page_of(app)

    app._safe_update(app.status_text)

    assert page.update_calls[-1] == (app.status_text,)


def test_parsed_html_blocks_are_cached_per_content() -> None:
    app = MailDesktopApp(FakePage())
    letter = _letter("l1", html="<p>Кэш</p>")

    first = app._get_html_blocks(letter)
    second = app._get_html_blocks(letter)

    assert first is second
    assert len(app.html_blocks_cache) == 1

    changed = _letter("l1", html="<p>Другой текст</p>")
    third = app._get_html_blocks(changed)

    assert third is not first
    assert len(app.html_blocks_cache) == 2


def test_select_account_is_noop_for_already_selected_account() -> None:
    app = MailDesktopApp(FakePage())
    page = _page_of(app)
    app.selected_account_id = "acc-1"
    before = page.updates

    app.select_account("acc-1")

    assert page.updates == before


def test_format_timestamp_does_not_scan_cache() -> None:
    app = MailDesktopApp(FakePage())
    app.letters_cache.clear()

    assert app._format_timestamp(1700000000) == _letter(date=1700000000).formatted_date
    assert app._format_timestamp(0) == "неизвестно"


def test_open_in_browser_writes_html_file_and_opens_it(monkeypatch: Any) -> None:
    import ui.app as app_module
    from urllib.parse import urlparse
    from urllib.request import url2pathname

    app = MailDesktopApp(FakePage())
    html = '<p onclick="evil()">Открыть в браузере</p><script>evil()</script>'
    app.selected_account_id = "acc-1"
    app.current_letters = [_letter("l1", html=html)]
    app._render_letters()
    app.select_letter("l1")
    opened: list[str] = []
    monkeypatch.setattr(app_module.webbrowser, "open", lambda url: opened.append(url) or True)

    app._on_open_in_browser_click(None)

    assert len(opened) == 1
    assert opened[0].startswith("file://")
    target = Path(url2pathname(urlparse(opened[0]).path))
    try:
        assert target.exists()
        written = target.read_text(encoding="utf-8-sig")
        assert "Открыть в браузере" in written
        assert "script" not in written.lower()
        assert "onclick" not in written.lower()
    finally:
        target.unlink(missing_ok=True)
    assert "Письмо открыто в браузере." in app.status_text.value


def test_cleanup_temp_letters_removes_cached_html(tmp_path: Path, monkeypatch: Any) -> None:
    import tempfile as tempfile_module

    monkeypatch.setattr(tempfile_module, "gettempdir", lambda: str(tmp_path))
    letters_dir = tmp_path / "NotLettersHUB" / "letters"
    letters_dir.mkdir(parents=True)
    (letters_dir / "letter-1.html").write_text("<p>x</p>", encoding="utf-8")

    app = MailDesktopApp(FakePage())
    app._on_page_closed(None)

    assert app.is_closing is True
    assert not letters_dir.exists()


def test_start_restores_saved_normal_window_size_and_centers(monkeypatch: Any) -> None:
    import ui.app as app_module

    monkeypatch.setattr(app_module, "_WINDOW_STATE_SAVE_DELAY", 0.0)
    window = FakeWindow()
    settings = AppSettings(window_width=1110, window_height=740)

    app, fake_window, _ = _started_app(settings, window)

    assert fake_window is window
    assert (window.width, window.height) == (1110, 740)
    assert (window.min_width, window.min_height) == (900, 620)
    assert window.maximized is False
    assert window.full_screen is False
    assert window.center_calls == 1
    assert window.on_event == app._on_window_event


def test_start_restores_maximized_window_without_centering() -> None:
    window = FakeWindow()
    settings = AppSettings(
        window_width=1110,
        window_height=740,
        window_maximized=True,
        window_full_screen=False,
    )

    _, _, _ = _started_app(settings, window)

    assert (window.width, window.height) == (1110, 740)
    assert window.maximized is True
    assert window.full_screen is False
    assert window.center_calls == 0


def test_start_restores_full_screen_with_priority_over_maximized() -> None:
    window = FakeWindow()
    settings = AppSettings(window_maximized=True, window_full_screen=True)

    _, _, _ = _started_app(settings, window)

    assert window.full_screen is True
    assert window.maximized is False
    assert window.center_calls == 0


def test_window_events_track_resize_maximize_and_save_on_close(monkeypatch: Any) -> None:
    import ui.app as app_module

    monkeypatch.setattr(app_module, "_WINDOW_STATE_SAVE_DELAY", 0.0)
    window = FakeWindow()
    app, _, store = _started_app(AppSettings(), window)

    window.width, window.height = 1400, 900
    app._on_window_event(SimpleNamespace(type=ft.WindowEventType.RESIZED))
    assert store.saved
    assert (store.saved[-1].window_width, store.saved[-1].window_height) == (1400, 900)
    assert store.saved[-1].window_maximized is False

    window.maximized = True
    window.width, window.height = 1920, 1040
    app._on_window_event(SimpleNamespace(type=ft.WindowEventType.MAXIMIZE))
    assert store.saved[-1].window_maximized is True
    assert (store.saved[-1].window_width, store.saved[-1].window_height) == (1400, 900)

    window.width, window.height = 1920, 1040
    app._on_window_event(SimpleNamespace(type=ft.WindowEventType.RESIZED))
    assert (store.saved[-1].window_width, store.saved[-1].window_height) == (1400, 900)

    window.maximized = False
    window.width, window.height = 1400, 900
    app._on_window_event(SimpleNamespace(type=ft.WindowEventType.UNMAXIMIZE))
    assert store.saved[-1].window_maximized is False

    window.width, window.height = 1300, 850
    app._on_window_event(SimpleNamespace(type=ft.WindowEventType.RESIZED))
    app._on_page_closed(None)
    assert (store.saved[-1].window_width, store.saved[-1].window_height) == (1300, 850)
    assert store.saved[-1].window_maximized is False


def test_fullscreen_events_and_close_event_save_state(monkeypatch: Any) -> None:
    import ui.app as app_module

    monkeypatch.setattr(app_module, "_WINDOW_STATE_SAVE_DELAY", 0.0)
    window = FakeWindow()
    app, _, store = _started_app(AppSettings(), window)

    window.full_screen = True
    app._on_window_event(SimpleNamespace(type=ft.WindowEventType.ENTER_FULL_SCREEN))
    assert store.saved[-1].window_full_screen is True

    window.full_screen = False
    window.width, window.height = 1280, 720
    app._on_window_event(SimpleNamespace(type=ft.WindowEventType.LEAVE_FULL_SCREEN))
    assert store.saved[-1].window_full_screen is False
    assert (store.saved[-1].window_width, store.saved[-1].window_height) == (1280, 720)

    window.width, window.height = 1500, 950
    app._on_window_event(SimpleNamespace(type=ft.WindowEventType.RESIZED))
    app._on_window_event(SimpleNamespace(type=ft.WindowEventType.CLOSE))
    assert (store.saved[-1].window_width, store.saved[-1].window_height) == (1500, 950)


def test_start_shows_storage_warning_dialog() -> None:
    class BrokenAccountsStorage:
        last_load_warning = "Файл accounts.json повреждён. Резервная копия сохранена: accounts.corrupt-1.json."

        def load_accounts(self) -> list[AccountConfig]:
            return []

    class EmptySettingsStorage:
        last_load_warning = None

        def load_settings(self) -> AppSettings:
            return AppSettings()

    app = MailDesktopApp(FakePage())
    page = _page_of(app)
    app.storage = BrokenAccountsStorage()  # type: ignore[assignment]
    app.settings_storage = EmptySettingsStorage()  # type: ignore[assignment]

    app.start()

    assert len(page.dialogs_shown) == 1
    dialog = page.dialogs_shown[0]
    assert isinstance(dialog, ft.AlertDialog)
    warning_text = dialog.content.content
    assert isinstance(warning_text, ft.Text)
    assert "повреждён" in warning_text.value
    assert app.status_text.value == "Добавьте аккаунт или импортируйте список из TXT."
