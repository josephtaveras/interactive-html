#!/usr/bin/env python3
"""Render a data-driven HTML report from JSON into base-report-template.html.

Design contract
---------------
- Python standard library only.
- Every piece of *source text* (anything from the report data) is HTML-escaped.
- Only trusted, code-defined component builders emit raw structural HTML.
- The one escape hatch is the ``html`` component, for deliberately trusted markup.
- CSS and JS live in the template; this script only fills placeholders.

Usage
-----
    python3 scripts/render_report.py report.json -o report.html
    cat report.json | python3 scripts/render_report.py - -o report.html
    python3 scripts/render_report.py report.json            # -> stdout

Programmatic
------------
    from render_report import render_report, load_template
    html = render_report(data, load_template())
"""

from __future__ import annotations

import argparse
import difflib
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths / constants
# --------------------------------------------------------------------------- #

_HERE = Path(__file__).resolve().parent
DEFAULT_TEMPLATE = _HERE.parent / "assets" / "base-report-template.html"

# Single-pass placeholder substitution. Because we replace in one pass, escaped
# source text that happens to contain "{{ something }}" (e.g. a Jinja snippet
# quoted as evidence) is never re-interpreted as a template placeholder.
_PLACEHOLDER_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")

_HEX_RE = re.compile(r"#?(?:[0-9A-Fa-f]{3,4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})\Z")
_STATUS_STYLE_TOKENS = {"bold", "italic", "underline"}
_VALID_CHECK_RESULTS = {"pass", "fail", "warn", "info"}
PRESETS = {
    "default": "Overview", "repo-audit": "Sources and risk summary",
    "config-preview": "Proposed changes", "statusline": "Theme preview",
    "comparison": "Decision matrix", "workflow-explainer": "Workflow",
}
_COMPONENT_SEQ = 0

SEVERITY_ORDER = ["critical", "high", "medium", "low", "info"]
SEVERITY_LABELS = {
    "critical": "Critical", "high": "High", "medium": "Medium",
    "low": "Low", "info": "Info",
}
_SEVERITY_ALIASES = {
    "crit": "critical", "blocker": "critical", "sev1": "critical",
    "warning": "medium", "warn": "medium", "moderate": "medium", "med": "medium",
    "minor": "low", "note": "info", "informational": "info", "ok": "info",
}
ACCENTS = {"good", "warn", "bad", "info"}


class ReportValidationError(ValueError):
    """Raised when report JSON fails the built-in schema checks."""


# --------------------------------------------------------------------------- #
# Escaping helpers
# --------------------------------------------------------------------------- #

def esc(value) -> str:
    """Escape any source value for safe HTML embedding (incl. quotes)."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def normalize_severity(value) -> str:
    s = str(value or "info").strip().lower()
    s = _SEVERITY_ALIASES.get(s, s)
    return s if s in SEVERITY_LABELS else "info"


def _safe_hex(raw) -> str:
    """Return a validated ``#rrggbb`` string, or '' if not a clean hex value."""
    s = str(raw or "").strip()
    if not _HEX_RE.match(s):
        return ""
    return s if s.startswith("#") else "#" + s


def _component_id(prefix: str) -> str:
    global _COMPONENT_SEQ
    _COMPONENT_SEQ += 1
    return f"rpt-{prefix}-{_COMPONENT_SEQ}"


def _reset_component_ids() -> None:
    global _COMPONENT_SEQ
    _COMPONENT_SEQ = 0


def _status_style_classes(raw) -> str:
    if raw is None:
        return ""
    parts = re.split(r"[\s,]+", raw) if isinstance(raw, str) else raw
    if not isinstance(parts, (list, tuple, set)):
        parts = [parts]
    tokens = []
    for part in parts:
        token = str(part).strip().lower()
        if token in _STATUS_STYLE_TOKENS and token not in tokens:
            tokens.append(token)
    return "".join(f" style-{token}" for token in tokens)


def _status_segments_html(segments) -> str:
    if segments is None:
        return ""
    if not isinstance(segments, (list, tuple)):
        segments = [segments]

    out = []
    for segment in segments:
        text, fg, bg, style = "", "", "", None
        if isinstance(segment, dict):
            text = segment.get("text", "")
            fg = segment.get("fg", segment.get("foreground", ""))
            bg = segment.get("bg", segment.get("background", ""))
            style = segment.get("style", segment.get("styles"))
        elif isinstance(segment, (list, tuple)):
            text = segment[0] if len(segment) > 0 else ""
            fg = segment[1] if len(segment) > 1 else ""
            bg = segment[2] if len(segment) > 2 else ""
            style = segment[3] if len(segment) > 3 else None
        else:
            text = segment

        safe_fg = _safe_hex(fg)
        safe_bg = _safe_hex(bg)
        styles = []
        if safe_fg:
            styles.append(f"color:{safe_fg}")
        if safe_bg:
            styles.append(f"background:{safe_bg}")
        style_attr = f' style="{";".join(styles)}"' if styles else ""
        classes = "rpt-status-segment" + _status_style_classes(style)
        out.append(f'<span class="{classes}"{style_attr}>{esc(text)}</span>')
    return "".join(out)


def _status_lines_html(lines) -> str:
    if not lines:
        return ""
    out = []
    for i, line in enumerate(lines, start=1):
        out.append(
            '<div class="rpt-status-line">'
            f'<span class="rpt-status-lineno">{i}</span>'
            f'<span class="rpt-status-code">{esc(line)}</span>'
            "</div>"
        )
    return "".join(out)


