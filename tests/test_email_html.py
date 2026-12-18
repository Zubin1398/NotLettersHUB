from __future__ import annotations

from email_html import (
    Block,
    ButtonBlock,
    DividerBlock,
    ImageBlock,
    PanelBlock,
    Span,
    TableBlock,
    TextBlock,
    parse_email_html,
    sanitize_html_for_browser,
)


def _text(block: TextBlock) -> str:
    return "".join(span.text for span in block.spans)


def _paragraphs(blocks: list[Block]) -> list[TextBlock]:
    return [block for block in blocks if isinstance(block, TextBlock)]


def test_plain_paragraphs_and_inline_formatting() -> None:
    blocks = parse_email_html("<p>Привет, <b>мир</b>!</p><p>Второй абзац</p>")

    assert len(blocks) == 2
    first, second = blocks
    assert isinstance(first, TextBlock)
    assert first.kind == "paragraph"
    assert [span.text for span in first.spans] == ["Привет, ", "мир", "!"]
    assert [span.bold for span in first.spans] == [False, True, False]
    assert _text(second) == "Второй абзац"


def test_inline_link_example_from_discord() -> None:
    href = "https://click.discord.com/ls/click?upn=u001.a0NJ38-2Fdef_3Q-2Bxyz&foo=bar"
    html = (
        '<p>Если вход запросили не вы, <strong><a href="' + href + '" '
        'style="font-family:Helvetica Neue,Helvetica,Arial,Lucida Grande,sans-serif;color:#5865f2" '
        'rel="noopener noreferrer" target="true">сбросьте свой пароль и выйдите из учётной записи '
        "на всех устройствах</a></strong>.</p>"
    )

    blocks = parse_email_html(html)

    assert len(blocks) == 1
    block = blocks[0]
    assert isinstance(block, TextBlock)
    assert len(block.spans) == 3
    prefix, link, suffix = block.spans
    assert prefix.text == "Если вход запросили не вы, "
    assert prefix.url is None
    assert link.text == "сбросьте свой пароль и выйдите из учётной записи на всех устройствах"
    assert link.url == href
    assert link.bold is True
    assert link.color == "#5865f2"
    assert link.underline is True
    assert suffix.text == "."
    assert suffix.url is None
    assert suffix.bold is False


def test_footer_link_without_underline_and_with_line_break() -> None:
    html = (
        "<p>Best regards,<br>"
        '<a href="https://fakecrime.bio/" style="color:#57534e;text-decoration:none">fakecrime</a></p>'
    )

    blocks = parse_email_html(html)

    assert len(blocks) == 1
    block = blocks[0]
    assert isinstance(block, TextBlock)
    assert [span.text for span in block.spans] == ["Best regards,\n", "fakecrime"]
    link = block.spans[1]
    assert link.url == "https://fakecrime.bio/"
    assert link.color == "#57534e"
    assert link.underline is False


def test_unsafe_links_are_not_clickable() -> None:
    html = (
        '<p><a href="javascript:alert(1)">bad</a> '
        '<a href="file:///C:/secret.txt">file</a> '
        '<a href="/relative">rel</a> '
        '<a href="mailto:a@b.c">mail</a> '
        '<a href="https://example.com/x?y=1">ok</a></p>'
    )

    blocks = parse_email_html(html)

    block = blocks[0]
    assert isinstance(block, TextBlock)
    assert _text(block) == "bad file rel mail ok"
    links = [(span.text, span.url) for span in block.spans if span.url]
    assert links == [
        ("mail", "mailto:a@b.c"),
        ("ok", "https://example.com/x?y=1"),
    ]
    assert all(span.underline for span in block.spans if span.url)
    assert not any(span.underline for span in block.spans if not span.url)


