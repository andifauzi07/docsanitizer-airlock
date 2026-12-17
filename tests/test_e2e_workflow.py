"""End-to-end offline workflow integration test covering ingestion through archive."""

from __future__ import annotations

import json
import py_compile
from pathlib import Path

import pymupdf
from docx import Document

from src.bundle import assemble_sanitized_bundle
from src.extractor import extract_document
from src.paths import atomic_write_text, get_paths
from src.prompt_builder import generate_staging_files
from src.relations import RelationStore
from src.restore import (
    apply_token_replacements,
    restore_and_render_outputs,
    validate_ai_response,
)
from src.sanitize import add_custom_term, add_ignore_term
from src.template_schema import generate_generic_templates, validate_all_templates


def test_full_end_to_end_offline_airlock_workflow(tmp_path: Path, monkeypatch) -> None:
    data_dir = tmp_path / "airlock_data"
    monkeypatch.setenv("DOCSANITIZER_DATA_DIR", str(data_dir))
    paths = get_paths(init=True)

    # Ensure templates exist and match schemas
    if not (paths.templates_dir / "template_spk.docx").exists():
        generate_generic_templates(paths.templates_dir)
    for tpl_res in validate_all_templates(paths.templates_dir):
        assert tpl_res.is_valid

    store = RelationStore(paths.relasi_db_path)

    # 1. Create archived reference PDF (SOP) and previous DOCX (SPK v1)
    ref_pdf = paths.inbox_dir / "SOP_Pengadaan.pdf"
    pdf_doc = pymupdf.open()
    p1 = pdf_doc.new_page()
    p1.insert_text((50, 80), "SOP/PROC/2025/009 - Prosedur Pengadaan Mitra PT Vendor Utama")
    p1.insert_text((50, 120), "Setiap kontrak wajib mencantumkan NPWP dan rekening resmi.")
    pdf_doc.save(str(ref_pdf))
    pdf_doc.close()

    ext_ref = extract_document(ref_pdf)
    ref_md = paths.extracted_dir / "SOP-2025-009.md"
    atomic_write_text(ref_md, ext_ref.markdown, create_backup=False)
    store.upsert_document(
        doc_id="SOP-2025-009",
        judul="SOP Pengadaan",
        tipe="SOP",
        versi="1.0",
        tanggal_berlaku="2025-06-01",
        status="inbox",
        source_filename=ref_pdf.name,
        source_path=str(ref_pdf),
        extracted_md_path=str(ref_md),
    )
    store.archive_document("SOP-2025-009", paths)

    # Active SPK DOCX
    spk_docx = paths.inbox_dir / "SPK_2026_001.docx"
    d = Document()
    d.add_heading("SURAT PERINTAH KERJA", level=1)
    d.add_paragraph("Nomor: 001/SPK-IT/2026")
    d.add_paragraph("Pihak Pertama: PT Klien Sentosa")
    d.add_paragraph("Pihak Kedua: PT Vendor Utama (PIC: Andi Wijaya, andi@vendorutama.co.id)")
    d.add_paragraph("Berlaku: 10 Januari 2026 sampai 10 Januari 2027")
    d.add_paragraph("Nilai: Rp 100.000.000,- (seratus juta rupiah)")
    d.add_paragraph("No. Rekening: 1370098765432 | NPWP: 01.234.567.8-901.000")
    d.add_paragraph("Nomor Tiket Proyek: 998877665544")
    d.save(str(spk_docx))

    ext_spk = extract_document(spk_docx)
    spk_md = paths.extracted_dir / "SPK-2026-001.md"
    atomic_write_text(spk_md, ext_spk.markdown, create_backup=False)
    store.upsert_document(
        doc_id="SPK-2026-001",
        judul="SPK Pemeliharaan Sistem",
        tipe="SPK",
        versi="1.0",
        tanggal_berlaku="2026-01-10",
        status="inbox",
        source_filename=spk_docx.name,
        source_path=str(spk_docx),
        extracted_md_path=str(spk_md),
    )
    store.set_document_relations("SPK-2026-001", ref_docs=["SOP-2025-009"])

    # 2. Dictionary setup & Gerbang Review iterative resolution
    add_custom_term(paths.custom_terms_path, category="ORG", canonical="PT Klien Sentosa")
    add_custom_term(paths.custom_terms_path, category="ORG", canonical="PT Vendor Utama")
    add_custom_term(paths.custom_terms_path, category="PERSON", canonical="Andi Wijaya")

    bundle_initial = assemble_sanitized_bundle("SPK-2026-001", store=store, paths=paths)
    assert "PT Klien Sentosa" not in bundle_initial.bundle_markdown
    assert "PT Vendor Utama" not in bundle_initial.bundle_markdown
    assert "Andi Wijaya" not in bundle_initial.bundle_markdown
    assert "andi@vendorutama.co.id" not in bundle_initial.bundle_markdown
    assert [w.value for w in bundle_initial.warnings] == ["998877665544"]

    # Ignore floating ticket code and re-sanitize
    add_ignore_term(paths.custom_terms_path, "998877665544")
    bundle_clean = assemble_sanitized_bundle("SPK-2026-001", store=store, paths=paths)
    assert bundle_clean.warnings == []

    # 3. Generate staging files
    staging = generate_staging_files(
        doc_id="SPK-2026-001",
        template_type="SPK",
        bundle_markdown=bundle_clean.bundle_markdown,
        paths=paths,
    )
    assert staging.bundle_clean_path.exists()
    assert staging.prompt_template_path.exists()

    # 4. Simulated AI response with a typo token ([ORG_1]) repaired via 1-click flow
    # Find the actual assigned tokens from the bundle
    # Note: SOP-2025-009 had PT Vendor Utama too, so let's locate tokens dynamically or check mapping
    from src.sanitize import load_mapping

    mapping = load_mapping(paths.mapping_path)
    rev = {v["canonical_value"]: k for k, v in mapping["tokens"].items()}
    org1_tok = rev["PT Klien Sentosa"]
    org2_tok = rev["PT Vendor Utama"]
    person_tok = rev["Andi Wijaya"]
    amt_tok = rev["Rp 100.000.000,-"]
    words_tok = rev["seratus juta rupiah"]
    docref_tok = rev["001/SPK-IT/2026"]
    date_tok = rev["10 Januari 2026"]
    bank_tok = rev["1370098765432"]
    npwp_tok = rev["01.234.567.8-901.000"]

    bad_org_typo = org1_tok.replace("_0", "_") if "_0" in org1_tok else "[ORG_9]"
    spk_payload = {
        "nomor_dokumen": docref_tok,
        "judul": "SPK Pemeliharaan Sistem Tahap Lanjutan",
        "tanggal_berlaku": date_tok,
        "jangka_waktu": "12 bulan",
        "pihak_pertama": org1_tok,
        "pihak_kedua": f"{org2_tok} (PIC: {person_tok})",
        "ruang_lingkup_pekerjaan": "Pemeliharaan infrastruktur dan layanan.",
        "nilai_kontrak": amt_tok,
        "terbilang": words_tok,
        "ketentuan_pembayaran": f"Pembayaran ke rekening {bank_tok} (NPWP: {npwp_tok}).",
        "ketentuan_khusus": [
            {"judul_pasal": "Pasal 1 - Kewajiban", "isi_pasal": "Mematuhi SOP terkait."},
            {"judul_pasal": "Pasal 2 - Sanksi", "isi_pasal": "[PERLU DIISI MANUAL]"},
        ],
        "referensi_terkait": rev["SOP-2025-009"],
        "penutup": "Draf disusun untuk ditinjau manajemen.",
    }
    ai_raw = f"""### [BAGIAN 1: ANALISA & RINGKASAN]
Kontrak antara {bad_org_typo} dan {org2_tok} merujuk pada {rev["SOP-2025-009"]}.

### [BAGIAN 2: PAYLOAD_JSON]
```json
{json.dumps(spk_payload, indent=2, ensure_ascii=False)}
```
"""

    val_bad = validate_ai_response(ai_raw, template_type="SPK", paths=paths)
    assert not val_bad.is_valid
    assert len(val_bad.token_issues) == 1
    assert val_bad.token_issues[0].token == bad_org_typo
    assert org1_tok in val_bad.token_issues[0].suggestions

    ai_fixed = apply_token_replacements(ai_raw, {bad_org_typo: org1_tok})
    out = restore_and_render_outputs(
        ai_fixed,
        doc_id="SPK-2026-001",
        template_type="SPK",
        paths=paths,
    )
    assert out.analysis_md_path.exists()
    assert out.draft_docx_path.name == "SPK-2026-001_draft.docx"
    assert out.draft_docx_path.exists()

    rendered_docx = Document(str(out.draft_docx_path))
    body_text = "\n".join(p.text for p in rendered_docx.paragraphs)
    assert "PT Klien Sentosa" in body_text
    assert "PT Vendor Utama" in body_text
    assert "Rp 100.000.000,-" in body_text
    assert "[PERLU DIISI MANUAL]" in body_text

    # 5. Archive approved draft & verify re-index
    archived = store.archive_document(
        "SPK-2026-001",
        paths,
        final_file_path=out.draft_docx_path,
        analysis_md_path=out.analysis_md_path,
        new_version="1.1-FINAL",
    )
    assert archived["status"] == "archived"
    assert Path(archived["source_path"]).parent == paths.arsip_dir
    assert Path(archived["extracted_md_path"]).exists()


