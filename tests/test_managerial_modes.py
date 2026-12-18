"""Tests for Managerial Task Modes, prompt auto-sanitization, candidate extraction, and universal report restore."""

from __future__ import annotations

from pathlib import Path

from docx import Document

from src.paths import atomic_write_json, get_paths
from src.prompt_builder import MANAGERIAL_TASK_MODES, generate_staging_files
from src.restore import (
    apply_token_replacements,
    detect_response_has_json_payload,
    restore_and_render_outputs,
    validate_ai_response,
)
from src.review_renderer import extract_sensitive_candidates
from src.sanitize import add_custom_term
from src.template_schema import generate_generic_templates


def _setup_managerial_env(tmp_path: Path):
    paths = get_paths(data_dir=tmp_path / "data", init=True)
    if not (paths.templates_dir / "template_sop.docx").exists():
        generate_generic_templates(paths.templates_dir)

    add_custom_term(
        paths.custom_terms_path,
        category="ORG",
        canonical="PT Mitra Logistik Nusantara",
        aliases=["Mitra Logistik"],
        whole_word=True,
    )
    mapping = {
        "version": 1,
        "anchor_date": "2026-01-10",
        "counters": {"ORG": 1, "DOC_REF": 2, "AMOUNT": 1},
        "tokens": {
            "[ORG_01]": {
                "category": "ORG",
                "canonical_value": "PT Mitra Logistik Nusantara",
                "normalized_key": "org:pt mitra logistik nusantara",
                "variants": ["PT Mitra Logistik Nusantara", "Mitra Logistik"],
            },
            "[DOC_REF_01]": {
                "category": "DOC_REF",
                "canonical_value": "SPK-LOG-2026-01",
                "normalized_key": "docref:SPK-LOG-2026-01",
                "variants": ["SPK-LOG-2026-01"],
            },
            "[DOC_REF_02]": {
                "category": "DOC_REF",
                "canonical_value": "DATA-KPI-Q1",
                "normalized_key": "docref:DATA-KPI-Q1",
                "variants": ["DATA-KPI-Q1"],
            },
            "[AMOUNT_01]": {
                "category": "AMOUNT",
                "canonical_value": "Rp 250.000.000",
                "normalized_key": "amount:idr:250000000",
                "variants": ["Rp 250.000.000"],
            },
        },
    }
    atomic_write_json(paths.mapping_path, mapping, create_backup=False)
    return paths


def test_manager_objective_auto_sanitization_and_all_task_modes(tmp_path: Path) -> None:
    paths = _setup_managerial_env(tmp_path)

    # Manager naturally types real company name, doc_id, and Rupiah amount!
    raw_question = (
        "Evaluasi apakah PT Mitra Logistik Nusantara pada DATA-KPI-Q1 melanggar SLA di SPK-LOG-2026-01 "
        "dengan nilai kontrak Rp 250.000.000, dan berikan opsi keputusan."
    )

    for mode in MANAGERIAL_TASK_MODES:
        res = generate_staging_files(
            doc_id="SPK-LOG-2026-01",
            template_type="SPK",
            bundle_markdown="Isi paket bersih [ORG_01] untuk [DOC_REF_01] & [DOC_REF_02].",
            paths=paths,
            user_objective=raw_question,
            task_mode=mode,
        )
        assert res.task_mode == mode
        assert res.objective_masked_count >= 4
        # Zero leakage of real PII in outgoing prompt!
        assert "PT Mitra Logistik Nusantara" not in res.short_prompt
        assert "250.000.000" not in res.short_prompt
        assert "SPK-LOG-2026-01" not in res.short_prompt
        assert "DATA-KPI-Q1" not in res.short_prompt
        # Exact matching tokens appear in prompt!
        assert "[ORG_01]" in res.short_prompt
        assert "[DOC_REF_01]" in res.short_prompt
        assert "[DOC_REF_02]" in res.short_prompt
        assert "[AMOUNT_01]" in res.short_prompt

        if mode == "DRAFT_DOCUMENT":
            assert res.requires_json_payload is True
            assert "PAYLOAD_JSON" in res.short_prompt
        elif mode == "FOLLOWUP_QUESTION":
            assert res.requires_json_payload is False
            assert "PAKET DOKUMEN BERSIH" not in res.combined_prompt_and_bundle
        else:
            assert res.requires_json_payload is False
            assert "PAYLOAD_JSON" not in res.short_prompt