def test_script_style_iframe_and_hidden_content_are_removed() -> None:
    html = (
        "<html><head><style>.x{color:red}</style><script>evil()</script></head><body>"
        '<div style="display:none;max-height:0;overflow:hidden">Скрытый прехедер</div>'
        '<iframe src="https://evil.example"></iframe>'
        "<p>Видимый текст</p>"
        "<p hidden>Скрыто атрибутом</p>"
        '<span style="visibility:hidden">тайна</span>'
        '<div style="opacity:0">прозрачно</div>'
        "<svg><text>svg</text></svg>"
        "</body></html>"
    )

    blocks = parse_email_html(html)

    assert [_text(block) for block in _paragraphs(blocks)] == ["Видимый текст"]
    assert len(blocks) == 1


def test_headings_lists_divider_and_quote() -> None:
    html = (
        "<h1>Заголовок</h1>"
        "<ul><li>Первый</li><li>Второй<ul><li>Вложенный</li></ul></li></ul>"
        "<ol><li>Раз</li><li>Два</li></ol><hr><blockquote>Цитата</blockquote>"
    )

    blocks = parse_email_html(html)

    assert len(blocks) == 8
    heading, first, second, nested, one, two, divider, quote = blocks
    assert isinstance(heading, TextBlock)
    assert heading.kind == "heading" and heading.level == 1 and _text(heading) == "Заголовок"
    assert (first.kind, first.marker, first.level, _text(first)) == ("list_item", "•", 0, "Первый")
    assert (second.kind, second.marker, second.level, _text(second)) == ("list_item", "•", 0, "Второй")
    assert (nested.kind, nested.marker, nested.level, _text(nested)) == ("list_item", "•", 1, "Вложенный")
    assert (one.kind, one.marker, _text(one)) == ("list_item", "1.", "Раз")
    assert (two.kind, two.marker, _text(two)) == ("list_item", "2.", "Два")
    assert isinstance(divider, DividerBlock)
    assert isinstance(quote, TextBlock) and quote.kind == "quote" and _text(quote) == "Цитата"


def test_whitespace_nbsp_and_entities() -> None:
    blocks = parse_email_html("<p>Цена&nbsp;100&amp;200&nbsp;руб.</p>")

    assert len(blocks) == 1
    assert _text(blocks[0]) == "Цена 100&200 руб."


def test_empty_and_meaningless_html_returns_no_blocks() -> None:
    assert parse_email_html("") == []
    assert parse_email_html("   ") == []
    assert parse_email_html("<div style='display:none'>x</div>") == []
    assert parse_email_html("<p>   </p>") == []


def test_text_align_inherits_and_overrides() -> None:
    html = (
        '<div align="center"><p style="text-align:right">Справа</p><p>По центру</p></div>'
        '<p style="text-align:center">Тоже центр</p>'
    )

    paragraphs = _paragraphs(parse_email_html(html))

    assert [( _text(block), block.align) for block in paragraphs] == [
        ("Справа", "right"),
        ("По центру", "center"),
        ("Тоже центр", "center"),
    ]


def test_emphasis_tags_compose() -> None:
    html = (
        "<p><b><i>Жирный курсив</i></b> <u>подчёркнутый</u> "
        "<s>зачёркнутый</s> <code>print()</code></p>"
    )

    blocks = parse_email_html(html)

    spans = [span for span in blocks[0].spans if span.text.strip()]
    assert [span.text for span in spans] == ["Жирный курсив", "подчёркнутый", "зачёркнутый", "print()"]
    assert spans[0].bold and spans[0].italic
    assert spans[1].underline and not spans[1].bold
    assert spans[2].strike
    assert spans[3].code


def test_long_html_is_truncated_without_crashing() -> None:
    blocks = parse_email_html("<p>" + ("а" * 100) + "</p>", max_chars=20)

    assert len(blocks) == 1
    assert len(_text(blocks[0])) < 100


