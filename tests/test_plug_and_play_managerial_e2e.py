"""End-to-end tests for plug-and-play self-bootstrap check and full managerial UI decision flow."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from docx import Document
from streamlit.testing.v1 import AppTest


def test_plug_and_play_launcher_check_mode_succeeds() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    res = subprocess.run(
        [sys.executable, str(repo_root / "launch.py"), "--check"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, f"launch.py --check failed: {res.stdout}\n{res.stderr}"
    assert "[OK] DocSanitizer Airlock siap dijalankan" in res.stdout

    sh_res = subprocess.run(
        [str(repo_root / "launch_app.sh"), "--check"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert sh_res.returncode == 0, f"launch_app.sh --check failed: {sh_res.stdout}\n{sh_res.stderr}"
    assert "[OK] DocSanitizer Airlock siap dijalankan" in sh_res.stdout


def test_managerial_one_click_demo_auto_relations_ask_and_decision_docx_e2e(
    tmp_path: Path,
    monkeypatch,
) -> None:
    data_dir = tmp_path / "manager_airlock_data"
    monkeypatch.setenv("DOCSANITIZER_DATA_DIR", str(data_dir))
    app_path = Path(__file__).resolve().parent.parent / "app.py"

    at = AppTest.from_file(str(app_path), default_timeout=20)
    at.run()
    assert not at.exception

    # 1. Manager clicks 1-click "Muat Contoh Kasus Manajerial" in Sidebar
    at.button(key="btn_seed_demo_case").click()
    at.run()
    assert not at.exception

    assert at.session_state["active_doc_id"] == "DATA-KPI-LOG-2026-Q1"
    bundle_res = at.session_state["bundle_result"]
    staging_res = at.session_state["staging_result"]

    # Verify all 3 multi-format documents (Excel KPI + SPK DOCX + SOP DOCX) auto-related into 2-hop bundle!
    bundled_ids = {d.doc_id for d in bundle_res.documents}
    assert bundled_ids == {"DATA-KPI-LOG-2026-Q1", "SPK-LOG-2026-01", "SOP-PROC-2025-01"}

    # Verify Excel KPI metrics are present while sensitive names/amounts in BOTH bundle AND manager's question are masked!
    combined_out = staging_res.combined_prompt_and_bundle
    assert "88.9%" in combined_out
    assert "91.4%" in combined_out
    assert "PT Nusantara Ekspres Mandiri" not in combined_out
    assert "PT Sinar Distribusi Utama" not in combined_out
    assert "Hendra Kusuma" not in combined_out
    assert "240.000.000" not in combined_out
    assert staging_res.objective_masked_count >= 2

    # 2. Simulate pasting AI Agent's Decision Matrix reply (with Markdown table, NO PAYLOAD_JSON) into Tab 3
    from src.sanitize import load_mapping

    mapping = load_mapping(data_dir / "config" / "mapping.json")
    rev = {v["canonical_value"]: k for k, v in mapping["tokens"].items()}
    vendor_tok = rev["PT Nusantara Ekspres Mandiri"]
    spk_tok = rev["SPK-LOG-2026-01"]
    sop_tok = rev["SOP-PROC-2025-01"]

    simulated_ai_decision = f"""## Ringkasan Evaluasi Kinerja Q1

Berdasarkan evaluasi data terhadap kontrak {spk_tok} dan standar {sop_tok}, mitra **{vendor_tok}** mengalami penurunan OTD di Februari (`91.4%`) dan Maret (`88.9%`).

## Matriks Opsi Keputusan Manajerial

| Opsi | Tindakan | Dampak Operasional |
| --- | --- | --- |
| **Opsi 1** | Terbitkan Surat Teguran & Klaim Denda 2% ke {vendor_tok} | Sesuai klausul {sop_tok} tanpa memutus distribusi |
| **Opsi 2** | Realokasi 40% Rute Semarang ke Vendor Cadangan | Menurunkan risiko keterlambatan Q2 |

