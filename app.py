"""DocSanitizer Airlock — Plug-and-Play Managerial Data & Decision Airlock (Streamlit UI)."""

from __future__ import annotations

import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from src.auto_relations import build_relation_mermaid, discover_and_apply_relations
from src.bundle import BundleAssemblyResult, assemble_sanitized_bundle
from src.demo_seed import (
    has_demo_case,
    remove_managerial_demo_case,
    seed_managerial_demo_case,
)
from src.extractor import (
    DOCUMENT_TYPES,
    SUPPORTED_EXTENSIONS,
    ExtractionError,
    ScannedPdfError,
    extract_document,
    infer_document_type,
)
from src.paths import (
    DEFAULT_WORKSPACE_SLUG,
    TOKEN_CATEGORIES,
    AppPaths,
    atomic_write_bytes,
    atomic_write_text,
    backup_path_for,
    create_workspace,
    delete_workspace,
    get_active_workspace_slug,
    get_paths,
    is_cloud_synced_path,
    list_workspaces,
    set_active_workspace_slug,
)
from src.prompt_builder import (
    MANAGERIAL_TASK_MODES,
    PromptStagingResult,
    generate_staging_files,
)
from src.relations import RelationStore
from src.restore import (
    ResponseValidationResult,
    RestorationOutput,
    apply_token_replacements,
    detect_response_has_json_payload,
    restore_and_render_outputs,
    validate_ai_response,
)
from src.review_renderer import (
    REVIEW_HIGHLIGHT_OPTIONS,
    extract_sensitive_candidates,
    get_review_css,
    render_review_legend_html,
    render_review_markdown,
)
from src.sanitize import (
    WarningItem,
    add_custom_term,
    add_ignore_term,
    load_custom_terms,
    load_mapping,
    remove_custom_term,
    remove_ignore_term,
)
from src.template_schema import (
    TEMPLATE_FILES,
    build_starter_custom_template_bytes,
    delete_custom_template,
    generate_generic_templates,
    inspect_docx_template_variables,
    list_available_templates,
    list_custom_templates,
    load_schema_for_type,
    register_custom_template,
    validate_all_templates,
)

UPLOADER_TYPES: list[str] = [ext.lstrip(".") for ext in SUPPORTED_EXTENSIONS]


def _open_local_folder(folder: Path) -> None:
    """Open a local folder in the OS file explorer when supported."""
    if sys.platform.startswith("win") and hasattr(os, "startfile"):
        os.startfile(str(folder))  # type: ignore[attr-defined]


def _render_clipboard_button(label: str, text_to_copy: str, key: str) -> None:
    """Render an offline-safe HTML/JS clipboard copy button."""
    safe_json = json.dumps(text_to_copy).replace("</", "<\\/")
    safe_id = "".join(ch if ch.isalnum() else "_" for ch in key)
    html = f"""
    <div style="margin: 0.25rem 0;">
      <button id="btn_{safe_id}" style="
        background-color: #0e7490;
        color: white;
        border: none;
        border-radius: 6px;
        padding: 0.45rem 0.9rem;
        font-size: 0.9rem;
        font-weight: 600;
        cursor: pointer;
        width: 100%;
      ">{label}</button>
      <div id="msg_{safe_id}" style="font-size: 0.8rem; color: #15803d; margin-top: 4px; min-height: 1rem;"></div>
    </div>
    <script>
      (function() {{
        const btn = document.getElementById("btn_{safe_id}");
        const msg = document.getElementById("msg_{safe_id}");
        const text = {safe_json};
        btn.addEventListener("click", async function() {{
          try {{
            await navigator.clipboard.writeText(text);
            msg.textContent = "Tersalin ke clipboard!";
            msg.style.color = "#15803d";
          }} catch (err) {{
            const ta = document.createElement("textarea");
            ta.value = text;
            document.body.appendChild(ta);
            ta.select();
            document.execCommand("copy");
            document.body.removeChild(ta);
            msg.textContent = "Tersalin ke clipboard (fallback).";
            msg.style.color = "#15803d";
          }}
        }});
      }})();
    </script>
    """
    components.html(html, height=68)


def _ensure_templates_ready(paths: AppPaths) -> list[Any]:
    missing_tpl = any(
        not (paths.templates_dir / docx_name).exists()
        for docx_name, _ in TEMPLATE_FILES.values()
    )
    if missing_tpl:
        generate_generic_templates(paths.templates_dir)
    return validate_all_templates(
        paths.templates_dir,
        custom_templates_dir=paths.custom_templates_dir,
    )


def _get_template_options(paths: AppPaths) -> tuple[list[str], dict[str, str]]:
    """Return ordered template IDs and display labels for SOP, SPK, and workspace custom templates."""
    items = list_available_templates(paths.templates_dir, paths.custom_templates_dir)
    ids: list[str] = []
    labels: dict[str, str] = {}
    for item in items:
        tid = str(item["template_id"])
        ids.append(tid)
        if item.get("is_custom"):
            labels[tid] = f"{item['title']} (Kustom)"
        else:
            labels[tid] = f"{tid} (Standar)"
    return ids, labels


def _reset_workspace_transient_state() -> None:
    """Clear document/bundle/validation widget session state when switching workspaces."""
    transient_keys = (
        "active_doc_id",
        "draft_doc_id",
        "draft_judul",
        "draft_tipe",
        "draft_versi",
        "draft_tanggal",
        "draft_source_path",
        "draft_source_filename",
        "draft_extracted_md",
        "last_uploaded_sig",
        "last_extract_error",
        "bundle_result",
        "staging_result",
        "selected_related_ids",
        "last_validation",
        "last_restoration",
        "last_auto_relation_notes",
        "target_template_type",
        "ai_response_text",
        "user_objective",
        "user_objective_input",
        "restore_doc_id_input",
    )
    for key in transient_keys:
        st.session_state.pop(key, None)


def _suggest_doc_id_from_filename(filename: str) -> str:
    stem = Path(filename).stem.strip()
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in stem)
    return cleaned.strip("_").upper() or f"DOC_{date.today().strftime('%Y%m%d')}"


def _default_task_mode_for_doc(doc: dict[str, Any] | None) -> str:
    if doc is None:
        return "EVALUATION_AUDIT"
    tipe = str(doc.get("tipe") or "").upper()
    if tipe in ("DATA_EVALUASI", "LAPORAN"):
        return "EVALUATION_AUDIT"
    if tipe == "MEMO":
        return "DECISION_BRIEF"
    return "EVALUATION_AUDIT"


def _activate_focus_doc_state(doc_id: str | None, *, objective: str | None = None) -> None:
    """Keep Tab 2 and Tab 3 widget session keys synchronized when active_doc_id changes."""
    st.session_state["active_doc_id"] = doc_id
    st.session_state["draft_doc_id"] = doc_id or ""
    st.session_state["restore_doc_id_input"] = doc_id or "LAPORAN_MANAJERIAL"
    if objective is not None:
        st.session_state["user_objective"] = objective
        st.session_state["user_objective_input"] = objective


def _refresh_bundle_and_staging(
    doc_id: str,
    *,
    store: RelationStore,
    paths: AppPaths,
    template_type: str,
    selected_related_ids: list[str] | None,
    user_objective: str,
    task_mode: str = "EVALUATION_AUDIT",
    default_hops: int = 2,
) -> tuple[BundleAssemblyResult, PromptStagingResult]:
    bundle_res = assemble_sanitized_bundle(
        doc_id,
        store=store,
        paths=paths,
        selected_related_ids=selected_related_ids,
        default_hops=default_hops,
        include_reverse_ref=True,
        persist_mapping=True,
    )
    staging_res = generate_staging_files(
        doc_id=doc_id,
        template_type=template_type,
        bundle_markdown=bundle_res.bundle_markdown,
        paths=paths,
        user_objective=user_objective,
        task_mode=task_mode,
        sanitize_objective=True,
    )
    st.session_state["bundle_result"] = bundle_res
    st.session_state["staging_result"] = staging_res
    return bundle_res, staging_res