def _coerce_columns(columns, rows) -> list[dict]:
    if columns:
        out = []
        for i, col in enumerate(columns):
            if isinstance(col, dict):
                key = str(col.get("key", col.get("label", f"col{i + 1}")))
                label = col.get("label", key)
            else:
                key = str(col)
                label = str(col)
            out.append({"key": key, "label": label})
        return out
    for row in rows:
        if isinstance(row, dict):
            return [{"key": str(k), "label": str(k)} for k in row.keys()]
        if isinstance(row, (list, tuple)):
            return [{"key": str(i), "label": f"Column {i + 1}"} for i in range(len(row))]
    return []


def _cell_value(row, column, index):
    if isinstance(row, dict):
        return row.get(column["key"], "")
    if isinstance(row, (list, tuple)):
        return row[index] if index < len(row) else ""
    return row if index == 0 else ""


def _diff_html(before: str, after: str, before_label: str, after_label: str) -> str:
    def split(text):
        return [line.removesuffix("\n").replace("\r", "␍") +
                ("" if line.endswith("\n") else "  [no final newline]")
                for line in text.splitlines(keepends=True)]

    lines = difflib.unified_diff(
        split(before),
        split(after),
        fromfile=before_label,
        tofile=after_label,
        lineterm="",
    )
    out = []
    for index, line in enumerate(lines):
        cls = "ctx"
        if index < 2:
            cls = "meta"
        elif line.startswith("+"):
            cls = "add"
        elif line.startswith("-"):
            cls = "del"
        elif line.startswith("@@"):
            cls = "hunk"
        out.append(f'<span class="rpt-diff-line rpt-diff-{cls}">{esc(line)}</span>')
    if not out:
        out.append('<span class="rpt-diff-line rpt-diff-ctx">No textual changes.</span>')
    return "".join(out)


# --------------------------------------------------------------------------- #
# Component builders (trusted: they emit structure, never raw source text)
# --------------------------------------------------------------------------- #

def render_component(spec) -> str:
    """Dispatch a component spec to its builder.

    Accepts a dict ({"type": ...}), a list of specs, a plain string
    (rendered as an escaped paragraph), or None (empty).
    """
    if spec is None or spec == "":
        return ""
    if isinstance(spec, str):
        return f'<p class="rpt-text">{esc(spec)}</p>'
    if isinstance(spec, (list, tuple)):
        return "\n".join(render_component(s) for s in spec)
    if not isinstance(spec, dict):
        return f'<p class="rpt-text">{esc(spec)}</p>'

    ctype = str(spec.get("type", "")).strip()
    builder = _COMPONENTS.get(ctype)
    if builder is None:
        return f'<div class="rpt-unknown">Unknown component type: {esc(ctype)}</div>'
    return builder(spec)


def c_tabs(spec) -> str:
    buttons, panels = [], []
    comp_id = _component_id("tabs")
    for i, tab in enumerate(spec.get("tabs", [])):
        active = " is-active" if i == 0 else ""
        selected = "true" if i == 0 else "false"
        tabindex = "0" if i == 0 else "-1"
        tab_id = f"{comp_id}-tab-{i}"
        panel_id = f"{comp_id}-panel-{i}"
        label = esc(tab.get("label", f"Tab {i + 1}"))
        content = render_component(tab.get("content"))
        buttons.append(
            f'<button id="{tab_id}" class="rpt-tab{active}" role="tab" '
            f'data-tab-target="{i}" aria-controls="{panel_id}" '
            f'aria-selected="{selected}" tabindex="{tabindex}">{label}</button>'
        )
        panels.append(
            f'<div id="{panel_id}" class="rpt-tab-panel{active}" role="tabpanel" '
            f'data-tab-panel="{i}" aria-labelledby="{tab_id}"><strong class="rpt-static">{label}</strong>{content}</div>'
        )
    return (
        '<div class="rpt-tabs" data-component="tabs">'
        f'<div class="rpt-tablist" role="tablist" aria-label="Report views">{"".join(buttons)}</div>'
        f'<div class="rpt-tab-panels">{"".join(panels)}</div>'
        "</div>"
    )


def c_toggles(spec) -> str:
    out = []
    for i, t in enumerate(spec.get("toggles", [])):
        on = bool(t.get("on", False))
        label = esc(t.get("label", f"Option {i + 1}"))
        content = render_component(t.get("content"))
        out.append(
            '<div class="rpt-toggle" data-component="toggle">'
            '<label class="rpt-switch">'
            f'<input type="checkbox" data-toggle{" checked" if on else ""}>'
            '<span class="rpt-slider"></span>'
            f'<span class="rpt-switch-label">{label}</span>'
            "</label>"
            f'<div class="rpt-toggle-content{" is-active" if on else ""}" data-toggle-content>{content}</div>'
            "</div>"
        )
    return f'<div class="rpt-toggles">{"".join(out)}</div>'


def c_details(spec) -> str:
    out = []
    for item in spec.get("items", []):
        summary = esc(item.get("summary", "Details"))
        content = render_component(item.get("content"))
        is_open = " open" if item.get("open") else ""
        out.append(
            f'<details class="rpt-details"{is_open}>'
            f"<summary>{summary}</summary>"
            f'<div class="rpt-details-body">{content}</div>'
            "</details>"
        )
    return f'<div class="rpt-details-group">{"".join(out)}</div>'


