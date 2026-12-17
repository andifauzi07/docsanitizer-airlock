"""Structured document extraction for digital .docx and .pdf files."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf
from docx import Document
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph


class ExtractionError(Exception):
    """Base error for document extraction failures."""


class ScannedPdfError(ExtractionError):
    """Raised when an uploaded PDF appears to be an image scan without extractable text."""


@dataclass
class ExtractionResult:
    """Extracted structured Markdown and diagnostics from a document."""

    markdown: str
    source_format: str
    page_count: int
    char_count: int
    table_count: int
    deduplicated_headers_count: int = 0
    warnings: list[str] = field(default_factory=list)


def _clean_cell_text(text: str) -> str:
    """Normalize table cell text so it fits safely on a single Markdown table row."""
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    joined = " <br> ".join(lines)
    return joined.replace("|", "\\|").strip()


def _rows_to_markdown_table(rows: list[list[str]]) -> str:
    """Convert a 2D list of string cells into a GitHub-flavored Markdown table."""
    if not rows:
        return ""
    col_count = max((len(r) for r in rows), default=0)
    if col_count == 0:
        return ""

    normalized_rows: list[list[str]] = []
    for row in rows:
        padded = [_clean_cell_text(cell or "") for cell in row]
        while len(padded) < col_count:
            padded.append("")
        normalized_rows.append(padded)

    # Skip tables where every single cell is empty
    if not any(any(cell for cell in row) for row in normalized_rows):
        return ""

    # Drop columns that are completely empty across all rows (common in PDF find_tables)
    keep_cols = [
        col_idx
        for col_idx in range(col_count)
        if any(row[col_idx] != "" for row in normalized_rows)
    ]
    if not keep_cols:
        return ""
    normalized_rows = [[row[col_idx] for col_idx in keep_cols] for row in normalized_rows]
    col_count = len(keep_cols)

    header = normalized_rows[0]
    separator = ["---"] * col_count
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separator) + " |",
    ]
    for body_row in normalized_rows[1:]:
        lines.append("| " + " | ".join(body_row) + " |")
    return "\n".join(lines)


def _docx_table_to_rows(table: Table) -> list[list[str]]:
    """Extract cell text from a python-docx Table, handling horizontal cell merges."""
    rows: list[list[str]] = []
    for row in table.rows:
        row_cells: list[str] = []
        last_tc = None
        for cell in row.cells:
            if cell._tc is last_tc:
                # Horizontal merge repeats the same underlying <w:tc> element
                row_cells.append("")
            else:
                row_cells.append(cell.text.strip())
                last_tc = cell._tc
        rows.append(row_cells)
    return rows


def _format_docx_paragraph(paragraph: Paragraph) -> str:
    """Format a python-docx Paragraph as Markdown preserving headings and lists."""
    text = paragraph.text.strip()
    if not text:
        return ""

    style_name = (paragraph.style.name or "").strip() if paragraph.style else ""
    lower_style = style_name.lower()

    if lower_style == "title":
        return f"# {text}"
    if lower_style.startswith("heading"):
        match = re.search(r"(\d+)", lower_style)
        level = int(match.group(1)) if match else 1
        level = max(1, min(6, level))
        return f"{'#' * level} {text}"

    # Preserve bullet list items unless already prefixed
    p_pr = paragraph._p.pPr
    has_num_pr = p_pr is not None and p_pr.numPr is not None
    if "bullet" in lower_style and not text.startswith(("-", "*", "•")):
        return f"- {text}"
    if has_num_pr and not re.match(r"^(?:[-*•]|\d+[.)]|[a-zA-Z][.)])\s+", text):
        if "list number" in lower_style:
            return f"1. {text}"
        if "list" in lower_style:
            return f"- {text}"

    return text


def _extract_docx_first_page_header(doc: Document) -> tuple[list[str], int]:
    """Extract first-page header paragraphs and tables once from section 0."""
    if not doc.sections:
        return [], 0

    section = doc.sections[0]
    header = section.first_page_header if section.different_first_page_header_footer else section.header
    if header is None:
        return [], 0

    # If first_page_header is empty when different_first_page_header_footer is on, fall back to primary header
    has_content = any(p.text.strip() for p in header.paragraphs) or bool(header.tables)
    if not has_content and section.different_first_page_header_footer:
        header = section.header

    parts: list[str] = []
    table_count = 0
    for child in header._element:
        if isinstance(child, CT_P):
            para = Paragraph(child, header)
            formatted = _format_docx_paragraph(para)
            if formatted:
                parts.append(formatted)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, header)
            md_tbl = _rows_to_markdown_table(_docx_table_to_rows(tbl))
            if md_tbl:
                parts.append(md_tbl)
                table_count += 1

    return parts, table_count


def extract_docx(file_path: Path | str) -> ExtractionResult:
    """Extract structured Markdown from a .docx file including body tables and first-page header."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File DOCX tidak ditemukan: {path}")

    doc = Document(str(path))
    sections_md: list[str] = []
    table_count = 0

    header_parts, header_tables = _extract_docx_first_page_header(doc)
    table_count += header_tables
    if header_parts:
        sections_md.append("## Header Dokumen (Halaman 1)")
        sections_md.extend(header_parts)

    body_parts: list[str] = []
    for child in doc.element.body:
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            formatted = _format_docx_paragraph(para)
            if formatted:
                body_parts.append(formatted)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            md_tbl = _rows_to_markdown_table(_docx_table_to_rows(tbl))
            if md_tbl:
                body_parts.append(md_tbl)
                table_count += 1

    sections_md.extend(body_parts)
    markdown = "\n\n".join(sections_md).strip()
    if markdown:
        markdown += "\n"

    alnum_count = sum(1 for ch in markdown if ch.isalnum())
    warnings: list[str] = []
    if alnum_count == 0:
        warnings.append("Dokumen DOCX tidak memuat teks yang dapat dibaca.")

    return ExtractionResult(
        markdown=markdown,
        source_format="docx",
        page_count=max(1, len(doc.sections)),
        char_count=len(markdown),
        table_count=table_count,
        deduplicated_headers_count=0,
        warnings=warnings,
    )