def _render_sidebar(paths: AppPaths, store: RelationStore, tpl_results: list[Any]) -> None:
    st.sidebar.title("DocSanitizer Airlock")
    st.sidebar.caption("Managerial Data & Decision Airlock")

    workspaces = list_workspaces()
    ws_by_slug = {str(w["slug"]): w for w in workspaces}
    ws_slugs = list(ws_by_slug.keys())
    cur_ws = paths.workspace_slug if paths.workspace_slug in ws_by_slug else DEFAULT_WORKSPACE_SLUG

    selected_ws = st.sidebar.selectbox(
        "Kasus / Workspace Aktif",
        options=ws_slugs,
        index=ws_slugs.index(cur_ws),
        format_func=lambda s: (
            str(ws_by_slug[s]["name"])
            if s == DEFAULT_WORKSPACE_SLUG
            else f"{ws_by_slug[s]['name']} ({s})"
        ),
        key="sidebar_workspace_select",
        help="Setiap workspace memiliki dokumen, relasi SQLite, dan tabel token mapping.json yang terisolasi.",
    )
    if selected_ws != paths.workspace_slug:
        set_active_workspace_slug(selected_ws)
        st.session_state["active_workspace"] = selected_ws
        _reset_workspace_transient_state()
        st.rerun()

    ws_desc = str(ws_by_slug.get(cur_ws, {}).get("description") or "").strip()
    if ws_desc:
        st.sidebar.caption(ws_desc)

    with st.sidebar.expander("+ Buat Kasus / Workspace Baru", expanded=False):
        with st.form("sidebar_create_workspace_form"):
            new_ws_name = st.text_input(
                "Nama Kasus / Divisi",
                placeholder="Contoh: Audit Logistik Q2",
                key="new_ws_name_input",
            )
            new_ws_desc = st.text_input(
                "Deskripsi Singkat (opsional)",
                placeholder="Evaluasi SLA & kontrak vendor Q2",
                key="new_ws_desc_input",
            )
            copy_terms_chk = st.checkbox(
                "Salin kamus istilah (custom_terms.json) saat ini",
                value=True,
                key="new_ws_copy_terms",
            )
            copy_tpl_chk = st.checkbox(
                "Salin template Word (.docx) kustom saat ini",
                value=True,
                key="new_ws_copy_tpls",
            )
            if st.form_submit_button("Buat & Aktifkan Workspace", use_container_width=True):
                try:
                    created = create_workspace(
                        new_ws_name,
                        description=new_ws_desc,
                        copy_from_slug=paths.workspace_slug,
                        copy_custom_terms=copy_terms_chk,
                        copy_custom_templates=copy_tpl_chk,
                        set_active=True,
                    )
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    st.session_state["active_workspace"] = str(created["slug"])
                    _reset_workspace_transient_state()
                    st.rerun()

    active_id = st.session_state.get("active_doc_id")
    if active_id:
        st.sidebar.success(f"Fokus Aktif: `{active_id}`")
    else:
        st.sidebar.info("Belum ada data/dokumen aktif. Unggah di Tab 1 atau muat contoh kasus di bawah.")

    st.sidebar.divider()
    st.sidebar.subheader("Mulai Cepat (Plug & Play)")
    if st.sidebar.button(
        "Muat Contoh Kasus Manajerial",
        key="btn_seed_demo_case",
        help="Membuat contoh SOP + Kontrak SPK + Tabel Excel KPI Q1 yang otomatis saling berelasi.",
        use_container_width=True,
    ):
        demo_info = seed_managerial_demo_case(paths, store)
        primary_id = demo_info["primary_doc_id"]
        demo_obj = (
            "Evaluasi capaian SLA PT Nusantara Ekspres Mandiri pada Q1 terhadap target SOP-PROC-2025-01 "
            "dan SPK-LOG-2026-01, hitung indikasi penalti, serta rekomendasikan keputusan manajerial."
        )
        _activate_focus_doc_state(primary_id, objective=demo_obj)
        st.session_state["managerial_task_mode"] = "DECISION_BRIEF"
        st.session_state["managerial_task_mode_select"] = "DECISION_BRIEF"
        st.session_state["selected_related_ids"] = None
        _refresh_bundle_and_staging(
            primary_id,
            store=store,
            paths=paths,
            template_type="SPK",
            selected_related_ids=None,
            user_objective=demo_obj,
            task_mode="DECISION_BRIEF",
            default_hops=2,
        )
        st.sidebar.success(
            f"Paket contoh dimuat (3 berkas + {demo_info['relations_applied']} relasi otomatis)! Buka **Tab 2**."
        )
        st.rerun()

    if has_demo_case(store) and st.sidebar.button(
        "Bersihkan Data Contoh",
        key="btn_clear_demo_case",
        use_container_width=True,
    ):
        remove_managerial_demo_case(paths, store)
        if st.session_state.get("active_doc_id") in ("SOP-PROC-2025-01", "SPK-LOG-2026-01", "DATA-KPI-LOG-2026-Q1"):
            _activate_focus_doc_state(None, objective="")
            st.session_state["bundle_result"] = None
            st.session_state["staging_result"] = None
        st.rerun()

    st.sidebar.divider()
    st.sidebar.subheader("Isolasi Data Lokal")
    st.sidebar.code(str(paths.data_root), language="text")
    if is_cloud_synced_path(paths.data_root):
        st.sidebar.warning(
            "Direktori data berada di dalam folder sinkronisasi cloud (OneDrive/Drive/Dropbox). "
            "Disarankan menyetel `DOCSANITIZER_DATA_DIR` ke folder lokal di luar cloud sync."
        )
    else:
        st.sidebar.caption("100% Offline Airlock aktif (tanpa koneksi keluar).")

    st.sidebar.divider()
    st.sidebar.subheader("Status Workspace")
    custom_tpl_count = sum(1 for res in tpl_results if str(res.template_id).startswith("CUSTOM:"))
    all_valid = all(res.is_valid for res in tpl_results)
    if all_valid:
        if custom_tpl_count > 0:
            st.sidebar.success(f"Template SOP, SPK + {custom_tpl_count} kustom siap pakai.")
        else:
            st.sidebar.success("Template SOP & SPK siap pakai.")
    else:
        for res in tpl_results:
            if not res.is_valid:
                st.sidebar.error(
                    f"Template {res.template_id} tidak sinkron: "
                    f"hilang di skema={res.missing_in_schema}, hilang di docx={res.missing_in_template}"
                )

    docs = store.list_documents()
    edges = store.list_all_relations()
    archived_count = sum(1 for d in docs if d["status"] == "archived")
    inbox_count = sum(1 for d in docs if d["status"] == "inbox")
    st.sidebar.caption(f"Terindeks: {inbox_count} aktif | {archived_count} arsip | {len(edges)} tautan relasi")


def _render_relation_network_panel(paths: AppPaths, store: RelationStore) -> None:
    docs = store.list_documents()
    if len(docs) < 2:
        return

    edges = store.list_all_relations()
    st.divider()
    hdr_l, hdr_r = st.columns([3, 1])
    hdr_l.subheader("Peta Jaringan Relasi Dokumen & Data")
    if hdr_r.button("Deteksi Ulang Relasi Otomatis", key="btn_rediscover_relations", use_container_width=True):
        rep = discover_and_apply_relations(store, paths, apply=True)
        st.session_state["last_auto_relation_notes"] = [
            f"`{r.source_doc_id}` -> `{r.target_doc_id}` ({r.relation_type}): {r.reason}"
            for r in rep.discovered
            if r.applied
        ]
        st.rerun()

    if st.session_state.get("last_auto_relation_notes"):
        notes = st.session_state["last_auto_relation_notes"]
        st.success(
            "Relasi baru otomatis terhubung:\n" + "\n".join(f"- {n}" for n in notes)
        )

    if edges:
        edge_rows = [
            {
                "Dari Dokumen / Data": e["source_doc_id"],
                "Jenis Relasi": "Versi Lanjut (NEXT)" if e["relation_type"] == "NEXT" else "Rujukan / Terkait (REF)",
                "Ke Dokumen Acuan": e["target_doc_id"],
                "Sumber": "Otomatis" if e["auto_detected"] else "Manual",
                "Alasan / Konteks": e["relation_reason"] or "Ditautkan manual oleh pengguna",
            }
            for e in edges
        ]
        st.dataframe(edge_rows, use_container_width=True, hide_index=True)
        with st.expander("Lihat Diagram Alur Relasi (Mermaid)", expanded=False):
            mermaid_src = build_relation_mermaid(store, focus_doc_id=st.session_state.get("active_doc_id"))
            st.code(mermaid_src, language="mermaid")
    else:
        st.caption(
            "Belum ada relasi terdeteksi di antara dokumen saat ini. Klik **Deteksi Ulang Relasi Otomatis** "
            "atau tautkan secara manual pada formulir metadata."
        )


def _ingest_batch_files(uploaded_files: list[Any], paths: AppPaths, store: RelationStore) -> None:
    ingested_ids: list[str] = []
    errors: list[str] = []
    today_iso = date.today().isoformat()

    for up in uploaded_files:
        inbox_dest = paths.inbox_dir / up.name
        atomic_write_bytes(inbox_dest, up.getvalue(), create_backup=False)
        try:
            extraction = extract_document(inbox_dest)
        except (ScannedPdfError, ExtractionError) as exc:
            errors.append(f"{up.name}: {exc}")
            continue

        doc_id = _suggest_doc_id_from_filename(up.name)
        safe_id = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in doc_id)
        md_dest = paths.extracted_dir / f"{safe_id}.md"
        atomic_write_text(md_dest, extraction.markdown, create_backup=False)

        existing = store.get_document(doc_id)
        store.upsert_document(
            doc_id=doc_id,
            judul=existing["judul"] if existing else Path(up.name).stem.replace("_", " ").replace("-", " "),
            tipe=existing["tipe"] if existing else infer_document_type(up.name),
            versi=existing["versi"] if existing else "1.0",
            tanggal_berlaku=existing["tanggal_berlaku"] if existing else today_iso,
            status=existing["status"] if existing else "inbox",
            source_filename=up.name,
            source_path=str(inbox_dest),
            extracted_md_path=str(md_dest),
        )
        ingested_ids.append(doc_id)

    for err in errors:
        st.error(err)

    if ingested_ids:
        rel_report = discover_and_apply_relations(
            store,
            paths,
            focus_doc_ids=ingested_ids,
            apply=True,
        )
        st.session_state["last_auto_relation_notes"] = [
            f"`{r.source_doc_id}` -> `{r.target_doc_id}` ({r.relation_type}): {r.reason}"
            for r in rel_report.discovered
            if r.applied
        ]
        primary_id = ingested_ids[-1]
        primary_doc = store.get_document(primary_id)
        _activate_focus_doc_state(primary_id)
        st.session_state["selected_related_ids"] = None
        mode = _default_task_mode_for_doc(primary_doc)
        st.session_state["managerial_task_mode"] = mode
        tpl = primary_doc["tipe"] if primary_doc and primary_doc["tipe"] in ("SOP", "SPK") else "SOP"
        _refresh_bundle_and_staging(
            primary_id,
            store=store,
            paths=paths,
            template_type=tpl,
            selected_related_ids=None,
            user_objective=st.session_state.get("user_objective", ""),
            task_mode=mode,
            default_hops=2,
        )
        st.success(
            f"Berhasil mengunggah {len(ingested_ids)} berkas ({', '.join(ingested_ids)}) dan menghubungkan "
            f"{rel_report.applied_count} relasi otomatis! Lanjut ke **Tab 2: Tanya Agent & Review**."
        )