def test_universal_freeform_decision_report_validation_repair_and_docx_tables(tmp_path: Path) -> None:
    paths = _setup_managerial_env(tmp_path)

    ai_decision_reply_with_typo = """# Nota Pertimbangan Keputusan Evaluasi Vendor

Berdasarkan data [DOC_REF_02] yang mengacu pada kontrak [DOC_REF_01], mitra **[ORG_1]** memiliki nilai kontrak [AMOUNT_01].

## Matriks Opsi Keputusan

| Opsi Keputusan | Kelebihan | Risiko & Implikasi Biaya |
| --- | --- | --- |
| **Opsi A: Renegosiasi SLA** | Layanan [ORG_01] tidak terputus | Terapkan klaim denda atas [DOC_REF_01] |
| **Opsi B: Terminasi Kontrak** | Disiplin kepatuhan tegas | Biaya transisi vendor baru |

- Rekomendasi utama: Pilih **Opsi A** dengan surat teguran resmi kepada `[ORG_01]`.
"""
    assert detect_response_has_json_payload(ai_decision_reply_with_typo) is False

    # Token integrity must catch mistyped [ORG_1] even without PAYLOAD_JSON!
    val_bad = validate_ai_response(
        ai_decision_reply_with_typo,
        paths=paths,
        require_json_payload=False,
    )
    assert not val_bad.is_valid
    assert val_bad.mode == "FREEFORM_REPORT"
    assert val_bad.token_issues[0].token == "[ORG_1]"
    assert "[ORG_01]" in val_bad.token_issues[0].suggestions

    fixed_reply = apply_token_replacements(ai_decision_reply_with_typo, {"[ORG_1]": "[ORG_01]"})
    val_ok = validate_ai_response(fixed_reply, paths=paths, require_json_payload=False)
    assert val_ok.is_valid

    out = restore_and_render_outputs(
        fixed_reply,
        doc_id="EVAL_LOG_Q1",
        paths=paths,
        require_json_payload=False,
    )
    assert out.analysis_md_path.exists()
    assert out.draft_docx_path.name == "EVAL_LOG_Q1_laporan_keputusan.docx"
    assert out.draft_docx_path.exists()

    assert "PT Mitra Logistik Nusantara" in out.unmasked_analysis_markdown
    assert "Rp 250.000.000" in out.unmasked_analysis_markdown
    assert "SPK-LOG-2026-01" in out.unmasked_analysis_markdown

    # Verify generated Word report contains native formatted Word tables and unmasked entities
    doc = Document(str(out.draft_docx_path))
    assert len(doc.tables) >= 2  # metadata table + decision matrix table
    all_docx_text = "\n".join(
        [p.text for p in doc.paragraphs]
        + [cell.text for tbl in doc.tables for row in tbl.rows for cell in row.cells]
    )
    assert "PT Mitra Logistik Nusantara" in all_docx_text
    assert "Opsi A: Renegosiasi SLA" in all_docx_text
    assert "SPK-LOG-2026-01" in all_docx_text


def test_extract_sensitive_candidates_for_one_click_masking() -> None:
    sample_md = (
        "Kontrak ditandatangani oleh Bapak Hendra Wijaya dari PT Sinar Abadi Teknik "
        "bersama Ibu Ratna Sari dan CV Karya Mandiri."
    )
    cands = extract_sensitive_candidates(sample_md, ignore_terms=["CV Karya Mandiri"])
    by_val = {c.value: c for c in cands}
    assert "PT Sinar Abadi Teknik" in by_val
    assert by_val["PT Sinar Abadi Teknik"].suggested_category == "ORG"
    assert "Hendra Wijaya" in by_val
    assert by_val["Hendra Wijaya"].suggested_category == "PERSON"
    assert "Bapak Hendra Wijaya" in by_val["Hendra Wijaya"].suggested_aliases
    assert "CV Karya Mandiri" not in by_val
