"""Unit and integration tests for prompt staging, AI response validation, unmasking, and DOCX render."""

from __future__ import annotations

import json
from pathlib import Path

from docx import Document

from src.paths import atomic_write_json, get_paths
from src.prompt_builder import generate_staging_files
from src.restore import (
    apply_token_replacements,
    restore_and_render_outputs,
    validate_ai_response,
)
from src.template_schema import generate_generic_templates


def _setup_env(tmp_path: Path):
    paths = get_paths(data_dir=tmp_path / "data", init=True)
    tpl_dir = paths.templates_dir
    if not (tpl_dir / "template_sop.docx").exists():
        generate_generic_templates(tpl_dir)

    mapping = {
        "version": 1,
        "anchor_date": "2026-01-15",
        "counters": {"ORG": 1, "PERSON": 1, "DOC_REF": 1, "DATE": 1, "AMOUNT": 1, "AMOUNT_WORDS": 1},
        "tokens": {
            "[ORG_01]": {
                "category": "ORG",
                "canonical_value": 'PT "Maju & Jaya" <Holding>\nDivisi Operasional',
                "normalized_key": 'org:pt "maju & jaya" <holding> divisi operasional',
                "variants": [],
            },
            "[PERSON_01]": {
                "category": "PERSON",
                "canonical_value": "Siti Rahmawati",
                "normalized_key": "person:siti rahmawati",
                "variants": [],
            },
            "[DOC_REF_01]": {
                "category": "DOC_REF",
                "canonical_value": "SOP/OPS/2026/001",
                "normalized_key": "docref:SOP/OPS/2026/001",
                "variants": [],
            },
            "[DATE_01_D0]": {
                "category": "DATE",
                "canonical_value": "15 Januari 2026",
                "normalized_key": "date:2026-01-15",
                "iso_date": "2026-01-15",
                "offset_days": 0,
                "variants": [],
            },
            "[AMOUNT_01]": {
                "category": "AMOUNT",
                "canonical_value": "Rp 75.000.000,-",
                "normalized_key": "amount:idr:75000000",
                "variants": [],
            },
            "[AMOUNT_WORDS_01]": {
                "category": "AMOUNT_WORDS",
                "canonical_value": "tujuh puluh lima juta rupiah",
                "normalized_key": "amount_words:tujuh puluh lima juta rupiah",
                "variants": [],
            },
        },
    }
    atomic_write_json(paths.mapping_path, mapping, create_backup=False)
    return paths


def _valid_sop_payload() -> dict:
    return {
        "nomor_dokumen": "[DOC_REF_01]",
        "judul": "SOP Evaluasi Mitra [ORG_01]",
        "versi": "2.0 (DRAF)",
        "tanggal_berlaku": "[DATE_01_D0]",
        "departemen_terkait": "Operasional & Kepatuhan",
        "tujuan": "Menstandarkan evaluasi kerja sama bersama [ORG_01].",
        "ruang_lingkup": "Berlaku untuk seluruh unit yang berkoordinasi dengan [PERSON_01].",
        "definisi_istilah": "[PERLU DIISI MANUAL]",
        "prosedur": [
            {
                "tahap": "1. Verifikasi",
                "pelaksana": "[PERSON_01]",
                "deskripsi": "Memeriksa dokumen [DOC_REF_01] dan memastikan nilai [AMOUNT_01].",
            }
        ],
        "referensi_terkait": "Merujuk [DOC_REF_01]",
        "catatan_persetujuan": "[PERLU DIISI MANUAL]",
    }


def test_prompt_builder_creates_staging_files_and_combined_output(tmp_path: Path) -> None:
    paths = _setup_env(tmp_path)
    staging = generate_staging_files(
        doc_id="SOP/OPS/2026/001",
        template_type="SOP",
        bundle_markdown="# Paket Bersih\n\nIsi dokumen [ORG_01]",
        paths=paths,
        user_objective="Perbarui klausul persetujuan.",
    )
    assert staging.bundle_clean_path.exists()
    assert staging.prompt_template_path.exists()
    assert "[PERLU DIISI MANUAL]" in staging.short_prompt
    assert "### [BAGIAN 1: ANALISA & RINGKASAN]" in staging.short_prompt
    assert "### [BAGIAN 2: PAYLOAD_JSON]" in staging.short_prompt
    assert "Perbarui klausul persetujuan." in staging.short_prompt
    assert "Isi dokumen [ORG_01]" in staging.combined_prompt_and_bundle


