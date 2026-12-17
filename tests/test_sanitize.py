"""Tests for two-layer span-based sanitization, warnings, allowlist, and cross-doc bundling."""

from __future__ import annotations

from pathlib import Path

from src.bundle import assemble_sanitized_bundle
from src.paths import atomic_write_text, backup_path_for, get_paths
from src.relations import RelationStore
from src.sanitize import (
    add_custom_term,
    add_ignore_term,
    load_mapping,
    sanitize_text,
)


def test_email_composite_protection_and_whole_word_and_longest_match(tmp_path: Path) -> None:
    paths = get_paths(data_dir=tmp_path / "data", init=True)
    add_custom_term(
        paths.custom_terms_path,
        category="ORG",
        canonical="Nusantara Sejahtera",
        aliases=["Nusantara", "PT Nusantara Sejahtera"],
        whole_word=True,
    )
    add_custom_term(
        paths.custom_terms_path,
        category="PERSON",
        canonical="Budi Santoso",
        aliases=["Budi"],
        whole_word=True,
    )
    add_custom_term(
        paths.custom_terms_path,
        category="PERSON",
        canonical="Ana Wijaya",
        aliases=["ana"],
        whole_word=True,
    )

    text = (
        "Kontak resmi PT Nusantara Sejahtera adalah Budi Santoso melalui "
        "budi.santoso@nusantara.co.id. Tim melaksanakan tugas dengan kualitas baik bersama Ana."
    )
    res = sanitize_text(
        text,
        custom_terms_path=paths.custom_terms_path,
        mapping_path=paths.mapping_path,
    )

    assert "[EMAIL_01]" in res.clean_text
    assert "budi.santoso@nusantara.co.id" not in res.clean_text
    # Longest match PT Nusantara Sejahtera stays one ORG token, not nested
    assert "[ORG_01]" in res.clean_text
    assert "[PERSON_01]" in res.clean_text
    # Whole-word prevents corrupting 'melaksanakan' and 'kualitas' with 'ana'
    assert "melaksanakan" in res.clean_text
    assert "kualitas" in res.clean_text
    # Standalone 'Ana' is masked
    assert "bersama [PERSON_02]." in res.clean_text


def test_indonesian_entities_terbilang_doc_ref_and_relative_dates(tmp_path: Path) -> None:
    paths = get_paths(data_dir=tmp_path / "data", init=True)
    text = (
        "Dokumen Nomor: 012/SPK-OPS/XII/2026 merujuk pada SOP-2025-003.\n"
        "Mulai berlaku 15 Januari 2026 hingga 15 Januari 2027 (persiapan sejak 16 Desember 2025).\n"
        "Nilai kontrak sebesar Rp 150.000.000,- (seratus lima puluh juta rupiah).\n"
        "NIK: 3273010101900001 | NPWP: 01.234.567.8-901.000 | No. Rekening: 1370012345678 | WA: +62 812-3456-7890."
    )
    res = sanitize_text(
        text,
        custom_terms_path=paths.custom_terms_path,
        mapping_path=paths.mapping_path,
    )

    assert "[DOC_REF_01]" in res.clean_text
    assert "[DOC_REF_02]" in res.clean_text
    assert "[DATE_01_D0]" in res.clean_text
    assert "[DATE_02_D365]" in res.clean_text
    assert "[DATE_03_D-30]" in res.clean_text
    assert "[AMOUNT_01] ([AMOUNT_WORDS_01])" in res.clean_text
    assert "NIK: [NIK_01]" in res.clean_text
    assert "NPWP: [NPWP_01]" in res.clean_text
    assert "No. Rekening: [BANK_ACCT_01]" in res.clean_text
    assert "WA: [PHONE_01]" in res.clean_text
    assert len(res.warnings) == 0


