"""AI response splitting, pre-unmasking schema/token validation, unmasking, and DOCX rendering."""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from docx import Document
from docx.shared import Inches, Pt
from docxtpl import DocxTemplate

from src.paths import AppPaths, atomic_write_text
from src.sanitize import load_mapping
from src.template_schema import load_schema_for_type, validate_payload_against_schema

SAFE_PLACEHOLDERS: set[str] = {"[PERLU DIISI MANUAL]"}

ANALYSIS_HEADING_RE = re.compile(
    r"(?im)^#{1,6}\s*\[?\s*BAGIAN\s*1\s*:\s*ANALISA[^\n]*\n?"
)
PAYLOAD_HEADING_RE = re.compile(
    r"(?im)^#{1,6}\s*\[?\s*BAGIAN\s*2\s*:\s*PAYLOAD_JSON\s*\]?\s*$"
)
JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)

# Matches uppercase tokens like [ORG_01], [DATE_01_D-30], or damaged/spaced variants like [ORG 01], [FAKE_TOKEN]
RE_TOKEN_CANDIDATE = re.compile(r"\[([A-Z][A-Z0-9_ -]{2,})\](?!\()")

# Normalize lightweight Markdown/AI escapes around bracketed tokens, e.g. \[ORG\_01\] -> [ORG_01]
RE_ESCAPED_BRACKET_TOKEN = re.compile(
    r"(?:\\\\|\\)\[([A-Z][A-Z0-9_ \\-]{2,})(?:\\\\|\\)\]"
)
RE_ESCAPED_INNER_UNDERSCORE = re.compile(
    r"\[([A-Z][A-Z0-9_ -]*?(?:\\\\_|\\_)[A-Z0-9_ \\-]*)\]"
)


@dataclass(frozen=True)
class TokenIntegrityIssue:
    """An unknown or damaged uppercase token found before unmasking."""

    token: str
    locations: list[str]
    suggestions: list[str]


@dataclass
class ResponseValidationResult:
    """Result of splitting and validating an AI response before unmasking."""

    is_valid: bool
    analysis_markdown: str = ""
    raw_json_str: str = ""
    payload: dict[str, Any] | None = None
    schema_errors: list[str] = field(default_factory=list)
    token_issues: list[TokenIntegrityIssue] = field(default_factory=list)
    general_errors: list[str] = field(default_factory=list)
    mode: str = "STRUCTURED_TEMPLATE"


@dataclass
class RestorationOutput:
    """Final unmasked output artifacts produced by Layer 3."""

    doc_id: str
    analysis_md_path: Path
    draft_docx_path: Path
    unmasked_analysis_markdown: str
    unmasked_payload: dict[str, Any]


def normalize_token_escapes(text: str) -> str:
    """Unescape Markdown backslashes around uppercase tokens without breaking JSON escapes."""
    step1 = RE_ESCAPED_BRACKET_TOKEN.sub(
        lambda m: "[" + m.group(1).replace("\\\\_", "_").replace("\\_", "_") + "]",
        text,
    )
    step2 = RE_ESCAPED_INNER_UNDERSCORE.sub(
        lambda m: "[" + m.group(1).replace("\\\\_", "_").replace("\\_", "_") + "]",
        step1,
    )
    return step2


def _extract_last_balanced_json_object(text: str) -> tuple[str, int, int] | None:
    """Find the last balanced {...} JSON object slice in text as a fallback."""
    last_end = text.rfind("}")
    while last_end != -1:
        in_str = False
        escape = False
        # Scan backwards? Scanning forward up to last_end is safer for string escapes
        idx = 0
        candidate_spans: list[tuple[int, int]] = []
        stack: list[int] = []
        while idx <= last_end:
            ch = text[idx]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    stack.append(idx)
                elif ch == "}" and stack:
                    start = stack.pop()
                    if not stack:
                        candidate_spans.append((start, idx + 1))
            idx += 1

        for start, end in reversed(candidate_spans):
            snippet = text[start:end]
            try:
                parsed = json.loads(normalize_token_escapes(snippet))
                if isinstance(parsed, dict):
                    return snippet, start, end
            except json.JSONDecodeError:
                continue
        break
    return None