def _render_tab1_ingest(paths: AppPaths, store: RelationStore) -> None:
    st.header("1. Unggah Data / Dokumen & Peta Relasi Otomatis")
    st.write(
        "Unggah satu atau banyak file sekaligus (`.xlsx`, `.csv`, `.tsv`, `.docx`, `.pdf` digital, `.md`, `.txt`). "
        "Dokumen dan tabel data yang saling berkaitan akan dihubungkan secara otomatis."
    )

    col_upload, col_existing = st.columns([3, 2])
    with col_upload:
        uploaded_list = st.file_uploader(
            "Unggah Dokumen / Spreadsheet Evaluasi (Bisa Pilih Banyak File Sekaligus)",
            type=UPLOADER_TYPES,
            accept_multiple_files=True,
            key="uploader_docs_multi",
        )
        if uploaded_list:
            if len(uploaded_list) > 1:
                st.info(
                    f"**{len(uploaded_list)} berkas dipilih** siap diimpor dan dipetakan relasinya secara otomatis:"
                )
                preview_rows = [
                    {
                        "Nama File": f.name,
                        "ID Otomatis": _suggest_doc_id_from_filename(f.name),
                        "Tipe Terdeteksi": infer_document_type(f.name),
                        "Ukuran (KB)": round(f.size / 1024, 1),
                    }
                    for f in uploaded_list
                ]
                st.dataframe(preview_rows, use_container_width=True, hide_index=True)
                if st.button(
                    f"Proses {len(uploaded_list)} File Sekaligus & Hubungkan Relasi Otomatis",
                    type="primary",
                    key="btn_batch_ingest",
                ):
                    _ingest_batch_files(uploaded_list, paths, store)
            else:
                uploaded = uploaded_list[0]
                file_sig = f"{uploaded.name}:{uploaded.size}"
                if st.session_state.get("last_uploaded_sig") != file_sig:
                    inbox_dest = paths.inbox_dir / uploaded.name
                    atomic_write_bytes(inbox_dest, uploaded.getvalue(), create_backup=False)
                    try:
                        extraction = extract_document(inbox_dest)
                    except ScannedPdfError as exc:
                        st.error(f"Penolakan PDF Scan: {exc}")
                        st.session_state["last_extract_error"] = str(exc)
                    except ExtractionError as exc:
                        st.error(f"Gagal mengekstrak berkas: {exc}")
                        st.session_state["last_extract_error"] = str(exc)
                    else:
                        st.session_state["last_uploaded_sig"] = file_sig
                        st.session_state["last_extract_error"] = ""
                        st.session_state["draft_source_path"] = str(inbox_dest)
                        st.session_state["draft_source_filename"] = uploaded.name
                        st.session_state["draft_extracted_md"] = extraction.markdown
                        st.session_state["draft_doc_id"] = _suggest_doc_id_from_filename(uploaded.name)
                        st.session_state["draft_judul"] = Path(uploaded.name).stem.replace("_", " ")
                        st.session_state["draft_tipe"] = infer_document_type(uploaded.name)
                        st.success(
                            f"Ekstraksi berhasil ({extraction.source_format.upper()}, "
                            f"{extraction.page_count} bagian/sheet, {extraction.table_count} tabel)."
                        )

        if st.session_state.get("last_extract_error"):
            st.error(st.session_state["last_extract_error"])

    with col_existing:
        all_docs = store.list_documents()
        doc_options = ["(Pilih dokumen/data tersimpan)"] + [
            f"{d['doc_id']} — {d['judul']} [{d['tipe']} | {d['status']}]" for d in all_docs
        ]
        chosen_existing = st.selectbox(
            "Atau Pilih Data / Dokumen yang Sudah Terdaftar",
            options=doc_options,
            key="existing_doc_selector",
        )
        if st.button("Jadikan Fokus Aktif", disabled=(chosen_existing == doc_options[0])):
            chosen_id = chosen_existing.split(" — ", 1)[0]
            loaded = store.get_document(chosen_id)
            if loaded is not None:
                _activate_focus_doc_state(loaded["doc_id"])
                st.session_state["draft_judul"] = loaded["judul"]
                st.session_state["draft_tipe"] = loaded["tipe"]
                st.session_state["draft_versi"] = loaded["versi"]
                st.session_state["draft_tanggal"] = loaded["tanggal_berlaku"]
                st.session_state["draft_source_path"] = loaded["source_path"]
                st.session_state["draft_source_filename"] = loaded["source_filename"]
                if loaded["extracted_md_path"] and Path(loaded["extracted_md_path"]).exists():
                    st.session_state["draft_extracted_md"] = Path(
                        loaded["extracted_md_path"]
                    ).read_text(encoding="utf-8")
                else:
                    st.session_state["draft_extracted_md"] = ""
                st.session_state["selected_related_ids"] = None
                st.success(f"`{loaded['doc_id']}` dimuat sebagai fokus evaluasi aktif.")

    st.divider()
    st.subheader("Detail Metadata & Penyesuaian Relasi")

    all_docs_for_rel = store.list_documents()
    current_doc_id_default = st.session_state.get("draft_doc_id") or st.session_state.get("active_doc_id") or ""
    existing_meta = store.get_document(current_doc_id_default) if current_doc_id_default else None

    with st.form("metadata_relations_form"):
        c1, c2, c3, c4 = st.columns([2, 3, 1.4, 0.8])
        doc_id_input = c1.text_input(
            "ID Dokumen / Data (doc_id)",
            value=current_doc_id_default,
            help="Contoh: DATA-KPI-Q1, SPK-LOG-2026-01, atau SOP-PROC-01",
        )
        judul_input = c2.text_input(
            "Judul Dokumen / Dataset",
            value=st.session_state.get("draft_judul") or (existing_meta["judul"] if existing_meta else ""),
        )
        tipe_choices = list(DOCUMENT_TYPES)
        default_tipe = st.session_state.get("draft_tipe") or (existing_meta["tipe"] if existing_meta else "SOP")
        tipe_idx = tipe_choices.index(default_tipe) if default_tipe in tipe_choices else 0
        tipe_input = c3.selectbox("Tipe", options=tipe_choices, index=tipe_idx)
        versi_input = c4.text_input(
            "Versi",
            value=st.session_state.get("draft_versi") or (existing_meta["versi"] if existing_meta else "1.0"),
        )

        tanggal_input = st.text_input(
            "Tanggal Berlaku / Periode Data (YYYY-MM-DD)",
            value=st.session_state.get("draft_tanggal")
            or (existing_meta["tanggal_berlaku"] if existing_meta else date.today().isoformat()),
        )

        candidate_ids = [d["doc_id"] for d in all_docs_for_rel if d["doc_id"] != doc_id_input.strip()]
        prev_options = ["(Tidak ada)"] + candidate_ids
        next_options = ["(Tidak ada)"] + candidate_ids

        cur_prev = (
            existing_meta["prev_doc_id"]
            if existing_meta and existing_meta.get("prev_doc_id") in candidate_ids
            else "(Tidak ada)"
        )
        cur_next = (
            existing_meta["next_doc_id"]
            if existing_meta and existing_meta.get("next_doc_id") in candidate_ids
            else "(Tidak ada)"
        )
        cur_refs = [r for r in (existing_meta.get("ref_docs", []) if existing_meta else []) if r in candidate_ids]

        r1, r2, r3 = st.columns(3)
        prev_selected = r1.selectbox(
            "Versi Sebelumnya (prev_doc_id — opsional)",
            options=prev_options,
            index=prev_options.index(cur_prev),
        )
        next_selected = r2.selectbox(
            "Versi Sesudahnya (next_doc_id — opsional)",
            options=next_options,
            index=next_options.index(cur_next),
        )
        refs_selected = r3.multiselect(
            "Rujukan Manual Tambahan (ref_docs — opsional)",
            options=candidate_ids,
            default=cur_refs,
        )

        save_submitted = st.form_submit_button(
            "Simpan, Deteksi Relasi Otomatis & Siapkan Paket Analisis",
            type="primary",
        )

    if save_submitted:
        clean_id = doc_id_input.strip()
        raw_md = st.session_state.get("draft_extracted_md", "")
        if not clean_id:
            st.error("ID Dokumen (`doc_id`) wajib diisi.")
        elif not raw_md and not (existing_meta and existing_meta.get("extracted_md_path")):
            st.error("Belum ada data terekstrak. Silakan unggah berkas terlebih dahulu.")
        else:
            safe_id = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in clean_id)
            extracted_path = paths.extracted_dir / f"{safe_id}.md"
            if raw_md:
                atomic_write_text(extracted_path, raw_md, create_backup=False)
            elif existing_meta and existing_meta.get("extracted_md_path"):
                extracted_path = Path(existing_meta["extracted_md_path"])

            saved_doc = store.upsert_document(
                doc_id=clean_id,
                judul=judul_input.strip() or clean_id,
                tipe=tipe_input,
                versi=versi_input.strip() or "1.0",
                tanggal_berlaku=tanggal_input.strip(),
                status=existing_meta["status"] if existing_meta else "inbox",
                source_filename=st.session_state.get("draft_source_filename", ""),
                source_path=st.session_state.get("draft_source_path", ""),
                extracted_md_path=str(extracted_path),
            )
            store.set_document_relations(
                clean_id,
                prev_doc_id=None if prev_selected == "(Tidak ada)" else prev_selected,
                next_doc_id=None if next_selected == "(Tidak ada)" else next_selected,
                ref_docs=refs_selected,
            )
            rel_report = discover_and_apply_relations(
                store,
                paths,
                focus_doc_ids=[clean_id],
                apply=True,
            )
            st.session_state["last_auto_relation_notes"] = [
                f"`{r.source_doc_id}` -> `{r.target_doc_id}` ({r.relation_type}): {r.reason}"
                for r in rel_report.discovered
                if r.applied
            ]

            _activate_focus_doc_state(clean_id)
            st.session_state["draft_judul"] = judul_input.strip() or clean_id
            st.session_state["draft_tipe"] = tipe_input
            st.session_state["draft_versi"] = versi_input.strip() or "1.0"
            st.session_state["draft_tanggal"] = tanggal_input.strip()

            default_tpl = tipe_input if tipe_input in ("SOP", "SPK") else "SOP"
            default_mode = st.session_state.get("managerial_task_mode") or _default_task_mode_for_doc(saved_doc)
            st.session_state["target_template_type"] = default_tpl
            st.session_state["managerial_task_mode"] = default_mode
            st.session_state["selected_related_ids"] = None
            _refresh_bundle_and_staging(
                clean_id,
                store=store,
                paths=paths,
                template_type=default_tpl,
                selected_related_ids=None,
                user_objective=st.session_state.get("user_objective", ""),
                task_mode=default_mode,
                default_hops=2,
            )
            st.success(
                f"`{clean_id}` tersimpan ({rel_report.applied_count} relasi otomatis baru terdeteksi). "
                "Lanjut ke **Tab 2: Tanya Agent & Review**."
            )

    _render_relation_network_panel(paths, store)

    if st.session_state.get("draft_extracted_md"):
        with st.expander("Pratinjau Teks / Tabel Mentah Lokal (Sebelum Sanitasi)", expanded=False):
            st.text_area(
                "Markdown Terekstrak",
                value=st.session_state["draft_extracted_md"],
                height=220,
                disabled=True,
                label_visibility="collapsed",
            )