def test_fakecrime_button_inherits_background_from_cell() -> None:
    html = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0">'
        "<tbody><tr>"
        '<td bgcolor="#d91a47" style="border-radius:9999px">'
        '<a href="https://fakecrime.bio/support" rel="noopener noreferrer nofollow" '
        'style="display:inline-block;padding:10px 20px;font-family:-apple-system,BlinkMacSystemFont,&quot;Segoe UI&quot;,'
        'Roboto,Helvetica,Arial,sans-serif;font-size:14px;font-weight:600;line-height:20px;color:#ffffff;'
        'text-decoration:none;border-radius:9999px" target="true">Support</a>'
        "</td></tr></tbody></table>"
    )

    blocks = parse_email_html(html)

    assert len(blocks) == 1
    button = blocks[0]
    assert isinstance(button, ButtonBlock)
    assert button.label == "Support"
    assert button.url == "https://fakecrime.bio/support"
    assert button.bgcolor == "#d91a47"
    assert button.color == "#ffffff"
    assert button.radius == 9999
    assert button.align == "left"


def test_discord_button_inside_nested_tables_is_centered() -> None:
    href = "https://click.discord.com/ls/click?upn=u001.test-2Fvalue"
    html = (
        '<td style="font-size:0px;padding:10px 25px;padding-top:20px" align="center">'
        '<table role="presentation" cellpadding="0" cellspacing="0" style="border-collapse:separate" align="center" border="0">'
        "<tbody><tr>"
        '<td style="border:none;border-radius:3px;color:white;padding:15px 19px" align="center" valign="middle" bgcolor="#5865f2">'
        '<a href="' + href + '" style="text-decoration:none;line-height:100%;background:#5865f2;color:white;'
        'font-family:Ubuntu,Helvetica,Arial,sans-serif;font-size:15px;font-weight:normal;text-transform:none;margin:0px" '
        'rel="noopener noreferrer" target="true">\n            Подтвердить вход\n          </a>'
        "</td></tr></tbody></table></td>"
    )

    blocks = parse_email_html(html)

    assert len(blocks) == 1
    button = blocks[0]
    assert isinstance(button, ButtonBlock)
    assert button.label == "Подтвердить вход"
    assert button.url == href
    assert button.bgcolor == "#5865f2"
    assert button.color == "#ffffff"
    assert button.radius == 3
    assert button.align == "center"


def test_standalone_styled_anchor_becomes_button() -> None:
    html = (
        '<p><a href="https://example.com/go" style="display:inline-block;padding:10px 20px;'
        'background-color:#2563eb;border-radius:6px;color:#fff;text-decoration:none">Перейти</a></p>'
    )

    blocks = parse_email_html(html)

    assert len(blocks) == 1
    button = blocks[0]
    assert isinstance(button, ButtonBlock)
    assert (button.label, button.url, button.bgcolor, button.color, button.radius) == (
        "Перейти",
        "https://example.com/go",
        "#2563eb",
        "#ffffff",
        6,
    )
    assert button.align == "left"


def test_inline_styled_anchor_stays_a_link() -> None:
    html = '<p>Нажмите <a href="https://example.com" style="display:inline-block;padding:2px;color:#00f">сюда</a> сейчас</p>'

    blocks = parse_email_html(html)

    assert len(blocks) == 1
    block = blocks[0]
    assert isinstance(block, TextBlock)
    link = next(span for span in block.spans if span.text == "сюда")
    assert link.url == "https://example.com"
    assert link.color == "#0000ff"


def test_button_with_unsafe_url_keeps_label_but_drops_url() -> None:
    html = (
        '<table role="presentation"><tr><td bgcolor="#111111" style="border-radius:4px">'
        '<a href="javascript:alert(1)" style="color:#fff;text-decoration:none">Жми</a>'
        "</td></tr></table>"
    )

    blocks = parse_email_html(html)

    assert len(blocks) == 1
    button = blocks[0]
    assert isinstance(button, ButtonBlock)
    assert button.label == "Жми"
    assert button.url is None
    assert button.bgcolor == "#111111"