def split_ai_response(response_text: str) -> tuple[str, str]:
    """Split pasted AI response into (analysis_markdown, raw_json_str)."""
    text = response_text.strip()
    if not text:
        raise ValueError("Respons AI kosong. Tempelkan respons AI terlebih dahulu.")

    payload_match = PAYLOAD_HEADING_RE.search(text)
    if payload_match:
        analysis_raw = text[: payload_match.start()].strip()
        payload_section = text[payload_match.end() :].strip()
        fences = list(JSON_FENCE_RE.finditer(payload_section))
        if fences:
            raw_json = fences[-1].group(1).strip()
        else:
            balanced = _extract_last_balanced_json_object(payload_section)
            if balanced is None:
                raise ValueError(
                    "Bagian PAYLOAD_JSON ditemukan, tetapi tidak berisi blok kode ```json ... ``` atau objek JSON yang valid."
                )
            raw_json = balanced[0].strip()
    else:
        # Fallback: take the last fenced json block (or last valid JSON object block)
        fences = list(JSON_FENCE_RE.finditer(text))
        selected_fence: re.Match[str] | None = None
        for match in reversed(fences):
            candidate = normalize_token_escapes(match.group(1).strip())
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    selected_fence = match
                    break
            except json.JSONDecodeError:
                if selected_fence is None:
                    selected_fence = match
        if selected_fence is not None:
            raw_json = selected_fence.group(1).strip()
            analysis_raw = (text[: selected_fence.start()] + text[selected_fence.end() :]).strip()
        else:
            balanced = _extract_last_balanced_json_object(text)
            if balanced is None:
                raise ValueError(
                    "Blok Payload JSON tidak ditemukan pada respons AI. "
                    "Pastikan respons memuat blok kode ```json ... ```."
                )
            raw_json, start, end = balanced
            analysis_raw = (text[:start] + text[end:]).strip()

    analysis_clean = ANALYSIS_HEADING_RE.sub("", analysis_raw).strip()
    return analysis_clean, raw_json


def _looks_like_token_candidate(inner: str) -> bool:
    """Filter bracketed uppercase strings so ordinary prose brackets are not over-flagged."""
    if not inner or any(ch.islower() for ch in inner):
        return False
    # Single-letter or purely numeric markers like [A] or [1] are not matched by {2,} anyway.
    # Require either underscore, hyphen, digit, or multi-word all-caps placeholder.
    if "_" in inner or "-" in inner or any(ch.isdigit() for ch in inner):
        return True
    if " " in inner.strip():
        return True
    return len(inner.strip()) >= 4


def _suggest_repairs(bad_token: str, valid_tokens: list[str]) -> list[str]:
    if not valid_tokens:
        return []

    suggestions: list[str] = []
    # Heuristic 1: normalize missing zero-padding or spaces/hyphens, e.g. [ORG_1] / [ORG-01] / [ORG 01] -> [ORG_01]
    inner = bad_token.strip("[]").strip()
    normalized_try = re.sub(r"[\s-]+", "_", inner)
    padded_try = re.sub(r"_(\d)$", lambda m: f"_0{m.group(1)}", normalized_try)
    for cand in (f"[{normalized_try}]", f"[{padded_try}]"):
        if cand in valid_tokens and cand not in suggestions:
            suggestions.append(cand)

    # Heuristic 2: difflib similarity
    close = difflib.get_close_matches(bad_token, valid_tokens, n=3, cutoff=0.55)
    for cand in close:
        if cand not in suggestions:
            suggestions.append(cand)

    return suggestions[:3]


def _scan_tokens_in_text(text: str, location_label: str, found_map: dict[str, list[str]]) -> None:
    for match in RE_TOKEN_CANDIDATE.finditer(text):
        inner = match.group(1)
        if not _looks_like_token_candidate(inner):
            continue
        token = f"[{inner}]"
        found_map.setdefault(token, [])
        if location_label not in found_map[token]:
            found_map[token].append(location_label)


def _scan_tokens_in_payload(value: Any, path_prefix: str, found_map: dict[str, list[str]]) -> None:
    if isinstance(value, str):
        _scan_tokens_in_text(value, path_prefix, found_map)
    elif isinstance(value, list):
        for idx, item in enumerate(value, start=1):
            _scan_tokens_in_payload(item, f"{path_prefix}[{idx}]", found_map)
    elif isinstance(value, dict):
        for k, v in value.items():
            sub_path = f"{path_prefix}.{k}" if path_prefix else str(k)
            _scan_tokens_in_payload(v, sub_path, found_map)


def check_token_integrity(
    analysis_markdown: str,
    payload: dict[str, Any],
    mapping: dict[str, Any],
) -> list[TokenIntegrityIssue]:
    """Identify unknown or damaged uppercase tokens in analysis and parsed JSON payload."""
    valid_tokens = set(mapping.get("tokens", {}).keys())
    valid_token_list = sorted(valid_tokens)
    found_map: dict[str, list[str]] = {}

    _scan_tokens_in_text(analysis_markdown, "analisa", found_map)
    _scan_tokens_in_payload(payload, "json", found_map)

    issues: list[TokenIntegrityIssue] = []
    for token, locations in found_map.items():
        if token in valid_tokens or token in SAFE_PLACEHOLDERS:
            continue
        issues.append(
            TokenIntegrityIssue(
                token=token,
                locations=locations,
                suggestions=_suggest_repairs(token, valid_token_list),
            )
        )
    return issues


