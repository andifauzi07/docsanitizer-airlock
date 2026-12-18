"""Unit, adversarial, E2E, and Streamlit AppTest tests for v2.1 Workspaces & Custom .docx Templates."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from docx import Document
from streamlit.testing.v1 import AppTest

from src.paths import (
    DEFAULT_WORKSPACE_SLUG,
    create_workspace,
    delete_workspace,
    get_active_workspace_slug,
    get_paths,
    list_workspaces,
    normalize_workspace_slug,
    set_active_workspace_slug,
)
from src.prompt_builder import generate_staging_files
from src.relations import RelationStore
from src.restore import (
    detect_response_has_json_payload,
    restore_and_render_outputs,
    validate_ai_response,
)
from src.sanitize import add_custom_term, load_custom_terms, load_mapping, sanitize_text_with_state, save_mapping
from src.template_schema import (
    build_starter_custom_template_bytes,
    delete_custom_template,
    generate_generic_templates,
    inspect_docx_template_variables,
    list_available_templates,
    register_custom_template,
)


def _extract_all_docx_text(docx_path: Path) -> str:
    doc = Document(str(docx_path))
    chunks: list[str] = []
    for sec in doc.sections:
        for hp in sec.header.paragraphs:
            if hp.text.strip():
                chunks.append(hp.text)
    for p in doc.paragraphs:
        if p.text.strip():
            chunks.append(p.text)
    for tbl in doc.tables:
        for row in tbl.rows:
            chunks.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(chunks)


def test_workspace_isolation_cloning_and_security_guards(tmp_path: Path) -> None:
    base_dir = tmp_path / "airlock_data"

    # 1. Default workspace maps directly to base_dir for 100% v2.0 backward compatibility
    default_paths = get_paths(data_dir=base_dir, init=True)
    assert default_paths.workspace_slug == DEFAULT_WORKSPACE_SLUG
    assert default_paths.data_root == base_dir.resolve()

    # Populate default workspace with dictionary term, custom template, minted token, and a document
    add_custom_term(
        default_paths.custom_terms_path,
        category="ORG",
        canonical="PT Garuda Logistik Nusantara",
        aliases=["Garuda Logistik"],
    )
    starter_bytes = build_starter_custom_template_bytes()
    register_custom_template(
        default_paths.custom_templates_dir,
        name="Berita Acara Evaluasi",
        docx_bytes=starter_bytes,
    )

    default_terms = load_custom_terms(default_paths.custom_terms_path)
    default_map = load_mapping(default_paths.mapping_path)
    _, changed = sanitize_text_with_state(
        "Kontrak dengan PT Garuda Logistik Nusantara senilai Rp 250.000.000.",
        custom_terms=default_terms,
        mapping=default_map,
    )
    assert changed
    save_mapping(default_paths.mapping_path, default_map)
    default_store = RelationStore(default_paths.relasi_db_path)
    default_store.upsert_document(
        doc_id="SPK-DEFAULT-01",
        judul="Kontrak Default",
        tipe="SPK",
        versi="1.0",
        tanggal_berlaku="2026-01-10",
    )

    # 2. Create isolated workspace copying custom_terms + custom_templates ONLY
    ws_entry = create_workspace(
        "Audit Vendor Q2",
        description="Evaluasi khusus kuartal 2",
        copy_from_slug=DEFAULT_WORKSPACE_SLUG,
        copy_custom_terms=True,
        copy_custom_templates=True,
        set_active=True,
        data_dir=base_dir,
    )
    assert ws_entry["slug"] == "audit-vendor-q2"
    assert get_active_workspace_slug(data_dir=base_dir) == "audit-vendor-q2"

    q2_paths = get_paths(data_dir=base_dir, workspace="audit-vendor-q2", init=True)
    assert q2_paths.data_root == (base_dir / "workspaces" / "audit-vendor-q2").resolve()

    # Dictionary and custom template WERE copied:
    q2_terms = load_custom_terms(q2_paths.custom_terms_path)
    assert any(t["canonical"] == "PT Garuda Logistik Nusantara" for t in q2_terms["terms"])
    assert (q2_paths.custom_templates_dir / "berita_acara_evaluasi.docx").exists()

    # Mapping tokens and SQLite documents MUST NOT leak from default workspace:
    q2_map = load_mapping(q2_paths.mapping_path)
    assert q2_map["tokens"] == {}
    q2_store = RelationStore(q2_paths.relasi_db_path)
    assert q2_store.list_documents() == []

    # 3. Security guards: path traversal, duplicate slug, and protected default workspace
    with pytest.raises(ValueError, match="tidak diizinkan"):
        normalize_workspace_slug("../keluar")
    with pytest.raises(ValueError, match="sudah ada"):
        create_workspace("Audit Vendor Q2", data_dir=base_dir)
    with pytest.raises(ValueError, match="dilindungi"):
        delete_workspace("default", data_dir=base_dir)

    # 4. Delete custom workspace resets active_workspace cleanly to default
    delete_workspace("audit-vendor-q2", data_dir=base_dir)
    assert not q2_paths.data_root.exists()
    assert get_active_workspace_slug(data_dir=base_dir) == DEFAULT_WORKSPACE_SLUG
    assert [w["slug"] for w in list_workspaces(data_dir=base_dir)] == [DEFAULT_WORKSPACE_SLUG]
    assert len(default_store.list_documents()) == 1


def test_custom_docx_ast_inspection_complex_patterns_and_errors(tmp_path: Path) -> None:
    # Build a rich custom .docx with header placeholder, scalar fields, table loop, string loop, & dotted object
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "DIVISI: {{ kode_divisi }} — RAHASIA"
    doc.add_heading("MEMO PERSETUJUAN ANGGARAN", level=1)
    doc.add_paragraph("Nomor: {{ nomor_memo }} | Tanggal: {{ tanggal_memo }}")
    doc.add_paragraph("Pejabat: {{ pejabat.nama }} ({{ pejabat.jabatan }})")
    doc.add_paragraph("Plafon Biaya: {{ total_anggaran }}")

    tbl = doc.add_table(rows=4, cols=2)
    tbl.rows[0].cells[0].text = "Komponen"
    tbl.rows[0].cells[1].text = "Biaya"
    tbl.rows[1].cells[0].text = "{%tr for pos in rincian_anggaran %}"
    tbl.rows[2].cells[0].text = "{{ pos.komponen }}"
    tbl.rows[2].cells[1].text = "{{ pos.biaya }}"
    tbl.rows[3].cells[0].text = "{%tr endfor %}"

    doc.add_paragraph("{%p for c in catatan_syarat %}")
    doc.add_paragraph("- {{ c }}")
    doc.add_paragraph("{%p endfor %}")

    buf = io.BytesIO()
    doc.save(buf)

    fields = inspect_docx_template_variables(buf.getvalue())
    by_name = {f["name"]: f for f in fields}

    assert set(by_name.keys()) == {
        "kode_divisi",
        "nomor_memo",
        "tanggal_memo",
        "pejabat",
        "total_anggaran",
        "rincian_anggaran",
        "catatan_syarat",
    }
    assert by_name["nomor_memo"]["type"] == "string"
    assert "[DOC_REF_xx]" in by_name["nomor_memo"]["description"]
    assert "[DATE_xx_D...]" in by_name["tanggal_memo"]["description"]
    assert "[AMOUNT_xx]" in by_name["total_anggaran"]["description"]
    assert by_name["pejabat"]["type"] == "object"
    assert by_name["pejabat"]["item_fields"] == ["nama", "jabatan"]
    assert by_name["rincian_anggaran"]["type"] == "array"
    assert by_name["rincian_anggaran"]["item_type"] == "object"
    assert by_name["rincian_anggaran"]["item_fields"] == ["komponen", "biaya"]
    assert by_name["catatan_syarat"]["type"] == "array"
    assert by_name["catatan_syarat"]["item_type"] == "string"

    # Malformed cases:
    # A) Non-docx bytes
    with pytest.raises(ValueError, match="bukan dokumen Word"):
        inspect_docx_template_variables(b"bukan file zip docx")

    # B) Docx without any {{ ... }} tags
    empty_doc = Document()
    empty_doc.add_paragraph("Dokumen statis tanpa variabel Jinja2.")
    empty_buf = io.BytesIO()
    empty_doc.save(empty_buf)
    with pytest.raises(ValueError, match="belum memiliki tag placeholder"):
        inspect_docx_template_variables(empty_buf.getvalue())

    # C) Docx with broken Jinja2 syntax
    bad_doc = Document()
    bad_doc.add_paragraph("Nomor: {{ nomor_surat ")
    bad_buf = io.BytesIO()
    bad_doc.save(bad_buf)
    with pytest.raises(ValueError, match="Sintaks tag placeholder Jinja2"):
        inspect_docx_template_variables(bad_buf.getvalue())

    # D) Built-in templates cannot be deleted
    with pytest.raises(ValueError, match="tidak dapat dihapus"):
        delete_custom_template(tmp_path, "SOP")


def test_custom_template_e2e_prompt_sanitization_and_docx_restoration(tmp_path: Path) -> None:
    paths = get_paths(data_dir=tmp_path / "ws_data", workspace=DEFAULT_WORKSPACE_SLUG, init=True)
    if not (paths.templates_dir / "template_sop.docx").exists():
        generate_generic_templates(paths.templates_dir)

    add_custom_term(
        paths.custom_terms_path,
        category="ORG",
        canonical="PT Sinar Samudera Abadi",
        aliases=["Sinar Samudera"],
    )

    starter_bytes = build_starter_custom_template_bytes()
    _, _, schema = register_custom_template(
        paths.custom_templates_dir,
        # Intentionally include real org name in custom template title to verify prompt metadata sanitization!
        name="Berita Acara Evaluasi PT Sinar Samudera Abadi",
        docx_bytes=starter_bytes,
        description="Format kop resmi PT Sinar Samudera Abadi untuk evaluasi vendor.",
    )
    tpl_id = schema["template_id"]
    avail_ids = [t["template_id"] for t in list_available_templates(paths.templates_dir, paths.custom_templates_dir)]
    assert tpl_id in avail_ids

    # Sanitize source text so tokens exist in mapping.json
    terms = load_custom_terms(paths.custom_terms_path)
    mapping = load_mapping(paths.mapping_path)
    san_res, _ = sanitize_text_with_state(
        "Evaluasi kontrak SPK-SSA-2026-09 bersama PT Sinar Samudera Abadi pada 15 Maret 2026 "
        "dengan potensi denda Rp 45.000.000.",
        custom_terms=terms,
        mapping=mapping,
    )
    save_mapping(paths.mapping_path, mapping)

    staging = generate_staging_files(
        doc_id="BA-EVAL-01",
        template_type=tpl_id,
        bundle_markdown=san_res.clean_text,
        paths=paths,
        user_objective="Susun berita acara evaluasi kuartal ini untuk PT Sinar Samudera Abadi.",
        task_mode="DRAFT_DOCUMENT",
        sanitize_objective=True,
    )

    # CRITICAL PRIVACY CHECK: Company name in custom template title/description MUST NOT leak into AI prompt!
    assert "PT Sinar Samudera Abadi" not in staging.short_prompt
    assert "PT Sinar Samudera Abadi" not in staging.combined_prompt_and_bundle
    assert "[ORG_01]" in staging.short_prompt
    assert "daftar_tindak_lanjut" in staging.short_prompt

    # Simulate AI Agent response using custom template JSON fields (even without PAYLOAD_JSON heading for AUTO detect)
    expected_keys = {f["name"] for f in schema["fields"]}
    ai_reply_no_heading = (
        "Berikut ringkasan analisa kepatuhan [ORG_01] dengan estimasi denda [AMOUNT_01].\n\n"
        "```json\n"
        + json.dumps(
            {
                "nomor_dokumen": "BA/2026/03/01",
                "tanggal_dokumen": "[DATE_01_D0]",
                "pihak_terkait": "[ORG_01]",
                "perihal": "Evaluasi SLA & Penalti Kontrak",
                "nilai_terkait": "[AMOUNT_01]",
                "ringkasan_evaluasi": "Ditemukan keterlambatan pengiriman oleh [ORG_01].",
                "daftar_tindak_lanjut": [
                    {
                        "aspek": "Ketepatan Jadwal",
                        "temuan": "SLA turun di bawah target pada periode [DATE_01_D0]",
                        "tindakan": "Kenakan klaim penalti [AMOUNT_01]",
                    }
                ],
                "keputusan_akhir": "Kontrak dilanjutkan dengan syarat perbaikan SLA oleh [ORG_01].",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n```\n"
    )
    assert detect_response_has_json_payload(ai_reply_no_heading, expected_fields=expected_keys) is True

    val = validate_ai_response(
        ai_reply_no_heading,
        template_type=tpl_id,
        paths=paths,
        require_json_payload=True,
    )
    assert val.is_valid, f"Errors: {val.general_errors} {val.schema_errors} {val.token_issues}"

    restored = restore_and_render_outputs(
        ai_reply_no_heading,
        doc_id="BA-EVAL-01",
        template_type=tpl_id,
        paths=paths,
        require_json_payload=True,
    )
    assert restored.draft_docx_path.exists()
    rendered_text = _extract_all_docx_text(restored.draft_docx_path)
    assert "PT Sinar Samudera Abadi" in rendered_text
    assert "Rp 45.000.000" in rendered_text
    assert "15 Maret 2026" in rendered_text
    assert "Ketepatan Jadwal" in rendered_text
    assert "[ORG_01]" not in rendered_text

    # Clean delete custom template
    delete_custom_template(paths.custom_templates_dir, tpl_id)
    avail_after = [t["template_id"] for t in list_available_templates(paths.templates_dir, paths.custom_templates_dir)]
    assert tpl_id not in avail_after


def test_streamlit_ui_workspace_switching_and_custom_template_dropdowns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "ui_ws_data"
    monkeypatch.setenv("DOCSANITIZER_DATA_DIR", str(data_dir))

    # Create a dedicated case workspace and register a custom template inside it
    create_workspace("Divisi Legal", description="Kasus kontrak legal", set_active=True, data_dir=data_dir)
    legal_paths = get_paths(data_dir=data_dir, workspace="divisi-legal", init=True)
    _, _, custom_schema = register_custom_template(
        legal_paths.custom_templates_dir,
        name="Nota Keputusan Direksi",
        docx_bytes=build_starter_custom_template_bytes(),
    )
    custom_id = custom_schema["template_id"]

    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=25)
    at.run()
    assert not at.exception
    assert len(at.tabs) == 4
    assert at.session_state["active_workspace"] == "divisi-legal"

    # Seed demo case inside 'divisi-legal' workspace
    at.button(key="btn_seed_demo_case").click()
    at.run()
    assert not at.exception

    # Custom template must appear in both Tab 2 and Tab 3 selectboxes for 'divisi-legal'
    expected_label = "Nota Keputusan Direksi (Kustom)"
    assert expected_label in at.selectbox(key="target_template_select").options
    assert expected_label in at.selectbox(key="restore_template_select").options

    # Activate custom template via Tab 4 button
    at.button(key=f"use_ctpl_{custom_id}").click()
    at.run()
    assert not at.exception
    assert at.session_state["target_template_type"] == custom_id

    # Default workspace must remain completely empty and isolated!
    default_paths = get_paths(data_dir=data_dir, workspace=DEFAULT_WORKSPACE_SLUG, init=True)
    default_store = RelationStore(default_paths.relasi_db_path)
    assert default_store.list_documents() == []

    # Switch back to 'default' workspace via sidebar selectbox
    at.selectbox(key="sidebar_workspace_select").select("Workspace Utama (Default)")
    at.run()
    assert not at.exception
    assert at.session_state["active_workspace"] == DEFAULT_WORKSPACE_SLUG
    assert at.session_state.get("active_doc_id") is None
    assert expected_label not in at.selectbox(key="restore_template_select").options

    # Ensure persisted active_workspace reflects the switch
    set_active_workspace_slug(DEFAULT_WORKSPACE_SLUG, data_dir=data_dir)
    assert get_active_workspace_slug(data_dir=data_dir) == DEFAULT_WORKSPACE_SLUG
