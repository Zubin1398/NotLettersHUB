from __future__ import annotations

from typing import Callable, Sequence

import flet as ft

from email_html import (
    Block,
    ButtonBlock,
    DividerBlock,
    ImageBlock,
    PanelBlock,
    Span,
    TableBlock,
    TextBlock,
)

PAPER_BG = "#F7F8FA"
TEXT_COLOR = "#1B2430"
MUTED_COLOR = "#5B6472"
CODE_FONT = "Consolas"

_CODE_BG = "#ECEFF3"
_TABLE_LINE = "#D9DEE7"
_QUOTE_LINE = "#C7CDD6"
_DEFAULT_BUTTON_BG = "#2563EB"
_DEFAULT_BUTTON_FG = "#FFFFFF"
_DEFAULT_PANEL_BG = "#EEF0F3"

_ALIGN_TEXT = {
    "left": ft.TextAlign.LEFT,
    "center": ft.TextAlign.CENTER,
    "right": ft.TextAlign.RIGHT,
}
_ALIGN_ROW = {
    "left": ft.MainAxisAlignment.START,
    "center": ft.MainAxisAlignment.CENTER,
    "right": ft.MainAxisAlignment.END,
}
_MAX_IMAGE_WIDTH = 560
_MAX_IMAGE_HEIGHT = 420
_HEADING_SIZES = {1: 22, 2: 20, 3: 18, 4: 17, 5: 16, 6: 15}


def _paper_container(content: ft.Control) -> ft.Container:
    return ft.Container(
        expand=True,
        bgcolor=PAPER_BG,
        border_radius=8,
        padding=ft.Padding(16, 14, 16, 16),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=content,
    )


def build_plain_text_content(text: str) -> ft.Control:
    """Создаёт представление текстовой версии письма."""
    return _paper_container(
        ft.Column(
            controls=[ft.Text(value=text, selectable=True, color=TEXT_COLOR, size=14)],
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )
    )