def c_before_after(spec) -> str:
    before_label = esc(spec.get("beforeLabel", "Before"))
    after_label = esc(spec.get("afterLabel", "After"))
    before = render_component(spec.get("before"))
    after = render_component(spec.get("after"))
    return (
        '<div class="rpt-beforeafter" data-component="beforeafter">'
        '<div class="rpt-ba-switch">'
        f'<button class="rpt-ba-btn is-active" data-ba="before">{before_label}</button>'
        f'<button class="rpt-ba-btn" data-ba="after">{after_label}</button>'
        "</div>"
        f'<div class="rpt-ba-panel is-active" data-ba-panel="before"><strong class="rpt-static">{before_label}</strong>{before}</div>'
        f'<div class="rpt-ba-panel" data-ba-panel="after"><strong class="rpt-static">{after_label}</strong>{after}</div>'
        "</div>"
    )


def c_code(spec) -> str:
    code = esc(spec.get("code", spec.get("value", "")))
    lang = esc(spec.get("language", ""))
    filename = spec.get("filename", spec.get("label"))
    name_html = f'<span class="rpt-code-name">{esc(filename)}</span>' if filename else ""
    head = (
        '<div class="rpt-code-head">'
        f"{name_html}"
        f'<span class="rpt-code-lang">{lang}</span>'
        '<button class="rpt-copy" data-copy>Copy</button>'
        "</div>"
    )
    return f'<div class="rpt-code" data-component="code">{head}<pre class="rpt-pre"><code>{code}</code></pre></div>'


def c_terminal(spec) -> str:
    rows = []
    for line in spec.get("lines", []):
        if isinstance(line, str):
            rows.append(f'<div class="rpt-term-out">{esc(line)}</div>')
            continue
        prompt = esc(line.get("prompt", "$"))
        command = line.get("command")
        output = line.get("output")
        if command is not None:
            rows.append(
                f'<div class="rpt-term-cmd"><span class="rpt-term-prompt">{prompt}</span> {esc(command)}</div>'
            )
        if output is not None:
            rows.append(f'<div class="rpt-term-out">{esc(output)}</div>')
    title = esc(spec.get("title", ""))
    return (
        '<div class="rpt-terminal" data-component="terminal">'
        '<div class="rpt-term-bar">'
        '<span class="rpt-dot red"></span><span class="rpt-dot yellow"></span><span class="rpt-dot green"></span>'
        f'<span class="rpt-term-title">{title}</span>'
        "</div>"
        f'<div class="rpt-term-body">{"".join(rows)}</div>'
        "</div>"
    )


def c_color_swatches(spec) -> str:
    out = []
    for s in spec.get("swatches", []):
        raw = s.get("hex", "")
        safe = _safe_hex(raw)
        name = esc(s.get("name", ""))
        shown = esc(safe or raw)  # show original text if it wasn't a clean hex
        style = f"background:{safe};" if safe else "background:repeating-linear-gradient(45deg,#ccc,#ccc 6px,#eee 6px,#eee 12px);"
        out.append(
            '<div class="rpt-swatch">'
            f'<div class="rpt-swatch-chip" style="{style}"></div>'
            '<div class="rpt-swatch-meta">'
            f'<span class="rpt-swatch-name">{name}</span>'
            f'<span class="rpt-swatch-hex">{shown}</span>'
            "</div></div>"
        )
    return f'<div class="rpt-swatches">{"".join(out)}</div>'


def c_table(spec) -> str:
    rows = spec.get("rows", [])
    if not isinstance(rows, list):
        rows = []
    columns = _coerce_columns(spec.get("columns", []), rows)
    title = spec.get("title")
    caption = spec.get("caption")
    title_html = f'<div class="rpt-table-title">{esc(title)}</div>' if title else ""
    caption_html = f'<div class="rpt-table-caption">{esc(caption)}</div>' if caption else ""

    head = "".join(f'<th scope="col">{esc(col["label"])}</th>' for col in columns)
    body_rows = []
    for row in rows:
        cells = []
        for i, col in enumerate(columns):
            cells.append(f'<td data-label="{esc(col["label"])}">{esc(_cell_value(row, col, i))}</td>')
        body_rows.append(f'<tr>{"".join(cells)}</tr>')

    empty = '<div class="rpt-empty">No rows provided.</div>' if not body_rows else ""
    table = (
        '<div class="rpt-table-scroll">'
        f'<table class="rpt-table"><thead><tr>{head}</tr></thead>'
        f'<tbody>{"".join(body_rows)}</tbody></table></div>'
        if columns else empty
    )
    return f'<div class="rpt-table-wrap" data-component="table">{title_html}{caption_html}{table}</div>'


def c_source_manifest(spec) -> str:
    sources = spec.get("sources", [])
    if not isinstance(sources, list):
        sources = []
    rows = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        observed = []
        for key, label in (
            ("lines", "lines"),
            ("commit", "commit"),
            ("checked", "checked"),
            ("modified", "modified"),
            ("result", "result"),
        ):
            value = source.get(key)
            if value not in (None, ""):
                observed.append(f"{label}: {value}")
        target = source.get("path") or source.get("url") or source.get("command") or source.get("label") or ""
        rows.append({
            "kind": source.get("kind", "source"),
            "target": target,
            "role": source.get("role", source.get("label", "")),
            "observed": "; ".join(str(x) for x in observed),
            "detail": source.get("detail", ""),
        })
    return c_table({
        "type": "table",
        "title": spec.get("title", "Source manifest"),
        "caption": spec.get("caption", "Inputs inspected while producing this report."),
        "columns": [
            {"key": "kind", "label": "Kind"},
            {"key": "target", "label": "Target"},
            {"key": "role", "label": "Role"},
            {"key": "observed", "label": "Observed"},
            {"key": "detail", "label": "Detail"},
        ],
        "rows": rows,
    }).replace('data-component="table"', 'data-component="sourceManifest"', 1)