def detect_response_has_json_payload(
    response_text: str,
    *,
    expected_fields: set[str] | None = None,
) -> bool:
    """Return True if pasted AI response appears to include a structured JSON draft payload."""
    text = response_text.strip()
    if not text:
        return False
    if PAYLOAD_HEADING_RE.search(text):
        return True
    known_keys = {"nomor_dokumen", "judul", "tujuan", "pihak_pertama", "prosedur"}
    if expected_fields:
        known_keys = known_keys | {str(k) for k in expected_fields}
    for match in reversed(list(JSON_FENCE_RE.finditer(text))):
        candidate = normalize_token_escapes(match.group(1).strip())
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict) and any(k in parsed for k in known_keys):
                return True
        except json.JSONDecodeError:
            # Even broken JSON under a json fence was likely intended as a JSON payload
            if any(f'"{k}"' in candidate for k in known_keys):
                return True
    return False


def validate_ai_response(
    response_text: str,
    *,
    template_type: str = "SOP",
    paths: AppPaths,
    require_json_payload: bool = True,
) -> ResponseValidationResult:
    """Validate AI response (either structured JSON template mode or freeform managerial report mode)."""
    if not require_json_payload:
        text = response_text.strip()
        if not text:
            return ResponseValidationResult(
                is_valid=False,
                general_errors=["Respons AI kosong. Tempelkan respons analisa/evaluasi dari AI Agent terlebih dahulu."],
                mode="FREEFORM_REPORT",
            )
        analysis_clean = ANALYSIS_HEADING_RE.sub("", text).strip()
        analysis_norm = normalize_token_escapes(analysis_clean)
        mapping = load_mapping(paths.mapping_path)
        token_issues = check_token_integrity(analysis_norm, {}, mapping)
        return ResponseValidationResult(
            is_valid=(len(token_issues) == 0),
            analysis_markdown=analysis_norm,
            payload={},
            token_issues=token_issues,
            mode="FREEFORM_REPORT",
        )

    try:
        analysis_raw, json_raw = split_ai_response(response_text)
    except ValueError as exc:
        return ResponseValidationResult(is_valid=False, general_errors=[str(exc)])

    analysis_norm = normalize_token_escapes(analysis_raw)
    json_norm = normalize_token_escapes(json_raw)

    try:
        payload = json.loads(json_norm)
    except json.JSONDecodeError as exc:
        return ResponseValidationResult(
            is_valid=False,
            analysis_markdown=analysis_norm,
            raw_json_str=json_norm,
            general_errors=[
                f"Sintaks JSON dari respons AI tidak valid (baris {exc.lineno}, kolom {exc.colno}): {exc.msg}."
            ],
        )

    _, schema = load_schema_for_type(
        template_type,
        paths.templates_dir,
        custom_templates_dir=paths.custom_templates_dir,
    )
    schema_errors = validate_payload_against_schema(payload, schema)
    if schema_errors or not isinstance(payload, dict):
        return ResponseValidationResult(
            is_valid=False,
            analysis_markdown=analysis_norm,
            raw_json_str=json_norm,
            payload=payload if isinstance(payload, dict) else None,
            schema_errors=schema_errors,
        )

    mapping = load_mapping(paths.mapping_path)
    token_issues = check_token_integrity(analysis_norm, payload, mapping)

    return ResponseValidationResult(
        is_valid=(len(schema_errors) == 0 and len(token_issues) == 0),
        analysis_markdown=analysis_norm,
        raw_json_str=json_norm,
        payload=payload,
        schema_errors=schema_errors,
        token_issues=token_issues,
    )


def apply_token_replacements(text: str, replacements: dict[str, str]) -> str:
    """Apply 1-click token repair replacements across the pasted AI response text."""
    updated = normalize_token_escapes(text)
    for bad_token, good_token in replacements.items():
        if bad_token and good_token:
            updated = updated.replace(bad_token, good_token)
    return updated


