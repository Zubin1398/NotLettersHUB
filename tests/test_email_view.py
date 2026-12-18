from __future__ import annotations

import flet as ft

from email_html import ButtonBlock, DividerBlock, ImageBlock, PanelBlock, TableBlock, TextBlock, parse_email_html
from ui.email_view import (
    CODE_FONT,
    PAPER_BG,
    TEXT_COLOR,
    EmailViewRenderer,
    build_plain_text_content,
)


def _renderer(opened: list[str]) -> EmailViewRenderer:
    return EmailViewRenderer(opened.append)


def _scroll_column(control: ft.Control) -> ft.Column:
    assert isinstance(control, ft.Container)
    assert control.bgcolor == PAPER_BG
    column = control.content
    assert isinstance(column, ft.Column)
    assert column.scroll == ft.ScrollMode.AUTO
    return column


def test_paragraph_with_styled_link_renders_spans_and_opens_url() -> None:
    opened: list[str] = []
    href = "https://click.discord.com/ls/click?upn=u001.a0NJ38-2Fdef_3Q-2Bxyz&foo=bar"
    html = (
        '<p>Если вход запросили не вы, <strong><a href="' + href + '" '
        'style="color:#5865f2">сбросьте пароль</a></strong>.</p>'
    )
    blocks = parse_email_html(html)

    control = _renderer(opened).build_content(blocks)

    column = _scroll_column(control)
    text = column.controls[0]
    assert isinstance(text, ft.Text)
    assert text.selectable is True
    assert text.color == TEXT_COLOR
    assert len(text.spans) == 3
    prefix, link, suffix = text.spans
    assert prefix.text == "Если вход запросили не вы, "
    assert link.text == "сбросьте пароль"
    assert link.style.weight == ft.FontWeight.BOLD
    assert link.style.color == "#5865f2"
    assert link.style.decoration == ft.TextDecoration.UNDERLINE
    assert callable(link.on_click)
    link.on_click(None)
    assert opened == [href]
    assert suffix.text == "."
    assert suffix.on_click is None


def test_heading_list_quote_code_and_divider_render() -> None:
    opened: list[str] = []
    html = (
        "<h1>Заголовок</h1>"
        "<ul><li>Пункт</li></ul>"
        "<blockquote>Цитата</blockquote>"
        "<pre>line 1\nline 2</pre>"
        "<hr>"
    )

    column = _scroll_column(_renderer(opened).build_content(parse_email_html(html)))

    heading, list_item, quote, code, divider = column.controls
    assert isinstance(heading, ft.Text)
    assert heading.weight == ft.FontWeight.BOLD
    assert heading.spans[0].text == "Заголовок"
    assert isinstance(list_item, ft.Container)
    item_text = list_item.content
    assert isinstance(item_text, ft.Text)
    assert item_text.spans[0].text == "• "
    assert item_text.spans[1].text == "Пункт"
    assert isinstance(quote, ft.Container)
    assert isinstance(quote.content, ft.Text)
    assert quote.content.spans[0].text == "Цитата"
    assert isinstance(code, ft.Container)
    code_text = code.content
    assert isinstance(code_text, ft.Text)
    assert code_text.value == "line 1\nline 2"
    assert code_text.font_family == CODE_FONT
    assert isinstance(divider, ft.Divider)


def test_button_renders_as_filled_button_and_opens_url() -> None:
    opened: list[str] = []
    href = "https://click.discord.com/ls/click?upn=u001.test-2Fvalue"
    html = (
        '<td style="font-size:0px;padding:10px 25px;padding-top:20px" align="center">'
        '<table role="presentation"><tbody><tr>'
        '<td style="border:none;border-radius:3px;color:white;padding:15px 19px" align="center" valign="middle" bgcolor="#5865f2">'
        '<a href="' + href + '" style="text-decoration:none;background:#5865f2;color:white;font-size:15px">\n'
        "   Подтвердить вход\n"
        "</a></td></tr></tbody></table></td>"
    )

    column = _scroll_column(_renderer(opened).build_content(parse_email_html(html)))

    row = column.controls[0]
    assert isinstance(row, ft.Row)
    assert row.alignment == ft.MainAxisAlignment.CENTER
    button = row.controls[0]
    assert isinstance(button, ft.FilledButton)
    assert button.content == "Подтвердить вход"
    assert button.bgcolor == "#5865f2"
    assert button.color == "#ffffff"
    assert button.disabled is False
    assert button.style.shape.radius == 3
    assert callable(button.on_click)
    button.on_click(None)
    assert opened == [href]


def test_button_without_url_is_disabled_and_has_default_colors() -> None:
    opened: list[str] = []
    block = ButtonBlock(label="Без ссылки", url=None, bgcolor=None, color=None, align="right")

    column = _scroll_column(_renderer(opened).build_content([block]))

    row = column.controls[0]
    assert isinstance(row, ft.Row)
    assert row.alignment == ft.MainAxisAlignment.END
    button = row.controls[0]
    assert isinstance(button, ft.FilledButton)
    assert button.disabled is True
    assert button.on_click is None
    assert button.bgcolor is not None
    assert button.color.lower() == "#ffffff"