def _normalize_header_footer_text(text: str) -> str:
    """Normalize header/footer text for repetition detection across pages."""
    collapsed = " ".join(text.strip().lower().split())
    if not collapsed:
        return ""
    # Treat page numbering footers like 'Halaman 1 dari 5' and 'Halaman 2 dari 5' as identical patterns
    if re.match(r"^(?:halaman|hal\.?|page)?\s*\d+(?:\s*(?:dari|of|/)\s*\d+)?$", collapsed):
        return "<PAGE_NUMBER>"
    if any(kw in collapsed for kw in ("halaman", "hal.", "page ")) and re.search(r"\d", collapsed):
        return re.sub(r"\d+", "<N>", collapsed)
    return collapsed


def _bbox_overlaps_table(block_bbox: tuple[float, float, float, float], table_bboxes: list[tuple[float, float, float, float]]) -> bool:
    """Check whether a text block overlaps or sits inside any detected table bbox."""
    bx0, by0, bx1, by1 = block_bbox
    b_cx = (bx0 + bx1) / 2.0
    b_cy = (by0 + by1) / 2.0
    b_area = max(1.0, (bx1 - bx0) * (by1 - by0))

    for tx0, ty0, tx1, ty1 in table_bboxes:
        if tx0 - 2 <= b_cx <= tx1 + 2 and ty0 - 2 <= b_cy <= ty1 + 2:
            return True
        ix0 = max(bx0, tx0)
        iy0 = max(by0, ty0)
        ix1 = min(bx1, tx1)
        iy1 = min(by1, ty1)
        if ix1 > ix0 and iy1 > iy0:
            overlap_area = (ix1 - ix0) * (iy1 - iy0)
            if overlap_area / b_area >= 0.45:
                return True
    return False


def _is_header_or_footer_zone(
    bbox: tuple[float, float, float, float],
    page_height: float,
) -> bool:
    """Identify whether a block lies in the top ~10-12% header or bottom ~10-12% footer band."""
    if page_height <= 0:
        return False
    _, y0, _, y1 = bbox
    in_top_band = y0 <= page_height * 0.12 and y1 <= page_height * 0.22
    in_bottom_band = y0 >= page_height * 0.88 or (y1 >= page_height * 0.90 and (y1 - y0) <= page_height * 0.15)
    return in_top_band or in_bottom_band