def c_timeline(spec) -> str:
    out = []
    for e in spec.get("events", []):
        status = str(e.get("status", "")).strip().lower()
        status_cls = status if status in ("done", "active", "pending", "fail") else ""
        time = esc(e.get("time", ""))
        title = esc(e.get("title", ""))
        detail = e.get("detail")
        detail_html = f'<div class="rpt-tl-detail">{esc(detail)}</div>' if detail else ""
        out.append(
            f'<li class="rpt-tl-item {status_cls}">'
            '<span class="rpt-tl-marker"></span>'
            '<div class="rpt-tl-content">'
            f'<div class="rpt-tl-time">{time}</div>'
            f'<div class="rpt-tl-title">{title}</div>'
            f"{detail_html}"
            "</div></li>"
        )
    return f'<ul class="rpt-timeline">{"".join(out)}</ul>'


def c_statusline_preview(spec) -> str:
    comp_id = _component_id("status")
    title = esc(spec.get("title", "Statusline preview"))
    caption = spec.get("caption")
    caption_html = f'<div class="rpt-status-caption">{esc(caption)}</div>' if caption else ""
    bg = _safe_hex(spec.get("background")) or "#1F1F28"
    fg = _safe_hex(spec.get("foreground")) or "#DDD8BB"
    default_lines = spec.get("sampleLines")
    modes = spec.get("modes", {})

    mode_items = []
    if isinstance(modes, dict):
        iterator = list(modes.items())
    elif isinstance(modes, list):
        iterator = [(f"mode{i + 1}", mode) for i, mode in enumerate(modes)]
    else:
        iterator = []

    if not iterator:
        iterator = [("preview", {
            "label": "Preview",
            "segments": spec.get("segments", []),
            "middle": spec.get("middle", []),
            "right": spec.get("right", []),
        })]

    for i, (key, value) in enumerate(iterator):
        if isinstance(value, dict):
            label = value.get("label", key)
            left = value.get("segments", value.get("left", []))
            middle = value.get("middle", [])
            right = value.get("right", [])
            lines = value.get("sampleLines", default_lines)
        else:
            label = key
            left, middle, right, lines = value, [], [], default_lines

        mode_id = f"mode{i}"
        btn_id = f"{comp_id}-btn-{i}"
        panel_id = f"{comp_id}-panel-{i}"
        active = " is-active" if i == 0 else ""
        mode_items.append({
            "button": (
                f'<button id="{btn_id}" class="rpt-status-mode{active}" role="tab" data-status-mode="{mode_id}" '
                f'aria-controls="{panel_id}" aria-selected="{"true" if i == 0 else "false"}" tabindex="{"0" if i == 0 else "-1"}">'
                f"{esc(label)}</button>"
            ),
            "panel": (
                f'<div id="{panel_id}" class="rpt-status-panel{active}" role="tabpanel" '
                f'data-status-panel="{mode_id}" aria-labelledby="{btn_id}">'
                f'<strong class="rpt-static">{esc(label)}</strong>'
                '<div class="rpt-status-editor">'
                f'<div class="rpt-status-lines">{_status_lines_html(lines)}</div>'
                '<div class="rpt-status-bar">'
                f'<div class="rpt-status-left">{_status_segments_html(left)}</div>'
                f'<div class="rpt-status-middle">{_status_segments_html(middle)}</div>'
                f'<div class="rpt-status-right">{_status_segments_html(right)}</div>'
                "</div></div></div>"
            ),
        })

    buttons = "".join(item["button"] for item in mode_items)
    panels = "".join(item["panel"] for item in mode_items)
    return (
        '<div class="rpt-status-preview" data-component="statuslinePreview" '
        f'style="--rpt-status-bg:{bg};--rpt-status-fg:{fg}">'
        '<div class="rpt-status-head">'
        f'<div><div class="rpt-status-title">{title}</div>{caption_html}</div>'
        f'<div class="rpt-status-modes" role="tablist" aria-label="Editor modes">{buttons}</div>'
        "</div>"
        f"{panels}"
        "</div>"
    )


