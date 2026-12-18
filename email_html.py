from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from bs4.element import Comment, NavigableString, Tag


@dataclass(frozen=True, slots=True)
class Span:
    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    code: bool = False
    color: str | None = None
    size: int | None = None
    url: str | None = None


@dataclass(frozen=True, slots=True)
class TextBlock:
    spans: tuple[Span, ...]
    kind: str = "paragraph"  # paragraph | heading | quote | list_item | code
    level: int = 0
    marker: str = ""
    align: str = "left"


@dataclass(frozen=True, slots=True)
class ButtonBlock:
    label: str
    url: str | None = None
    bgcolor: str | None = None
    color: str | None = None
    radius: int | None = None
    align: str = "left"


@dataclass(frozen=True, slots=True)
class ImageBlock:
    src: str
    alt: str = ""
    width: int | None = None
    height: int | None = None
    align: str = "left"


@dataclass(frozen=True, slots=True)
class TableBlock:
    rows: tuple[tuple[tuple[Span, ...], ...], ...]


@dataclass(frozen=True, slots=True)
class DividerBlock:
    pass


@dataclass(frozen=True, slots=True)
class PanelBlock:
    blocks: tuple["Block", ...]
    bgcolor: str | None = None
    radius: int = 12
    padding: int = 16


Block = TextBlock | ButtonBlock | ImageBlock | TableBlock | DividerBlock | PanelBlock


_MAX_DEPTH = 40
_MAX_TABLE_ROWS = 100
_MAX_TABLE_COLS = 8
_DEFAULT_LINK_COLOR = "#0563c1"
_DEFAULT_BUTTON_TEXT_COLOR = "#ffffff"

_FORBIDDEN_TAGS = frozenset(
    {
        "script",
        "style",
        "iframe",
        "object",
        "embed",
        "form",
        "input",
        "select",
        "textarea",
        "svg",
        "noscript",
        "meta",
        "link",
        "base",
        "title",
        "head",
        "canvas",
        "video",
        "audio",
        "source",
        "template",
        "map",
        "area",
    }
)

_BLOCK_CONTAINER_TAGS = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "header",
        "footer",
        "main",
        "aside",
        "center",
        "address",
        "figure",
        "figcaption",
        "dl",
        "dt",
        "dd",
    }
)

_PANEL_TAGS = frozenset({"td", "th", "div", "section", "article", "center", "figure"})

_NAMED_COLORS: dict[str, str | None] = {
    "white": "#ffffff",
    "black": "#000000",
    "red": "#ff0000",
    "green": "#008000",
    "blue": "#0000ff",
    "yellow": "#ffff00",
    "orange": "#ffa500",
    "purple": "#800080",
    "gray": "#808080",
    "grey": "#808080",
    "silver": "#c0c0c0",
    "maroon": "#800000",
    "navy": "#000080",
    "teal": "#008080",
    "aqua": "#00ffff",
    "cyan": "#00ffff",
    "lime": "#00ff00",
    "olive": "#808000",
    "fuchsia": "#ff00ff",
    "magenta": "#ff00ff",
    "whitesmoke": "#f5f5f5",
    "lightgray": "#d3d3d3",
    "lightgrey": "#d3d3d3",
    "darkgray": "#a9a9a9",
    "darkgrey": "#a9a9a9",
    "dimgray": "#696969",
    "dimgrey": "#696969",
    "gainsboro": "#dcdcdc",
    "cornflowerblue": "#6495ed",
    "royalblue": "#4169e1",
    "steelblue": "#4682b4",
    "tomato": "#ff6347",
    "crimson": "#dc143c",
    "indigo": "#4b0082",
    "violet": "#ee82ee",
    "pink": "#ffc0cb",
    "brown": "#a52a2a",
    "gold": "#ffd700",
    "beige": "#f5f5dc",
    "ivory": "#fffff0",
    "khaki": "#f0e68c",
    "salmon": "#fa8072",
    "turquoise": "#40e0d0",
    "tan": "#d2b48c",
    "chocolate": "#d2691e",
    "darkblue": "#00008b",
    "darkgreen": "#006400",
    "darkred": "#8b0000",
    "lightblue": "#add8e6",
    "lightgreen": "#90ee90",
    "skyblue": "#87ceeb",
    "slateblue": "#6a5acd",
    "rebeccapurple": "#663399",
    "transparent": None,
    "currentcolor": None,
    "inherit": None,
    "initial": None,
    "unset": None,
}

_HEX6_RE = re.compile(r"^#([0-9a-f]{6})$")
_RGB_FUNC_RE = re.compile(r"rgba?\(\s*([^)]+)\)")
_HEX_IN_TEXT_RE = re.compile(r"#[0-9a-f]{3,8}\b")
_BTN_MARKER_RE = re.compile(r"(?:^|[^a-z0-9])(btn|button|cta)(?:$|[^a-z0-9])")