def extract_pdf(file_path: Path | str) -> ExtractionResult:
    """Extract structured Markdown from a digital PDF, rejecting scanned image PDFs."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File PDF tidak ditemukan: {path}")

    with pymupdf.open(str(path)) as doc:
        page_count = len(doc)
        if page_count == 0:
            raise ExtractionError("File PDF kosong dan tidak memiliki halaman.")

        total_alnum = 0
        pages_with_images = 0
        page_items: list[list[dict[str, Any]]] = []
        zone_counter: Counter[str] = Counter()
        total_tables = 0

        for page_idx, page in enumerate(doc):
            raw_text = page.get_text("text") or ""
            total_alnum += sum(1 for ch in raw_text if ch.isalnum())
            if page.get_images(full=False):
                pages_with_images += 1

            page_height = float(page.rect.height or 0.0)

            # Detect tables first so overlapping text blocks are not duplicated
            table_bboxes: list[tuple[float, float, float, float]] = []
            items: list[dict[str, Any]] = []
            try:
                found_tables = page.find_tables()
                raw_tables = found_tables.tables if found_tables else []
            except Exception:
                raw_tables = []

            for tbl in raw_tables:
                bbox = tuple(float(v) for v in tbl.bbox)
                rows = tbl.extract() or []
                md_table = _rows_to_markdown_table(rows)
                if md_table:
                    table_bboxes.append(bbox)
                    total_tables += 1
                    items.append(
                        {
                            "kind": "table",
                            "bbox": bbox,
                            "text": md_table,
                            "zone_key": None,
                        }
                    )

            blocks = page.get_text("blocks", sort=True) or []
            seen_zone_keys_on_page: set[str] = set()
            for block in blocks:
                if len(block) < 7 or block[6] != 0:
                    continue
                bbox = (float(block[0]), float(block[1]), float(block[2]), float(block[3]))
                text = str(block[4]).strip()
                if not text:
                    continue
                if _bbox_overlaps_table(bbox, table_bboxes):
                    continue

                zone_key: str | None = None
                if _is_header_or_footer_zone(bbox, page_height):
                    norm = _normalize_header_footer_text(text)
                    if norm:
                        zone_key = norm
                        if norm not in seen_zone_keys_on_page:
                            zone_counter[norm] += 1
                            seen_zone_keys_on_page.add(norm)

                items.append(
                    {
                        "kind": "text",
                        "bbox": bbox,
                        "text": text,
                        "zone_key": zone_key,
                    }
                )

            items.sort(key=lambda item: (round(item["bbox"][1], 1), round(item["bbox"][0], 1)))
            page_items.append(items)

        avg_alnum_per_page = total_alnum / max(1, page_count)
        if avg_alnum_per_page < 50 and pages_with_images > 0:
            raise ScannedPdfError(
                "File PDF ini terdeteksi sebagai PDF hasil scan gambar tanpa lapisan teks digital yang memadai "
                f"(rata-rata {avg_alnum_per_page:.0f} karakter per halaman). "
                "DocSanitizer Airlock v1.0 belum mendukung OCR untuk PDF scan. "
                "Silakan gunakan PDF teks digital atau file .docx."
            )

        if total_alnum == 0:
            raise ExtractionError("File PDF tidak memiliki teks yang dapat diekstrak.")

        repeating_zone_keys = {
            key
            for key, count in zone_counter.items()
            if (page_count >= 2 and (count >= 3 or count > (page_count / 2.0)))
        }

        rendered_parts: list[str] = []
        dedup_removed = 0
        for page_idx, items in enumerate(page_items):
            page_blocks: list[str] = []
            for item in items:
                zone_key = item["zone_key"]
                if page_idx > 0 and zone_key and zone_key in repeating_zone_keys:
                    dedup_removed += 1
                    continue
                if page_idx > 0 and zone_key == "<PAGE_NUMBER>":
                    dedup_removed += 1
                    continue
                text = str(item["text"]).strip()
                if text:
                    page_blocks.append(text)
            if page_blocks:
                rendered_parts.append("\n\n".join(page_blocks))

    markdown = "\n\n".join(rendered_parts).strip()
    if markdown:
        markdown += "\n"

    return ExtractionResult(
        markdown=markdown,
        source_format="pdf",
        page_count=page_count,
        char_count=len(markdown),
        table_count=total_tables,
        deduplicated_headers_count=dedup_removed,
        warnings=[],
    )


def extract_document(file_path: Path | str) -> ExtractionResult:
    """Dispatch document extraction based on file suffix (.docx or .pdf)."""
    path = Path(file_path)
    suffix = path.suffix.lower()
    if suffix == ".docx":
        return extract_docx(path)
    if suffix == ".pdf":
        return extract_pdf(path)
    raise ExtractionError(
        f"Format file '{suffix or '(tanpa ekstensi)'}' tidak didukung. Unggah file .pdf (digital) atau .docx."
    )
