"""Template schema loading, DocxTemplate variable verification, and generic template generation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from docx import Document
from docx.shared import Inches, Pt
from docxtpl import DocxTemplate

TEMPLATE_FILES: dict[str, tuple[str, str]] = {
    "SOP": ("template_sop.docx", "template_sop.schema.json"),
    "SPK": ("template_spk.docx", "template_spk.schema.json"),
}


@dataclass(frozen=True)
class TemplateValidationResult:
    """Result of cross-checking a .docx template against its .schema.json."""

    template_id: str
    docx_path: Path
    schema_path: Path
    is_valid: bool
    template_variables: set[str]
    schema_fields: set[str]
    missing_in_schema: list[str]
    missing_in_template: list[str]


def normalize_template_type(template_type: str) -> str:
    """Normalize template type identifier (e.g. 'sop' -> 'SOP')."""
    normalized = template_type.strip().upper()
    if normalized not in TEMPLATE_FILES:
        supported = ", ".join(sorted(TEMPLATE_FILES))
        raise ValueError(f"Tipe template tidak dikenal: '{template_type}'. Pilihan yang tersedia: {supported}.")
    return normalized


def get_template_paths(template_type: str, templates_dir: Path) -> tuple[Path, Path]:
    """Return (docx_path, schema_path) for the requested template type."""
    key = normalize_template_type(template_type)
    docx_name, schema_name = TEMPLATE_FILES[key]
    return templates_dir / docx_name, templates_dir / schema_name


def load_template_schema(schema_path: Path | str) -> dict[str, Any]:
    """Load a template schema JSON file."""
    path = Path(schema_path)
    if not path.exists():
        raise FileNotFoundError(f"File skema template tidak ditemukan: {path}")
    with path.open("r", encoding="utf-8") as handle:
        schema = json.load(handle)
    if not isinstance(schema, dict) or "fields" not in schema or not isinstance(schema["fields"], list):
        raise ValueError(f"Format skema template tidak valid pada {path}")
    return schema


def load_schema_for_type(template_type: str, templates_dir: Path) -> tuple[Path, dict[str, Any]]:
    """Load both docx path and parsed schema for SOP or SPK."""
    docx_path, schema_path = get_template_paths(template_type, templates_dir)
    return docx_path, load_template_schema(schema_path)


def validate_template_variables(
    docx_path: Path | str,
    schema_path: Path | str,
    template_id: str = "",
) -> TemplateValidationResult:
    """Verify DocxTemplate undeclared variables match the field names in .schema.json."""
    docx_p = Path(docx_path)
    schema_p = Path(schema_path)
    if not docx_p.exists():
        raise FileNotFoundError(f"File template DOCX tidak ditemukan: {docx_p}")

    schema = load_template_schema(schema_p)
    schema_fields = {str(field["name"]) for field in schema["fields"]}

    doc_tpl = DocxTemplate(str(docx_p))
    template_vars = set(doc_tpl.get_undeclared_template_variables())

    missing_in_schema = sorted(template_vars - schema_fields)
    missing_in_template = sorted(schema_fields - template_vars)
    is_valid = not missing_in_schema and not missing_in_template

    return TemplateValidationResult(
        template_id=template_id or str(schema.get("template_id", "")),
        docx_path=docx_p,
        schema_path=schema_p,
        is_valid=is_valid,
        template_variables=template_vars,
        schema_fields=schema_fields,
        missing_in_schema=missing_in_schema,
        missing_in_template=missing_in_template,
    )


def validate_all_templates(templates_dir: Path) -> list[TemplateValidationResult]:
    """Validate all built-in SOP and SPK templates against their schemas."""
    results: list[TemplateValidationResult] = []
    for template_id in TEMPLATE_FILES:
        docx_path, schema_path = get_template_paths(template_id, templates_dir)
        results.append(validate_template_variables(docx_path, schema_path, template_id=template_id))
    return results


def validate_payload_against_schema(payload: Any, schema: dict[str, Any]) -> list[str]:
    """Validate a parsed AI JSON payload against template schema requirements."""
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["Payload JSON harus berupa objek JSON (`{...}`), bukan daftar atau tipe dasar."]

    for field in schema.get("fields", []):
        name = str(field["name"])
        label = str(field.get("label", name))
        required = bool(field.get("required", True))
        expected_type = str(field.get("type", "string"))

        if name not in payload:
            if required:
                errors.append(f"Field wajib '{name}' ({label}) tidak ditemukan di dalam payload JSON.")
            continue

        value = payload[name]
        if value is None:
            if required:
                errors.append(f"Field wajib '{name}' ({label}) bernilai null.")
            continue

        if expected_type == "string":
            if not isinstance(value, str):
                errors.append(f"Field '{name}' ({label}) harus berupa teks (string).")
            elif required and not value.strip():
                errors.append(f"Field wajib '{name}' ({label}) tidak boleh kosong.")
        elif expected_type == "array":
            if not isinstance(value, list):
                errors.append(f"Field '{name}' ({label}) harus berupa daftar (array).")
                continue
            if required and len(value) == 0:
                errors.append(f"Field wajib '{name}' ({label}) harus berisi minimal satu item.")
                continue

            item_type = str(field.get("item_type", "string"))
            item_fields = [str(k) for k in field.get("item_fields", [])]
            for idx, item in enumerate(value, start=1):
                if item_type == "object":
                    if not isinstance(item, dict):
                        errors.append(
                            f"Item ke-{idx} pada '{name}' harus berupa objek dengan kunci: {', '.join(item_fields)}."
                        )
                        continue
                    for subkey in item_fields:
                        if subkey not in item or not isinstance(item[subkey], str) or not item[subkey].strip():
                            errors.append(
                                f"Item ke-{idx} pada '{name}' harus memiliki teks non-kosong untuk kunci '{subkey}'."
                            )
                elif item_type == "string":
                    if not isinstance(item, str) or not item.strip():
                        errors.append(f"Item ke-{idx} pada '{name}' harus berupa teks non-kosong.")

    return errors


def _set_cell_text(cell: Any, text: str, bold: bool = False) -> None:
    cell.text = ""
    paragraph = cell.paragraphs[0]
    run = paragraph.add_run(text)
    run.bold = bold
    run.font.size = Pt(10)


def _create_base_document() -> Document:
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)
    return doc


def build_generic_sop_template(output_path: Path | str) -> Path:
    """Create the generic standard SOP DocxTemplate at output_path."""
    doc = _create_base_document()

    header = doc.sections[0].header
    header_para = header.paragraphs[0]
    header_para.text = "DRAF STANDAR OPERASIONAL PROSEDUR (SOP) — PERLU REVIEW MANUSIA"

    doc.add_heading("STANDAR OPERASIONAL PROSEDUR (SOP)", level=1)

    meta_table = doc.add_table(rows=5, cols=2)
    meta_table.style = "Table Grid"
    meta_rows = [
        ("Nomor Dokumen", "{{ nomor_dokumen }}"),
        ("Judul SOP", "{{ judul }}"),
        ("Versi", "{{ versi }}"),
        ("Tanggal Berlaku", "{{ tanggal_berlaku }}"),
        ("Departemen / Unit Terkait", "{{ departemen_terkait }}"),
    ]
    for row_idx, (label, placeholder) in enumerate(meta_rows):
        _set_cell_text(meta_table.rows[row_idx].cells[0], label, bold=True)
        _set_cell_text(meta_table.rows[row_idx].cells[1], placeholder)

    doc.add_heading("1. Tujuan", level=2)
    doc.add_paragraph("{{ tujuan }}")

    doc.add_heading("2. Ruang Lingkup", level=2)
    doc.add_paragraph("{{ ruang_lingkup }}")

    doc.add_heading("3. Definisi dan Istilah", level=2)
    doc.add_paragraph("{{ definisi_istilah }}")

    doc.add_heading("4. Prosedur / Langkah Kerja", level=2)
    proc_table = doc.add_table(rows=4, cols=3)
    proc_table.style = "Table Grid"
    _set_cell_text(proc_table.rows[0].cells[0], "Tahap", bold=True)
    _set_cell_text(proc_table.rows[0].cells[1], "Pelaksana", bold=True)
    _set_cell_text(proc_table.rows[0].cells[2], "Deskripsi Aktivitas", bold=True)
    _set_cell_text(proc_table.rows[1].cells[0], "{%tr for item in prosedur %}")
    _set_cell_text(proc_table.rows[2].cells[0], "{{ item.tahap }}")
    _set_cell_text(proc_table.rows[2].cells[1], "{{ item.pelaksana }}")
    _set_cell_text(proc_table.rows[2].cells[2], "{{ item.deskripsi }}")
    _set_cell_text(proc_table.rows[3].cells[0], "{%tr endfor %}")

    doc.add_heading("5. Referensi Dokumen Terkait", level=2)
    doc.add_paragraph("{{ referensi_terkait }}")

    doc.add_heading("6. Catatan Persetujuan", level=2)
    doc.add_paragraph("{{ catatan_persetujuan }}")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


def build_generic_spk_template(output_path: Path | str) -> Path:
    """Create the generic standard SPK DocxTemplate at output_path."""
    doc = _create_base_document()

    header = doc.sections[0].header
    header_para = header.paragraphs[0]
    header_para.text = "DRAF SURAT PERINTAH / PERJANJIAN KERJA (SPK) — PERLU REVIEW MANUSIA"

    doc.add_heading("SURAT PERINTAH / PERJANJIAN KERJA (SPK)", level=1)

    meta_table = doc.add_table(rows=4, cols=2)
    meta_table.style = "Table Grid"
    meta_rows = [
        ("Nomor SPK", "{{ nomor_dokumen }}"),
        ("Judul Pekerjaan", "{{ judul }}"),
        ("Tanggal Berlaku", "{{ tanggal_berlaku }}"),
        ("Jangka Waktu", "{{ jangka_waktu }}"),
    ]
    for row_idx, (label, placeholder) in enumerate(meta_rows):
        _set_cell_text(meta_table.rows[row_idx].cells[0], label, bold=True)
        _set_cell_text(meta_table.rows[row_idx].cells[1], placeholder)

    doc.add_heading("1. Para Pihak", level=2)
    doc.add_paragraph("Pihak Pertama: {{ pihak_pertama }}")
    doc.add_paragraph("Pihak Kedua: {{ pihak_kedua }}")

    doc.add_heading("2. Ruang Lingkup Pekerjaan", level=2)
    doc.add_paragraph("{{ ruang_lingkup_pekerjaan }}")

    doc.add_heading("3. Nilai Kontrak dan Ketentuan Pembayaran", level=2)
    doc.add_paragraph("Nilai Kontrak: {{ nilai_kontrak }}")
    doc.add_paragraph("Terbilang: {{ terbilang }}")
    doc.add_paragraph("Ketentuan Pembayaran:\n{{ ketentuan_pembayaran }}")

    doc.add_heading("4. Ketentuan Khusus dan Pasal Perjanjian", level=2)
    doc.add_paragraph("{%p for pasal in ketentuan_khusus %}")
    p_title = doc.add_paragraph()
    title_run = p_title.add_run("{{ pasal.judul_pasal }}")
    title_run.bold = True
    doc.add_paragraph("{{ pasal.isi_pasal }}")
    doc.add_paragraph("{%p endfor %}")

    doc.add_heading("5. Referensi Dokumen Terkait", level=2)
    doc.add_paragraph("{{ referensi_terkait }}")

    doc.add_heading("6. Penutup", level=2)
    doc.add_paragraph("{{ penutup }}")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


def generate_generic_templates(templates_dir: Path) -> tuple[Path, Path]:
    """Generate both generic SOP and SPK .docx templates."""
    sop_path = build_generic_sop_template(templates_dir / "template_sop.docx")
    spk_path = build_generic_spk_template(templates_dir / "template_spk.docx")
    return sop_path, spk_path