def _select_review_preview_source(
    bundle_res: BundleAssemblyResult,
    selected_doc_id: str,
) -> tuple[str, list[WarningItem]]:
    """Select full bundle Markdown or a single document entry with its scoped warnings."""
    if selected_doc_id != "ALL":
        for entry in bundle_res.documents:
            if entry.doc_id == selected_doc_id:
                role_label = (
                    "DOKUMEN AKTIF"
                    if entry.role == "ACTIVE"
                    else f"DOKUMEN TERKAIT ({entry.role})"
                )
                doc_markdown = (
                    f"## [{role_label}] {entry.doc_ref_token} — {entry.judul}\n"
                    f"- **Tipe:** {entry.tipe} | **Versi:** {entry.versi} | "
                    f"**Tanggal Berlaku:** {entry.tanggal_berlaku or '-'} | **Status:** {entry.status}\n\n"
                    f"{entry.clean_markdown.strip()}\n"
                )
                return doc_markdown, list(entry.sanitization.warnings)
    return bundle_res.bundle_markdown, list(bundle_res.warnings)


def _render_markdown_review_preview(
    bundle_res: BundleAssemblyResult,
    paths: AppPaths,
) -> None:
    """Render the interactive Markdown Review toolbar, legend, summary, and preview box."""
    st.subheader("Pratinjau Markdown Review Paket Bersih (*_bundle_clean.md)")

    doc_options = ["ALL"] + [doc.doc_id for doc in bundle_res.documents]
    doc_labels = {"ALL": "Semua Dokumen (Paket Lengkap)"}
    for doc in bundle_res.documents:
        doc_labels[doc.doc_id] = f"[{doc.role}] {doc.doc_ref_token} — {doc.judul}"

    if st.session_state.get("review_doc_filter") not in doc_options:
        st.session_state["review_doc_filter"] = "ALL"

    tb1, tb2, tb3 = st.columns([2, 2, 2])
    search_query = tb1.text_input(
        "Cari kata / token di pratinjau",
        placeholder="Contoh: [ORG_01], PT, SLA, 9988...",
        key="review_search_query",
    )
    selected_doc_id = tb2.selectbox(
        "Filter Dokumen",
        options=doc_options,
        format_func=lambda did: doc_labels.get(did, did),
        key="review_doc_filter",
    )
    selected_highlights = tb3.multiselect(
        "Sorotan Aktif",
        options=list(REVIEW_HIGHLIGHT_OPTIONS),
        default=list(REVIEW_HIGHLIGHT_OPTIONS),
        key="review_highlight_types",
    )

    show_original_tooltip = st.checkbox(
        "Tampilkan nilai asli di tooltip (hover)",
        value=True,
        key="review_show_original_tooltip",
        help="Matikan saat berbagi layar untuk menyembunyikan nilai kanonik asli pada tooltip.",
    )

    preview_markdown, preview_warnings = _select_review_preview_source(
        bundle_res,
        selected_doc_id,
    )
    mapping = load_mapping(paths.mapping_path)
    custom_terms = load_custom_terms(paths.custom_terms_path)

    render_res = render_review_markdown(
        preview_markdown,
        mapping=mapping,
        warnings=preview_warnings,
        search_query=search_query,
        highlight_tokens=("Token Tersensor" in selected_highlights),
        highlight_warnings=("Peringatan Angka" in selected_highlights),
        highlight_hints=("Kandidat Perlu Cek" in selected_highlights),
        show_original_tooltip=show_original_tooltip,
        ignore_terms=custom_terms.get("ignore_terms", []),
    )

    st.markdown(
        f"{get_review_css()}\n{render_review_legend_html()}",
        unsafe_allow_html=True,
    )

    summary_parts = [
        f"Sorotan aktif: **{render_res.token_count}** token tersensor",
        f"**{render_res.warning_count}** peringatan angka",
        f"**{render_res.hint_count}** kandidat perlu cek",
    ]
    if search_query.strip():
        safe_q = search_query.strip().replace("`", "'")
        summary_parts.append(
            f"**{render_res.search_match_count}** kecocokan untuk `{safe_q}`"
        )
    st.markdown(" | ".join(summary_parts))

    if search_query.strip() and render_res.search_match_count == 0:
        st.info(f"Tidak ada kecocokan untuk '{search_query.strip()}' pada tampilan dokumen aktif.")

    st.markdown(render_res.html, unsafe_allow_html=True)