def test_floating_number_warning_and_allowlist(tmp_path: Path) -> None:
    paths = get_paths(data_dir=tmp_path / "data", init=True)
    text = "Kode proyek internal 987654321012 tercantum pada lampiran bersama rekening 123456789012."
    # Notice 'rekening 123456789012' IS anchored, while '987654321012' is unanchored!
    res = sanitize_text(
        text,
        custom_terms_path=paths.custom_terms_path,
        mapping_path=paths.mapping_path,
    )

    assert "987654321012" in res.clean_text
    assert "[BANK_ACCT_01]" in res.clean_text
    assert [w.value for w in res.warnings] == ["987654321012"]

    # Add floating value to allowlist -> warning disappears
    add_ignore_term(paths.custom_terms_path, "987654321012")
    res_after = sanitize_text(
        text,
        custom_terms_path=paths.custom_terms_path,
        mapping_path=paths.mapping_path,
    )
    assert "987654321012" in res_after.clean_text
    assert res_after.warnings == []


def test_cross_session_normalization_monotonic_and_backup(tmp_path: Path) -> None:
    paths = get_paths(data_dir=tmp_path / "data", init=True)

    res1 = sanitize_text(
        "Nilai awal Rp 150.000.000,- berlaku 15 Januari 2026, hubungi 081234567890.",
        custom_terms_path=paths.custom_terms_path,
        mapping_path=paths.mapping_path,
    )
    assert "[AMOUNT_01]" in res1.clean_text
    assert "[DATE_01_D0]" in res1.clean_text
    assert "[PHONE_01]" in res1.clean_text

    # Second session with formatting variants
    res2 = sanitize_text(
        "Nilai revisi Rp150.000.000,00 pada 2026-01-15, hubungi +62 812-3456-7890 atau Rp 200.000.000.",
        custom_terms_path=paths.custom_terms_path,
        mapping_path=paths.mapping_path,
    )
    assert "[AMOUNT_01]" in res2.clean_text
    assert "[DATE_01_D0]" in res2.clean_text
    assert "[PHONE_01]" in res2.clean_text
    assert "[AMOUNT_02]" in res2.clean_text

    mapping = load_mapping(paths.mapping_path)
    assert mapping["counters"]["AMOUNT"] == 2
    assert backup_path_for(paths.mapping_path).exists()


def test_bundle_resanitizes_archived_document_with_latest_dictionary(tmp_path: Path) -> None:
    paths = get_paths(data_dir=tmp_path / "data", init=True)
    store = RelationStore(paths.relasi_db_path)

    old_md = paths.extracted_dir / "SOP_001.md"
    new_md = paths.extracted_dir / "SOP_002.md"
    atomic_write_text(old_md, "Dokumen lama bekerja sama dengan Vendor Rahasia Alpha.", create_backup=False)
    atomic_write_text(new_md, "Dokumen baru memperbarui ketentuan SOP_001.", create_backup=False)

    store.upsert_document(
        doc_id="SOP-001",
        judul="SOP Lama",
        tipe="SOP",
        versi="1.0",
        tanggal_berlaku="2026-01-15",
        status="archived",
        extracted_md_path=str(old_md),
    )
    store.upsert_document(
        doc_id="SOP-002",
        judul="SOP Baru",
        tipe="SOP",
        versi="2.0",
        tanggal_berlaku="2026-02-01",
        status="inbox",
        extracted_md_path=str(new_md),
    )
    store.set_document_relations("SOP-002", prev_doc_id="SOP-001")

    # Add newly discovered sensitive vendor AFTER SOP-001 was archived
    add_custom_term(
        paths.custom_terms_path,
        category="ORG",
        canonical="Vendor Rahasia Alpha",
    )

    bundle = assemble_sanitized_bundle("SOP-002", store=store, paths=paths)
    assert "Vendor Rahasia Alpha" not in bundle.bundle_markdown
    assert "[ORG_01]" in bundle.bundle_markdown
    assert "[DOC_REF_01]" in bundle.bundle_markdown
    assert "[DOC_REF_02]" in bundle.bundle_markdown
    assert "Peta Relasi Dokumen" in bundle.bundle_markdown