def unmask_text(text: str, mapping: dict[str, Any]) -> str:
    """Replace all valid tokens in text with their canonical values in a single pass."""
    tokens_dict = mapping.get("tokens", {})
    if not tokens_dict:
        return text

    def _replace(match: re.Match[str]) -> str:
        candidate = f"[{match.group(1)}]"
        entry = tokens_dict.get(candidate)
        if entry is not None:
            return str(entry.get("canonical_value", candidate))
        return match.group(0)

    return RE_TOKEN_CANDIDATE.sub(_replace, text)


def unmask_payload(value: Any, mapping: dict[str, Any]) -> Any:
    """Recursively unmask strings inside a validated JSON payload structure."""
    if isinstance(value, str):
        return unmask_text(value, mapping)
    if isinstance(value, list):
        return [unmask_payload(item, mapping) for item in value]
    if isinstance(value, dict):
        return {k: unmask_payload(v, mapping) for k, v in value.items()}
    return value


def _sanitize_doc_id_filename(doc_id: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in doc_id.strip())
    return cleaned.strip("_") or "DOKUMEN"


def _xml_safe_context(value: Any) -> Any:
    """Prepare values for docxtpl rendering with autoescape=True (preserving newlines safely)."""
    if isinstance(value, str):
        return value.replace("\r\n", "\n").replace("\r", "\n")
    if isinstance(value, list):
        return [_xml_safe_context(item) for item in value]
    if isinstance(value, dict):
        return {k: _xml_safe_context(v) for k, v in value.items()}
    return value


_INLINE_BOLD_CODE_RE = re.compile(r"(\*\*[^*\n]+\*\*|`[^`\n]+`)")
_MD_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
_MD_BULLET_RE = re.compile(r"^\s*[-*+]\s+(.+?)\s*$")
_MD_NUMBERED_RE = re.compile(r"^\s*\d+[.)]\s+(.+?)\s*$")
_MD_TABLE_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")


def _append_formatted_runs(paragraph: Any, text: str) -> None:
    parts = _INLINE_BOLD_CODE_RE.split(text)
    for part in parts:
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            run.font.name = "Consolas"
        else:
            paragraph.add_run(part)


def _split_md_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    cells = [cell.replace("\\|", "|").replace("<br>", "\n").strip() for cell in stripped.split("|")]
    return cells


def _is_md_table_delimiter(line: str) -> bool:
    if "|" not in line:
        return False
    cells = _split_md_table_row(line)
    return bool(cells) and all(_MD_TABLE_SEP_CELL_RE.match(c.strip()) for c in cells if c.strip() != "") and any(
        c.strip() for c in cells
    )


def render_markdown_report_docx(
    markdown_text: str,
    output_path: Path | str,
    *,
    doc_id: str,
    report_title: str = "LAPORAN ANALISA, EVALUASI & KEPUTUSAN MANAJERIAL",
) -> Path:
    """Render an unmasked Markdown analysis/decision report (including tables) into a formatted Word .docx."""
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.85)
        section.right_margin = Inches(0.85)
        section.header.paragraphs[0].text = "LAPORAN EVALUASI & KEPUTUSAN MANAJERIAL — DOCSANITIZER AIRLOCK"

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)

    doc.add_heading(report_title, level=1)
    meta_tbl = doc.add_table(rows=2, cols=2)
    meta_tbl.style = "Table Grid"
    meta_tbl.rows[0].cells[0].paragraphs[0].add_run("Referensi Dokumen / Paket").bold = True
    meta_tbl.rows[0].cells[1].paragraphs[0].add_run(doc_id)
    meta_tbl.rows[1].cells[0].paragraphs[0].add_run("Tanggal Pembuatan Laporan").bold = True
    meta_tbl.rows[1].cells[1].paragraphs[0].add_run(date.today().isoformat())
    doc.add_paragraph()

    lines = markdown_text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    idx = 0
    in_code_block = False
    code_lines: list[str] = []

    while idx < len(lines):
        line = lines[idx]
        stripped = line.strip()

        if stripped.startswith("```"):
            if in_code_block:
                p = doc.add_paragraph()
                r = p.add_run("\n".join(code_lines))
                r.font.name = "Consolas"
                r.font.size = Pt(9.5)
                code_lines = []
                in_code_block = False
            else:
                in_code_block = True
            idx += 1
            continue

        if in_code_block:
            code_lines.append(line)
            idx += 1
            continue

        if not stripped or stripped in ("---", "***", "___"):
            idx += 1
            continue

        # Markdown Table detection
        if "|" in line and idx + 1 < len(lines) and _is_md_table_delimiter(lines[idx + 1]):
            header_cells = _split_md_table_row(line)
            col_count = max(1, len(header_cells))
            body_rows: list[list[str]] = []
            idx += 2
            while idx < len(lines) and "|" in lines[idx] and lines[idx].strip():
                row_cells = _split_md_table_row(lines[idx])
                while len(row_cells) < col_count:
                    row_cells.append("")
                body_rows.append(row_cells[:col_count])
                idx += 1

            word_tbl = doc.add_table(rows=1 + len(body_rows), cols=col_count)
            word_tbl.style = "Table Grid"
            for c_i, h_text in enumerate(header_cells[:col_count]):
                p_cell = word_tbl.rows[0].cells[c_i].paragraphs[0]
                run = p_cell.add_run(h_text.replace("**", ""))
                run.bold = True
                run.font.size = Pt(10)
            for r_i, b_row in enumerate(body_rows, start=1):
                for c_i, cell_val in enumerate(b_row):
                    p_cell = word_tbl.rows[r_i].cells[c_i].paragraphs[0]
                    _append_formatted_runs(p_cell, cell_val)
            doc.add_paragraph()
            continue

        heading_m = _MD_HEADING_RE.match(stripped)
        if heading_m:
            level = min(4, max(2, len(heading_m.group(1)) + 1))
            doc.add_heading(heading_m.group(2).replace("**", ""), level=level)
            idx += 1
            continue

        bullet_m = _MD_BULLET_RE.match(line)
        if bullet_m:
            p = doc.add_paragraph(style="List Bullet")
            _append_formatted_runs(p, bullet_m.group(1))
            idx += 1
            continue

        num_m = _MD_NUMBERED_RE.match(line)
        if num_m:
            p = doc.add_paragraph(style="List Number")
            _append_formatted_runs(p, num_m.group(1))
            idx += 1
            continue

        if stripped.startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.3)
            _append_formatted_runs(p, stripped.lstrip(">").strip())
            idx += 1
            continue

        p = doc.add_paragraph()
        _append_formatted_runs(p, stripped)
        idx += 1

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


