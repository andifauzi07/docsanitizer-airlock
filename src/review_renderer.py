"""HTML-safe pure-Python Markdown Review renderer for Tab 2 Gerbang Review."""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from src.paths import TOKEN_CATEGORIES
from src.sanitize import (
    RE_AMOUNT,
    RE_EMAIL,
    RE_FLOATING_NUMBER,
    RE_PHONE_LANDLINE,
    RE_PHONE_MOBILE,
    WarningItem,
)

REVIEW_HIGHLIGHT_OPTIONS: tuple[str, ...] = (
    "Token Tersensor",
    "Peringatan Angka",
    "Kandidat Perlu Cek",
)

# Color palette per token category (high-contrast pastel pills on white document card)
TOKEN_CATEGORY_STYLES: dict[str, tuple[str, str, str]] = {
    "ORG": ("#dbeafe", "#1e40af", "#93c5fd"),
    "PERSON": ("#ede9fe", "#5b21b6", "#c4b5fd"),
    "EMAIL": ("#cffafe", "#155e75", "#67e8f9"),
    "PHONE": ("#e0e7ff", "#3730a3", "#a5b4fc"),
    "NPWP": ("#fef3c7", "#92400e", "#fcd34d"),
    "NIK": ("#ffe4e6", "#9f1239", "#fda4af"),
    "BANK_ACCT": ("#ffedd5", "#9a3412", "#fdba74"),
    "AMOUNT": ("#d1fae5", "#065f46", "#6ee7b7"),
    "AMOUNT_WORDS": ("#ccfbf1", "#115e59", "#5eead4"),
    "DOC_REF": ("#e2e8f0", "#334155", "#94a3b8"),
    "DATE": ("#fae8ff", "#86198f", "#f0abfc"),
}