def c_before_after_code(spec) -> str:
    comp_id = _component_id("codecompare")
    before_label = str(spec.get("beforeLabel", "Before"))
    after_label = str(spec.get("afterLabel", "After"))
    before = str(spec.get("before", ""))
    after = str(spec.get("after", ""))
    language = spec.get("language", "")
    filename = spec.get("filename", "")
    diff = spec.get("diff")
    if diff is None:
        diff_html = _diff_html(before, after, before_label, after_label)
    elif isinstance(diff, list):
        diff_html = "".join(f'<span class="rpt-diff-line">{esc(line)}</span>' for line in diff)
    else:
        diff_html = "".join(f'<span class="rpt-diff-line">{esc(line)}</span>' for line in str(diff).splitlines())

    panels = [
        ("before", before_label, c_code({"type": "code", "filename": filename or before_label, "language": language, "code": before})),
        ("after", after_label, c_code({"type": "code", "filename": filename or after_label, "language": language, "code": after})),
        ("diff", "Diff" if diff is None else "Supplied diff", f'<div class="rpt-code rpt-diff" data-component="code"><div class="rpt-code-head"><span class="rpt-code-name">{esc(filename or "diff")}</span><span class="rpt-code-lang">diff</span></div><pre class="rpt-pre"><code>{diff_html}</code></pre></div>'),
    ]
    buttons, panel_html = [], []
    if spec.get("initial") == "diff":
        panels.insert(0, panels.pop())
    for i, (key, label, content) in enumerate(panels):
        active = " is-active" if i == 0 else ""
        selected = "true" if i == 0 else "false"
        tabindex = "0" if i == 0 else "-1"
        btn_id = f"{comp_id}-btn-{key}"
        panel_id = f"{comp_id}-panel-{key}"
        buttons.append(
            f'<button id="{btn_id}" class="rpt-codecompare-btn{active}" role="tab" data-codecompare="{key}" '
            f'aria-controls="{panel_id}" aria-selected="{selected}" tabindex="{tabindex}">{esc(label)}</button>'
        )
        panel_html.append(
            f'<div id="{panel_id}" class="rpt-codecompare-panel{active}" data-codecompare-panel="{key}" '
            f'role="tabpanel" aria-labelledby="{btn_id}"><strong class="rpt-static">{esc(label)}</strong>{content}</div>'
        )
    title = spec.get("title")
    title_html = f'<div class="rpt-codecompare-title">{esc(title)}</div>' if title else ""
    return (
        '<div class="rpt-codecompare" data-component="beforeAfterCode">'
        f"{title_html}"
        f'<div class="rpt-codecompare-switch" role="tablist" aria-label="Code versions">{"".join(buttons)}</div>'
        f'{"".join(panel_html)}'
        "</div>"
    )


def c_html(spec) -> str:
    """ESCAPE HATCH: emit raw, trusted HTML verbatim.

    Use only for markup the report author controls. Never route arbitrary
    source text (file contents, scraped pages, user input) through here --
    use a structural component (code, terminal, text) instead.
    """
    return str(spec.get("html", ""))


_COMPONENTS = {
    "tabs": c_tabs,
    "toggles": c_toggles,
    "details": c_details,
    "beforeAfter": c_before_after,
    "before_after": c_before_after,
    "code": c_code,
    "terminal": c_terminal,
    "table": c_table,
    "sourceManifest": c_source_manifest,
    "source_manifest": c_source_manifest,
    "colorSwatches": c_color_swatches,
    "color_swatches": c_color_swatches,
    "swatches": c_color_swatches,
    "statuslinePreview": c_statusline_preview,
    "statusline_preview": c_statusline_preview,
    "beforeAfterCode": c_before_after_code,
    "before_after_code": c_before_after_code,
    "diff": c_before_after_code,
    "timeline": c_timeline,
    "text": lambda s: f'<p class="rpt-text">{esc(s.get("text", ""))}</p>',
    "html": c_html,
}


# --------------------------------------------------------------------------- #
# Report validation
# --------------------------------------------------------------------------- #

def _err(errors: list[str], path: str, message: str) -> None:
    errors.append(f"{path}: {message}")


def _validate_hex_field(value, path: str, errors: list[str]) -> None:
    if value in (None, ""):
        return
    if not _safe_hex(value):
        _err(errors, path, f"expected hex color, got {value!r}")


def _validate_segments(segments, path: str, errors: list[str]) -> None:
    if segments in (None, ""):
        return
    if not isinstance(segments, list):
        _err(errors, path, "expected a list of statusline segments")
        return
    for i, segment in enumerate(segments):
        item_path = f"{path}[{i}]"
        if isinstance(segment, dict):
            if "text" not in segment:
                _err(errors, item_path, "segment should include text")
            _validate_hex_field(segment.get("fg", segment.get("foreground")), f"{item_path}.fg", errors)
            _validate_hex_field(segment.get("bg", segment.get("background")), f"{item_path}.bg", errors)
        elif isinstance(segment, list):
            if len(segment) > 1:
                _validate_hex_field(segment[1], f"{item_path}[1]", errors)
            if len(segment) > 2:
                _validate_hex_field(segment[2], f"{item_path}[2]", errors)


def _items(items, path, errors, *, required=False, strings=False):
    if not isinstance(items, list) or (required and not items):
        _err(errors, path, "expected a non-empty list" if required else "expected a list")
        return
    for i, item in enumerate(items):
        key = f"{path}[{i}]"
        if strings and isinstance(item, str):
            continue
        if not isinstance(item, dict):
            _err(errors, key, "expected an object or string" if strings else "expected an object")
            continue
        yield key, item