def test_panel_renders_nested_blocks_with_background_and_padding() -> None:
    html = (
        '<table role="presentation"><tbody><tr>'
        '<td bgcolor="#f5f5f4" style="padding:20px 24px;border-radius:12px;background-color:#f5f5f4">'
        '<p style="margin:0;font-family:Menlo,Consolas,monospace;font-size:32px;font-weight:700;color:#1c1917">216925</p>'
        '<p style="margin:8px 0 0;font-size:14px;color:#57534e">This code expires in 10 minutes.</p>'
        "</td></tr></tbody></table>"
    )
    blocks = parse_email_html(html)
    assert isinstance(blocks[0], PanelBlock)

    column = _scroll_column(_renderer([]).build_content(blocks))

    panel = column.controls[0]
    assert isinstance(panel, ft.Container)
    assert panel.bgcolor == "#f5f5f4"
    assert panel.border_radius == 12
    assert panel.padding.left == 20
    inner = panel.content
    assert isinstance(inner, ft.Column)
    code_text = inner.controls[0]
    assert isinstance(code_text, ft.Text)
    code_span = code_text.spans[0]
    assert code_span.text == "216925"
    assert code_span.style.font_family == CODE_FONT
    assert code_span.style.size == 32
    assert code_span.style.weight == ft.FontWeight.BOLD
    assert code_span.style.color == "#1c1917"


def test_table_renders_rows_and_cells() -> None:
    html = "<table><tr><th>Товар</th><th>Цена</th></tr><tr><td>Хлеб</td><td>100 ₽</td></tr></table>"
    blocks = parse_email_html(html)
    assert isinstance(blocks[0], TableBlock)

    column = _scroll_column(_renderer([]).build_content(blocks))

    table = column.controls[0]
    assert isinstance(table, ft.Column)
    assert len(table.controls) == 2
    first_row, second_row = table.controls
    assert isinstance(first_row, ft.Row) and isinstance(second_row, ft.Row)
    assert len(first_row.controls) == 2 and len(second_row.controls) == 2
    cell = second_row.controls[0]
    assert isinstance(cell, ft.Container)
    assert cell.expand is True
    cell_text = cell.content
    assert isinstance(cell_text, ft.Text)
    assert cell_text.spans[0].text == "Хлеб"
    assert cell_text.selectable is True


def test_image_renders_with_height_limit_and_alt_fallback() -> None:
    block = ImageBlock(
        src="https://cdn.example/banner.png",
        alt="Баннер",
        width=600,
        height=900,
        align="center",
    )

    column = _scroll_column(_renderer([]).build_content([block]))

    row = column.controls[0]
    assert isinstance(row, ft.Row)
    assert row.alignment == ft.MainAxisAlignment.CENTER
    image = row.controls[0]
    assert isinstance(image, ft.Image)
    assert image.src == "https://cdn.example/banner.png"
    assert (image.width, image.height) == (280, 420)
    assert image.fit == ft.BoxFit.CONTAIN
    assert isinstance(image.error_content, ft.Text)
    assert "Баннер" in image.error_content.value


def test_image_with_only_width_keeps_width_and_natural_height() -> None:
    block = ImageBlock(src="https://cdn.example/icon.png", alt="Иконка", width=24, height=None)

    column = _scroll_column(_renderer([]).build_content([block]))

    image = column.controls[0].controls[0]
    assert isinstance(image, ft.Image)
    assert image.width == 24
    assert image.height is None


def test_image_without_dimensions_keeps_natural_size() -> None:
    block = ImageBlock(src="https://cdn.example/photo.png", alt="Фото")

    column = _scroll_column(_renderer([]).build_content([block]))

    image = column.controls[0].controls[0]
    assert isinstance(image, ft.Image)
    assert image.width is None
    assert image.height is None


def test_image_with_only_height_is_capped() -> None:
    block = ImageBlock(src="https://cdn.example/tall.png", alt="Высокая", width=None, height=900)

    column = _scroll_column(_renderer([]).build_content([block]))

    image = column.controls[0].controls[0]
    assert isinstance(image, ft.Image)
    assert image.width is None
    assert image.height == 420


def test_divider_renders() -> None:
    column = _scroll_column(_renderer([]).build_content([DividerBlock()]))

    assert isinstance(column.controls[0], ft.Divider)


def test_plain_text_content_uses_selectable_text_on_paper() -> None:
    control = build_plain_text_content("Первая строка\nВторая строка")

    column = _scroll_column(control)
    text = column.controls[0]
    assert isinstance(text, ft.Text)
    assert text.value == "Первая строка\nВторая строка"
    assert text.selectable is True
    assert text.color == TEXT_COLOR