def test_otp_panel_with_monospace_code() -> None:
    html = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0"><tbody><tr>'
        '<td class="email-panel_mr_css_attr" bgcolor="#f5f5f4" style="padding:20px 24px;border-radius:12px;background-color:#f5f5f4">'
        '<p class="email-text_mr_css_attr email-code_mr_css_attr" style="margin:0;font-family:Menlo,Consolas,monospace;'
        'font-size:32px;line-height:40px;font-weight:700;letter-spacing:6px;color:#1c1917">216925</p>'
        '<p class="email-muted_mr_css_attr" style="margin:8px 0 0;font-size:14px;line-height:20px;color:#57534e">'
        "This code expires in 10 minutes.</p>"
        "</td></tr></tbody></table>"
    )

    blocks = parse_email_html(html)

    assert len(blocks) == 1
    panel = blocks[0]
    assert isinstance(panel, PanelBlock)
    assert panel.bgcolor == "#f5f5f4"
    assert panel.radius == 12
    assert panel.padding == 20
    assert len(panel.blocks) == 2
    code_block, hint_block = panel.blocks
    assert isinstance(code_block, TextBlock)
    code_span = code_block.spans[0]
    assert code_span.text == "216925"
    assert code_span.code is True
    assert code_span.bold is True
    assert code_span.size == 32
    assert code_span.color == "#1c1917"
    assert _text(hint_block) == "This code expires in 10 minutes."
    assert hint_block.spans[0].size == 14
    assert hint_block.spans[0].color == "#57534e"


def test_info_panel_with_inline_block_spans() -> None:
    html = (
        '<table role="presentation"><tr>'
        '<td class="email-panel_mr_css_attr" bgcolor="#f5f5f4" style="padding:12px 16px;border-radius:12px;background-color:#f5f5f4">'
        '<div style="padding:4px 0;font-family:Arial,sans-serif;font-size:14px;line-height:20px">'
        '<span style="display:inline-block;min-width:135px;padding-right:20px;font-weight:600;color:#1c1917;white-space:nowrap;vertical-align:top">IP Address</span> '
        '<span style="display:inline-block;max-width:100%;font-size:13px;color:#57534e;vertical-align:top">185.223.171.41</span>'
        "</div></td></tr></table>"
    )

    blocks = parse_email_html(html)

    assert len(blocks) == 1
    panel = blocks[0]
    assert isinstance(panel, PanelBlock)
    assert panel.padding == 12
    assert panel.radius == 12
    assert len(panel.blocks) == 1
    text_block = panel.blocks[0]
    assert isinstance(text_block, TextBlock)
    spans = [span for span in text_block.spans if span.text.strip()]
    assert [span.text for span in spans] == ["IP Address", "185.223.171.41"]
    assert spans[0].bold is True
    assert spans[0].color == "#1c1917"
    assert spans[0].size == 14
    assert spans[1].color == "#57534e"
    assert spans[1].size == 13


def test_layout_table_is_flattened() -> None:
    html = (
        '<table role="presentation"><tr>'
        "<td><p>Первая</p></td><td><p>Вторая</p></td>"
        "</tr></table>"
    )

    blocks = parse_email_html(html)

    assert [_text(block) for block in _paragraphs(blocks)] == ["Первая", "Вторая"]
    assert not any(isinstance(block, TableBlock) for block in blocks)


def test_data_table_becomes_table_block() -> None:
    html = (
        "<table>"
        "<tr><th>Товар</th><th>Цена</th></tr>"
        "<tr><td>Хлеб</td><td>100 ₽</td></tr>"
        "</table>"
    )

    blocks = parse_email_html(html)

    assert len(blocks) == 1
    table = blocks[0]
    assert isinstance(table, TableBlock)
    assert [["".join(span.text for span in cell) for cell in row] for row in table.rows] == [
        ["Товар", "Цена"],
        ["Хлеб", "100 ₽"],
    ]


def test_tracking_pixels_and_cid_images_are_dropped() -> None:
    html = (
        "<p>"
        '<img src="https://track.example/p.gif" width="1" height="1">'
        '<img src="cid:logo" alt="logo">'
        '<img src="https://cdn.example/banner.png" alt="Баннер" width="600" height="200">'
        "</p>"
    )

    blocks = parse_email_html(html)

    images = [block for block in blocks if isinstance(block, ImageBlock)]
    assert len(images) == 1
    image = images[0]
    assert image.src == "https://cdn.example/banner.png"
    assert image.alt == "Баннер"
    assert (image.width, image.height) == (600, 200)