def _parse_style(raw: Any) -> dict[str, str]:
    styles: dict[str, str] = {}
    if not raw:
        return styles
    for part in str(raw).split(";"):
        key, separator, value = part.partition(":")
        if not separator:
            continue
        key = key.strip().lower()
        value = value.replace("!important", "").replace("!IMPORTANT", "").strip()
        if key and value:
            styles[key] = value
    return styles


def normalize_color(value: Any) -> str | None:
    if value is None:
        return None
    raw = str(value).strip().lower().replace("!important", "").strip()
    if not raw:
        return None
    if raw in _NAMED_COLORS:
        return _NAMED_COLORS[raw]

    if raw.startswith("#"):
        hex_part = raw[1:]
        if len(hex_part) in (3, 4):
            if len(hex_part) == 4 and hex_part[3] == "0":
                return None
            hex_part = "".join(ch * 2 for ch in hex_part[:3])
        elif len(hex_part) in (6, 8):
            if len(hex_part) == 8 and hex_part[6:] == "00":
                return None
            hex_part = hex_part[:6]
        else:
            return None
        if _HEX6_RE.match("#" + hex_part):
            return "#" + hex_part
        return None

    if raw.startswith("rgb"):
        match = _RGB_FUNC_RE.match(raw)
        if not match:
            return None
        return _parse_rgb_components(match.group(1))

    return None


def _parse_rgb_components(inner: str) -> str | None:
    parts = [part for part in inner.replace("/", " ").replace(",", " ").split() if part]
    if len(parts) < 3:
        return None
    channels: list[int] = []
    for part in parts[:3]:
        try:
            number = float(part[:-1]) * 2.55 if part.endswith("%") else float(part)
        except ValueError:
            return None
        channels.append(max(0, min(255, round(number))))
    if len(parts) >= 4:
        alpha_part = parts[3]
        try:
            alpha = float(alpha_part[:-1]) / 100 if alpha_part.endswith("%") else float(alpha_part)
        except ValueError:
            alpha = 1.0
        if alpha <= 0:
            return None
    return "#{:02x}{:02x}{:02x}".format(*channels)


def _extract_color(value: str) -> str | None:
    raw = value.strip().lower()
    direct = normalize_color(raw)
    if direct is not None:
        return direct
    rgb_match = _RGB_FUNC_RE.search(raw)
    if rgb_match:
        color = normalize_color(rgb_match.group(0))
        if color:
            return color
    hex_match = _HEX_IN_TEXT_RE.search(raw)
    if hex_match:
        color = normalize_color(hex_match.group(0))
        if color:
            return color
    for token in re.split(r"[\s,]+", raw):
        color = _NAMED_COLORS.get(token)
        if color:
            return color
    return None


def _is_white(color: str | None) -> bool:
    return color in {"#ffffff", "#fefefe", "#fdfdfd", "#fcfcfc"}


def _style_background(tag: Tag, styles: dict[str, str]) -> str | None:
    if "background-color" in styles:
        color = normalize_color(styles["background-color"])
        if color is not None:
            return color
    if "background" in styles:
        color = _extract_color(styles["background"])
        if color is not None:
            return color
    bgcolor_attr = tag.get("bgcolor")
    if bgcolor_attr:
        color = normalize_color(str(bgcolor_attr))
        if color is not None:
            return color
    return None


def _padding_px(styles: dict[str, str]) -> int | None:
    value = styles.get("padding") or styles.get("padding-top") or styles.get("padding-left")
    if not value:
        return None
    match = re.search(r"(-?\d+(?:\.\d+)?)", value)
    if not match:
        return None
    return max(0, int(float(match.group(1))))


def _radius_px(styles: dict[str, str]) -> int | None:
    value = styles.get("border-radius")
    if not value:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)", value)
    if not match:
        return None
    return min(9999, max(0, int(float(match.group(1)))))


def _font_size_px(value: str) -> int | None:
    match = re.match(r"\s*(\d+(?:\.\d+)?)\s*(px|pt|em|rem)?", value.strip().lower())
    if not match:
        return None
    size = float(match.group(1))
    unit = match.group(2) or "px"
    if unit == "pt":
        size *= 1.333
    elif unit in ("em", "rem"):
        size *= 14
    return max(8, min(48, int(round(size))))


def _is_monospace(font_family: str) -> bool:
    lowered = font_family.lower()
    return any(
        token in lowered
        for token in (
            "monospace",
            "courier",
            "consolas",
            "menlo",
            "monaco",
            "lucida console",
            "sfmono",
            "roboto mono",
            "dejavu sans mono",
            "liberation mono",
        )
    )


