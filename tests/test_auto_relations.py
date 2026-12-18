"""Tests for automatic document & dataset relation discovery (src/auto_relations.py)."""

from __future__ import annotations

from pathlib import Path

from src.auto_relations import build_relation_mermaid, discover_and_apply_relations
from src.bundle import assemble_sanitized_bundle
from src.paths import atomic_write_text, get_paths
from src.relations import RelationStore


def _register_md_doc(
    store: RelationStore,
    paths,
    *,
    doc_id: str,
    judul: str,
    tipe: str,
    versi: str,
    tanggal: str,
    content: str,
) -> None:
    md_path = paths.extracted_dir / f"{doc_id}.md"
    atomic_write_text(md_path, content, create_backup=False)
    store.upsert_document(
        doc_id=doc_id,
        judul=judul,
        tipe=tipe,
        versi=versi,
        tanggal_berlaku=tanggal,
        source_filename=f"{doc_id}.md",
        source_path=str(md_path),
        extracted_md_path=str(md_path),
    )


def test_upload_order_independent_id_mention_and_reverse_bundle(tmp_path: Path) -> None:
    paths = get_paths(data_dir=tmp_path / "data", init=True)
    store = RelationStore(paths.relasi_db_path)

    # 1. Manager uploads KPI dataset FIRST (mentioning SPK-LOG-2026-01 before that SPK is uploaded!)
    _register_md_doc(
        store,
        paths,
        doc_id="DATA-KPI-Q1",
        judul="Evaluasi SLA Pengiriman Q1",
        tipe="DATA_EVALUASI",
        versi="1.0",
        tanggal="2026-04-02",
        content="| Kontrak | SLA |\n| --- | --- |\n| SPK-LOG-2026-01 | 91.5% |\n",
    )

    # 2. Manager uploads SPK contract SECOND
    _register_md_doc(
        store,
        paths,
        doc_id="SPK-LOG-2026-01",
        judul="Kontrak Jasa Pengiriman Logistik",
        tipe="SPK",
        versi="1.0",
        tanggal="2026-01-05",
        content="Target SLA pengiriman minimal 95% sesuai kesepakatan kontrak.",
    )

    report = discover_and_apply_relations(store, paths, focus_doc_ids=["SPK-LOG-2026-01"])
    assert report.applied_count == 1
    assert report.discovered[0].source_doc_id == "DATA-KPI-Q1"
    assert report.discovered[0].target_doc_id == "SPK-LOG-2026-01"
    assert report.discovered[0].relation_type == "REF"

    # Opening SPK-LOG-2026-01 automatically pulls DATA-KPI-Q1 into the sanitized bundle via REFERENCED_BY!
    bundle = assemble_sanitized_bundle("SPK-LOG-2026-01", store=store, paths=paths)
    included_ids = [entry.doc_id for entry in bundle.documents]
    assert "SPK-LOG-2026-01" in included_ids
    assert "DATA-KPI-Q1" in included_ids
    assert "91.5%" in bundle.bundle_markdown


def test_version_lineage_and_shared_entity_auto_linking(tmp_path: Path) -> None:
    paths = get_paths(data_dir=tmp_path / "data", init=True)
    store = RelationStore(paths.relasi_db_path)

    _register_md_doc(
        store,
        paths,
        doc_id="SOP-PROC-01",
        judul="SOP Evaluasi Vendor Logistik v1.0",
        tipe="SOP",
        versi="1.0",
        tanggal="2025-01-10",
        content="Standar evaluasi vendor tahun 2025.",
    )
    _register_md_doc(
        store,
        paths,
        doc_id="SOP-PROC-02",
        judul="SOP Evaluasi Vendor Logistik v2.0",
        tipe="SOP",
        versi="2.0",
        tanggal="2026-01-10",
        content="Revisi standar evaluasi vendor dengan penalti keterlambatan baru.",
    )
    _register_md_doc(
        store,
        paths,
        doc_id="SPK-EKSPRES-01",
        judul="Perjanjian Kerja Sama Pengangkutan",
        tipe="SPK",
        versi="1.0",
        tanggal="2026-02-01",
        content="Kontrak kerja sama dengan PT Nusantara Ekspres Mandiri senilai Rp 300.000.000.",
    )
    _register_md_doc(
        store,
        paths,
        doc_id="LAP-AUDIT-MARET",
        judul="Laporan Audit Operasional Maret",
        tipe="LAPORAN",
        versi="1.0",
        tanggal="2026-03-30",
        content="Hasil inspeksi armada PT Nusantara Ekspres Mandiri menunjukkan 3 keterlambatan.",
    )

    report = discover_and_apply_relations(store, paths)
    assert report.applied_count >= 2

    sop1 = store.get_document("SOP-PROC-01")
    sop2 = store.get_document("SOP-PROC-02")
    assert sop1 is not None and sop2 is not None
    assert sop1["next_doc_id"] == "SOP-PROC-02"
    assert sop2["prev_doc_id"] == "SOP-PROC-01"

    lap = store.get_document("LAP-AUDIT-MARET")
    assert lap is not None
    assert "SPK-EKSPRES-01" in lap["ref_docs"]

    # Running discovery a second time is idempotent (0 newly applied duplicates)
    second_report = discover_and_apply_relations(store, paths)
    assert second_report.applied_count == 0

    mermaid = build_relation_mermaid(store, focus_doc_id="SOP-PROC-02")
    assert "flowchart LR" in mermaid
    assert "Versi Lanjut" in mermaid
    assert "Auto-Ref" in mermaid