def test_image_inside_link_is_kept() -> None:
    html = '<a href="https://example.com"><img src="https://cdn.example/logo.png" alt="Logo" height="40"></a>'

    blocks = parse_email_html(html)

    images = [block for block in blocks if isinstance(block, ImageBlock)]
    assert len(images) == 1
    assert images[0].src == "https://cdn.example/logo.png"
    assert images[0].height == 40


def test_content_root_prefers_letter_body_container() -> None:
    html = (
        '<div class="mail-toolbar"><span>Ответить</span><span>Переслать</span></div>'
        '<div class="letter-body__body-content"><div class="html-parser">'
        "<p>Текст письма</p>"
        "</div></div>"
    )

    blocks = parse_email_html(html)

    assert [_text(block) for block in _paragraphs(blocks)] == ["Текст письма"]


def test_named_colors_rgb_and_transparent() -> None:
    html = (
        '<p style="color: white">A</p>'
        '<p style="color: rgb(88, 101, 242)">B</p>'
        '<p style="color: rgba(0, 0, 0, 0)">C</p>'
    )

    blocks = parse_email_html(html)

    paragraphs = _paragraphs(blocks)
    assert [paragraph.spans[0].color for paragraph in paragraphs] == ["#ffffff", "#5865f2", None]


def test_span_style_inheritance_and_overrides() -> None:
    html = (
        '<div style="font-size:15px;color:#111111">'
        '<p>Обычный <span style="font-weight:600;color:#57534e;font-size:20px">выделенный</span></p>'
        "</div>"
    )

    blocks = parse_email_html(html)

    block = blocks[0]
    assert isinstance(block, TextBlock)
    normal = next(span for span in block.spans if span.text.startswith("Обычный"))
    accent = next(span for span in block.spans if span.text.startswith("выделенный"))
    assert normal.color == "#111111" and normal.size == 15 and normal.bold is False
    assert accent.color == "#57534e" and accent.size == 20 and accent.bold is True


def test_span_factory_kwargs_are_stable() -> None:
    span = Span("x", bold=True, url="https://example.com")

    assert span.bold is True
    assert span.url == "https://example.com"
    assert span.italic is False


def test_browser_sanitizer_removes_active_content_but_keeps_layout() -> None:
    html = (
        "<html><head><style>.btn{color:red}</style><script>evil()</script></head>"
        '<body onload="evil()">'
        '<p style="color:#111"><a href="https://example.com" onclick="evil()">ok</a>'
        '<a href="javascript:alert(1)">bad</a>'
        '<a href="java&#10;script:alert(2)">newline</a>'
        '<a href="data:text/html,<script>evil()</script>">data</a>'
        '<a href="data:image/svg+xml;base64,PHN2Zz4=">svg</a>'
        '<img src="data:image/png;base64,AAAA" onerror="evil()">'
        "</p>"
        '<iframe srcdoc="<script>1</script>"></iframe>'
        '<meta http-equiv="refresh" content="0;url=https://evil.example">'
        "</body></html>"
    )

    cleaned = sanitize_html_for_browser(html)

    lowered = cleaned.lower()
    assert "<script" not in lowered
    assert "<iframe" not in lowered
    assert "onload" not in lowered
    assert "onclick" not in lowered
    assert "onerror" not in lowered
    assert "alert(1)" not in lowered
    assert "alert(2)" not in lowered
    assert "javascript:" not in lowered
    assert "data:text/html" not in lowered
    assert "svg+xml" not in lowered
    assert "http-equiv" not in lowered
    assert ".btn{color:red}" in cleaned
    assert 'href="https://example.com"' in cleaned
    assert 'style="color:#111"' in cleaned
    assert "data:image/png;base64,AAAA" in cleaned
    assert sanitize_html_for_browser("") == ""
    assert sanitize_html_for_browser("   ") == ""


