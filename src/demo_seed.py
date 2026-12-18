"""1-click synthetic Managerial Demo Case generator (SOP + SPK + Excel KPI Evaluation)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import openpyxl
from docx import Document

from src.auto_relations import AutoRelationReport, discover_and_apply_relations
from src.extractor import extract_document
from src.paths import AppPaths, atomic_write_text
from src.relations import RelationStore
from src.sanitize import add_custom_term

DEMO_DOC_IDS: tuple[str, ...] = (
    "SOP-PROC-2025-01",
    "SPK-LOG-2026-01",
    "DATA-KPI-LOG-2026-Q1",
)


def _create_demo_sop_docx(target: Path) -> None:
    doc = Document()
    doc.add_heading("STANDAR OPERASIONAL PROSEDUR: EVALUASI VENDOR LOGISTIK", level=1)
    doc.add_paragraph("Nomor Dokumen: SOP-PROC-2025-01 | Versi: 1.0 | Tanggal Berlaku: 2025-06-01")
    doc.add_heading("1. Standar Kinerja Minimum (SLA)", level=2)
    doc.add_paragraph(
        "Setiap mitra pengiriman distribusi regional wajib mempertahankan tingkat ketepatan waktu "
        "(On-Time Delivery / OTD) minimal 95.0% pada setiap bulan kalender dan tingkat kerusakan barang maksimal 0.5%."
    )
    doc.add_heading("2. Ketentuan Sanksi & Evaluasi Manajerial", level=2)
    doc.add_paragraph(
        "1) Apabila capaian OTD turun di bawah 95.0% selama 2 bulan berturut-turut, manajer operasional "
        "wajib menerbitkan Surat Teguran Evaluasi dan mengenakan penalti 2% dari nilai tagihan bulanan.\n"
        "2) Apabila capaian OTD turun di bawah 90.0%, manajer berwenang melakukan renegosiasi porsi rute "
        "atau penghentian kontrak."
    )
    doc.save(str(target))


def _create_demo_spk_docx(target: Path) -> None:
    doc = Document()
    doc.add_heading("SURAT PERJANJIAN KERJA JASA DISTRIBUSI REGIONAL", level=1)
    doc.add_paragraph("Nomor SPK: SPK-LOG-2026-01")
    doc.add_paragraph("Mengacu pada Standar: SOP-PROC-2025-01")
    doc.add_paragraph("Pihak Pertama: PT Sinar Distribusi Utama")
    doc.add_paragraph(
        "Pihak Kedua: PT Nusantara Ekspres Mandiri (Penanggung Jawab: Bapak Hendra Kusuma, "
        "Email: hendra.kusuma@nusantaraekspres.co.id, Telp: 0812-8899-7766)"
    )
    doc.add_paragraph("Periode Kontrak: 05 Januari 2026 sampai dengan 31 Desember 2026")
    doc.add_paragraph("Nilai Kontrak Tahunan: Rp 240.000.000,- (dua ratus empat puluh juta rupiah)")
    doc.add_paragraph("Pembayaran: Bank Mandiri No. Rekening 1370088776655 | NPWP: 02.345.678.9-012.000")
    doc.add_heading("Klausul SLA & Denda", level=2)
    doc.add_paragraph(
        "Pihak Kedua wajib memenuhi target OTD minimal 95.0% sesuai SOP-PROC-2025-01 dengan plafon "
        "tagihan bulanan maksimal Rp 20.000.000,- per bulan."
    )
    doc.save(str(target))


def _create_demo_kpi_xlsx(target: Path) -> None:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Evaluasi SLA Q1"
    ws1.append(
        [
            "Bulan",
            "Nomor Kontrak",
            "Mitra Vendor",
            "Total Pengiriman",
            "Tepat Waktu (OTD)",
            "Tingkat Kerusakan",
            "Tagihan Diajukan",
            "Tanggal Rekap",
        ]
    )
    rows = [
        ["Januari 2026", "SPK-LOG-2026-01", "PT Nusantara Ekspres Mandiri", 180, 0.961, 0.002, 19500000, date(2026, 1, 31)],
        ["Februari 2026", "SPK-LOG-2026-01", "PT Nusantara Ekspres Mandiri", 175, 0.914, 0.004, 20000000, date(2026, 2, 28)],
        ["Maret 2026", "SPK-LOG-2026-01", "PT Nusantara Ekspres Mandiri", 190, 0.889, 0.007, 22500000, date(2026, 3, 31)],
    ]
    for r_idx, row in enumerate(rows, start=2):
        ws1.append(row)
        ws1.cell(row=r_idx, column=5).number_format = "0.0%"
        ws1.cell(row=r_idx, column=6).number_format = "0.0%"
        ws1.cell(row=r_idx, column=7).number_format = '"Rp"#,##0'

    ws2 = wb.create_sheet("Catatan Insiden")
    ws2.append(["Bulan", "Rute Terdampak", "Akar Masalah", "PIC Mitra"])
    ws2.append(["Februari 2026", "Gudang Barat - Surabaya", "Kekurangan armada cadangan", "Hendra Kusuma"])
    ws2.append(["Maret 2026", "Gudang Barat - Semarang", "Keterlambatan muat & klaim lembur di luar plafon", "Hendra Kusuma"])

    wb.save(str(target))
    wb.close()


def has_demo_case(store: RelationStore) -> bool:
    existing = {d["doc_id"] for d in store.list_documents()}
    return any(did in existing for did in DEMO_DOC_IDS)


def seed_managerial_demo_case(paths: AppPaths, store: RelationStore) -> dict[str, Any]:
    """Create and index a 3-document managerial case (SOP + SPK + Excel KPI) with automatic relations."""
    sop_file = paths.inbox_dir / "SOP-PROC-2025-01.docx"
    spk_file = paths.inbox_dir / "SPK-LOG-2026-01.docx"
    xlsx_file = paths.inbox_dir / "DATA-KPI-LOG-2026-Q1.xlsx"

    _create_demo_sop_docx(sop_file)
    _create_demo_spk_docx(spk_file)
    _create_demo_kpi_xlsx(xlsx_file)

    specs = [
        ("SOP-PROC-2025-01", "SOP Evaluasi Vendor Logistik", "SOP", "1.0", "2025-06-01", sop_file),
        ("SPK-LOG-2026-01", "SPK Jasa Distribusi Regional", "SPK", "1.0", "2026-01-05", spk_file),
        ("DATA-KPI-LOG-2026-Q1", "Data Evaluasi SLA & Tagihan Q1 2026", "DATA_EVALUASI", "1.0", "2026-03-31", xlsx_file),
    ]

    for doc_id, judul, tipe, versi, tanggal, fpath in specs:
        ext = extract_document(fpath)
        md_dest = paths.extracted_dir / f"{doc_id}.md"
        atomic_write_text(md_dest, ext.markdown, create_backup=False)
        store.upsert_document(
            doc_id=doc_id,
            judul=judul,
            tipe=tipe,
            versi=versi,
            tanggal_berlaku=tanggal,
            status="inbox",
            source_filename=fpath.name,
            source_path=str(fpath),
            extracted_md_path=str(md_dest),
        )

    # Seed core entities into custom dictionary so first preview demonstrates full deterministic masking
    add_custom_term(
        paths.custom_terms_path,
        category="ORG",
        canonical="PT Sinar Distribusi Utama",
        aliases=["Sinar Distribusi Utama"],
    )
    add_custom_term(
        paths.custom_terms_path,
        category="ORG",
        canonical="PT Nusantara Ekspres Mandiri",
        aliases=["Nusantara Ekspres Mandiri"],
    )
    add_custom_term(
        paths.custom_terms_path,
        category="PERSON",
        canonical="Hendra Kusuma",
        aliases=["Bapak Hendra Kusuma"],
    )

    rel_report: AutoRelationReport = discover_and_apply_relations(
        store,
        paths,
        focus_doc_ids=list(DEMO_DOC_IDS),
        apply=True,
    )
    return {
        "doc_ids": list(DEMO_DOC_IDS),
        "primary_doc_id": "DATA-KPI-LOG-2026-Q1",
        "relations_applied": rel_report.applied_count,
        "discovered": rel_report.discovered,
    }


def remove_managerial_demo_case(paths: AppPaths, store: RelationStore) -> int:
    """Remove synthetic demo documents and their inbox/extracted files."""
    removed = 0
    for doc_id in DEMO_DOC_IDS:
        if store.delete_document(doc_id):
            removed += 1
        for candidate in (
            paths.inbox_dir / f"{doc_id}.docx",
            paths.inbox_dir / f"{doc_id}.xlsx",
            paths.extracted_dir / f"{doc_id}.md",
            paths.staging_dir / f"{doc_id}_bundle_clean.md",
        ):
            if candidate.exists():
                candidate.unlink(missing_ok=True)
    return removed
