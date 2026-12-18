"""Tests for multi-format managerial data extraction (.xlsx, .csv, .tsv, .md, .txt)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import openpyxl
import pytest

from src.extractor import (
    DOCUMENT_TYPES,
    SUPPORTED_EXTENSIONS,
    ExtractionError,
    extract_document,
    infer_document_type,
)
from src.paths import get_paths
from src.relations import RelationStore
from src.sanitize import sanitize_text_with_state


def test_supported_extensions_and_type_inference() -> None:
    for ext in (".docx", ".pdf", ".xlsx", ".csv", ".tsv", ".md", ".txt"):
        assert ext in SUPPORTED_EXTENSIONS
    assert "DATA_EVALUASI" in DOCUMENT_TYPES
    assert "LAPORAN" in DOCUMENT_TYPES

    assert infer_document_type("Evaluasi_Vendor_Q1.xlsx") == "DATA_EVALUASI"
    assert infer_document_type("Laporan_Audit_Tahunan.xlsx") == "LAPORAN"
    assert infer_document_type("SPK-LOG-2026-01.docx") == "SPK"
    assert infer_document_type("SOP_Pengadaan_v2.pdf") == "SOP"
    assert infer_document_type("Notulen_Rapat_Direksi.md") == "MEMO"


def test_xlsx_multisheet_currency_percentage_date_and_sanitization(tmp_path: Path) -> None:
    xlsx_path = tmp_path / "KPI_Vendor_2026.xlsx"
    wb = openpyxl.Workbook()

    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Evaluasi SLA"
    ws1.append(["Vendor", "Kontrak", "Nilai Kontrak", "Capaian SLA", "Tanggal Evaluasi"])
    ws1.append(["PT Mitra Logistik Nusantara", "SPK-LOG-2026-01", 250000000, 0.965, date(2026, 3, 31)])
    ws1.cell(row=2, column=3).number_format = '"Rp"#,##0'
    ws1.cell(row=2, column=4).number_format = "0.0%"

    # Empty sheet should be skipped cleanly
    wb.create_sheet("SheetKosong")

    ws3 = wb.create_sheet("Catatan Temuan")
    ws3.append(["Kategori", "Keterangan"])
    ws3.append(["Keterlambatan", "2 pengiriman terlambat di rute Surabaya"])

    wb.save(str(xlsx_path))
    wb.close()

    res = extract_document(xlsx_path)
    assert res.source_format == "xlsx"
    assert res.page_count == 2
    assert res.table_count == 2
    assert "## Sheet: Evaluasi SLA" in res.markdown
    assert "SheetKosong" not in res.markdown
    assert "Rp 250.000.000" in res.markdown
    assert "96.5%" in res.markdown
    assert "2026-03-31" in res.markdown

    # Verify extracted Excel table integrates seamlessly with sanitization engine
    custom_terms = {
        "version": 1,
        "terms": [
            {
                "id": "t1",
                "category": "ORG",
                "canonical": "PT Mitra Logistik Nusantara",
                "aliases": [],
                "whole_word": True,
            }
        ],
        "ignore_terms": [],
    }
    mapping = {"version": 1, "anchor_date": None, "counters": {}, "tokens": {}}
    san_res, _ = sanitize_text_with_state(res.markdown, custom_terms=custom_terms, mapping=mapping)
    assert "PT Mitra Logistik Nusantara" not in san_res.clean_text
    assert "250.000.000" not in san_res.clean_text
    assert "[ORG_01]" in san_res.clean_text
    assert "[AMOUNT_01]" in san_res.clean_text
    assert "[DOC_REF_01]" in san_res.clean_text
    assert "[DATE_01_D0]" in san_res.clean_text
    # Non-sensitive KPI metric stays visible for managerial AI evaluation!
    assert "96.5%" in san_res.clean_text


def test_csv_semicolon_bom_tsv_and_plain_text_extraction(tmp_path: Path) -> None:
    csv_path = tmp_path / "Realisasi_Anggaran.csv"
    # UTF-8 with BOM + semicolon delimiter (typical Indonesian Windows Excel CSV export)
    csv_bytes = (
        "\ufeffDivisi;Anggaran;Realisasi;Status\r\n"
        "Operasional;Rp 120.000.000;Rp 115.000.000;Aman\r\n"
        "IT & Sistem;Rp 80.000.000;Rp 92.000.000;Overbudget\r\n"
    ).encode("utf-8")
    csv_path.write_bytes(csv_bytes)

    csv_res = extract_document(csv_path)
    assert csv_res.source_format == "csv"
    assert csv_res.table_count == 1
    assert "**Jumlah Baris Data:** 2" in csv_res.markdown
    assert "| Operasional | Rp 120.000.000 | Rp 115.000.000 | Aman |" in csv_res.markdown

    tsv_path = tmp_path / "rik_data.tsv"
    tsv_path.write_text("Kode\tSkor\nA1\t88\nA2\t94\n", encoding="utf-8")
    tsv_res = extract_document(tsv_path)
    assert tsv_res.source_format == "tsv"
    assert "| A1 | 88 |" in tsv_res.markdown

    note_path = tmp_path / "Memo_Evaluasi.txt"
    note_path.write_text("Catatan Rapat Evaluasi Q1\nKeputusan: Tinjau ulang SLA vendor.", encoding="utf-8")
    note_res = extract_document(note_path)
    assert note_res.source_format == "txt"
    assert "Tinjau ulang SLA vendor." in note_res.markdown


def test_empty_spreadsheet_and_archive_xlsx_lifecycle(tmp_path: Path) -> None:
    empty_xlsx = tmp_path / "empty.xlsx"
    wb = openpyxl.Workbook()
    wb.save(str(empty_xlsx))
    wb.close()

    with pytest.raises(ExtractionError):
        extract_document(empty_xlsx)

    # Verify archiving an .xlsx document re-extracts Markdown cleanly
    paths = get_paths(data_dir=tmp_path / "data", init=True)
    store = RelationStore(paths.relasi_db_path)

    valid_xlsx = paths.inbox_dir / "Data_Q1.xlsx"
    wb2 = openpyxl.Workbook()
    ws = wb2.active
    assert ws is not None
    ws.append(["Metrik", "Nilai"])
    ws.append(["On-Time Delivery", "94%"])
    wb2.save(str(valid_xlsx))
    wb2.close()

    ext = extract_document(valid_xlsx)
    md_path = paths.extracted_dir / "DATA_Q1.md"
    md_path.write_text(ext.markdown, encoding="utf-8")

    store.upsert_document(
        doc_id="DATA-Q1",
        judul="Data Evaluasi Q1",
        tipe="DATA_EVALUASI",
        versi="1.0",
        tanggal_berlaku="2026-04-01",
        source_filename=valid_xlsx.name,
        source_path=str(valid_xlsx),
        extracted_md_path=str(md_path),
    )
    archived = store.archive_document("DATA-Q1", paths, new_version="1.1")
    assert archived["status"] == "archived"
    assert Path(archived["source_path"]).exists()
    assert "On-Time Delivery" in Path(archived["extracted_md_path"]).read_text(encoding="utf-8")