def restore_and_render_outputs(
    response_text: str,
    *,
    doc_id: str,
    template_type: str = "SOP",
    paths: AppPaths,
    require_json_payload: bool = True,
) -> RestorationOutput:
    """Validate response, unmask tokens, and render output/*_analisa.md plus Word .docx."""
    validation = validate_ai_response(
        response_text,
        template_type=template_type,
        paths=paths,
        require_json_payload=require_json_payload,
    )
    if not validation.is_valid or validation.payload is None:
        details = validation.general_errors + validation.schema_errors
        if validation.token_issues:
            bad = ", ".join(issue.token for issue in validation.token_issues)
            details.append(f"Ditemukan token rusak/asing yang belum terdaftar: {bad}")
        raise ValueError(" | ".join(details) if details else "Validasi respons AI gagal.")

    mapping = load_mapping(paths.mapping_path)
    unmasked_analysis = unmask_text(validation.analysis_markdown, mapping)
    safe_id = _sanitize_doc_id_filename(doc_id)
    unmasked_doc_title = unmask_text(doc_id, mapping)

    analysis_out = paths.output_dir / f"{safe_id}_analisa.md"
    analysis_content = (
        f"# Hasil Analisa Dokumen: {unmasked_doc_title}\n\n"
        f"{unmasked_analysis.strip()}\n"
    )
    atomic_write_text(analysis_out, analysis_content, create_backup=False)

    if not require_json_payload:
        report_docx_out = paths.output_dir / f"{safe_id}_laporan_keputusan.docx"
        render_markdown_report_docx(
            unmasked_analysis,
            report_docx_out,
            doc_id=unmasked_doc_title,
        )
        return RestorationOutput(
            doc_id=doc_id,
            analysis_md_path=analysis_out,
            draft_docx_path=report_docx_out,
            unmasked_analysis_markdown=analysis_content,
            unmasked_payload={},
        )

    unmasked_payload = unmask_payload(validation.payload, mapping)
    docx_template_path, _ = load_schema_for_type(
        template_type,
        paths.templates_dir,
        custom_templates_dir=paths.custom_templates_dir,
    )
    doc_tpl = DocxTemplate(str(docx_template_path))
    doc_tpl.render(_xml_safe_context(unmasked_payload), autoescape=True)

    draft_docx_out = paths.output_dir / f"{safe_id}_draft.docx"
    draft_docx_out.parent.mkdir(parents=True, exist_ok=True)
    doc_tpl.save(str(draft_docx_out))

    return RestorationOutput(
        doc_id=doc_id,
        analysis_md_path=analysis_out,
        draft_docx_path=draft_docx_out,
        unmasked_analysis_markdown=analysis_content,
        unmasked_payload=unmasked_payload,
    )