def _render_tab2_review_gate(paths: AppPaths, store: RelationStore) -> None:
    st.header("2. Tanya AI Agent, Gerbang Review & Salin Paket")
    active_id = st.session_state.get("active_doc_id")
    if not active_id:
        st.info("Pilih atau unggah data/dokumen terlebih dahulu di Tab 1 (atau klik **Muat Contoh Kasus Manajerial** di panel kiri).")
        return

    active_doc = store.get_document(active_id)
    if active_doc is None:
        st.warning("Dokumen aktif tidak ditemukan di database relasi.")
        return

    mode_keys = list(MANAGERIAL_TASK_MODES.keys())
    default_mode = st.session_state.get("managerial_task_mode") or _default_task_mode_for_doc(active_doc)
    if default_mode not in mode_keys:
        default_mode = "EVALUATION_AUDIT"

    with st.expander("1. Pilih Tugas Manajerial & Lingkup Dokumen Terelasi", expanded=True):
        m_col1, m_col2, m_col3 = st.columns([2.2, 1.1, 1.1])
        task_mode = m_col1.selectbox(
            "Apa yang Ingin Diminta kepada AI Agent?",
            options=mode_keys,
            index=mode_keys.index(default_mode),
            format_func=lambda k: str(MANAGERIAL_TASK_MODES[k]["label"]),
            key="managerial_task_mode_select",
        )
        st.session_state["managerial_task_mode"] = task_mode

        tpl_ids, tpl_labels = _get_template_options(paths)
        tpl_default = st.session_state.get("target_template_type") or (
            active_doc["tipe"] if active_doc["tipe"] in ("SOP", "SPK") else "SOP"
        )
        if tpl_default not in tpl_ids:
            tpl_default = "SOP"
        template_type = m_col2.selectbox(
            "Template Draf (.docx)",
            options=tpl_ids,
            index=tpl_ids.index(tpl_default),
            format_func=lambda k: tpl_labels.get(k, k),
            key="target_template_select",
            disabled=(task_mode != "DRAFT_DOCUMENT"),
            help="Pilih SOP, SPK, atau template Word (.docx) kustom perusahaan yang diunggah di Tab 4.",
        )
        st.session_state["target_template_type"] = template_type

        hops = m_col3.selectbox(
            "Jangkauan Relasi",
            options=[1, 2],
            index=1,
            format_func=lambda h: f"{h}-Hop (Rantai Penuh)" if h == 2 else "1-Hop (Langsung)",
            key="relation_hops_select",
        )

        user_objective = st.text_input(
            "Pertanyaan / Fokus Evaluasi Manajer (Boleh Menyebut Nama/Angka Asli — Otomatis Disamarkan!)",
            value=st.session_state.get("user_objective", ""),
            placeholder=str(MANAGERIAL_TASK_MODES[task_mode]["default_placeholder"]),
            key="user_objective_input",
        )
        st.session_state["user_objective"] = user_objective
        if task_mode == "DRAFT_DOCUMENT":
            st.caption(
                "Tips: Anda juga dapat mengunggah template Word (`.docx`) ber-kop resmi perusahaan sendiri "
                "di **Tab 4 -> B. Template Word Kustom Perusahaan**."
            )

        related_auto = store.get_related_documents(active_id, hops=hops, include_reverse_ref=True)
        other_docs = [d for d in store.list_documents() if d["doc_id"] != active_id]
        rel_by_id = {r["doc_id"]: r for r in related_auto}

        if other_docs:
            rel_labels: dict[str, str] = {}
            for d in other_docs:
                did = d["doc_id"]
                if did in rel_by_id:
                    r_info = rel_by_id[did]
                    reason_str = f" — {r_info['relation_reason']}" if r_info.get("relation_reason") else ""
                    rel_labels[did] = f"{did} [{r_info['relation_role']} | {d['tipe']}] {d['judul']}{reason_str}"
                else:
                    rel_labels[did] = f"{did} [{d['tipe']}] {d['judul']} (Dokumen Lain)"

            default_rel_ids = st.session_state.get("selected_related_ids")
            if default_rel_ids is None:
                default_rel_ids = list(rel_by_id.keys())

            selected_rel_ids = st.multiselect(
                "Dokumen & Tabel Data yang Disertakan ke Paket Konteks",
                options=list(rel_labels.keys()),
                default=[rid for rid in default_rel_ids if rid in rel_labels],
                format_func=lambda rid: rel_labels[rid],
            )
            st.session_state["selected_related_ids"] = selected_rel_ids
        else:
            selected_rel_ids = []
            st.caption("Belum ada dokumen lain di database untuk digabungkan.")

        if st.button("Terapkan Pertanyaan & Segarkan Paket Bersih", type="primary"):
            _refresh_bundle_and_staging(
                active_id,
                store=store,
                paths=paths,
                template_type=template_type,
                selected_related_ids=selected_rel_ids,
                user_objective=user_objective,
                task_mode=task_mode,
                default_hops=hops,
            )
            st.rerun()

    bundle_res: BundleAssemblyResult | None = st.session_state.get("bundle_result")
    staging_res: PromptStagingResult | None = st.session_state.get("staging_result")
    if (
        bundle_res is None
        or bundle_res.active_doc_id != active_id
        or staging_res is None
        or staging_res.template_type != template_type
        or staging_res.task_mode != task_mode
    ):
        bundle_res, staging_res = _refresh_bundle_and_staging(
            active_id,
            store=store,
            paths=paths,
            template_type=template_type,
            selected_related_ids=selected_rel_ids,
            user_objective=user_objective,
            task_mode=task_mode,
            default_hops=hops,
        )

    if staging_res.objective_masked_count > 0:
        st.success(
            f"Proteksi Pertanyaan Aktif: **{staging_res.objective_masked_count} nama/kode/nominal sensitif** "
            f"pada pertanyaan Anda otomatis diubah menjadi token (`{staging_res.sanitized_objective}`)."
        )

    # Summary metrics
    st.subheader("Ringkasan Hasil Sanitasi Paket")
    m1, m2, m3 = st.columns(3)
    m1.metric("Total Entitas Disamarkan", bundle_res.total_masked)
    m2.metric("Dokumen / Dataset Terkait", len(bundle_res.documents))
    m3.metric("Peringatan Angka", len(bundle_res.warnings))

    if bundle_res.counts_by_category:
        cat_cols = st.columns(min(6, len(bundle_res.counts_by_category)))
        for idx, (cat, count) in enumerate(sorted(bundle_res.counts_by_category.items())):
            cat_cols[idx % len(cat_cols)].metric(cat, count)

    # Interactive Warning & 1-Click Candidate Entity Resolution
    st.divider()
    st.subheader("Peringatan & Sensor Cepat 1-Klik")

    custom_terms_now = load_custom_terms(paths.custom_terms_path)
    candidates = extract_sensitive_candidates(
        bundle_res.bundle_markdown,
        ignore_terms=custom_terms_now.get("ignore_terms", []),
    )
    if candidates:
        cand_hdr_l, cand_hdr_r = st.columns([3, 1])
        cand_hdr_l.info(
            f"Terdeteksi **{len(candidates)} kandidat nama organisasi/orang** yang belum masuk kamus. "
            "Sensor dengan 1 klik sebelum mengirim ke AI:"
        )
        if cand_hdr_r.button("Masking Semua Kandidat", key="btn_mask_all_candidates", use_container_width=True):
            for cand in candidates:
                add_custom_term(
                    paths.custom_terms_path,
                    category=cand.suggested_category,
                    canonical=cand.value,
                    aliases=list(cand.suggested_aliases),
                    whole_word=True,
                )
            _refresh_bundle_and_staging(
                active_id,
                store=store,
                paths=paths,
                template_type=template_type,
                selected_related_ids=selected_rel_ids,
                user_objective=user_objective,
                task_mode=task_mode,
                default_hops=hops,
            )
            st.rerun()

        for c_idx, cand in enumerate(candidates[:8]):
            with st.container(border=True):
                cc1, cc2, cc3 = st.columns([3, 1.5, 2])
                cc1.markdown(f"**Kandidat:** `{cand.value}`")
                cc2.caption(f"Kategori: `{cand.suggested_category}`")
                cb1, cb2 = cc3.columns(2)
                if cb1.button("Masking", key=f"cand_mask_{c_idx}_{cand.value}"):
                    add_custom_term(
                        paths.custom_terms_path,
                        category=cand.suggested_category,
                        canonical=cand.value,
                        aliases=list(cand.suggested_aliases),
                        whole_word=True,
                    )
                    _refresh_bundle_and_staging(
                        active_id,
                        store=store,
                        paths=paths,
                        template_type=template_type,
                        selected_related_ids=selected_rel_ids,
                        user_objective=user_objective,
                        task_mode=task_mode,
                        default_hops=hops,
                    )
                    st.rerun()
                if cb2.button("Abaikan", key=f"cand_ign_{c_idx}_{cand.value}"):
                    add_ignore_term(paths.custom_terms_path, cand.value)
                    for al in cand.suggested_aliases:
                        add_ignore_term(paths.custom_terms_path, al)
                    _refresh_bundle_and_staging(
                        active_id,
                        store=store,
                        paths=paths,
                        template_type=template_type,
                        selected_related_ids=selected_rel_ids,
                        user_objective=user_objective,
                        task_mode=task_mode,
                        default_hops=hops,
                    )
                    st.rerun()

    if bundle_res.warnings:
        st.warning(
            f"Ditemukan {len(bundle_res.warnings)} angka 10–16 digit tanpa label konteks. "
            "Tentukan apakah perlu dimasukkan ke kamus atau diabaikan (allowlist):"
        )
        for idx, warn in enumerate(bundle_res.warnings):
            with st.container(border=True):
                w1, w2, w3, w4 = st.columns([2, 3, 2, 2])
                w1.markdown(f"**Nilai:** `{warn.value}`")
                w2.caption(f"Konteks: `...{warn.context}...`")
                chosen_cat = w3.selectbox(
                    "Kategori",
                    options=["BANK_ACCT", "NIK", "NPWP", "PHONE", "DOC_REF", "ORG"],
                    key=f"warn_cat_{idx}_{warn.value}",
                    label_visibility="collapsed",
                )
                b_add, b_ign = w4.columns(2)
                if b_add.button("Masking", key=f"warn_mask_{idx}_{warn.value}", help="Tambahkan ke kamus & sanitasi ulang"):
                    add_custom_term(
                        paths.custom_terms_path,
                        category=chosen_cat,
                        canonical=warn.value,
                        aliases=[warn.value],
                        whole_word=True,
                    )
                    _refresh_bundle_and_staging(
                        active_id,
                        store=store,
                        paths=paths,
                        template_type=template_type,
                        selected_related_ids=selected_rel_ids,
                        user_objective=user_objective,
                        task_mode=task_mode,
                        default_hops=hops,
                    )
                    st.rerun()
                if b_ign.button("Abaikan", key=f"warn_ign_{idx}_{warn.value}", help="Masukkan ke allowlist"):
                    add_ignore_term(paths.custom_terms_path, warn.value)
                    _refresh_bundle_and_staging(
                        active_id,
                        store=store,
                        paths=paths,
                        template_type=template_type,
                        selected_related_ids=selected_rel_ids,
                        user_objective=user_objective,
                        task_mode=task_mode,
                        default_hops=hops,
                    )
                    st.rerun()
    elif not candidates:
        st.success("Seluruh entitas terdeteksi sudah aman tersensor (0 peringatan terbuka).")

    with st.expander("Tambah Manual Istilah Khusus ke Kamus", expanded=False):
        with st.form("quick_add_term_form"):
            q1, q2, q3 = st.columns([2, 2, 1])
            q_canon = q1.text_input("Istilah / Nama Asli", placeholder="Contoh: PT Mitra Abadi")
            q_aliases = q2.text_input("Alias Opsional (pisah koma)", placeholder="Mitra Abadi, PT MA")
            q_cat = q3.selectbox("Kategori", options=list(TOKEN_CATEGORIES), index=0)
            q_whole = st.checkbox("Cocokkan Kata Utuh (Whole Word)", value=True)
            if st.form_submit_button("Simpan ke Kamus & Sanitasi Ulang"):
                if not q_canon.strip():
                    st.error("Istilah asli wajib diisi.")
                else:
                    aliases_list = [a.strip() for a in q_aliases.split(",") if a.strip()]
                    add_custom_term(
                        paths.custom_terms_path,
                        category=q_cat,
                        canonical=q_canon.strip(),
                        aliases=aliases_list,
                        whole_word=q_whole,
                    )
                    _refresh_bundle_and_staging(
                        active_id,
                        store=store,
                        paths=paths,
                        template_type=template_type,
                        selected_related_ids=selected_rel_ids,
                        user_objective=user_objective,
                        task_mode=task_mode,
                        default_hops=hops,
                    )
                    st.success(f"Istilah '{q_canon.strip()}' ditambahkan dan paket disanitasi ulang.")
                    st.rerun()

    # Clean Bundle Markdown Review Preview
    st.divider()
    _render_markdown_review_preview(bundle_res, paths)

    # Dual Export Section
    st.divider()
    st.subheader("Kirim ke AI Agent (Claude / ChatGPT / Codex / Antigravity)")
    exp1, exp2 = st.columns(2)

    with exp1:
        st.markdown("#### Metode A: Salin 1-Klik (Prompt + Data Bersih)")
        st.caption("Paling praktis: klik tombol di bawah lalu langsung Paste (Ctrl+V) ke chat AI Agent Anda.")
        _render_clipboard_button(
            "Salin Gabungan (Prompt + Paket Data Bersih)",
            staging_res.combined_prompt_and_bundle,
            key="copy_combined",
        )
        with st.expander("Lihat Isi Prompt & Paket yang Disalin", expanded=False):
            st.code(staging_res.combined_prompt_and_bundle, language="markdown")

    with exp2:
        st.markdown("#### Metode B: Lampirkan File + Salin Prompt Saja")
        st.caption(f"Cocok untuk paket data berukuran besar (`{staging_res.bundle_clean_path.name}`).")
        _render_clipboard_button(
            "Salin Prompt Instruksi Saja",
            staging_res.short_prompt,
            key="copy_short_prompt",
        )
        b_dl, b_dir = st.columns(2)
        b_dl.download_button(
            "Unduh *_bundle_clean.md",
            data=bundle_res.bundle_markdown.encode("utf-8"),
            file_name=staging_res.bundle_clean_path.name,
            mime="text/markdown",
            use_container_width=True,
        )
        if b_dir.button("Buka Folder Staging", use_container_width=True):
            _open_local_folder(paths.staging_dir)