def _validate_component(spec, path, errors, allow_html):
    if spec is None or isinstance(spec, str):
        return
    if isinstance(spec, list):
        for i, item in enumerate(spec):
            _validate_component(item, f"{path}[{i}]", errors, allow_html)
        return
    if not isinstance(spec, dict):
        _err(errors, path, "expected a component, string or list")
        return
    kind = str(spec.get("type", "")).strip()
    builder = _COMPONENTS.get(kind)
    if not builder:
        _err(errors, path, f"unknown component type {kind!r}")
        return

    def items(key, **options):
        return _items(spec.get(key), f"{path}.{key}", errors, **options)

    def require(*keys):
        for key in keys:
            if key not in spec or spec[key] is None:
                _err(errors, f"{path}.{key}", "required")

    if builder is c_html:
        if not isinstance(spec.get("html"), str):
            _err(errors, path + ".html", "expected a string")
        if not allow_html:
            _err(errors, path, "trusted markup requires --allow-html")
    elif kind == "text":
        require("text")
    elif builder in (c_tabs, c_toggles, c_details):
        key = "items" if builder is c_details else kind
        for loc, item in items(key, required=True):
            if "content" not in item:
                _err(errors, loc, "missing content")
            _validate_component(item.get("content"), loc + ".content", errors, allow_html)
    elif builder in (c_before_after, c_before_after_code):
        require("before", "after")
        for key in ("before", "after"):
            if builder is c_before_after:
                _validate_component(spec.get(key), f"{path}.{key}", errors, allow_html)
            elif not isinstance(spec.get(key), str):
                _err(errors, f"{path}.{key}", "expected a string")
    elif builder is c_code:
        if not isinstance(spec.get("code", spec.get("value")), str):
            _err(errors, path + ".code", "expected a string")
    elif builder is c_terminal:
        for loc, item in items("lines", strings=True):
            if item.get("command") is None and item.get("output") is None:
                _err(errors, loc, "missing command or output")
    elif builder is c_table:
        for key in ("rows", "columns"):
            if (key == "rows" or key in spec) and not isinstance(spec.get(key), list):
                _err(errors, f"{path}.{key}", "expected a list")
        rows = spec.get("rows")
        columns = spec.get("columns", [])
        if isinstance(rows, list) and isinstance(columns, list):
            for i, col in enumerate(columns):
                if not isinstance(col, str) and not (isinstance(col, dict) and ("key" in col or "label" in col)):
                    _err(errors, f"{path}.columns[{i}]", "expected a column name or key/label object")
            for i, row in enumerate(rows):
                if not isinstance(row, (dict, list)):
                    _err(errors, f"{path}.rows[{i}]", "expected an object or list")
    elif builder is c_source_manifest:
        for loc, item in items("sources", required=True):
            if not any(item.get(k) for k in ("path", "url", "command", "label")):
                _err(errors, loc, "missing source target")
    elif builder is c_color_swatches:
        for loc, item in items("swatches", required=True):
            if not _safe_hex(item.get("hex")):
                _err(errors, loc + ".hex", "expected a hex color")
    elif builder is c_statusline_preview:
        for key in ("background", "foreground"):
            _validate_hex_field(spec.get(key), f"{path}.{key}", errors)
        modes = spec.get("modes", {})
        if not isinstance(modes, (dict, list)):
            _err(errors, path + ".modes", "expected an object or list")
            return
        entries = modes.items() if isinstance(modes, dict) else enumerate(modes)
        for loc, mode in [(path, spec)] + [(f"{path}.modes[{k}]", v) for k, v in entries]:
            if isinstance(mode, dict):
                if "sampleLines" in mode and not isinstance(mode["sampleLines"], list):
                    _err(errors, loc + ".sampleLines", "expected a list")
                for part in ("segments", "left", "middle", "right"):
                    _validate_segments(mode.get(part, []), f"{loc}.{part}", errors)
            else:
                _validate_segments(mode, loc, errors)
    elif builder is c_timeline:
        for loc, event in items("events"):
            if not event.get("title"):
                _err(errors, loc + ".title", "required")


def validate_report(data: dict, *, allow_html=False) -> list[str]:
    errors = []
    if not isinstance(data, dict):
        return ["$: expected a JSON object"]
    if not isinstance(data.get("title"), str) or not data["title"].strip():
        _err(errors, "title", "expected a non-empty string")
    if str(data.get("preset", "default")) not in PRESETS:
        _err(errors, "preset", "unknown report preset")
    evidence = data.get("evidence", [])
    if not isinstance(evidence, list):
        evidence = [evidence]
    for field, keys in (("summaryCards", ("label", "value")), ("findings", ("title",)),
                        ("recommendations", ("text",))):
        for loc, item in _items(data.get(field, []), field, errors, strings=field == "recommendations"):
            for key in keys:
                if item.get(key) in (None, ""):
                    _err(errors, f"{loc}.{key}", "required")
            if field == "findings":
                if "evidenceIndex" in item:
                    index = item["evidenceIndex"]
                    if type(index) is not int or not 0 <= index < len(evidence):
                        _err(errors, loc + ".evidenceIndex", "expected an existing evidence index")
                sev = str(item.get("severity", "info")).strip().lower()
                if sev not in SEVERITY_LABELS and sev not in _SEVERITY_ALIASES:
                    _err(errors, loc + ".severity", "unknown severity")
            if field == "recommendations" and str(item.get("priority", "low")).strip().lower() not in ("high", "medium", "low"):
                _err(errors, loc + ".priority", "expected high, medium or low")
    _validate_component(data.get("mainVisual"), "mainVisual", errors, allow_html)
    for loc, item in _items(evidence, "evidence", errors, strings=True):
        if "type" in item:
            _validate_component(item, loc, errors, allow_html)
        elif "value" not in item:
            _err(errors, loc, "missing value or component type")
    verification = data.get("verification", {})
    if isinstance(verification, dict):
        for loc, check in _items(verification.get("checks", []), "verification.checks", errors, strings=True):
            if str(check.get("result", "info")).strip().lower() not in _VALID_CHECK_RESULTS:
                _err(errors, loc + ".result", "expected pass, fail, warn or info")
            if not check.get("name"):
                _err(errors, loc + ".name", "required")
    elif not isinstance(verification, str):
        _err(errors, "verification", "expected an object or string")
    return errors


# --------------------------------------------------------------------------- #
# Fixed section renderers
# --------------------------------------------------------------------------- #

