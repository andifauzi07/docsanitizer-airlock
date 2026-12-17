"""Tests for paths, templates, DOCX/PDF extraction, SQLite relations, and archive lifecycle."""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf
from docx import Document

from src.extractor import ScannedPdfError, extract_document
from src.paths import atomic_write_json, backup_path_for, get_paths
from src.relations import RelationStore
from src.template_schema import generate_generic_templates, validate_all_templates


def test_paths_data_dir_and_atomic_backup(tmp_path: Path, monkeypatch) -> None:
    data_dir = tmp_path / "isolated_data"
    monkeypatch.setenv("DOCSANITIZER_DATA_DIR", str(data_dir))
    paths = get_paths(init=True)

    assert paths.data_root == data_dir.resolve()
    for d in (
        paths.inbox_dir,
        paths.arsip_dir,
        paths.config_dir,
        paths.extracted_dir,
        paths.staging_dir,
        paths.output_dir,
    ):
        assert d.is_dir()

    target = paths.config_dir / "sample.json"
    atomic_write_json(target, {"step": 1}, create_backup=True)
    assert target.exists()
    assert not backup_path_for(target).exists()

    atomic_write_json(target, {"step": 2}, create_backup=True)
    bak = backup_path_for(target)
    assert bak.exists()
    assert '"step": 1' in bak.read_text(encoding="utf-8")
    assert '"step": 2' in target.read_text(encoding="utf-8")


def test_template_generation_and_schema_validation(tmp_path: Path) -> None:
    tpl_dir = tmp_path / "templates"
    tpl_dir.mkdir(parents=True, exist_ok=True)
    # Copy schema files from repo templates/
    repo_tpl_dir = Path(__file__).resolve().parent.parent / "templates"
    for schema_name in ("template_sop.schema.json", "template_spk.schema.json"):
        (tpl_dir / schema_name).write_text(
            (repo_tpl_dir / schema_name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    generate_generic_templates(tpl_dir)
    results = validate_all_templates(tpl_dir)
    assert len(results) == 2
    for res in results:
        assert res.is_valid, f"{res.template_id} mismatch: {res.missing_in_schema} / {res.missing_in_template}"


def test_docx_extraction_includes_tables_and_first_page_header(tmp_path: Path) -> None:
    docx_path = tmp_path / "sop_uji.docx"
    doc = Document()

    # Header table on page 1
    hdr_table = doc.sections[0].header.add_table(rows=1, cols=2, width=4000000)
    hdr_table.rows[0].cells[0].text = "Nomor SOP"
    hdr_table.rows[0].cells[1].text = "SOP/OPS/2026/001"

    doc.add_heading("1. Ketentuan Umum", level=1)
    doc.add_paragraph("1.1 Dokumen ini mengatur pengadaan barang.")

    tbl = doc.add_table(rows=2, cols=2)
    tbl.rows[0].cells[0].text = "Komponen"
    tbl.rows[0].cells[1].text = "Biaya"
    tbl.rows[1].cells[0].text = "Lisensi Server"
    tbl.rows[1].cells[1].text = "Rp 25.000.000"

    doc.add_paragraph("1.2 Penutup klausul.")
    doc.save(str(docx_path))

    res = extract_document(docx_path)
    assert res.source_format == "docx"
    assert res.table_count == 2
    assert "| Nomor SOP | SOP/OPS/2026/001 |" in res.markdown
    assert "| Komponen | Biaya |" in res.markdown
    assert "| Lisensi Server | Rp 25.000.000 |" in res.markdown

    # Verify ordering: heading before body table, body table before closing paragraph
    pos_heading = res.markdown.index("# 1. Ketentuan Umum")
    pos_table = res.markdown.index("| Komponen | Biaya |")
    pos_end = res.markdown.index("1.2 Penutup klausul.")
    assert pos_heading < pos_table < pos_end


def test_pdf_extraction_deduplicates_repeating_headers_and_footers(tmp_path: Path) -> None:
    pdf_path = tmp_path / "multi_page.pdf"
    doc = pymupdf.open()
    for idx in range(1, 5):
        page = doc.new_page(width=595, height=842)
        # Top repeating header (~y=35 out of 842 -> ~4%)
        page.insert_text((50, 35), "PT NUSANTARA SEJAHTERA - DOKUMEN INTERNAL")
        # Body content unique per page
        page.insert_text((50, 150), f"Pasal {idx}: Ketentuan operasional halaman ke-{idx} dengan uraian lengkap untuk evaluasi.")
        # Bottom repeating footer (~y=800 out of 842 -> ~95%)
        page.insert_text((50, 805), f"Halaman {idx} dari 4")
    doc.save(str(pdf_path))
    doc.close()

    res = extract_document(pdf_path)
    assert res.source_format == "pdf"
    assert res.page_count == 4
    # Kept once on page 1, removed on pages 2..4
    assert res.markdown.count("PT NUSANTARA SEJAHTERA - DOKUMEN INTERNAL") == 1
    assert res.deduplicated_headers_count >= 6
    for idx in range(1, 5):
        assert f"Pasal {idx}:" in res.markdown


def test_pdf_scan_image_only_is_rejected_early(tmp_path: Path) -> None:
    pdf_path = tmp_path / "scanned.pdf"
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 200), False)
    pix.set_rect(pix.irect, (240, 240, 240))
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(50, 50, 500, 700), pixmap=pix)
    doc.save(str(pdf_path))
    doc.close()

    try:
        extract_document(pdf_path)
        assert False, "Expected ScannedPdfError"
    except ScannedPdfError as exc:
        msg = str(exc).lower()
        assert "scan" in msg
        assert "v1.0" in msg