def _align_of(tag: Tag, styles: dict[str, str]) -> str | None:
    text_align = styles.get("text-align", "").strip().lower()
    if text_align in {"left", "center", "right"}:
        return text_align
    align_attr = str(tag.get("align") or "").strip().lower()
    if align_attr in {"left", "center", "right"}:
        return align_attr
    return None


def _is_hidden(tag: Tag, styles: dict[str, str]) -> bool:
    if tag.has_attr("hidden"):
        return True
    if styles.get("display", "").strip().lower() == "none":
        return True
    if styles.get("visibility", "").strip().lower() in {"hidden", "collapse"}:
        return True
    if "opacity" in styles:
        try:
            if float(styles["opacity"].strip()) <= 0:
                return True
        except ValueError:
            pass
    if styles.get("max-height", "").strip().lower() in {"0", "0px", "0em", "0%", "0rem"}:
        if styles.get("overflow", "").strip().lower() == "hidden":
            return True
    return False


def _safe_url(href: Any) -> str | None:
    if href is None:
        return None
    url = str(href).strip()
    if not url:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return None
    if url.startswith("//"):
        url = "https:" + url
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if scheme in {"http", "https"}:
        return url if parsed.netloc else None
    if scheme in {"mailto", "tel"}:
        return url
    return None


def _has_button_marker(tag: Tag) -> bool:
    parts: list[str] = []
    classes = tag.get("class")
    if isinstance(classes, list):
        parts.extend(str(item) for item in classes)
    elif classes:
        parts.append(str(classes))
    for attr in ("id", "role"):
        value = tag.get(attr)
        if value:
            parts.append(str(value))
    text = " ".join(parts).lower()
    return bool(text) and bool(_BTN_MARKER_RE.search(text))


def _normalize_label(text: str) -> str:
    return " ".join(text.replace("\xa0", " ").split())


def _dimension(tag: Tag, styles: dict[str, str], attr: str) -> int | None:
    attr_value = tag.get(attr)
    if attr_value is not None:
        match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(?:px)?\s*$", str(attr_value).strip().lower())
        if match:
            return int(float(match.group(1)))
    style_value = styles.get(attr)
    if style_value:
        match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(?:px)?\s*$", style_value.strip().lower())
        if match:
            return int(float(match.group(1)))
    return None


@dataclass(frozen=True, slots=True)
class _Ctx:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    code: bool = False
    color: str | None = None
    size: int | None = None
    url: str | None = None
    align: str = "left"
    bg: str | None = None


def _style_key(span: Span) -> tuple[Any, ...]:
    return (
        span.bold,
        span.italic,
        span.underline,
        span.strike,
        span.code,
        span.color,
        span.size,
        span.url,
    )


def _clean_spans(raw: list[Span]) -> tuple[Span, ...]:
    merged: list[Span] = []
    for span in raw:
        text = span.text.replace("\xa0", " ")
        text = re.sub(r"[ \t\r\f\v]+", " ", text)
        if not text:
            continue
        if merged and _style_key(merged[-1]) == _style_key(span):
            merged[-1] = replace(merged[-1], text=merged[-1].text + text)
        else:
            merged.append(replace(span, text=text))

    normalized: list[Span] = []
    for span in merged:
        text = re.sub(r" *\n *", "\n", span.text)
        if text:
            normalized.append(replace(span, text=text))

    while normalized:
        first = normalized[0]
        stripped = first.text.lstrip(" \n")
        if stripped:
            normalized[0] = replace(first, text=stripped)
            break
        normalized.pop(0)

    while normalized:
        last = normalized[-1]
        stripped = last.text.rstrip(" \n")
        if stripped:
            normalized[-1] = replace(last, text=stripped)
            break
        normalized.pop()

    return tuple(normalized)