def render_summary_cards(cards) -> str:
    if not cards:
        return ""
    out = []
    for c in cards:
        accent = str(c.get("accent", "")).strip().lower()
        accent_cls = f" accent-{accent}" if accent in ACCENTS else ""
        value = esc(c.get("value", ""))
        label = esc(c.get("label", ""))
        detail = c.get("detail")
        detail_html = f'<div class="rpt-card-detail">{esc(detail)}</div>' if detail else ""
        out.append(
            f'<div class="rpt-card{accent_cls}">'
            f'<div class="rpt-card-value">{value}</div>'
            f'<div class="rpt-card-label">{label}</div>'
            f"{detail_html}"
            "</div>"
        )
    return "".join(out)


def render_findings(findings) -> str:
    if not findings:
        return ""
    present, rows = [], []
    for f in findings:
        sev = normalize_severity(f.get("severity"))
        if sev not in present:
            present.append(sev)
        title = esc(f.get("title", ""))
        evidence = f.get("evidence")
        detail = f.get("detail")
        blob = " ".join(
            str(f.get(k, "")) for k in ("title", "evidence", "detail", "severity")
        ).lower()
        evidence_html = (
            f'<div class="rpt-finding-evidence"><code>{esc(evidence)}</code></div>'
            if evidence else ""
        )
        if "evidenceIndex" in f:
            index = f["evidenceIndex"]
            evidence_html += f'<a data-evidence-link href="#evidence-{index}">View evidence</a>'
        detail_html = f'<div class="rpt-finding-detail">{esc(detail)}</div>' if detail else ""
        rows.append(
            f'<tr class="rpt-finding" data-severity="{sev}" data-search="{esc(blob)}">'
            f'<td class="rpt-finding-sev"><span class="rpt-sev rpt-sev-{sev}">{SEVERITY_LABELS[sev]}</span></td>'
            '<td class="rpt-finding-main">'
            f'<div class="rpt-finding-title">{title}</div>'
            f"{evidence_html}{detail_html}"
            "</td></tr>"
        )

    chips = ['<button class="rpt-chip is-active" data-filter="all">All</button>']
    for sev in SEVERITY_ORDER:
        if sev in present:
            chips.append(
                f'<button class="rpt-chip" data-filter="{sev}">'
                f'<span class="rpt-dot-sev rpt-sev-{sev}"></span>{SEVERITY_LABELS[sev]}</button>'
            )

    return (
        '<div class="rpt-findings" data-component="findings">'
        '<div class="rpt-findings-controls">'
        f'<div class="rpt-chips">{"".join(chips)}</div>'
        '<input type="search" class="rpt-search" data-findings-search placeholder="Filter findings…" aria-label="Filter findings">'
        '<span class="rpt-count" role="status"></span></div>'
        f'<table class="rpt-findings-table"><tbody>{"".join(rows)}</tbody></table>'
        '<p class="rpt-findings-empty" hidden>No findings match the current filter.</p>'
        "</div>"
    )


def render_evidence(evidence) -> str:
    if evidence is None or evidence == []:
        return ""
    out = []
    for index, item in enumerate(evidence if isinstance(evidence, list) else [evidence]):
        if isinstance(item, dict) and "type" in item:
            body = render_component(item)
        else:
            label = "" if isinstance(item, str) else esc(item.get("label", "Source"))
            value = item if isinstance(item, str) else item["value"]
            heading = f'<div class="rpt-evidence-label">{label}</div>' if label else ""
            body = (f'<div class="rpt-evidence-item">{heading}'
                    f'<div class="rpt-evidence-text">{esc(value)}</div></div>')
        out.append(f'<div id="evidence-{index}" tabindex="-1">{body}</div>')
    return f'<div class="rpt-evidence-list">{"".join(out)}</div>'


def render_recommendations(recs) -> str:
    if not recs:
        return ""
    out = []
    for r in recs:
        if isinstance(r, str):
            out.append(f'<li class="rpt-rec"><div class="rpt-rec-body"><div class="rpt-rec-text">{esc(r)}</div></div></li>')
            continue
        text = esc(r.get("text", ""))
        priority = str(r.get("priority", "")).strip().lower()
        pri_html = (
            f'<span class="rpt-rec-pri rpt-pri-{priority}">{esc(priority)}</span>'
            if priority in ("high", "medium", "low") else ""
        )
        rationale = r.get("rationale")
        rationale_html = f'<div class="rpt-rec-rationale">{esc(rationale)}</div>' if rationale else ""
        out.append(
            '<li class="rpt-rec">'
            f"{pri_html}"
            f'<div class="rpt-rec-body"><div class="rpt-rec-text">{text}</div>{rationale_html}</div>'
            "</li>"
        )
    return f'<ol class="rpt-recs">{"".join(out)}</ol>'


def render_verification(v) -> str:
    if not v:
        return ""
    if isinstance(v, str):
        return f'<div class="rpt-verify-note">{esc(v)}</div>'

    status = v.get("status")
    status_html = f'<div class="rpt-verify-status">{esc(status)}</div>' if status else ""
    icons = {"pass": "✓", "fail": "✗", "warn": "!", "info": "•"}
    rows = []
    for c in v.get("checks", []):
        if isinstance(c, str):
            result, name, detail = "info", c, ""
        else:
            result = str(c.get("result", "info")).strip().lower()
            if result not in icons:
                result = "info"
            name = c.get("name", "")
            detail = c.get("detail", "")
        detail_html = f'<span class="rpt-check-detail">{esc(detail)}</span>' if detail else ""
        rows.append(
            f'<li class="rpt-check rpt-check-{result}">'
            f'<span class="rpt-check-icon">{icons[result]}</span>'
            f'<span class="rpt-check-name">{esc(name)}</span>{detail_html}</li>'
        )
    checks_html = f'<ul class="rpt-checks">{"".join(rows)}</ul>' if rows else ""
    return status_html + checks_html