**Rekomendasi:** Jalankan **Opsi 1 + Opsi 2** secara bertahap mulai bulan depan.
"""

    at.text_area(key="ai_response_text").set_value(simulated_ai_decision)
    at.button(key="btn_validate_and_restore").click()
    at.run()
    assert not at.exception

    restored = at.session_state["last_restoration"]
    assert restored is not None
    assert restored.draft_docx_path.name == "DATA-KPI-LOG-2026-Q1_laporan_keputusan.docx"
    assert restored.draft_docx_path.exists()
    assert "PT Nusantara Ekspres Mandiri" in restored.unmasked_analysis_markdown
    assert "SPK-LOG-2026-01" in restored.unmasked_analysis_markdown

    rendered_doc = Document(str(restored.draft_docx_path))
    docx_all_text = "\n".join(
        [p.text for p in rendered_doc.paragraphs]
        + [cell.text for t in rendered_doc.tables for r in t.rows for cell in r.cells]
    )
    assert "PT Nusantara Ekspres Mandiri" in docx_all_text
    assert "SOP-PROC-2025-01" in docx_all_text
    assert "Opsi 1" in docx_all_text

    # 3. Clean up demo data in 1 click
    at.button(key="btn_clear_demo_case").click()
    at.run()
    assert not at.exception
    assert at.session_state["active_doc_id"] is None


def test_batch_multifile_ingest_and_one_click_candidate_masking_ui(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import io

    from app import _ingest_batch_files
    from src.paths import get_paths
    from src.relations import RelationStore

    data_dir = tmp_path / "batch_manager_data"
    monkeypatch.setenv("DOCSANITIZER_DATA_DIR", str(data_dir))
    paths = get_paths(init=True)
    store = RelationStore(paths.relasi_db_path)

    class _FakeUpload:
        def __init__(self, name: str, raw: bytes) -> None:
            self.name = name
            self._raw = raw
            self.size = len(raw)

        def getvalue(self) -> bytes:
            return self._raw

    # Create a DOCX contract + CSV evaluation dataset in memory
    contract_buf = io.BytesIO()
    d = Document()
    d.add_heading("KONTRAK JASA KONSULTANSI", level=1)
    d.add_paragraph("Kode: SPK-KONSULTAN-2026-07")
    d.add_paragraph("Mitra: PT Cakrawala Solusi Digital (PIC: Ibu Dewi Lestari)")
    d.add_paragraph("Plafon Biaya: Rp 180.000.000")
    d.save(contract_buf)

    csv_bytes = (
        b"Kontrak;Mitra;Skor_Evaluasi;Realisasi\n"
        b"SPK-KONSULTAN-2026-07;PT Cakrawala Solusi Digital;92%;Rp 165.000.000\n"
    )

    # Simulate Streamlit session_state in headless AppTest context by running batch ingest then opening Tab 2
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=20)
    at.run()
    assert not at.exception

    _ingest_batch_files(
        [
            _FakeUpload("SPK-KONSULTAN-2026-07.docx", contract_buf.getvalue()),
            _FakeUpload("Evaluasi_Konsultan_Q2.csv", csv_bytes),
        ],
        paths,
        store,
    )

    edges = store.list_all_relations()
    assert len(edges) == 1
    assert edges[0]["source_doc_id"] == "EVALUASI_KONSULTAN_Q2"
    assert edges[0]["target_doc_id"] == "SPK-KONSULTAN-2026-07"
    assert edges[0]["auto_detected"] is True

    # Load batch-ingested dataset in UI and test 1-click "Masking Semua Kandidat"
    at.session_state["active_doc_id"] = "EVALUASI_KONSULTAN_Q2"
    at.run()
    assert not at.exception

    # Before clicking "Masking Semua Kandidat", PT Cakrawala Solusi Digital & Dewi Lestari are detected as 1-click candidates
    at.button(key="btn_mask_all_candidates").click()
    at.run()
    assert not at.exception

    clean_bundle = at.session_state["bundle_result"].bundle_markdown
    assert "PT Cakrawala Solusi Digital" not in clean_bundle
    assert "Dewi Lestari" not in clean_bundle
    assert "[ORG_01]" in clean_bundle
    assert "[PERSON_01]" in clean_bundle
    assert "92%" in clean_bundle