def test_app_and_launcher_python_syntax() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    py_compile.compile(str(repo_root / "app.py"), doraise=True)
    py_compile.compile(str(repo_root / "launch.py"), doraise=True)


def test_streamlit_app_renders_cleanly_offline(tmp_path: Path, monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("DOCSANITIZER_DATA_DIR", str(tmp_path / "ui_data"))
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=15)
    at.run()
    assert not at.exception
    assert len(at.tabs) == 4


def test_tab2_markdown_review_preview_controls_and_clean_export(tmp_path: Path, monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest

    data_dir = tmp_path / "ui_tab2_data"
    monkeypatch.setenv("DOCSANITIZER_DATA_DIR", str(data_dir))
    paths = get_paths(init=True)
    if not (paths.templates_dir / "template_spk.docx").exists():
        generate_generic_templates(paths.templates_dir)
    store = RelationStore(paths.relasi_db_path)

    ref_md = paths.extracted_dir / "SOP-REF-01.md"
    atomic_write_text(
        ref_md,
        "# SOP Referensi\n\nKetentuan umum pengadaan vendor.\n",
        create_backup=False,
    )
    store.upsert_document(
        doc_id="SOP-REF-01",
        judul="SOP Referensi Pengadaan",
        tipe="SOP",
        versi="1.0",
        tanggal_berlaku="2025-05-01",
        status="archived",
        extracted_md_path=str(ref_md),
    )

    active_md = paths.extracted_dir / "SPK-TEST-01.md"
    atomic_write_text(
        active_md,
        "# Klausul Kontrak <script>alert(1)</script> & Uji\n\n"
        "Pihak Pertama: PT Alpha.\n"
        "Mitra cadangan: PT Mitra Baru (Bapak Budi Santoso).\n"
        "Kode verifikasi: 998877665544.\n\n"
        "| Komponen | Keterangan |\n"
        "| --- | --- |\n"
        "| Rekanan | PT Alpha |\n"
        "| Tiket | 998877665544 |\n",
        create_backup=False,
    )
    store.upsert_document(
        doc_id="SPK-TEST-01",
        judul="SPK Uji Review",
        tipe="SPK",
        versi="1.0",
        tanggal_berlaku="2026-01-10",
        status="inbox",
        extracted_md_path=str(active_md),
    )
    store.set_document_relations("SPK-TEST-01", ref_docs=["SOP-REF-01"])
    add_custom_term(paths.custom_terms_path, category="ORG", canonical="PT Alpha")

    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=15)
    at.session_state["active_doc_id"] = "SPK-TEST-01"
    at.run()
    assert not at.exception

    tab2 = at.tabs[1]
    # Plain text preview text_area and plain-text mode toggle must not exist in Tab 2
    assert len(tab2.text_area) == 0
    assert len(tab2.toggle) == 0
    assert len(tab2.radio) == 0

    # Toolbar controls exist with expected defaults
    assert at.text_input(key="review_search_query").label == "Cari kata / token di pratinjau"
    assert at.selectbox(key="review_doc_filter").value == "ALL"
    assert list(at.multiselect(key="review_highlight_types").value) == [
        "Token Tersensor",
        "Peringatan Angka",
        "Kandidat Perlu Cek",
    ]
    assert at.checkbox(key="review_show_original_tooltip").value is True

    tab2_md_joined = "\n".join(m.value for m in tab2.markdown)
    assert '<div class="airlock-review-box">' in tab2_md_joined
    assert "<table><thead><tr>" in tab2_md_joined
    assert "airlock-badge" in tab2_md_joined
    assert "airlock-warn" in tab2_md_joined
    assert "airlock-hint" in tab2_md_joined
    assert "PT Alpha" in tab2_md_joined  # visible in original-value tooltip
    assert "<script>alert(1)</script>" not in tab2_md_joined
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in tab2_md_joined

    # Interactive search + hiding original tooltip
    at.text_input(key="review_search_query").set_value("Mitra")
    at.checkbox(key="review_show_original_tooltip").uncheck()
    at.run()
    assert not at.exception

    tab2_after_search = "\n".join(m.value for m in at.tabs[1].markdown)
    assert '<mark class="airlock-search">Mitra</mark>' in tab2_after_search
    assert "PT Alpha" not in tab2_after_search

    # Document filter isolates preview to the referenced document
    at.selectbox(key="review_doc_filter").select("SOP-REF-01")
    at.run()
    assert not at.exception
    review_boxes = [m.value for m in at.tabs[1].markdown if '<div class="airlock-review-box">' in m.value]
    assert len(review_boxes) == 1
    assert "Ketentuan umum pengadaan vendor." in review_boxes[0]
    assert "998877665544" not in review_boxes[0]

    # Export files and combined prompt remain pure Markdown without review HTML markup
    staging_bundle_path = paths.staging_dir / "SPK-TEST-01_bundle_clean.md"
    assert staging_bundle_path.exists()
    staging_text = staging_bundle_path.read_text(encoding="utf-8")
    assert "PT Alpha" not in staging_text
    assert "airlock-review-box" not in staging_text
    assert "airlock-badge" not in staging_text
    assert "<span " not in staging_text
    assert "<mark " not in staging_text
    assert "<table>" not in staging_text

    combined_text = at.session_state["staging_result"].combined_prompt_and_bundle
    assert "airlock-review-box" not in combined_text
    assert "<mark " not in combined_text