def _resolve_require_json(
    mode_choice: str,
    response_text: str,
    *,
    template_type: str = "SOP",
    paths: AppPaths | None = None,
) -> bool:
    if mode_choice == "STRUCTURED_TEMPLATE":
        return True
    if mode_choice == "FREEFORM_REPORT":
        return False
    expected_fields: set[str] | None = None
    if paths is not None:
        try:
            _, schema = load_schema_for_type(
                template_type,
                paths.templates_dir,
                custom_templates_dir=paths.custom_templates_dir,
            )
            expected_fields = {str(f["name"]) for f in schema.get("fields", [])}
        except Exception:
            expected_fields = None
    return detect_response_has_json_payload(response_text, expected_fields=expected_fields)


def _render_tab3_restore(paths: AppPaths, store: RelationStore) -> None:
    st.header("3. Buka Sensor Jawaban AI & Unduh Laporan Keputusan (.docx)")
    active_id = st.session_state.get("active_doc_id") or "LAPORAN_MANAJERIAL"
    tpl_ids, tpl_labels = _get_template_options(paths)
    default_tpl = st.session_state.get("target_template_type") or "SOP"
    if default_tpl not in tpl_ids:
        default_tpl = "SOP"

    c1, c2, c3 = st.columns([2, 2, 1.2])
    output_doc_id = c1.text_input("Nama / ID Laporan Output", value=active_id, key="restore_doc_id_input")
    restore_mode_options = ["AUTO", "FREEFORM_REPORT", "STRUCTURED_TEMPLATE"]
    restore_mode_labels = {
        "AUTO": "Otomatis (Laporan Keputusan/Data atau Draf Template)",
        "FREEFORM_REPORT": "Laporan Analisa / Evaluasi / Keputusan (.docx + .md)",
        "STRUCTURED_TEMPLATE": "Draf Template Resmi SOP / SPK / Kustom (Wajib JSON)",
    }
    restore_mode = c2.selectbox(
        "Format Hasil Output",
        options=restore_mode_options,
        format_func=lambda k: restore_mode_labels[k],
        key="restore_mode_select",
    )
    template_type = c3.selectbox(
        "Skema Template",
        options=tpl_ids,
        index=tpl_ids.index(default_tpl),
        format_func=lambda k: tpl_labels.get(k, k),
        key="restore_template_select",
    )

    if "ai_response_text" not in st.session_state:
        st.session_state["ai_response_text"] = ""

    response_input = st.text_area(
        "Tempelkan Jawaban dari AI Agent di Sini (Tabel Data, Evaluasi, Rekomendasi Keputusan, atau JSON Draf)",
        key="ai_response_text",
        height=280,
        placeholder="Tempelkan jawaban AI yang masih berisi token seperti [ORG_01], [AMOUNT_01], [DOC_REF_01]...",
    )

    require_json = _resolve_require_json(
        restore_mode,
        response_input,
        template_type=template_type,
        paths=paths,
    )

    if st.button("Periksa Token & Buka Sensor Jawaban AI", type="primary", key="btn_validate_and_restore"):
        val_res = validate_ai_response(
            response_input,
            template_type=template_type,
            paths=paths,
            require_json_payload=require_json,
        )
        st.session_state["last_validation"] = val_res
        st.session_state["last_require_json"] = require_json
        if val_res.is_valid:
            try:
                output = restore_and_render_outputs(
                    st.session_state["ai_response_text"],
                    doc_id=output_doc_id.strip() or "LAPORAN_MANAJERIAL",
                    template_type=template_type,
                    paths=paths,
                    require_json_payload=require_json,
                )
            except Exception as exc:
                st.error(f"Gagal merender dokumen output: {exc}")
            else:
                st.session_state["last_restoration"] = output
                # Save link to analysis_md_path on active document if registered
                if store.get_document(output_doc_id.strip()) is not None:
                    doc_meta = store.get_document(output_doc_id.strip())
                    assert doc_meta is not None
                    store.upsert_document(
                        doc_id=doc_meta["doc_id"],
                        judul=doc_meta["judul"],
                        tipe=doc_meta["tipe"],
                        versi=doc_meta["versi"],
                        tanggal_berlaku=doc_meta["tanggal_berlaku"],
                        status=doc_meta["status"],
                        analysis_md_path=str(output.analysis_md_path),
                    )

    val_res: ResponseValidationResult | None = st.session_state.get("last_validation")
    active_req_json = bool(st.session_state.get("last_require_json", require_json))

    if val_res is not None:
        for err in val_res.general_errors:
            st.error(err)
        for err in val_res.schema_errors:
            st.error(f"Kesalahan Skema Template: {err}")

        if val_res.token_issues:
            st.error(
                f"De-sanitasi ditahan sementara: ditemukan {len(val_res.token_issues)} token yang salah ketik "
                "atau dikarang oleh AI. Klik tombol perbaikan di bawah:"
            )
            mapping = load_mapping(paths.mapping_path)
            valid_tokens = sorted(mapping.get("tokens", {}).keys()) + ["[PERLU DIISI MANUAL]"]

            for idx, issue in enumerate(val_res.token_issues):
                with st.container(border=True):
                    i1, i2, i3 = st.columns([2, 3, 3])
                    i1.markdown(f"**Token Bermasalah:** `{issue.token}`")
                    i1.caption(f"Lokasi: {', '.join(issue.locations)}")

                    with i2:
                        if issue.suggestions:
                            st.caption("Perbaikan Cepat 1-Klik:")
                            for s_idx, sug in enumerate(issue.suggestions):
                                if st.button(
                                    f"Ganti -> {sug}",
                                    key=f"fix_sug_{idx}_{s_idx}_{issue.token}",
                                ):
                                    st.session_state["ai_response_text"] = apply_token_replacements(
                                        st.session_state["ai_response_text"],
                                        {issue.token: sug},
                                    )
                                    st.session_state["last_validation"] = validate_ai_response(
                                        st.session_state["ai_response_text"],
                                        template_type=template_type,
                                        paths=paths,
                                        require_json_payload=active_req_json,
                                    )
                                    st.rerun()
                        else:
                            if st.button(
                                "Ganti -> [PERLU DIISI MANUAL]",
                                key=f"fix_manual_{idx}_{issue.token}",
                            ):
                                st.session_state["ai_response_text"] = apply_token_replacements(
                                    st.session_state["ai_response_text"],
                                    {issue.token: "[PERLU DIISI MANUAL]"},
                                )
                                st.session_state["last_validation"] = validate_ai_response(
                                    st.session_state["ai_response_text"],
                                    template_type=template_type,
                                    paths=paths,
                                    require_json_payload=active_req_json,
                                )
                                st.rerun()

                    with i3:
                        custom_choice = st.selectbox(
                            "Atau pilih token valid:",
                            options=valid_tokens,
                            key=f"manual_tok_sel_{idx}_{issue.token}",
                        )
                        if st.button("Terapkan Pilihan", key=f"apply_sel_{idx}_{issue.token}"):
                            st.session_state["ai_response_text"] = apply_token_replacements(
                                st.session_state["ai_response_text"],
                                {issue.token: custom_choice},
                            )
                            st.session_state["last_validation"] = validate_ai_response(
                                st.session_state["ai_response_text"],
                                template_type=template_type,
                                paths=paths,
                                require_json_payload=active_req_json,
                            )
                            st.rerun()

        elif val_res.is_valid:
            mode_badge = (
                "Draf Template Resmi (.docx)"
                if val_res.mode == "STRUCTURED_TEMPLATE"
                else "Laporan Analisa & Keputusan Manajerial (.docx)"
            )
            st.success(f"Integritas token LULUS! Mode output: **{mode_badge}**.")

    last_out: RestorationOutput | None = st.session_state.get("last_restoration")
    if last_out is not None and last_out.draft_docx_path.exists():
        st.divider()
        st.subheader("Hasil Akhir (Nama, Nominal & Tanggal Asli Sudah Dipulihkan)")
        d1, d2, d3 = st.columns(3)
        d1.download_button(
            f"Unduh Word ({last_out.draft_docx_path.name})",
            data=last_out.draft_docx_path.read_bytes(),
            file_name=last_out.draft_docx_path.name,
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            use_container_width=True,
            type="primary",
        )
        d2.download_button(
            f"Unduh Markdown ({last_out.analysis_md_path.name})",
            data=last_out.analysis_md_path.read_bytes(),
            file_name=last_out.analysis_md_path.name,
            mime="text/markdown",
            use_container_width=True,
        )
        if d3.button("Buka Folder Output", use_container_width=True):
            _open_local_folder(paths.output_dir)

        with st.expander("Baca Laporan Ter-Unmask Langsung di Layar", expanded=True):
            st.markdown(last_out.unmasked_analysis_markdown)