def _apply_tag_style(tag: Tag, ctx: _Ctx, styles: dict[str, str]) -> _Ctx:
    changes: dict[str, Any] = {}
    name = tag.name

    if name in {"b", "strong"}:
        changes["bold"] = True
    elif name in {"i", "em", "cite", "var"}:
        changes["italic"] = True
    elif name in {"u", "ins"}:
        changes["underline"] = True
    elif name in {"s", "strike", "del"}:
        changes["strike"] = True
    elif name in {"code", "kbd", "samp", "tt"}:
        changes["code"] = True
    elif name == "font":
        font_color = tag.get("color")
        if font_color:
            normalized = normalize_color(font_color)
            if normalized:
                changes["color"] = normalized
    elif name == "small":
        changes["size"] = max(8, (ctx.size or 14) - 2)
    elif name == "big":
        changes["size"] = min(48, (ctx.size or 14) + 2)

    if "color" in styles:
        raw_color = styles["color"].strip().lower()
        if raw_color not in {"inherit", "unset", "currentcolor", "initial", "revert"}:
            normalized = normalize_color(styles["color"])
            if normalized is not None:
                changes["color"] = normalized

    if "font-weight" in styles:
        weight = styles["font-weight"].strip().lower()
        if weight in {"bold", "bolder"}:
            changes["bold"] = True
        elif weight in {"normal", "lighter", "400"}:
            changes["bold"] = False
        elif weight.isdigit():
            changes["bold"] = int(weight) >= 600

    if "font-style" in styles:
        font_style = styles["font-style"].strip().lower()
        if font_style in {"italic", "oblique"}:
            changes["italic"] = True
        elif font_style == "normal":
            changes["italic"] = False

    decoration = styles.get("text-decoration") or styles.get("text-decoration-line")
    if decoration:
        lowered = decoration.lower()
        if "none" in lowered:
            changes["underline"] = False
            changes["strike"] = False
        else:
            if "underline" in lowered:
                changes["underline"] = True
            if "line-through" in lowered:
                changes["strike"] = True

    if "font-size" in styles:
        size = _font_size_px(styles["font-size"])
        if size is not None:
            changes["size"] = size

    if "font-family" in styles and _is_monospace(styles["font-family"]):
        changes["code"] = True

    return replace(ctx, **changes) if changes else ctx