def test_button_with_only_image_keeps_image() -> None:
    html = (
        '<p><a href="https://example.com/buy" style="display:inline-block;padding:12px 24px;'
        'background-color:#ff6600;border-radius:6px">'
        '<img src="https://cdn.example/cta.png" alt="Купить" height="40"></a></p>'
        '<div><button><img src="https://cdn.example/icon.png" alt="Иконка" height="20"></button></div>'
    )

    blocks = parse_email_html(html)

    images = [block for block in blocks if isinstance(block, ImageBlock)]
    assert [image.src for image in images] == ["https://cdn.example/cta.png", "https://cdn.example/icon.png"]


def test_hidden_table_rows_and_row_groups_are_skipped() -> None:
    html = (
        '<table><tr style="display:none"><td>Скрытая</td><td>секрет</td></tr>'
        "<tr><td>Видимая</td><td>1</td></tr></table>"
        '<table role="presentation"><tbody style="display:none"><tr><td><p>Скрытая группа</p></td></tr></tbody>'
        "<tbody><tr><td><p>Открытая</p></td></tr></tbody></table>"
    )

    blocks = parse_email_html(html)

    table = blocks[0]
    assert isinstance(table, TableBlock)
    cell_texts = ["".join(span.text for span in cell) for row in table.rows for cell in row]
    assert "Видимая" in cell_texts and "1" in cell_texts
    assert "Скрытая" not in " ".join(cell_texts)
    assert "секрет" not in " ".join(cell_texts)
    paragraphs = [block for block in blocks if isinstance(block, TextBlock)]
    assert [_text(block) for block in paragraphs] == ["Открытая"]


def test_data_table_cell_separates_blocks_and_keeps_image_alt() -> None:
    html = (
        "<table><tr><th>A</th><th>B</th></tr>"
        "<tr><td><p>Hello</p><p>World</p></td>"
        '<td><ul><li>one</li><li>two</li></ul>'
        '<img src="https://cdn.example/x.png" alt="Иконка" height="20"></td></tr></table>'
    )

    blocks = parse_email_html(html)

    table = blocks[0]
    assert isinstance(table, TableBlock)
    cells = ["".join(span.text for span in cell) for cell in table.rows[1]]
    assert cells[0] == "Hello\nWorld"
    assert cells[1] == "• one\n• two\nИконка"


def test_color_inherit_does_not_reset_inherited_color() -> None:
    html = (
        '<div style="color:#ff0000"><p>Красный '
        '<span style="color:inherit">тоже красный</span> '
        '<span style="color:currentColor">и этот</span></p></div>'
    )

    blocks = parse_email_html(html)

    block = blocks[0]
    assert _text(block) == "Красный тоже красный и этот"
    assert all(span.color == "#ff0000" for span in block.spans)


def test_tracking_pixels_are_detected_in_styles_without_px() -> None:
    html = (
        "<p>"
        '<img src="https://track.example/p.gif" style="width:1;height:1">'
        '<img src="https://cdn.example/ok.png" style="width:40px">'
        '<img src="https://cdn.example/icon.png" style="width:1px">'
        "</p>"
    )

    images = [block for block in parse_email_html(html) if isinstance(block, ImageBlock)]

    assert [(image.src, image.width, image.height) for image in images] == [
        ("https://cdn.example/ok.png", 40, None)
    ]


def test_deeply_nested_lists_do_not_crash() -> None:
    html = "<ul><li>пункт" * 600 + "</li></ul>" * 600

    blocks = parse_email_html(html)

    assert blocks
    assert isinstance(blocks[0], TextBlock)
    assert "пункт" in _text(blocks[0])


def test_link_with_control_characters_is_rejected() -> None:
    blocks = parse_email_html('<p><a href="https://exa\nmple.com/x">nl</a></p>')

    block = blocks[0]
    assert isinstance(block, TextBlock)
    assert block.spans[0].text == "nl"
    assert block.spans[0].url is None