def _render_custom_template_manager(paths: AppPaths) -> None:
    st.subheader("B. Template Word (.docx) Kustom Perusahaan")
    st.write(
        "Unggah file `.docx` ber-kop resmi perusahaan yang memuat tag `{{ nama_field }}`. "
        "Aplikasi otomatis mendeteksi seluruh variabel (termasuk tabel berulang) tanpa pernah mengirim "
        "berkas template maupun kop surat asli Anda ke AI Agent eksternal."
    )

    g_col1, g_col2 = st.columns([1.4, 2.6])
    g_col1.download_button(
        "Unduh Contoh Starter Template (.docx)",
        data=build_starter_custom_template_bytes(),
        file_name="contoh_template_kustom.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        use_container_width=True,
        key="btn_dl_starter_custom_tpl",
    )
    with g_col2.expander("Panduan Singkat Menulis Tag Placeholder di Microsoft Word", expanded=False):
        st.markdown(
            "- **Isian Teks Tunggal**: ketik `{{ nomor_surat }}`, `{{ tanggal_dokumen }}`, `{{ perihal }}`.\n"
            "- **Baris Tabel Otomatis**: baris atas `{%tr for item in rincian %}`, baris isi "
            "`{{ item.uraian }}` | `{{ item.jumlah }}`, baris penutup `{%tr endfor %}`.\n"
            "- **Paragraf Berulang**: `{%p for pasal in daftar_pasal %}` ... `{{ pasal.isi }}` ... `{%p endfor %}`."
        )

    uploaded_tpl = st.file_uploader(
        "Unggah Template Word Perusahaan (.docx)",
        type=["docx"],
        key="custom_tpl_uploader",
    )
    if uploaded_tpl is not None:
        raw_bytes = uploaded_tpl.getvalue()
        try:
            detected_fields = inspect_docx_template_variables(raw_bytes)
        except ValueError as exc:
            st.error(f"Template Word belum dapat didaftarkan: {exc}")
        else:
            st.success(
                f"Berhasil mendeteksi **{len(detected_fields)} variabel placeholder** dari `{uploaded_tpl.name}`!"
            )
            default_title = Path(uploaded_tpl.name).stem.replace("_", " ").replace("-", " ").strip().title()
            with st.form("register_custom_template_form"):
                tc1, tc2 = st.columns([2, 3])
                tpl_title = tc1.text_input(
                    "Nama Tampilan Template",
                    value=default_title or "Template Kustom",
                )
                tpl_desc = tc2.text_input(
                    "Deskripsi Singkat (opsional)",
                    placeholder="Contoh: Format resmi Berita Acara Evaluasi Vendor",
                )
                st.caption("Pratinjau variabel yang terdeteksi otomatis (sesuaikan label/status wajib bila perlu):")
                overrides: list[dict[str, Any]] = []
                for f_idx, fld in enumerate(detected_fields):
                    fc1, fc2, fc3, fc4 = st.columns([1.8, 1.8, 2.2, 1.0])
                    fname = str(fld["name"])
                    ftype = str(fld["type"])
                    type_badge = ftype
                    if ftype == "array":
                        if fld.get("item_fields"):
                            type_badge = f"array[objek: {', '.join(fld['item_fields'])}]"
                        else:
                            type_badge = "array[teks]"
                    elif ftype == "object" and fld.get("item_fields"):
                        type_badge = f"objek[{', '.join(fld['item_fields'])}]"

                    fc1.markdown(f"`{{{{ {fname} }}}}`")
                    fc2.caption(f"Tipe: `{type_badge}`")
                    lbl_val = fc3.text_input(
                        f"Label {fname}",
                        value=str(fld["label"]),
                        key=f"ctpl_lbl_{uploaded_tpl.name}_{f_idx}_{fname}",
                        label_visibility="collapsed",
                    )
                    req_val = fc4.checkbox(
                        "Wajib",
                        value=bool(fld.get("required", True)),
                        key=f"ctpl_req_{uploaded_tpl.name}_{f_idx}_{fname}",
                    )
                    overrides.append(
                        {
                            "name": fname,
                            "label": lbl_val,
                            "required": req_val,
                        }
                    )

                if st.form_submit_button("Simpan & Aktifkan Template Kustom", type="primary"):
                    try:
                        _, _, saved_schema = register_custom_template(
                            paths.custom_templates_dir,
                            name=tpl_title,
                            docx_bytes=raw_bytes,
                            description=tpl_desc,
                            fields_override=overrides,
                            overwrite=True,
                        )
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        st.session_state["target_template_type"] = str(saved_schema["template_id"])
                        st.success(
                            f"Template **{saved_schema['title']}** (`{saved_schema['template_id']}`) siap dipilih "
                            "di Tab 2 dan Tab 3!"
                        )
                        st.rerun()

    custom_list = list_custom_templates(paths.custom_templates_dir)
    if custom_list:
        st.markdown("**Daftar Template Kustom Terdaftar di Workspace Ini**")
        for item in custom_list:
            tid = str(item["template_id"])
            with st.container(border=True):
                cl1, cl2, cl3 = st.columns([3.5, 1.3, 1.0])
                cl1.markdown(
                    f"**{item['title']}** (`{tid}`) — **{item['field_count']} variabel**  \n"
                    f"*{item['description']}*"
                )
                field_names = ", ".join(f"`{f['name']}`" for f in item["fields"])
                cl1.caption(f"Placeholder: {field_names}")
                if cl2.button("Gunakan di Tab 2/3", key=f"use_ctpl_{tid}", use_container_width=True):
                    st.session_state["target_template_type"] = tid
                    st.session_state["managerial_task_mode"] = "DRAFT_DOCUMENT"
                    st.success(f"Template `{tid}` diaktifkan untuk mode Draf Dokumen.")
                if cl3.button("Hapus", key=f"del_ctpl_{tid}", use_container_width=True):
                    delete_custom_template(paths.custom_templates_dir, tid)
                    if st.session_state.get("target_template_type") == tid:
                        st.session_state["target_template_type"] = "SOP"
                    st.rerun()
    else:
        st.caption("Belum ada template `.docx` kustom di workspace ini (template standar SOP & SPK tetap aktif).")