class EmailViewRenderer:
    def __init__(self, on_open_url: Callable[[str], None]) -> None:
        self._on_open_url = on_open_url

    def build_content(self, blocks: Sequence[Block]) -> ft.Control:
        controls: list[ft.Control] = []
        for block in blocks:
            controls.extend(self._build_block(block))
        return _paper_container(
            ft.Column(
                controls=controls,
                spacing=10,
                scroll=ft.ScrollMode.AUTO,
                expand=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            )
        )

    def _build_block(self, block: Block) -> list[ft.Control]:
        if isinstance(block, TextBlock):
            return [self._build_text_block(block)]
        if isinstance(block, ButtonBlock):
            return [self._build_button_block(block)]
        if isinstance(block, ImageBlock):
            return [self._build_image_block(block)]
        if isinstance(block, PanelBlock):
            return [self._build_panel_block(block)]
        if isinstance(block, TableBlock):
            return [self._build_table_block(block)]
        if isinstance(block, DividerBlock):
            return [ft.Divider(height=1, thickness=1, color=_TABLE_LINE)]
        return []

    def _build_span(self, span: Span) -> ft.TextSpan:
        decoration = None
        if span.underline and span.strike:
            decoration = ft.TextDecoration.UNDERLINE | ft.TextDecoration.LINE_THROUGH
        elif span.underline:
            decoration = ft.TextDecoration.UNDERLINE
        elif span.strike:
            decoration = ft.TextDecoration.LINE_THROUGH

        style = ft.TextStyle(
            size=span.size,
            weight=ft.FontWeight.BOLD if span.bold else None,
            italic=True if span.italic else None,
            decoration=decoration,
            color=span.color,
            font_family=CODE_FONT if span.code else None,
        )

        if span.url:
            url = span.url
            return ft.TextSpan(
                span.text,
                style=style,
                on_click=lambda _event, target=url: self._on_open_url(target),
            )
        return ft.TextSpan(span.text, style=style)

    def _build_text_block(self, block: TextBlock) -> ft.Control:
        if block.kind == "code":
            return self._build_code_block(block)
        if block.kind == "list_item":
            return self._build_list_item(block)

        spans = [self._build_span(span) for span in block.spans]
        if block.kind == "heading":
            base_size = _HEADING_SIZES.get(block.level, 16)
            weight = ft.FontWeight.BOLD
            color = TEXT_COLOR
        elif block.kind == "quote":
            base_size = 14
            weight = None
            color = MUTED_COLOR
        else:
            base_size = 14
            weight = None
            color = TEXT_COLOR

        text = ft.Text(
            spans=spans,
            size=base_size,
            weight=weight,
            color=color,
            selectable=True,
            text_align=_ALIGN_TEXT.get(block.align, ft.TextAlign.LEFT),
        )

        if block.kind == "quote":
            return ft.Container(
                border=ft.Border(left=ft.BorderSide(3, _QUOTE_LINE)),
                padding=ft.Padding(12, 2, 4, 2),
                content=text,
            )
        return text

    def _build_list_item(self, block: TextBlock) -> ft.Control:
        spans: list[ft.TextSpan] = []
        if block.marker:
            spans.append(ft.TextSpan(f"{block.marker} ", style=ft.TextStyle(color=MUTED_COLOR)))
        spans.extend(self._build_span(span) for span in block.spans)
        text = ft.Text(
            spans=spans,
            size=14,
            color=TEXT_COLOR,
            selectable=True,
            text_align=_ALIGN_TEXT.get(block.align, ft.TextAlign.LEFT),
        )
        return ft.Container(
            padding=ft.Padding(block.level * 16, 0, 0, 0),
            content=text,
        )

    def _build_code_block(self, block: TextBlock) -> ft.Control:
        code = "".join(span.text for span in block.spans)
        text = ft.Text(
            value=code,
            size=13,
            font_family=CODE_FONT,
            color="#1F2937",
            selectable=True,
        )
        return ft.Container(
            bgcolor=_CODE_BG,
            border_radius=6,
            padding=ft.Padding(12, 10, 12, 10),
            content=text,
        )

    def _build_button_block(self, block: ButtonBlock) -> ft.Control:
        radius = 8 if block.radius is None else min(max(block.radius, 0), 999)
        url = block.url
        button = ft.FilledButton(
            block.label,
            bgcolor=block.bgcolor or _DEFAULT_BUTTON_BG,
            color=block.color or _DEFAULT_BUTTON_FG,
            disabled=url is None,
            on_click=(lambda _event, target=url: self._on_open_url(target)) if url else None,
            style=ft.ButtonStyle(
                shape=ft.RoundedRectangleBorder(radius=radius),
                padding=ft.Padding(20, 10, 20, 10),
            ),
        )
        return ft.Row(
            controls=[button],
            alignment=_ALIGN_ROW.get(block.align, ft.MainAxisAlignment.START),
        )

    def _build_image_block(self, block: ImageBlock) -> ft.Control:
        width = block.width
        height = block.height
        if width is not None and height is not None:
            scale = min(1.0, _MAX_IMAGE_WIDTH / max(width, 1), _MAX_IMAGE_HEIGHT / max(height, 1))
            display_width: int | None = max(1, int(round(width * scale)))
            display_height: int | None = max(1, int(round(height * scale)))
        elif width is not None:
            display_width = min(width, _MAX_IMAGE_WIDTH)
            display_height = None
        elif height is not None:
            display_width = None
            display_height = min(height, _MAX_IMAGE_HEIGHT)
        else:
            display_width = None
            display_height = None
        image = ft.Image(
            src=block.src,
            width=display_width,
            height=display_height,
            fit=ft.BoxFit.CONTAIN,
            border_radius=6,
            error_content=ft.Text(block.alt or "Изображение недоступно", color=MUTED_COLOR, size=12),
        )
        return ft.Row(
            controls=[image],
            alignment=_ALIGN_ROW.get(block.align, ft.MainAxisAlignment.START),
        )

    def _build_panel_block(self, block: PanelBlock) -> ft.Control:
        radius = min(max(block.radius, 0), 24)
        pad = min(max(block.padding, 8), 28)
        controls: list[ft.Control] = []
        for child in block.blocks:
            controls.extend(self._build_block(child))
        return ft.Container(
            bgcolor=block.bgcolor or _DEFAULT_PANEL_BG,
            border_radius=radius,
            padding=ft.Padding(pad, pad, pad, pad),
            content=ft.Column(
                controls=controls,
                spacing=8,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
        )

    def _build_table_block(self, block: TableBlock) -> ft.Control:
        if not block.rows:
            return ft.Container()
        max_cols = max(len(row) for row in block.rows)
        if max_cols <= 0:
            return ft.Container()
        rows: list[ft.Control] = []
        for row in block.rows:
            cells: list[ft.Control] = []
            for column in range(max_cols):
                spans = row[column] if column < len(row) else ()
                cells.append(self._build_table_cell(spans))
            rows.append(
                ft.Row(
                    controls=cells,
                    spacing=0,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                )
            )
        return ft.Column(
            controls=rows,
            spacing=0,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )

    def _build_table_cell(self, spans: Sequence[Span]) -> ft.Control:
        if spans:
            content: ft.Control = ft.Text(
                spans=[self._build_span(span) for span in spans],
                color=TEXT_COLOR,
                size=14,
                selectable=True,
            )
        else:
            content = ft.Text("", size=14)
        return ft.Container(
            expand=True,
            padding=ft.Padding(8, 6, 8, 6),
            border=ft.Border(bottom=ft.BorderSide(1, _TABLE_LINE)),
            content=content,
        )