_ATX_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_HR_RE = re.compile(
    r"^ {0,3}(?:(\*[ \t]*){3,}|(-[ \t]*){3,}|(_[ \t]*){3,})$"
)
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})([^`]*)$")
_UL_RE = re.compile(r"^([ ]{0,7})([-*+])[ \t]+(.+)$")
_OL_RE = re.compile(r"^([ ]{0,7})(\d+)[.)][ \t]+(.+)$")
_BLOCKQUOTE_RE = re.compile(r"^ {0,3}>[ \t]?(.*)$")
_TABLE_ALIGN_CELL_RE = re.compile(r"^:?-{1,}:?$")

_INLINE_TOKEN_RE = re.compile(
    r"(`[^`]+`|\*\*(?:[^*\n]|(?<!\*)\*(?!\*))+?\*\*|\*(?!\s)[^*\n]+?(?<!\s)\*)"
)

_PRIORITY_TOKEN = 300
_PRIORITY_WARNING = 200
_PRIORITY_HINT = 100

RE_MASKED_TOKEN = re.compile(r"\[([A-Z]+(?:_[A-Z]+)*_\d+(?:_D-?\d+)?)\]")

# Conservative soft-hint regexes for missed sensitive candidates (case-sensitive prefixes/names)
RE_HINT_ORG = re.compile(
    r"\b(?:PT|CV|UD|PD|Firma|Yayasan|Koperasi)\b\.?[ \t]+[A-Z][A-Za-z0-9.&'-]*(?:[ \t]+[A-Z][A-Za-z0-9.&'-]*){0,4}"
)
RE_HINT_PERSON = re.compile(
    r"\b(?:Bapak|Ibu|Sdr\.?|Sdri\.?|Bp\.?|Ir\.?|Dr\.?|Drs\.?|Dra\.?|Prof\.?)(?=[ \t])[ \t]+[A-Z][A-Za-z'-]+(?:[ \t]+[A-Z][A-Za-z'-]+){0,2}"
)


@dataclass(frozen=True)
class _HighlightSpan:
    """Non-overlapping inline highlight span over plain literal text."""

    start: int
    end: int
    priority: int
    kind: str  # "TOKEN" | "WARNING" | "HINT"
    category: str = ""
    tooltip: str = ""


@dataclass
class ReviewRenderResult:
    """Rendered HTML fragment and highlight counters for Tab 2 review UI."""

    html: str
    token_count: int = 0
    warning_count: int = 0
    hint_count: int = 0
    search_match_count: int = 0
    token_counts_by_category: dict[str, int] = field(default_factory=dict)


@dataclass
class _RenderContext:
    """Mutable rendering context tracking active options and highlight counters."""

    mapping_tokens: dict[str, dict[str, Any]]
    warning_values: dict[str, str]
    use_fallback_floating_warnings: bool
    search_query: str
    highlight_tokens: bool
    highlight_warnings: bool
    highlight_hints: bool
    show_original_tooltip: bool
    ignore_lower: set[str]
    warning_pattern: re.Pattern[str] | None = None
    search_pattern: re.Pattern[str] | None = None
    token_count: int = 0
    warning_count: int = 0
    hint_count: int = 0
    search_match_count: int = 0
    token_counts_by_category: dict[str, int] = field(default_factory=dict)


def get_review_css() -> str:
    """Return scoped CSS for the Tab 2 Markdown Review container, badges, and legend."""
    cat_rules = "\n".join(
        f".airlock-cat-{cat} {{ background-color: {bg}; color: {fg}; border-color: {bd}; }}"
        for cat, (bg, fg, bd) in TOKEN_CATEGORY_STYLES.items()
    )
    return f"""<style>
.airlock-legend {{
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem 0.65rem;
  align-items: center;
  padding: 0.5rem 0.75rem;
  margin-bottom: 0.5rem;
  background-color: #f8fafc;
  color: #1e293b;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  font-size: 0.82rem;
}}
.airlock-legend-label {{
  font-weight: 600;
  color: #475569;
  margin-right: 0.25rem;
}}
.airlock-review-box {{
  max-height: 540px;
  overflow-y: auto;
  background-color: #ffffff;
  color: #0f172a;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  padding: 1rem 1.25rem;
  font-size: 0.94rem;
  line-height: 1.6;
}}
.airlock-review-box h1,
.airlock-review-box h2,
.airlock-review-box h3,
.airlock-review-box h4,
.airlock-review-box h5,
.airlock-review-box h6 {{
  color: #0f172a;
  margin: 0.85rem 0 0.4rem 0;
  line-height: 1.3;
  font-weight: 700;
}}
.airlock-review-box h1 {{ font-size: 1.35rem; border-bottom: 1px solid #e2e8f0; padding-bottom: 0.25rem; }}
.airlock-review-box h2 {{ font-size: 1.18rem; border-bottom: 1px solid #f1f5f9; padding-bottom: 0.2rem; }}
.airlock-review-box h3 {{ font-size: 1.05rem; }}
.airlock-review-box p {{ margin: 0.45rem 0; }}
.airlock-review-box ul,
.airlock-review-box ol {{ margin: 0.35rem 0 0.55rem 1.35rem; padding-left: 0.5rem; }}
.airlock-review-box li {{ margin: 0.2rem 0; }}
.airlock-review-box hr {{ border: none; border-top: 1px solid #cbd5e1; margin: 0.85rem 0; }}
.airlock-review-box blockquote {{
  border-left: 3px solid #94a3b8;
  margin: 0.5rem 0;
  padding: 0.2rem 0.75rem;
  color: #334155;
  background-color: #f8fafc;
}}
.airlock-review-box code {{
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.86em;
  background-color: #f1f5f9;
  color: #0f172a;
  padding: 0.08rem 0.3rem;
  border-radius: 4px;
}}
.airlock-review-box pre {{
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  padding: 0.65rem 0.85rem;
  overflow-x: auto;
  margin: 0.5rem 0;
}}
.airlock-review-box pre code {{
  background: transparent;
  padding: 0;
}}
.airlock-table-wrap {{
  overflow-x: auto;
  margin: 0.6rem 0;
}}
.airlock-review-box table {{
  border-collapse: collapse;
  width: 100%;
  font-size: 0.88rem;
}}
.airlock-review-box th,
.airlock-review-box td {{
  border: 1px solid #cbd5e1;
  padding: 0.4rem 0.55rem;
  text-align: left;
  vertical-align: top;
}}
.airlock-review-box th {{
  background-color: #f1f5f9;
  font-weight: 700;
  color: #0f172a;
}}
.airlock-review-box tr:nth-child(even) td {{
  background-color: #f8fafc;
}}
.airlock-badge {{
  display: inline-block;
  padding: 0.04rem 0.34rem;
  border-radius: 4px;
  border: 1px solid #cbd5e1;
  background-color: #f1f5f9;
  color: #1e293b;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.85em;
  font-weight: 600;
  cursor: help;
}}
{cat_rules}
mark.airlock-warn {{
  background-color: #fef08a;
  color: #991b1b;
  border: 1px solid #ef4444;
  border-radius: 3px;
  padding: 0.02rem 0.28rem;
  font-weight: 700;
}}
mark.airlock-warn::before {{
  content: "⚠ ";
}}
.airlock-hint {{
  border-bottom: 2px dotted #d97706;
  background-color: #fffbeb;
  color: #78350f;
  border-radius: 2px;
  padding: 0 0.14rem;
  cursor: help;
}}
mark.airlock-search {{
  background-color: #fde047;
  color: #111827;
  border-radius: 2px;
  padding: 0 0.1rem;
  box-shadow: 0 0 0 1px #ca8a04;
}}
.airlock-empty {{
  color: #64748b;
  font-style: italic;
}}
</style>"""


def render_review_legend_html() -> str:
    """Return an HTML legend explaining category badges, warnings, soft-hints, and search."""
    parts = [
        '<div class="airlock-legend">',
        '<span class="airlock-legend-label">Legenda Sorotan:</span>',
        '<span class="airlock-badge airlock-cat-ORG">ORG</span>',
        '<span class="airlock-badge airlock-cat-PERSON">PERSON</span>',
        '<span class="airlock-badge airlock-cat-EMAIL">EMAIL</span>',
        '<span class="airlock-badge airlock-cat-PHONE">PHONE</span>',
        '<span class="airlock-badge airlock-cat-NIK">NIK</span>',
        '<span class="airlock-badge airlock-cat-NPWP">NPWP</span>',
        '<span class="airlock-badge airlock-cat-BANK_ACCT">BANK_ACCT</span>',
        '<span class="airlock-badge airlock-cat-AMOUNT">AMOUNT</span>',
        '<span class="airlock-badge airlock-cat-DOC_REF">DOC_REF</span>',
        '<span class="airlock-badge airlock-cat-DATE">DATE</span>',
        '<mark class="airlock-warn">Peringatan Angka</mark>',
        '<span class="airlock-hint">Kandidat Perlu Cek</span>',
        '<mark class="airlock-search">Hasil Cari</mark>',
        "</div>",
    ]
    return "".join(parts)


def _split_table_row(line: str) -> list[str]:
    """Split a GFM pipe table row into unescaped cell strings without splitting inline code."""
    stripped = line.strip()
    cells: list[str] = []
    current: list[str] = []
    in_code = False
    i = 0
    n = len(stripped)
    while i < n:
        ch = stripped[i]
        if ch == "\\" and i + 1 < n and stripped[i + 1] == "|":
            current.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            current.append(ch)
            i += 1
            continue
        if ch == "|" and not in_code:
            cells.append("".join(current).strip())
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    cells.append("".join(current).strip())

    if stripped.startswith("|") and cells:
        cells = cells[1:]
    if len(stripped) > 1 and stripped.endswith("|") and not stripped.endswith("\\|") and cells:
        cells = cells[:-1]
    return cells


def _parse_table_delimiter_row(line: str) -> list[str] | None:
    """Parse a GFM table delimiter row (e.g. `| --- | :---: |`), returning alignments or None."""
    if "|" not in line:
        return None
    cells = _split_table_row(line)
    if not cells:
        return None
    stripped = line.strip()
    if len(cells) == 1 and not (stripped.startswith("|") and stripped.endswith("|")):
        return None
    alignments: list[str] = []
    for cell in cells:
        compact = cell.replace(" ", "")
        if not _TABLE_ALIGN_CELL_RE.match(compact):
            return None
        if compact.startswith(":") and compact.endswith(":"):
            alignments.append("center")
        elif compact.endswith(":"):
            alignments.append("right")
        else:
            alignments.append("left")
    return alignments


def _extract_token_category(
    full_token: str,
    inner: str,
    mapping_tokens: dict[str, dict[str, Any]],
) -> str | None:
    """Return official token category from mapping.json or token name prefix."""
    entry = mapping_tokens.get(full_token)
    if isinstance(entry, dict):
        cat = str(entry.get("category", "")).strip().upper()
        if cat:
            return cat
    inferred = re.sub(r"_\d+(?:_D-?\d+)?$", "", inner)
    if inferred in TOKEN_CATEGORIES:
        return inferred
    return None


def _collect_token_spans(text: str, ctx: _RenderContext) -> list[_HighlightSpan]:
    """Collect masked token spans such as [ORG_01] or [DATE_01_D-30]."""
    spans: list[_HighlightSpan] = []
    for match in RE_MASKED_TOKEN.finditer(text):
        full_token = match.group(0)
        inner = match.group(1)
        cat = _extract_token_category(full_token, inner, ctx.mapping_tokens)
        if not cat:
            continue
        entry = ctx.mapping_tokens.get(full_token) or {}
        canonical = str(entry.get("canonical_value", "")).strip() if isinstance(entry, dict) else ""
        if ctx.show_original_tooltip and canonical:
            tooltip = f"Kategori: {cat} | Nilai asli: {canonical}"
        else:
            tooltip = f"Kategori: {cat}"
        spans.append(
            _HighlightSpan(
                start=match.start(),
                end=match.end(),
                priority=_PRIORITY_TOKEN,
                kind="TOKEN",
                category=cat,
                tooltip=tooltip,
            )
        )
    return spans


def _collect_warning_spans(text: str, ctx: _RenderContext) -> list[_HighlightSpan]:
    """Collect active 10-16 digit WarningItem spans (or fallback unanchored numbers)."""
    if not ctx.highlight_warnings:
        return []
    spans: list[_HighlightSpan] = []
    if ctx.warning_pattern is not None:
        for match in ctx.warning_pattern.finditer(text):
            val = match.group(1)
            reason = ctx.warning_values.get(val, "Angka 10–16 digit tanpa label konteks")
            spans.append(
                _HighlightSpan(
                    start=match.start(1),
                    end=match.end(1),
                    priority=_PRIORITY_WARNING,
                    kind="WARNING",
                    tooltip=f"Peringatan: {reason}",
                )
            )
    elif ctx.use_fallback_floating_warnings:
        for match in RE_FLOATING_NUMBER.finditer(text):
            val = match.group(0)
            if val.lower() in ctx.ignore_lower:
                continue
            spans.append(
                _HighlightSpan(
                    start=match.start(),
                    end=match.end(),
                    priority=_PRIORITY_WARNING,
                    kind="WARNING",
                    tooltip="Peringatan: Angka 10–16 digit tanpa label konteks",
                )
            )
    return spans


def _collect_hint_spans(text: str, ctx: _RenderContext) -> list[_HighlightSpan]:
    """Collect conservative soft-hint spans for potential unmasked sensitive entities."""
    if not ctx.highlight_hints:
        return []
    spans: list[_HighlightSpan] = []

    hint_sources: tuple[tuple[re.Pattern[str], str], ...] = (
        (RE_HINT_ORG, "Kandidat badan usaha/lembaga belum tersensor (perlu cek)"),
        (RE_HINT_PERSON, "Kandidat nama/sapaan orang belum tersensor (perlu cek)"),
        (RE_EMAIL, "Kandidat alamat email belum tersensor (perlu cek)"),
        (RE_PHONE_MOBILE, "Kandidat nomor telepon belum tersensor (perlu cek)"),
        (RE_PHONE_LANDLINE, "Kandidat nomor telepon belum tersensor (perlu cek)"),
        (RE_AMOUNT, "Kandidat nominal uang belum tersensor (perlu cek)"),
    )
    for pattern, reason in hint_sources:
        for match in pattern.finditer(text):
            raw = match.group(0)
            if raw.strip().lower() in ctx.ignore_lower:
                continue
            spans.append(
                _HighlightSpan(
                    start=match.start(),
                    end=match.end(),
                    priority=_PRIORITY_HINT,
                    kind="HINT",
                    tooltip=reason,
                )
            )
    return spans


def _resolve_non_overlapping_spans(candidates: list[_HighlightSpan]) -> list[_HighlightSpan]:
    """Resolve overlapping candidate spans by (priority DESC, length DESC, start ASC)."""
    ordered = sorted(
        candidates,
        key=lambda sp: (-sp.priority, -(sp.end - sp.start), sp.start),
    )
    accepted: list[_HighlightSpan] = []
    for cand in ordered:
        if cand.end <= cand.start:
            continue
        if any(not (cand.end <= ex.start or cand.start >= ex.end) for ex in accepted):
            continue
        accepted.append(cand)
    accepted.sort(key=lambda sp: sp.start)
    return accepted


def _render_plain_segment(text: str, ctx: _RenderContext) -> str:
    """HTML-escape plain text segment and highlight case-insensitive search matches."""
    if not text:
        return ""
    if ctx.search_pattern is None:
        return html.escape(text, quote=True)

    out: list[str] = []
    cursor = 0
    for match in ctx.search_pattern.finditer(text):
        if match.start() > cursor:
            out.append(html.escape(text[cursor:match.start()], quote=True))
        ctx.search_match_count += 1
        out.append(
            f'<mark class="airlock-search">{html.escape(match.group(0), quote=True)}</mark>'
        )
        cursor = match.end()
    if cursor < len(text):
        out.append(html.escape(text[cursor:], quote=True))
    return "".join(out)


def _render_literal_with_highlights(text: str, ctx: _RenderContext) -> str:
    """Scan non-overlapping spans and render HTML-safe badges, warnings, hints, and search."""
    if not text:
        return ""
    candidates = _collect_token_spans(text, ctx)
    candidates.extend(_collect_warning_spans(text, ctx))
    candidates.extend(_collect_hint_spans(text, ctx))
    accepted = _resolve_non_overlapping_spans(candidates)
    if not accepted:
        return _render_plain_segment(text, ctx)

    out: list[str] = []
    cursor = 0
    for span in accepted:
        if span.start > cursor:
            out.append(_render_plain_segment(text[cursor:span.start], ctx))
        raw_chunk = text[span.start:span.end]
        inner_html = _render_plain_segment(raw_chunk, ctx)
        safe_title = html.escape(span.tooltip, quote=True)
        if span.kind == "TOKEN":
            if ctx.highlight_tokens:
                safe_cat = re.sub(r"[^A-Z0-9_]", "_", span.category)
                ctx.token_count += 1
                ctx.token_counts_by_category[span.category] = (
                    ctx.token_counts_by_category.get(span.category, 0) + 1
                )
                out.append(
                    f'<span class="airlock-badge airlock-cat-{safe_cat}" title="{safe_title}">'
                    f"{inner_html}</span>"
                )
            else:
                out.append(inner_html)
        elif span.kind == "WARNING":
            ctx.warning_count += 1
            out.append(
                f'<mark class="airlock-warn" title="{safe_title}">{inner_html}</mark>'
            )
        elif span.kind == "HINT":
            ctx.hint_count += 1
            out.append(
                f'<span class="airlock-hint" title="{safe_title}">{inner_html}</span>'
            )
        else:
            out.append(inner_html)
        cursor = span.end
    if cursor < len(text):
        out.append(_render_plain_segment(text[cursor:], ctx))
    return "".join(out)


def _render_inline_markdown(text: str, ctx: _RenderContext) -> str:
    """Render inline Markdown (`code`, **bold**, *italic*) with HTML-safe highlights."""
    if not text:
        return ""
    out: list[str] = []
    cursor = 0
    for match in _INLINE_TOKEN_RE.finditer(text):
        if match.start() > cursor:
            out.append(_render_literal_with_highlights(text[cursor:match.start()], ctx))
        token = match.group(0)
        if token.startswith("`") and token.endswith("`") and len(token) >= 2:
            inner = token[1:-1]
            out.append(f"<code>{_render_literal_with_highlights(inner, ctx)}</code>")
        elif token.startswith("**") and token.endswith("**") and len(token) >= 4:
            inner = token[2:-2]
            out.append(f"<strong>{_render_inline_markdown(inner, ctx)}</strong>")
        elif token.startswith("*") and token.endswith("*") and len(token) >= 2:
            inner = token[1:-1]
            out.append(f"<em>{_render_inline_markdown(inner, ctx)}</em>")
        else:
            out.append(_render_literal_with_highlights(token, ctx))
        cursor = match.end()
    if cursor < len(text):
        out.append(_render_literal_with_highlights(text[cursor:], ctx))
    return "".join(out)


def _split_cell_line_breaks(cell_text: str) -> list[str]:
    """Split extractor-inserted `<br>` outside inline code backticks into lines."""
    parts: list[str] = []
    current: list[str] = []
    in_code = False
    i = 0
    n = len(cell_text)
    br_re = re.compile(r"<br\s*/?>", re.IGNORECASE)
    while i < n:
        ch = cell_text[i]
        if ch == "`":
            in_code = not in_code
            current.append(ch)
            i += 1
            continue
        if not in_code and ch == "<":
            m = br_re.match(cell_text, i)
            if m:
                parts.append("".join(current).strip())
                current = []
                i = m.end()
                continue
        current.append(ch)
        i += 1
    parts.append("".join(current).strip())
    return parts


def _render_table_cell(cell_text: str, ctx: _RenderContext) -> str:
    """Render a GFM table cell supporting inline formatting and extractor `<br>` breaks."""
    if not cell_text:
        return ""
    lines = _split_cell_line_breaks(cell_text)
    return "<br />".join(_render_inline_markdown(part, ctx) for part in lines)


def _is_block_starter(lines: list[str], idx: int) -> bool:
    """Return True if line at idx begins a non-paragraph Markdown block."""
    line = lines[idx]
    if not line.strip():
        return True
    if _HR_RE.match(line):
        return True
    if _ATX_HEADING_RE.match(line):
        return True
    if _FENCE_OPEN_RE.match(line):
        return True
    if _UL_RE.match(line) or _OL_RE.match(line):
        return True
    if _BLOCKQUOTE_RE.match(line):
        return True
    if "|" in line and idx + 1 < len(lines) and _parse_table_delimiter_row(lines[idx + 1]) is not None:
        return True
    return False


def _render_list_block(lines: list[str], start_idx: int, ctx: _RenderContext) -> tuple[str, int]:
    """Parse consecutive unordered/ordered list lines (including valid HTML nesting)."""
    # Each frame: [tag ("ul"|"ol"), indent_len, has_open_li]
    stack: list[list[Any]] = []
    out: list[str] = []
    idx = start_idx

    def close_top() -> None:
        tag, _, has_li = stack.pop()
        if has_li:
            out.append("</li>")
        out.append(f"</{tag}>")

    while idx < len(lines):
        line = lines[idx]
        ul_m = _UL_RE.match(line)
        ol_m = _OL_RE.match(line)
        if not ul_m and not ol_m:
            break

        if ul_m:
            indent = len(ul_m.group(1))
            tag = "ul"
            start_attr = ""
            content = ul_m.group(3).strip()
        else:
            assert ol_m is not None
            indent = len(ol_m.group(1))
            tag = "ol"
            num = int(ol_m.group(2))
            start_attr = f' start="{num}"' if num != 1 else ""
            content = ol_m.group(3).strip()

        while stack and indent < stack[-1][1]:
            close_top()

        if stack and indent == stack[-1][1] and stack[-1][0] != tag:
            close_top()

        if not stack or indent > stack[-1][1]:
            stack.append([tag, indent, False])
            out.append(f"<{tag}{start_attr}>")
        elif stack[-1][2]:
            out.append("</li>")
            stack[-1][2] = False

        out.append(f"<li>{_render_inline_markdown(content, ctx)}")
        stack[-1][2] = True
        idx += 1

    while stack:
        close_top()

    return "".join(out), idx


def _render_table_block(lines: list[str], start_idx: int, ctx: _RenderContext) -> tuple[str, int]:
    """Parse a GFM pipe table starting at start_idx into an HTML table."""
    header_cells = _split_table_row(lines[start_idx])
    alignments = _parse_table_delimiter_row(lines[start_idx + 1]) or ["left"] * len(header_cells)
    body_rows: list[list[str]] = []

    idx = start_idx + 2
    while idx < len(lines):
        line = lines[idx]
        if not line.strip() or "|" not in line:
            break
        if _ATX_HEADING_RE.match(line) or _FENCE_OPEN_RE.match(line):
            break
        body_rows.append(_split_table_row(line))
        idx += 1

    col_count = max(
        len(header_cells),
        len(alignments),
        max((len(row) for row in body_rows), default=0),
    )
    padded_headers = header_cells + [""] * (col_count - len(header_cells))
    padded_aligns = alignments + ["left"] * (col_count - len(alignments))

    out: list[str] = ['<div class="airlock-table-wrap"><table><thead><tr>']
    for col_idx, h_cell in enumerate(padded_headers):
        align = padded_aligns[col_idx]
        align_attr = f' style="text-align:{align};"' if align != "left" else ""
        out.append(f"<th{align_attr}>{_render_table_cell(h_cell, ctx)}</th>")
    out.append("</tr></thead>")

    if body_rows:
        out.append("<tbody>")
        for row in body_rows:
            padded_row = row + [""] * (col_count - len(row))
            out.append("<tr>")
            for col_idx, cell in enumerate(padded_row):
                align = padded_aligns[col_idx]
                align_attr = f' style="text-align:{align};"' if align != "left" else ""
                out.append(f"<td{align_attr}>{_render_table_cell(cell, ctx)}</td>")
            out.append("</tr>")
        out.append("</tbody>")

    out.append("</table></div>")
    return "".join(out), idx


def _render_fenced_code_block(lines: list[str], start_idx: int, ctx: _RenderContext) -> tuple[str, int]:
    """Parse a fenced code block (``` or ~~~), escaping content and preserving newlines."""
    open_match = _FENCE_OPEN_RE.match(lines[start_idx])
    assert open_match is not None
    fence_char = open_match.group(1)[0]
    fence_len = len(open_match.group(1))
    lang = open_match.group(2).strip().split()[0] if open_match.group(2).strip() else ""
    close_re = re.compile(rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$")

    code_lines: list[str] = []
    idx = start_idx + 1
    while idx < len(lines):
        if close_re.match(lines[idx]):
            idx += 1
            break
        code_lines.append(_render_literal_with_highlights(lines[idx], ctx))
        idx += 1

    # Join lines with HTML entity &#10; so blank lines inside <pre> never create `\n\n`
    # that would terminate Streamlit/CommonMark HTML block parsing.
    joined_code = "&#10;".join(code_lines)
    lang_attr = f' data-lang="{html.escape(lang, quote=True)}"' if lang else ""
    return f"<pre><code{lang_attr}>{joined_code}</code></pre>", idx


def _render_markdown_blocks(markdown_text: str, ctx: _RenderContext) -> str:
    """Convert Markdown text into compact HTML blocks without blank lines."""
    lines = markdown_text.splitlines()
    blocks: list[str] = []
    idx = 0
    total = len(lines)

    while idx < total:
        line = lines[idx]
        if not line.strip():
            idx += 1
            continue

        if _HR_RE.match(line):
            blocks.append("<hr />")
            idx += 1
            continue

        heading_match = _ATX_HEADING_RE.match(line)
        if heading_match:
            level = len(heading_match.group(1))
            heading_text = (heading_match.group(2) or "").strip()
            blocks.append(f"<h{level}>{_render_inline_markdown(heading_text, ctx)}</h{level}>")
            idx += 1
            continue

        if _FENCE_OPEN_RE.match(line):
            html_block, idx = _render_fenced_code_block(lines, idx, ctx)
            blocks.append(html_block)
            continue

        if "|" in line and idx + 1 < total and _parse_table_delimiter_row(lines[idx + 1]) is not None:
            html_block, idx = _render_table_block(lines, idx, ctx)
            blocks.append(html_block)
            continue

        if _UL_RE.match(line) or _OL_RE.match(line):
            html_block, idx = _render_list_block(lines, idx, ctx)
            blocks.append(html_block)
            continue

        if _BLOCKQUOTE_RE.match(line):
            quote_lines: list[str] = []
            while idx < total:
                q_m = _BLOCKQUOTE_RE.match(lines[idx])
                if not q_m:
                    break
                quote_lines.append(q_m.group(1).strip())
                idx += 1
            inner_html = "<br />".join(_render_inline_markdown(ql, ctx) for ql in quote_lines)
            blocks.append(f"<blockquote><p>{inner_html}</p></blockquote>")
            continue

        # Paragraph: collect consecutive lines until blank line or next block starter
        para_lines: list[str] = []
        while idx < total and not _is_block_starter(lines, idx):
            para_lines.append(lines[idx].strip())
            idx += 1
        if para_lines:
            joined_para = " ".join(para_lines)
            blocks.append(f"<p>{_render_inline_markdown(joined_para, ctx)}</p>")
        else:
            # Safety advance if a line wasn't claimed above
            blocks.append(f"<p>{_render_inline_markdown(line.strip(), ctx)}</p>")
            idx += 1

    if not blocks:
        return '<div class="airlock-review-box"><p class="airlock-empty">Tidak ada konten untuk ditampilkan.</p></div>'
    return '<div class="airlock-review-box">' + "\n".join(blocks) + "</div>"


def render_review_markdown(
    markdown_text: str,
    *,
    mapping: dict[str, Any] | None = None,
    warnings: Sequence[WarningItem] | None = None,
    search_query: str = "",
    highlight_tokens: bool = True,
    highlight_warnings: bool = True,
    highlight_hints: bool = True,
    show_original_tooltip: bool = True,
    ignore_terms: Iterable[str] | None = None,
) -> ReviewRenderResult:
    """Render clean sanitized Markdown to HTML-safe review markup with highlight counters."""
    mapping_tokens: dict[str, dict[str, Any]] = {}
    if mapping and isinstance(mapping.get("tokens"), dict):
        mapping_tokens = mapping["tokens"]

    warning_values: dict[str, str] = {}
    if warnings is not None:
        for w in warnings:
            val = str(getattr(w, "value", "")).strip()
            if val and val not in warning_values:
                warning_values[val] = str(
                    getattr(w, "reason", "Angka 10–16 digit tanpa label konteks")
                )

    ignore_lower = {
        str(item).strip().lower() for item in (ignore_terms or []) if str(item).strip()
    }

    clean_query = search_query.strip()
    search_pattern = re.compile(re.escape(clean_query), re.IGNORECASE) if clean_query else None
    warning_pattern: re.Pattern[str] | None = None
    if warning_values:
        sorted_vals = sorted(warning_values.keys(), key=len, reverse=True)
        warning_pattern = re.compile(
            r"(?<!\d)(" + "|".join(re.escape(val) for val in sorted_vals) + r")(?!\d)"
        )

    ctx = _RenderContext(
        mapping_tokens=mapping_tokens,
        warning_values=warning_values,
        use_fallback_floating_warnings=(warnings is None),
        search_query=clean_query,
        highlight_tokens=highlight_tokens,
        highlight_warnings=highlight_warnings,
        highlight_hints=highlight_hints,
        show_original_tooltip=show_original_tooltip,
        ignore_lower=ignore_lower,
        warning_pattern=warning_pattern,
        search_pattern=search_pattern,
    )

    rendered_html = _render_markdown_blocks(markdown_text or "", ctx)
    return ReviewRenderResult(
        html=rendered_html,
        token_count=ctx.token_count,
        warning_count=ctx.warning_count,
        hint_count=ctx.hint_count,
        search_match_count=ctx.search_match_count,
        token_counts_by_category=dict(sorted(ctx.token_counts_by_category.items())),
    )


@dataclass(frozen=True)
class DetectedCandidate:
    """An unmasked candidate entity (organization or person) surfaced for 1-click masking."""

    value: str
    suggested_category: str  # "ORG" or "PERSON"
    suggested_aliases: tuple[str, ...] = ()


def extract_sensitive_candidates(
    markdown_text: str,
    *,
    ignore_terms: Iterable[str] | None = None,
) -> list[DetectedCandidate]:
    """Extract unique unmasked PT/CV/Yayasan and Bapak/Ibu/Sdr. candidate entities for 1-click masking."""
    ignore_lower = {
        str(item).strip().lower() for item in (ignore_terms or []) if str(item).strip()
    }
    seen_lower: set[str] = set()
    candidates: list[DetectedCandidate] = []

    for match in RE_HINT_ORG.finditer(markdown_text or ""):
        val = " ".join(match.group(0).split()).strip(".,;:)")
        if len(val) < 5 or val.lower() in ignore_lower or val.lower() in seen_lower:
            continue
        seen_lower.add(val.lower())
        # Suggest bare company body without PT/CV prefix as alias
        bare = re.sub(r"^(?:PT|CV|UD|PD|Firma|Yayasan|Koperasi)\.?\s+", "", val, flags=re.IGNORECASE).strip()
        aliases = (bare,) if bare and bare.lower() != val.lower() and len(bare) >= 5 else ()
        candidates.append(DetectedCandidate(value=val, suggested_category="ORG", suggested_aliases=aliases))

    for match in RE_HINT_PERSON.finditer(markdown_text or ""):
        val = " ".join(match.group(0).split()).strip(".,;:)")
        if len(val) < 5 or val.lower() in ignore_lower or val.lower() in seen_lower:
            continue
        seen_lower.add(val.lower())
        bare = re.sub(
            r"^(?:Bapak|Ibu|Sdr\.?|Sdri\.?|Bp\.?|Ir\.?|Dr\.?|Drs\.?|Dra\.?|Prof\.?)\s+",
            "",
            val,
            flags=re.IGNORECASE,
        ).strip()
        canonical = bare if len(bare) >= 3 else val
        aliases_list = [val] if canonical != val else []
        if canonical.lower() in ignore_lower or canonical.lower() in seen_lower:
            if canonical != val:
                continue
        seen_lower.add(canonical.lower())
        candidates.append(
            DetectedCandidate(
                value=canonical,
                suggested_category="PERSON",
                suggested_aliases=tuple(aliases_list),
            )
        )

    return candidates