def test_pdf_table_extraction_to_markdown(tmp_path: Path) -> None:
    pdf_path = tmp_path / "pdf_with_table.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 60), "Ringkasan Biaya Proyek Tahap Awal")

    # Draw a 2x2 bordered table
    x0, x1, x2 = 50, 250, 450
    y0, y1, y2 = 100, 140, 180
    for y in (y0, y1, y2):
        page.draw_line((x0, y), (x2, y))
    for x in (x0, x1, x2):
        page.draw_line((x, y0), (x, y2))

    page.insert_text((60, 125), "Item")
    page.insert_text((260, 125), "Nominal")
    page.insert_text((60, 165), "Audit")
    page.insert_text((260, 165), "Rp 15.000.000")
    doc.save(str(pdf_path))
    doc.close()

    res = extract_document(pdf_path)
    assert res.table_count >= 1
    assert "| Item | Nominal |" in res.markdown
    assert "| Audit | Rp 15.000.000 |" in res.markdown
    assert res.markdown.count("Rp 15.000.000") == 1


def test_sqlite_bidirectional_relations_multiple_refs_and_archive_lifecycle(tmp_path: Path) -> None:
    paths = get_paths(data_dir=tmp_path / "data", init=True)
    store = RelationStore(paths.relasi_db_path)

    # Create raw DOCX files in inbox
    doc_a_file = paths.inbox_dir / "sop_lama.docx"
    d1 = Document()
    d1.add_paragraph("Konten SOP Versi 1.0 dari PT Lama")
    d1.save(str(doc_a_file))

    doc_r1_file = paths.inbox_dir / "ref_1.docx"
    d_r1 = Document()
    d_r1.add_paragraph("Referensi Kebijakan A")
    d_r1.save(str(doc_r1_file))

    doc_r2_file = paths.inbox_dir / "ref_2.docx"
    d_r2 = Document()
    d_r2.add_paragraph("Referensi Kebijakan B")
    d_r2.save(str(doc_r2_file))

    doc_b_file = paths.inbox_dir / "sop_baru.docx"
    d2 = Document()
    d2.add_paragraph("Konten SOP Versi 2.0 revisi lanjutan")
    d2.save(str(doc_b_file))

    store.upsert_document(
        doc_id="SOP-001",
        judul="SOP Pengadaan v1",
        tipe="SOP",
        versi="1.0",
        tanggal_berlaku="2025-01-10",
        status="inbox",
        source_filename=doc_a_file.name,
        source_path=str(doc_a_file),
    )
    store.upsert_document(
        doc_id="REF-001",
        judul="Kebijakan Mutu",
        tipe="MEMO",
        versi="1.0",
        status="archived",
        source_filename=doc_r1_file.name,
        source_path=str(doc_r1_file),
    )
    store.upsert_document(
        doc_id="REF-002",
        judul="Lampiran Teknis",
        tipe="MEMO",
        versi="1.0",
        status="archived",
        source_filename=doc_r2_file.name,
        source_path=str(doc_r2_file),
    )
    store.upsert_document(
        doc_id="SOP-002",
        judul="SOP Pengadaan v2",
        tipe="SOP",
        versi="2.0",
        tanggal_berlaku="2026-01-15",
        status="inbox",
        source_filename=doc_b_file.name,
        source_path=str(doc_b_file),
    )

    # Link SOP-002 -> prev SOP-001 and multiple refs
    store.set_document_relations(
        "SOP-002",
        prev_doc_id="SOP-001",
        ref_docs=["REF-001", "REF-002"],
    )

    doc_a = store.get_document("SOP-001")
    doc_b = store.get_document("SOP-002")
    assert doc_a is not None and doc_b is not None
    assert doc_a["next_doc_id"] == "SOP-002"
    assert doc_b["prev_doc_id"] == "SOP-001"
    assert doc_b["ref_docs"] == ["REF-001", "REF-002"]

    related = store.get_related_documents("SOP-002", hops=1)
    related_ids = {r["doc_id"]: r["relation_role"] for r in related}
    assert related_ids == {"SOP-001": "PREV", "REF-001": "REF", "REF-002": "REF"}

    # Archive SOP-001
    archived = store.archive_document("SOP-001", paths)
    assert archived["status"] == "archived"
    assert Path(archived["source_path"]).parent == paths.arsip_dir
    assert Path(archived["source_path"]).exists()
    assert not doc_a_file.exists()  # moved out of inbox
    assert Path(archived["extracted_md_path"]).exists()