# --------------------------------------------------------------------------- #
# Assembly
# --------------------------------------------------------------------------- #

def _embed_json(data) -> str:
    """Serialize data for the <script type="application/json"> island.

    Escapes characters that could break out of the script context.
    """
    text = json.dumps(data, ensure_ascii=False, indent=2)
    return (
        text.replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026")
            .replace(" ", "\\u2028")
            .replace(" ", "\\u2029")
    )


def _generated_at(data) -> str:
    if data.get("generatedAt"):
        return esc(data["generatedAt"])
    # Local time, no network, deterministic format.
    return esc(datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z").strip())


def build_fields(data: dict, *, embed_data=False) -> dict:
    """Map report data to the template's placeholder names (all values are HTML)."""
    preset = data.get("preset", "default")
    visual = data.get("mainVisual")
    if preset == "config-preview" and isinstance(visual, dict):
        visual = {"initial": "diff", **visual}
    return {
        "visual_title": PRESETS[preset],
        "demo": '<span class="rpt-demo">Demo data</span>' if data.get("demo") else "",
        "title": esc(data.get("title", "Report")),
        "subtitle": esc(data.get("subtitle", "")),
        "generated_at": _generated_at(data),
        "source_scope": esc(data.get("sourceScope", data.get("scope", "—"))),
        "summary_cards": render_summary_cards(data.get("summaryCards", [])),
        "main_visual": render_component(visual),
        "findings": render_findings(data.get("findings", [])),
        "evidence": render_evidence(data.get("evidence")),
        "recommendations": render_recommendations(data.get("recommendations", [])),
        "verification": render_verification(data.get("verification")),
        "embedded_data_json": _embed_json(data) if embed_data else "",
    }


def fill_template(template: str, fields: dict) -> str:
    """Single-pass placeholder replacement; unknown placeholders are left intact."""
    def repl(match: re.Match) -> str:
        key = match.group(1)
        return fields[key] if key in fields else match.group(0)
    return _PLACEHOLDER_RE.sub(repl, template)


def load_template(path: Path | str = DEFAULT_TEMPLATE) -> str:
    return Path(path).read_text(encoding="utf-8")


def render_report(data: dict, template: str, *, allow_html=False, embed_data=False) -> str:
    """Render report ``data`` into a ``template`` string. Returns full HTML."""
    errors = validate_report(data, allow_html=allow_html)
    if errors:
        raise ReportValidationError("\n".join(errors))
    _reset_component_ids()
    fields = build_fields(data, embed_data=embed_data)

    def section(key, title, body):
        if not body:
            return ""
        return (f'<section class="rpt-section" data-section="{key}">'
                f'<h2 class="rpt-h2">{title}</h2>'
                f'<div class="rpt-section-body">{body}</div></section>')

    visual = section("visual", fields["visual_title"], fields["main_visual"])
    findings = section("findings", "Findings", fields["findings"])
    fields["overview"] = findings + visual if data.get("preset") == "repo-audit" else visual + findings
    fields["data_script"] = (
        '<script type="application/json" id="rpt-data">' + fields["embedded_data_json"] + '</script>'
        if embed_data else ""
    )
    return fill_template(template, fields)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Render a data-driven HTML report from JSON.",
    )
    parser.add_argument("data", help="Path to report JSON, or '-' for stdin.")
    parser.add_argument("-o", "--output", help="Output HTML path (default: stdout).")
    parser.add_argument(
        "-t", "--template", default=str(DEFAULT_TEMPLATE),
        help="Template HTML path (default: assets/base-report-template.html).",
    )
    parser.add_argument(
        "--validate", action="store_true",
        help="Compatibility flag. Validation is always enabled.",
    )
    parser.add_argument(
        "--validate-only", action="store_true",
        help="Validate report JSON and exit without rendering.",
    )
    parser.add_argument("--allow-html", action="store_true", help="Allow trusted raw HTML components")
    parser.add_argument("--embed-data", action="store_true", help="Include ALL input fields in the shared HTML")
    args = parser.parse_args(argv)

    try:
        raw = sys.stdin.read() if args.data == "-" else Path(args.data).read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeError) as e:
        parser.error(str(e))
    except json.JSONDecodeError as e:
        parser.error(f"invalid JSON in report data: {e}")

    if args.validate_only:
        errors = validate_report(data, allow_html=args.allow_html)
        if errors:
            parser.error("\n".join(errors))
        print("Report data is valid")
        return 0
    try:
        if args.output:
            out = Path(args.output)
            for source in [args.template] + ([] if args.data == "-" else [args.data]):
                if out.resolve() == Path(source).resolve() or (out.exists() and out.samefile(source)):
                    parser.error("output must differ from input and template")
        html_out = render_report(data, load_template(args.template),
                                 allow_html=args.allow_html, embed_data=args.embed_data)
        if args.output:
            size = out.write_bytes(html_out.encode("utf-8"))
            print(f"Wrote {size:,} bytes to {args.output}", file=sys.stderr)
        else:
            sys.stdout.write(html_out)
    except (OSError, UnicodeError, ReportValidationError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