class _EmailHtmlParser:
    def _inline_ctx(self, tag: Tag, styles: dict[str, str], ctx: _Ctx) -> _Ctx:
        child_ctx = _apply_tag_style(tag, ctx, styles)
        align = _align_of(tag, styles)
        if align is not None:
            child_ctx = replace(child_ctx, align=align)
        background = _style_background(tag, styles)
        if background is not None:
            child_ctx = replace(child_ctx, bg=background)
        return child_ctx

    def _append_text(self, text: Any, ctx: _Ctx, spans: list[Span]) -> None:
        normalized = re.sub(r"\s+", " ", str(text).replace("\xa0", " "))
        if not normalized:
            return
        spans.append(
            Span(
                text=normalized,
                bold=ctx.bold,
                italic=ctx.italic,
                underline=ctx.underline,
                strike=ctx.strike,
                code=ctx.code,
                color=ctx.color,
                size=ctx.size,
                url=ctx.url,
            )
        )

    def _walk_inline(self, el: Tag, ctx: _Ctx, spans: list[Span], images: list[ImageBlock], depth: int) -> None:
        if depth > _MAX_DEPTH:
            self._append_text(el.get_text(" ", strip=False), ctx, spans)
            return
        name = el.name
        if name in _FORBIDDEN_TAGS:
            return
        styles = _parse_style(el.get("style"))
        if _is_hidden(el, styles):
            return

        if name == "br":
            spans.append(Span(text="\n"))
            return
        if name == "img":
            image = self._make_image(el, ctx, styles)
            if image is not None:
                images.append(image)
            return

        child_ctx = _apply_tag_style(el, ctx, styles)

        if name == "a":
            url = _safe_url(el.get("href"))
            if url is not None:
                changes: dict[str, Any] = {"url": url}
                if "color" not in styles:
                    changes["color"] = _DEFAULT_LINK_COLOR
                if "text-decoration" not in styles and "text-decoration-line" not in styles:
                    changes["underline"] = True
                child_ctx = replace(child_ctx, **changes)

        if name == "button":
            child_ctx = replace(child_ctx, bold=True)

        for child in el.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                self._append_text(child, child_ctx, spans)
            elif isinstance(child, Tag):
                self._walk_inline(child, child_ctx, spans, images, depth + 1)

    def _collect_inline_children(
        self,
        parent: Tag,
        ctx: _Ctx,
        spans: list[Span],
        images: list[ImageBlock],
        depth: int,
    ) -> None:
        for child in parent.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                self._append_text(child, ctx, spans)
            elif isinstance(child, Tag):
                self._walk_inline(child, ctx, spans, images, depth + 1)

    def _make_image(self, tag: Tag, ctx: _Ctx, styles: dict[str, str]) -> ImageBlock | None:
        src = str(tag.get("src") or "").strip()
        if src.startswith("//"):
            src = "https:" + src
        if not src:
            return None
        try:
            parsed = urlsplit(src)
        except ValueError:
            return None
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            return None

        width = _dimension(tag, styles, "width")
        height = _dimension(tag, styles, "height")
        if (width is not None and width <= 2) or (height is not None and height <= 2):
            return None

        alt = _normalize_label(str(tag.get("alt") or ""))
        return ImageBlock(src=src, alt=alt, width=width, height=height, align=ctx.align)

    def _anchor_looks_like_button(self, anchor: Tag) -> bool:
        if anchor.name != "a":
            return False
        if anchor.find("button") is not None:
            return True
        styles = _parse_style(anchor.get("style"))
        background = _style_background(anchor, styles)
        background_colored = background is not None and not _is_white(background)
        display = styles.get("display", "").strip().lower()
        radius = _radius_px(styles)
        padding = _padding_px(styles)
        marker = _has_button_marker(anchor)
        if background_colored and (
            display in {"inline-block", "block"} or radius is not None or padding is not None or marker
        ):
            return True
        if marker and (display in {"inline-block", "block"} or padding is not None):
            return True
        return False

    def _button_from_anchor(self, anchor: Tag, ctx: _Ctx) -> ButtonBlock | None:
        label = _normalize_label(anchor.get_text(" ", strip=True))
        if not label:
            return None
        styles = _parse_style(anchor.get("style"))
        background = _style_background(anchor, styles)
        color = normalize_color(styles.get("color")) or ctx.color or _DEFAULT_BUTTON_TEXT_COLOR
        radius = _radius_px(styles)
        return ButtonBlock(
            label=label,
            url=_safe_url(anchor.get("href")),
            bgcolor=background,
            color=color,
            radius=radius,
            align=ctx.align,
        )

    def _button_from_tag(self, button: Tag, styles: dict[str, str], ctx: _Ctx) -> ButtonBlock | None:
        label = _normalize_label(button.get_text(" ", strip=True))
        if not label:
            return None
        background = _style_background(button, styles)
        color = normalize_color(styles.get("color")) or ctx.color or _DEFAULT_BUTTON_TEXT_COLOR
        return ButtonBlock(
            label=label,
            url=ctx.url,
            bgcolor=background,
            color=color,
            radius=_radius_px(styles),
            align=ctx.align,
        )

    def _text_outside_anchor(self, container: Tag, anchor: Tag) -> str:
        parts: list[str] = []
        for node in container.find_all(string=True):
            if isinstance(node, Comment):
                continue
            parent = node.parent
            if parent is None or parent.name in _FORBIDDEN_TAGS:
                continue
            if node is anchor or anchor in node.parents:
                continue
            text = str(node).strip()
            if text:
                parts.append(text)
        return " ".join(parts)

    def _button_from_wrapper(
        self,
        tag: Tag,
        styles: dict[str, str],
        ctx: _Ctx,
        effective_bg: str | None,
    ) -> ButtonBlock | None:
        if tag.name not in {"td", "th", "div", "center", "p", "span"}:
            return None
        anchors = tag.find_all("a")
        if len(anchors) != 1:
            return None
        anchor = anchors[0]
        if self._text_outside_anchor(tag, anchor):
            return None
        label = _normalize_label(anchor.get_text(" ", strip=True))
        if not label:
            return None

        anchor_styles = _parse_style(anchor.get("style"))
        anchor_bg = _style_background(anchor, anchor_styles)
        background = anchor_bg if anchor_bg is not None else effective_bg
        if background is None or _is_white(background):
            return None

        anchor_bg_colored = anchor_bg is not None and not _is_white(anchor_bg)
        container_radius = _radius_px(styles)
        anchor_radius = _radius_px(anchor_styles)
        anchor_padding = _padding_px(anchor_styles)
        anchor_display = anchor_styles.get("display", "").strip().lower()
        marker = _has_button_marker(anchor) or _has_button_marker(tag)
        looks_like_button = (
            container_radius is not None
            or anchor_radius is not None
            or marker
            or (anchor_bg_colored and (anchor_padding is not None or anchor_display in {"inline-block", "block"}))
        )
        if not looks_like_button:
            return None

        color = (
            normalize_color(anchor_styles.get("color"))
            or normalize_color(styles.get("color"))
            or ctx.color
            or _DEFAULT_BUTTON_TEXT_COLOR
        )
        radius = container_radius if container_radius is not None else anchor_radius
        align = _align_of(tag, styles) or ctx.align
        return ButtonBlock(
            label=label,
            url=_safe_url(anchor.get("href")),
            bgcolor=background,
            color=normalize_color(color) or _DEFAULT_BUTTON_TEXT_COLOR,
            radius=radius,
            align=align,
        )

    def _is_panel(self, tag: Tag, styles: dict[str, str], own_bg: str | None) -> bool:
        if tag.name not in _PANEL_TAGS:
            return False
        if own_bg is None or _is_white(own_bg):
            return False
        return _padding_px(styles) is not None or _radius_px(styles) is not None

    def _process_container(
        self,
        tag: Tag,
        styles: dict[str, str],
        ctx: _Ctx,
        blocks: list[Block],
        depth: int,
    ) -> None:
        if depth > _MAX_DEPTH:
            text = _normalize_label(tag.get_text(" ", strip=True))
            if text:
                blocks.append(TextBlock(spans=(Span(text=text),), align=ctx.align))
            return

        own_bg = _style_background(tag, styles)
        effective_bg = own_bg if own_bg is not None else ctx.bg
        child_ctx = self._inline_ctx(tag, styles, ctx)
        if effective_bg is not None:
            child_ctx = replace(child_ctx, bg=effective_bg)

        button = self._button_from_wrapper(tag, styles, ctx, effective_bg)
        if button is not None:
            blocks.append(button)
            return

        if self._is_panel(tag, styles, own_bg):
            panel_ctx = replace(child_ctx, bg=own_bg)
            inner: list[Block] = []
            self._walk_children(tag, panel_ctx, inner, depth + 1)
            if inner:
                blocks.append(
                    PanelBlock(
                        blocks=tuple(inner),
                        bgcolor=own_bg,
                        radius=_radius_px(styles) or 4,
                        padding=_padding_px(styles) or 12,
                    )
                )
                return

        self._walk_children(tag, child_ctx, blocks, depth + 1)

    def _walk_children(
        self,
        parent: Tag,
        ctx: _Ctx,
        blocks: list[Block],
        depth: int,
        exclude: set[int] | None = None,
    ) -> None:
        if depth > _MAX_DEPTH:
            text = _normalize_label(parent.get_text(" ", strip=True))
            if text:
                blocks.append(TextBlock(spans=(Span(text=text),), align=ctx.align))
            return

        spans: list[Span] = []
        images_buf: list[ImageBlock] = []

        def flush(kind: str = "paragraph", **kwargs: Any) -> None:
            nonlocal spans
            cleaned = _clean_spans(spans)
            spans = []
            if cleaned:
                blocks.append(TextBlock(spans=cleaned, kind=kind, align=ctx.align, **kwargs))

        for child in parent.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                self._append_text(child, ctx, spans)
                continue
            if not isinstance(child, Tag):
                continue
            if exclude and id(child) in exclude:
                continue
            name = child.name
            if name in _FORBIDDEN_TAGS:
                continue
            styles = _parse_style(child.get("style"))
            if _is_hidden(child, styles):
                continue

            if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                flush()
                heading_ctx = self._inline_ctx(child, styles, ctx)
                heading_spans: list[Span] = []
                heading_images: list[ImageBlock] = []
                self._collect_inline_children(child, heading_ctx, heading_spans, heading_images, depth)
                cleaned = _clean_spans(heading_spans)
                if cleaned:
                    blocks.append(
                        TextBlock(
                            spans=cleaned,
                            kind="heading",
                            level=int(name[1]),
                            align=heading_ctx.align,
                        )
                    )
                blocks.extend(heading_images)
                continue

            if name in {"ul", "ol"}:
                flush()
                self._handle_list(child, styles, ctx, blocks, depth, level=0)
                continue

            if name == "li":
                flush()
                self._handle_list_item(child, styles, ctx, blocks, depth, marker="•", level=0, exclude=set())
                continue

            if name == "hr":
                flush()
                blocks.append(DividerBlock())
                continue

            if name == "pre":
                flush()
                self._handle_pre(child, styles, ctx, blocks)
                continue

            if name == "blockquote":
                flush()
                self._handle_quote(child, styles, ctx, blocks, depth)
                continue

            if name == "table":
                flush()
                self._handle_table(child, styles, ctx, blocks, depth)
                continue

            if name == "img":
                flush()
                image = self._make_image(child, ctx, styles)
                if image is not None:
                    blocks.append(image)
                continue

            if name == "br":
                spans.append(Span(text="\n"))
                continue

            if name == "a" and self._anchor_looks_like_button(child):
                button = self._button_from_anchor(child, ctx)
                if button is not None:
                    flush()
                    blocks.append(button)
                    continue

            if name == "button":
                button = self._button_from_tag(child, styles, ctx)
                if button is not None:
                    flush()
                    blocks.append(button)
                    continue

            if name in _BLOCK_CONTAINER_TAGS or name in {"td", "th"}:
                flush()
                self._process_container(child, styles, ctx, blocks, depth + 1)
                continue

            if name in {"tr", "tbody", "thead", "tfoot"}:
                flush()
                row_ctx = self._inline_ctx(child, styles, ctx)
                self._walk_children(child, row_ctx, blocks, depth + 1, exclude)
                continue

            images_before = len(images_buf)
            self._walk_inline(child, ctx, spans, images_buf, depth + 1)
            if len(images_buf) > images_before:
                flush()
                blocks.extend(images_buf[images_before:])
                del images_buf[images_before:]

        flush()

    def _handle_list(
        self,
        el: Tag,
        styles: dict[str, str],
        ctx: _Ctx,
        blocks: list[Block],
        depth: int,
        level: int,
    ) -> None:
        if depth > _MAX_DEPTH:
            return
        ordered = el.name == "ol"
        list_ctx = self._inline_ctx(el, styles, ctx)
        counter = 1
        for child in el.children:
            if not isinstance(child, Tag):
                continue
            if child.name in {"ul", "ol"}:
                nested_styles = _parse_style(child.get("style"))
                if not _is_hidden(child, nested_styles):
                    self._handle_list(child, nested_styles, list_ctx, blocks, depth + 1, level + 1)
                continue
            if child.name != "li":
                continue
            li_styles = _parse_style(child.get("style"))
            if _is_hidden(child, li_styles):
                continue
            marker = f"{counter}." if ordered else "•"
            counter += 1
            nested = [
                node
                for node in child.children
                if isinstance(node, Tag) and node.name in {"ul", "ol"}
            ]
            if nested:
                self._handle_list_item(
                    child,
                    li_styles,
                    list_ctx,
                    blocks,
                    depth + 1,
                    marker=marker,
                    level=level,
                    exclude={id(node) for node in nested},
                )
            else:
                self._handle_list_item(child, li_styles, list_ctx, blocks, depth + 1, marker=marker, level=level)
            for node in nested:
                nested_styles = _parse_style(node.get("style"))
                if not _is_hidden(node, nested_styles):
                    self._handle_list(node, nested_styles, list_ctx, blocks, depth + 1, level + 1)

    def _handle_list_item(
        self,
        li: Tag,
        styles: dict[str, str],
        ctx: _Ctx,
        blocks: list[Block],
        depth: int,
        marker: str,
        level: int,
        exclude: set[int] | None = None,
    ) -> None:
        li_ctx = self._inline_ctx(li, styles, ctx)
        inner: list[Block] = []
        self._walk_children(li, li_ctx, inner, depth + 1, exclude=exclude)
        marker_used = False
        for block in inner:
            if isinstance(block, TextBlock) and not marker_used:
                blocks.append(
                    replace(
                        block,
                        kind="list_item",
                        marker=marker,
                        level=min(level, 2),
                        align=block.align or li_ctx.align,
                    )
                )
                marker_used = True
            else:
                blocks.append(block)

    def _handle_quote(
        self,
        el: Tag,
        styles: dict[str, str],
        ctx: _Ctx,
        blocks: list[Block],
        depth: int,
    ) -> None:
        quote_ctx = self._inline_ctx(el, styles, ctx)
        inner: list[Block] = []
        self._walk_children(el, quote_ctx, inner, depth + 1)
        for block in inner:
            if isinstance(block, TextBlock):
                blocks.append(replace(block, kind="quote"))
            else:
                blocks.append(block)

    def _handle_pre(self, el: Tag, styles: dict[str, str], ctx: _Ctx, blocks: list[Block]) -> None:
        pre_ctx = self._inline_ctx(el, styles, ctx)
        raw_text = el.get_text().replace("\xa0", " ").strip("\n")
        if not raw_text.strip():
            return
        blocks.append(
            TextBlock(
                spans=(
                    Span(
                        text=raw_text,
                        code=True,
                        color=pre_ctx.color,
                        size=pre_ctx.size or 13,
                    ),
                ),
                kind="code",
                align=pre_ctx.align,
            )
        )

    def _direct_rows(self, table: Tag) -> list[Tag]:
        rows: list[Tag] = []
        for child in table.children:
            if not isinstance(child, Tag):
                continue
            if child.name in _FORBIDDEN_TAGS:
                continue
            if _is_hidden(child, _parse_style(child.get("style"))):
                continue
            if child.name == "tr":
                rows.append(child)
            elif child.name in {"thead", "tbody", "tfoot"}:
                for sub in child.children:
                    if isinstance(sub, Tag) and sub.name == "tr":
                        if _is_hidden(sub, _parse_style(sub.get("style"))):
                            continue
                        rows.append(sub)
        return rows

    def _row_cells(self, row: Tag) -> list[Tag]:
        return [child for child in row.children if isinstance(child, Tag) and child.name in {"td", "th"}]

    def _flatten_cell_blocks(self, blocks: list[Block]) -> tuple[Span, ...]:
        spans: list[Span] = []

        def add_separator() -> None:
            if spans:
                spans.append(Span(text="\n"))

        for block in blocks:
            if isinstance(block, TextBlock):
                add_separator()
                if block.kind == "list_item" and block.marker:
                    spans.append(Span(text=f"{block.marker} "))
                spans.extend(block.spans)
            elif isinstance(block, ImageBlock):
                add_separator()
                spans.append(Span(text=block.alt or "[изображение]", italic=True))
            elif isinstance(block, ButtonBlock):
                add_separator()
                spans.append(Span(text=block.label, bold=True, url=block.url))
            elif isinstance(block, PanelBlock):
                add_separator()
                spans.extend(self._flatten_cell_blocks(list(block.blocks)))
            elif isinstance(block, TableBlock):
                add_separator()
                row_texts = [
                    " | ".join("".join(span.text for span in cell) for cell in row)
                    for row in block.rows
                ]
                spans.append(Span(text="\n".join(row_texts)))
        return _clean_spans(spans)

    def _handle_table(
        self,
        table: Tag,
        styles: dict[str, str],
        ctx: _Ctx,
        blocks: list[Block],
        depth: int,
    ) -> None:
        rows = self._direct_rows(table)
        cell_rows = [self._row_cells(row) for row in rows]
        cell_rows = [cells for cells in cell_rows if cells]
        if not cell_rows:
            return

        is_presentation = str(table.get("role") or "").strip().lower() == "presentation"
        has_th = any(cell.name == "th" for cells in cell_rows for cell in cells)
        max_cols = max(len(cells) for cells in cell_rows)
        is_data_table = (not is_presentation and max_cols >= 2) or (has_th and max_cols >= 2)

        if is_data_table and max_cols <= _MAX_TABLE_COLS and len(cell_rows) <= _MAX_TABLE_ROWS and depth <= _MAX_DEPTH:
            table_rows: list[tuple[tuple[Span, ...], ...]] = []
            for cells in cell_rows:
                rendered_cells: list[tuple[Span, ...]] = []
                for cell in cells:
                    cell_styles = _parse_style(cell.get("style"))
                    if _is_hidden(cell, cell_styles):
                        rendered_cells.append(())
                        continue
                    cell_ctx = self._inline_ctx(cell, cell_styles, ctx)
                    inner: list[Block] = []
                    self._walk_children(cell, cell_ctx, inner, depth + 1)
                    rendered_cells.append(self._flatten_cell_blocks(inner))
                table_rows.append(tuple(rendered_cells))
            if any(any(cell for cell in row) for row in table_rows):
                blocks.append(TableBlock(rows=tuple(table_rows)))
                return

        flat_ctx = self._inline_ctx(table, styles, ctx)
        for cells in cell_rows:
            for cell in cells:
                cell_styles = _parse_style(cell.get("style"))
                if _is_hidden(cell, cell_styles):
                    continue
                self._process_container(cell, cell_styles, flat_ctx, blocks, depth + 1)