def _render_tab4_archive_dictionary(paths: AppPaths, store: RelationStore) -> None:
    st.header("4. Arsip, Template Kustom, Kamus & Workspace")

    # Section A: Archive lifecycle
    st.subheader("A. Pengarsipan Dokumen / Data Final")
    docs = store.list_documents()
    if docs:
        doc_choices = [d["doc_id"] for d in docs]
        sel_doc_id = st.selectbox("Pilih Dokumen untuk Diarsipkan", options=doc_choices, key="archive_doc_sel")
        sel_doc = store.get_document(sel_doc_id)

        a1, a2 = st.columns([2, 1])
        final_upload = a1.file_uploader(
            "Unggah File Final Disetujui — opsional (kosongkan untuk mengarsipkan berkas sumber saat ini)",
            type=UPLOADER_TYPES,
            key="archive_final_upload",
        )
        new_ver = a2.text_input(
            "Perbarui Versi Final",
            value=sel_doc["versi"] if sel_doc else "1.0",
            key="archive_new_version",
        )
        if st.button("Setujui & Pindahkan ke Arsip", type="primary"):
            final_path: Path | None = None
            if final_upload is not None:
                temp_dest = paths.inbox_dir / final_upload.name
                atomic_write_bytes(temp_dest, final_upload.getvalue(), create_backup=False)
                final_path = temp_dest
            try:
                archived = store.archive_document(
                    sel_doc_id,
                    paths,
                    final_file_path=final_path,
                    new_version=new_ver,
                )
            except Exception as exc:
                st.error(f"Gagal mengarsipkan dokumen: {exc}")
            else:
                st.success(
                    f"Dokumen `{archived['doc_id']}` berstatus `archived` dan tersimpan di `{archived['source_path']}`."
                )
                st.rerun()

        st.markdown("**Daftar Seluruh Dokumen & Dataset Terindeks (relasi.db)**")
        table_rows = [
            {
                "doc_id": d["doc_id"],
                "judul": d["judul"],
                "tipe": d["tipe"],
                "versi": d["versi"],
                "status": d["status"],
                "prev": d["prev_doc_id"] or "-",
                "next": d["next_doc_id"] or "-",
                "ref": ", ".join(d["ref_docs"]) if d["ref_docs"] else "-",
            }
            for d in docs
        ]
        st.dataframe(table_rows, use_container_width=True, hide_index=True)
    else:
        st.info("Belum ada dokumen terdaftar di `relasi.db`.")

    st.divider()
    _render_custom_template_manager(paths)

    st.divider()
    # Section C: Dictionary & Allowlist Manager
    st.subheader("C. Pengelola Kamus Istilah (custom_terms.json) & Allowlist")
    custom_terms = load_custom_terms(paths.custom_terms_path)

    c_dict, c_allow = st.columns(2)
    with c_dict:
        st.markdown("**Entri Kamus Aktif**")
        if custom_terms["terms"]:
            for entry in custom_terms["terms"]:
                row_l, row_r = st.columns([4, 1])
                aliases_str = ", ".join(entry.get("aliases", []))
                row_l.markdown(
                    f"- `[{entry.get('category')}]` **{entry.get('canonical')}** "
                    f"*(alias: {aliases_str}; whole_word={entry.get('whole_word', True)})*"
                )
                if row_r.button("Hapus", key=f"del_term_{entry.get('id', entry.get('canonical'))}"):
                    remove_custom_term(paths.custom_terms_path, str(entry.get("id") or entry.get("canonical")))
                    st.rerun()
        else:
            st.caption("Kamus istilah masih kosong.")

        with st.form("tab4_add_term"):
            t_canon = st.text_input("Tambah Nilai Kanonik", key="t4_canon")
            t_alias = st.text_input("Alias (pisah koma)", key="t4_alias")
            t_cat = st.selectbox("Kategori", options=list(TOKEN_CATEGORIES), key="t4_cat")
            t_whole = st.checkbox("Whole Word", value=True, key="t4_whole")
            if st.form_submit_button("Tambah Istilah"):
                if t_canon.strip():
                    add_custom_term(
                        paths.custom_terms_path,
                        category=t_cat,
                        canonical=t_canon.strip(),
                        aliases=[a.strip() for a in t_alias.split(",") if a.strip()],
                        whole_word=t_whole,
                    )
                    st.rerun()

    with c_allow:
        st.markdown("**Daftar Abaikan / Allowlist (`ignore_terms`)**")
        if custom_terms["ignore_terms"]:
            for idx, item in enumerate(custom_terms["ignore_terms"]):
                al_l, al_r = st.columns([4, 1])
                al_l.markdown(f"- `{item}`")
                if al_r.button("Hapus", key=f"del_ign_{idx}_{item}"):
                    remove_ignore_term(paths.custom_terms_path, item)
                    st.rerun()
        else:
            st.caption("Belum ada istilah dalam allowlist.")

        with st.form("tab4_add_ignore"):
            ign_val = st.text_input("Tambah ke Allowlist", key="t4_ign")
            if st.form_submit_button("Tambah Allowlist"):
                if ign_val.strip():
                    add_ignore_term(paths.custom_terms_path, ign_val.strip())
                    st.rerun()

    st.divider()
    # Section D: Mapping Overview, Backups & Workspace Isolation Management
    st.subheader("D. Tabel Pemetaan Deterministik (mapping.json), Backup & Kelola Workspace")
    mapping = load_mapping(paths.mapping_path)
    st.caption(
        f"Tanggal Jangkar (`anchor_date`): `{mapping.get('anchor_date') or 'Belum ditentukan'}` | "
        f"Total Token Terdaftar: `{len(mapping.get('tokens', {}))}`"
    )
    if mapping.get("tokens"):
        tok_rows = [
            {
                "Token": tok,
                "Kategori": info.get("category", ""),
                "Nilai Kanonik": info.get("canonical_value", ""),
                "Variasi Terlihat": ", ".join(info.get("variants", [])),
            }
            for tok, info in mapping["tokens"].items()
        ]
        st.dataframe(tok_rows, use_container_width=True, hide_index=True)

    b1, b2 = st.columns(2)
    map_bak = backup_path_for(paths.mapping_path)
    ct_bak = backup_path_for(paths.custom_terms_path)
    b1.info(
        f"Backup `mapping.json.bak`: {'Tersedia' if map_bak.exists() else 'Belum ada (dibuat saat pembaruan)'}"
    )
    b2.info(
        f"Backup `custom_terms.json.bak`: {'Tersedia' if ct_bak.exists() else 'Belum ada (dibuat saat pembaruan)'}"
    )

    if paths.workspace_slug != DEFAULT_WORKSPACE_SLUG:
        st.divider()
        with st.expander(f"Zona Kelola Workspace Kasus (`{paths.workspace_slug}`)", expanded=False):
            st.warning(
                f"Menghapus workspace `{paths.workspace_slug}` akan menghapus seluruh dokumen, tabel relasi, "
                "template kustom, dan `mapping.json` khusus di dalam workspace kasus ini. "
                "Workspace Utama (`default`) dan workspace lain tidak akan terpengaruh."
            )
            confirm_del = st.checkbox(
                f"Saya yakin ingin menghapus permanen workspace '{paths.workspace_slug}'",
                key=f"chk_del_ws_{paths.workspace_slug}",
            )
            if st.button(
                f"Hapus Workspace '{paths.workspace_slug}'",
                disabled=not confirm_del,
                key=f"btn_del_ws_{paths.workspace_slug}",
            ):
                delete_workspace(paths.workspace_slug)
                st.session_state["active_workspace"] = DEFAULT_WORKSPACE_SLUG
                _reset_workspace_transient_state()
                st.rerun()


def main() -> None:
    st.set_page_config(
        page_title="DocSanitizer Airlock — Managerial Data & Decision Airlock",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    workspaces = list_workspaces()
    known_ws = {str(w["slug"]) for w in workspaces}
    active_ws = st.session_state.get("active_workspace") or get_active_workspace_slug()
    if active_ws not in known_ws:
        active_ws = DEFAULT_WORKSPACE_SLUG
    st.session_state["active_workspace"] = active_ws

    paths = get_paths(init=True, workspace=active_ws)
    tpl_results = _ensure_templates_ready(paths)
    store = RelationStore(paths.relasi_db_path)

    _render_sidebar(paths, store, tpl_results)

    tab1, tab2, tab3, tab4 = st.tabs(
        [
            "1. Unggah Data & Relasi",
            "2. Tanya Agent & Review",
            "3. Restore & Laporan Keputusan",
            "4. Arsip, Template & Kamus",
        ]
    )

    with tab1:
        _render_tab1_ingest(paths, store)
    with tab2:
        _render_tab2_review_gate(paths, store)
    with tab3:
        _render_tab3_restore(paths, store)
    with tab4:
        _render_tab4_archive_dictionary(paths, store)


if __name__ == "__main__":
    main()