def test_split_validate_and_render_with_special_characters_and_manual_placeholder(tmp_path: Path) -> None:
    paths = _setup_env(tmp_path)
    payload_json = json.dumps(_valid_sop_payload(), indent=2, ensure_ascii=False)
    ai_response = f"""### [BAGIAN 1: ANALISA & RINGKASAN]
- [x] Dokumen \\[ORG\\_01\\] telah dianalisis bersama [PERSON_01].
- [ ] Referensi [Lihat Lampiran](https://example.com) aman dilewati.
- Field yang belum ada memakai [PERLU DIISI MANUAL].

### [BAGIAN 2: PAYLOAD_JSON]
```json
{payload_json}
```
"""

    validation = validate_ai_response(ai_response, template_type="SOP", paths=paths)
    assert validation.is_valid, f"Unexpected errors: {validation}"
    assert validation.token_issues == []

    output = restore_and_render_outputs(
        ai_response,
        doc_id="SOP_2026_001",
        template_type="SOP",
        paths=paths,
    )
    assert output.analysis_md_path.exists()
    assert output.draft_docx_path.name == "SOP_2026_001_draft.docx"
    assert output.draft_docx_path.exists()

    md_text = output.analysis_md_path.read_text(encoding="utf-8")
    assert 'PT "Maju & Jaya" <Holding>' in md_text
    assert "Siti Rahmawati" in md_text
    assert "[PERLU DIISI MANUAL]" in md_text

    # Re-open rendered DOCX with python-docx to confirm valid XML & unmasked contents
    rendered_doc = Document(str(output.draft_docx_path))
    full_text_parts = [p.text for p in rendered_doc.paragraphs]
    for tbl in rendered_doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                full_text_parts.append(cell.text)
    combined_docx_text = "\n".join(full_text_parts)
    assert 'PT "Maju & Jaya" <Holding>' in combined_docx_text
    assert "Siti Rahmawati" in combined_docx_text
    assert "SOP/OPS/2026/001" in combined_docx_text
    assert "15 Januari 2026" in combined_docx_text
    assert "[PERLU DIISI MANUAL]" in combined_docx_text


def test_invalid_json_and_missing_required_field_block_render(tmp_path: Path) -> None:
    paths = _setup_env(tmp_path)

    bad_json_response = """### [BAGIAN 1: ANALISA & RINGKASAN]
Ringkasan singkat.

### [BAGIAN 2: PAYLOAD_JSON]
```json
{ "nomor_dokumen": "[DOC_REF_01]", "judul": }
```
"""
    res_bad_json = validate_ai_response(bad_json_response, template_type="SOP", paths=paths)
    assert not res_bad_json.is_valid
    assert res_bad_json.general_errors

    incomplete_payload = _valid_sop_payload()
    del incomplete_payload["tujuan"]
    missing_field_response = f"""Ringkasan tanpa heading tetap bisa dipisah.
```json
{json.dumps(incomplete_payload)}
```
"""
    res_missing = validate_ai_response(missing_field_response, template_type="SOP", paths=paths)
    assert not res_missing.is_valid
    assert any("tujuan" in err for err in res_missing.schema_errors)


def test_unknown_token_blocks_and_provides_one_click_repair_suggestions(tmp_path: Path) -> None:
    paths = _setup_env(tmp_path)
    payload = _valid_sop_payload()
    payload["tujuan"] = "Bekerja sama dengan [ORG_1] dan [VENDOR_ASING_99]."

    response = f"""### [BAGIAN 1: ANALISA & RINGKASAN]
Ringkasan untuk [ORG_1].

### [BAGIAN 2: PAYLOAD_JSON]
```json
{json.dumps(payload)}
```
"""
    res = validate_ai_response(response, template_type="SOP", paths=paths)
    assert not res.is_valid
    issue_map = {issue.token: issue for issue in res.token_issues}
    assert "[ORG_1]" in issue_map
    assert "[ORG_01]" in issue_map["[ORG_1]"].suggestions
    assert "[VENDOR_ASING_99]" in issue_map

    # Repair both tokens cleanly
    repaired = apply_token_replacements(
        response,
        {"[ORG_1]": "[ORG_01]", "[VENDOR_ASING_99]": "[PERLU DIISI MANUAL]"},
    )
    res_repaired = validate_ai_response(repaired, template_type="SOP", paths=paths)
    assert res_repaired.is_valid