_BROWSER_FORBIDDEN_TAGS = frozenset(
    {"script", "iframe", "object", "embed", "applet", "base", "form", "input", "select", "textarea"}
)
_URL_ATTRIBUTES = frozenset({"href", "src", "action", "formaction", "xlink:href", "srcdoc"})
_SAFE_DATA_IMAGE_RE = re.compile(r"^data:image/(?:png|jpe?g|gif|webp);", re.IGNORECASE)


def _is_unsafe_url(value: str) -> bool:
    normalized = re.sub(r"[\x00-\x20]+", "", value).lower()
    if normalized.startswith(("javascript:", "vbscript:")):
        return True
    if normalized.startswith("data:"):
        return not bool(_SAFE_DATA_IMAGE_RE.match(normalized))
    return False


def sanitize_html_for_browser(html: str) -> str:
    """Удаляет активный контент из HTML, сохраняя вёрстку для открытия в браузере."""
    if not html or not html.strip():
        return ""
    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception:
        return ""

    for tag in soup.find_all(list(_BROWSER_FORBIDDEN_TAGS)):
        tag.decompose()

    for tag in soup.find_all("meta"):
        if str(tag.get("http-equiv") or "").strip().lower() == "refresh":
            tag.decompose()

    for tag in soup.find_all(True):
        if tag.attrs is None:
            continue
        for attr in list(tag.attrs):
            lowered = attr.lower()
            if lowered.startswith("on"):
                del tag[attr]
            elif lowered in _URL_ATTRIBUTES:
                value = tag.get(attr)
                if isinstance(value, str) and _is_unsafe_url(value):
                    del tag[attr]

    return str(soup)


def parse_email_html(html: str, *, max_chars: int = 1_000_000) -> list[Block]:
    """Разбирает HTML письма в список безопасных блоков для отрисовки."""
    if not html or not html.strip():
        return []
    if len(html) > max_chars:
        html = html[:max_chars]

    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception:
        return []

    root: Tag = soup
    try:
        content_roots = soup.select('[class*="letter-body__body-content"]')
    except Exception:
        content_roots = []
    if content_roots:
        root = content_roots[0]
    elif soup.body is not None:
        root = soup.body

    parser = _EmailHtmlParser()
    blocks: list[Block] = []
    try:
        parser._walk_children(root, _Ctx(), blocks, 0)
    except RecursionError:
        if not blocks:
            fallback_text = _normalize_label(root.get_text(" ", strip=True))
            if fallback_text:
                blocks.append(TextBlock(spans=(Span(text=fallback_text[:4000]),)))
    return blocks
