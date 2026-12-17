"""DocSanitizer Airlock — Local-First Streamlit Application."""

from __future__ import annotations

import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from src.bundle import BundleAssemblyResult, assemble_sanitized_bundle
from src.extractor import ExtractionError, ScannedPdfError, extract_document
from src.paths import (
    APP_ROOT,
    TOKEN_CATEGORIES,
    AppPaths,
    atomic_write_bytes,
    atomic_write_text,
    backup_path_for,
    get_paths,
    is_cloud_synced_path,
)
from src.prompt_builder import PromptStagingResult, generate_staging_files
from src.relations import RelationStore
from src.restore import (
    ResponseValidationResult,
    RestorationOutput,
    apply_token_replacements,
    restore_and_render_outputs,
    validate_ai_response,
)
from src.review_renderer import (
    REVIEW_HIGHLIGHT_OPTIONS,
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
    generate_generic_templates,
    validate_all_templates,
)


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
    return validate_all_templates(paths.templates_dir)


def _suggest_doc_id_from_filename(filename: str) -> str:
    stem = Path(filename).stem.strip()
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in stem)
    return cleaned.strip("_").upper() or f"DOC_{date.today().strftime('%Y%m%d')}"


def _refresh_bundle_and_staging(
    doc_id: str,
    *,
    store: RelationStore,
    paths: AppPaths,
    template_type: str,
    selected_related_ids: list[str] | None,
    user_objective: str,
) -> tuple[BundleAssemblyResult, PromptStagingResult]:
    bundle_res = assemble_sanitized_bundle(
        doc_id,
        store=store,
        paths=paths,
        selected_related_ids=selected_related_ids,
        default_hops=1,
        persist_mapping=True,
    )
    staging_res = generate_staging_files(
        doc_id=doc_id,
        template_type=template_type,
        bundle_markdown=bundle_res.bundle_markdown,
        paths=paths,
        user_objective=user_objective,
    )
    st.session_state["bundle_result"] = bundle_res
    st.session_state["staging_result"] = staging_res
    return bundle_res, staging_res


def _render_sidebar(paths: AppPaths, store: RelationStore, tpl_results: list[Any]) -> None:
    st.sidebar.title("DocSanitizer Airlock")
    st.sidebar.caption("Local-First Privacy Gateway v1.0")

    active_id = st.session_state.get("active_doc_id")
    if active_id:
        st.sidebar.success(f"Dokumen Aktif: `{active_id}`")
    else:
        st.sidebar.info("Belum ada dokumen aktif. Mulai di Tab 1.")

    st.sidebar.divider()
    st.sidebar.subheader("Isolasi Data Lokal")
    st.sidebar.code(str(paths.data_root), language="text")
    if is_cloud_synced_path(paths.data_root):
        st.sidebar.warning(
            "Direktori data berada di dalam folder sinkronisasi cloud (OneDrive/Drive/Dropbox). "
            "Disarankan menyetel `DOCSANITIZER_DATA_DIR` ke folder lokal di luar cloud sync."
        )
    else:
        st.sidebar.caption("Mode offline lokal aktif (tanpa panggilan API keluar).")

    st.sidebar.divider()
    st.sidebar.subheader("Status Template & Indeks")
    all_valid = all(res.is_valid for res in tpl_results)
    if all_valid:
        st.sidebar.success("Template SOP & SPK sesuai skema JSON.")
    else:
        for res in tpl_results:
            if not res.is_valid:
                st.sidebar.error(
                    f"Template {res.template_id} tidak sinkron dengan skema: "
                    f"hilang di skema={res.missing_in_schema}, hilang di docx={res.missing_in_template}"
                )

    docs = store.list_documents()
    archived_count = sum(1 for d in docs if d["status"] == "archived")
    inbox_count = sum(1 for d in docs if d["status"] == "inbox")
    st.sidebar.caption(f"Terindeks: {inbox_count} inbox | {archived_count} arsip")


def _render_tab1_ingest(paths: AppPaths, store: RelationStore) -> None:
    st.header("1. Unggah Dokumen, Metadata & Pilih Relasi")
    st.write(
        "Unggah file `.docx` atau `.pdf` (teks digital), lengkapi metadata dokumen, "
        "dan tautkan dokumen sebelum/sesudah/referensi."
    )

    col_upload, col_existing = st.columns([3, 2])
    with col_upload:
        uploaded = st.file_uploader(
            "Unggah Dokumen Baru (.docx atau .pdf digital)",
            type=["docx", "pdf"],
            key="uploader_doc",
        )
        if uploaded is not None:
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
                    st.error(f"Gagal mengekstrak dokumen: {exc}")
                    st.session_state["last_extract_error"] = str(exc)
                else:
                    st.session_state["last_uploaded_sig"] = file_sig
                    st.session_state["last_extract_error"] = ""
                    st.session_state["draft_source_path"] = str(inbox_dest)
                    st.session_state["draft_source_filename"] = uploaded.name
                    st.session_state["draft_extracted_md"] = extraction.markdown
                    st.session_state["draft_doc_id"] = _suggest_doc_id_from_filename(uploaded.name)
                    st.session_state["draft_judul"] = Path(uploaded.name).stem.replace("_", " ")
                    st.success(
                        f"Ekstraksi berhasil ({extraction.source_format.upper()}, "
                        f"{extraction.page_count} halaman/bagian, {extraction.table_count} tabel, "
                        f"{extraction.deduplicated_headers_count} header/footer berulang dibersihkan)."
                    )

        if st.session_state.get("last_extract_error"):
            st.error(st.session_state["last_extract_error"])

    with col_existing:
        all_docs = store.list_documents()
        doc_options = ["(Pilih dokumen tersimpan)"] + [
            f"{d['doc_id']} — {d['judul']} [{d['status']}]" for d in all_docs
        ]
        chosen_existing = st.selectbox(
            "Atau Muat Dokumen yang Sudah Terdaftar",
            options=doc_options,
            key="existing_doc_selector",
        )
        if st.button("Muat Dokumen Terdaftar", disabled=(chosen_existing == doc_options[0])):
            chosen_id = chosen_existing.split(" — ", 1)[0]
            loaded = store.get_document(chosen_id)
            if loaded is not None:
                st.session_state["active_doc_id"] = loaded["doc_id"]
                st.session_state["draft_doc_id"] = loaded["doc_id"]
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
                st.success(f"Dokumen `{loaded['doc_id']}` dimuat sebagai dokumen aktif.")

    st.divider()
    st.subheader("Metadata & Relasi Dokumen")

    all_docs_for_rel = store.list_documents()
    current_doc_id_default = st.session_state.get("draft_doc_id") or st.session_state.get("active_doc_id") or ""
    existing_meta = store.get_document(current_doc_id_default) if current_doc_id_default else None

    with st.form("metadata_relations_form"):
        c1, c2, c3, c4 = st.columns([2, 3, 1, 1])
        doc_id_input = c1.text_input(
            "ID Dokumen (doc_id)",
            value=current_doc_id_default,
            help="Contoh: SOP-OPS-2026-001 atau SPK-IT-2026-01",
        )
        judul_input = c2.text_input(
            "Judul Dokumen",
            value=st.session_state.get("draft_judul") or (existing_meta["judul"] if existing_meta else ""),
        )
        tipe_choices = ["SOP", "SPK", "MEMO", "LAINNYA"]
        default_tipe = st.session_state.get("draft_tipe") or (existing_meta["tipe"] if existing_meta else "SOP")
        tipe_idx = tipe_choices.index(default_tipe) if default_tipe in tipe_choices else 0
        tipe_input = c3.selectbox("Tipe", options=tipe_choices, index=tipe_idx)
        versi_input = c4.text_input(
            "Versi",
            value=st.session_state.get("draft_versi") or (existing_meta["versi"] if existing_meta else "1.0"),
        )

        tanggal_input = st.text_input(
            "Tanggal Berlaku (YYYY-MM-DD)",
            value=st.session_state.get("draft_tanggal")
            or (existing_meta["tanggal_berlaku"] if existing_meta else date.today().isoformat()),
        )

        candidate_ids = [d["doc_id"] for d in all_docs_for_rel if d["doc_id"] != doc_id_input.strip()]
        prev_options = ["(Tidak ada)"] + candidate_ids
        next_options = ["(Tidak ada)"] + candidate_ids

        cur_prev = existing_meta["prev_doc_id"] if existing_meta and existing_meta.get("prev_doc_id") in candidate_ids else "(Tidak ada)"
        cur_next = existing_meta["next_doc_id"] if existing_meta and existing_meta.get("next_doc_id") in candidate_ids else "(Tidak ada)"
        cur_refs = [r for r in (existing_meta.get("ref_docs", []) if existing_meta else []) if r in candidate_ids]

        r1, r2, r3 = st.columns(3)
        prev_selected = r1.selectbox("Dokumen Sebelumnya (prev_doc_id)", options=prev_options, index=prev_options.index(cur_prev))
        next_selected = r2.selectbox("Dokumen Sesudahnya (next_doc_id)", options=next_options, index=next_options.index(cur_next))
        refs_selected = r3.multiselect("Dokumen Referensi (ref_docs)", options=candidate_ids, default=cur_refs)

        save_submitted = st.form_submit_button("Simpan Metadata, Relasi & Jalankan Sanitasi", type="primary")

    if save_submitted:
        clean_id = doc_id_input.strip()
        raw_md = st.session_state.get("draft_extracted_md", "")
        if not clean_id:
            st.error("ID Dokumen (`doc_id`) wajib diisi.")
        elif not raw_md and not (existing_meta and existing_meta.get("extracted_md_path")):
            st.error("Belum ada teks terekstrak. Silakan unggah file `.docx` atau `.pdf` terlebih dahulu.")
        else:
            safe_id = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in clean_id)
            extracted_path = paths.extracted_dir / f"{safe_id}.md"
            if raw_md:
                atomic_write_text(extracted_path, raw_md, create_backup=False)
            elif existing_meta and existing_meta.get("extracted_md_path"):
                extracted_path = Path(existing_meta["extracted_md_path"])

            store.upsert_document(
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
            st.session_state["active_doc_id"] = clean_id
            st.session_state["draft_doc_id"] = clean_id
            st.session_state["draft_judul"] = judul_input.strip() or clean_id
            st.session_state["draft_tipe"] = tipe_input
            st.session_state["draft_versi"] = versi_input.strip() or "1.0"
            st.session_state["draft_tanggal"] = tanggal_input.strip()

            default_tpl = tipe_input if tipe_input in ("SOP", "SPK") else "SOP"
            st.session_state["target_template_type"] = default_tpl
            st.session_state["selected_related_ids"] = None
            _refresh_bundle_and_staging(
                clean_id,
                store=store,
                paths=paths,
                template_type=default_tpl,
                selected_related_ids=None,
                user_objective=st.session_state.get("user_objective", ""),
            )
            st.success(
                f"Dokumen `{clean_id}` tersimpan & paket konteks bersih siap ditinjau di **Tab 2: Gerbang Review**."
            )

    if st.session_state.get("draft_extracted_md"):
        with st.expander("Pratinjau Teks Mentah Lokal (Sebelum Sanitasi)", expanded=False):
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
        placeholder="Contoh: [ORG_01], PT, penalti, 9988...",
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
    st.header("2. Gerbang Review, Peringatan & Ekspor Prompt")
    active_id = st.session_state.get("active_doc_id")
    if not active_id:
        st.info("Pilih atau unggah dokumen terlebih dahulu di Tab 1.")
        return

    active_doc = store.get_document(active_id)
    if active_doc is None:
        st.warning("Dokumen aktif tidak ditemukan di database relasi.")
        return

    # Controls for target template & which 1-hop related docs to include in bundle
    related_1hop = store.get_related_documents(active_id, hops=1)
    with st.expander("Pengaturan Paket Konteks & Target Draf", expanded=True):
        c1, c2 = st.columns([1, 2])
        tpl_default = st.session_state.get("target_template_type") or (
            active_doc["tipe"] if active_doc["tipe"] in ("SOP", "SPK") else "SOP"
        )
        template_type = c1.selectbox(
            "Template Target Draf (.docx)",
            options=["SOP", "SPK"],
            index=0 if tpl_default == "SOP" else 1,
            key="target_template_select",
        )
        st.session_state["target_template_type"] = template_type

        user_objective = c2.text_input(
            "Tujuan / Instruksi Tambahan ke AI (Opsional)",
            value=st.session_state.get("user_objective", ""),
            placeholder="Contoh: Bandingkan klausul penalti dengan SOP sebelumnya dan buat draf revisi.",
            key="user_objective_input",
        )
        st.session_state["user_objective"] = user_objective

        if related_1hop:
            rel_labels = {
                r["doc_id"]: f"{r['doc_id']} ({r['relation_role']} — {r['judul']} [{r['status']}])"
                for r in related_1hop
            }
            default_rel_ids = st.session_state.get("selected_related_ids")
            if default_rel_ids is None:
                default_rel_ids = list(rel_labels.keys())
            selected_rel_ids = st.multiselect(
                "Dokumen Terkait (Bawaan 1-Hop) untuk Disertakan ke Paket",
                options=list(rel_labels.keys()),
                default=[rid for rid in default_rel_ids if rid in rel_labels],
                format_func=lambda rid: rel_labels[rid],
            )
            st.session_state["selected_related_ids"] = selected_rel_ids
        else:
            selected_rel_ids = []
            st.caption("Tidak ada dokumen relasi 1-hop tertaut pada dokumen aktif ini.")

        if st.button("Sanitasi Ulang & Segarkan Paket", type="secondary"):
            _refresh_bundle_and_staging(
                active_id,
                store=store,
                paths=paths,
                template_type=template_type,
                selected_related_ids=selected_rel_ids,
                user_objective=user_objective,
            )
            st.rerun()

    bundle_res: BundleAssemblyResult | None = st.session_state.get("bundle_result")
    staging_res: PromptStagingResult | None = st.session_state.get("staging_result")
    if (
        bundle_res is None
        or bundle_res.active_doc_id != active_id
        or staging_res is None
        or staging_res.template_type != template_type
    ):
        bundle_res, staging_res = _refresh_bundle_and_staging(
            active_id,
            store=store,
            paths=paths,
            template_type=template_type,
            selected_related_ids=selected_rel_ids,
            user_objective=user_objective,
        )

    # Summary metrics
    st.subheader("Ringkasan Hasil Sanitasi")
    m1, m2, m3 = st.columns(3)
    m1.metric("Total Entitas Disamarkan", bundle_res.total_masked)
    m2.metric("Dokumen dalam Paket", len(bundle_res.documents))
    m3.metric("Peringatan Tinjauan", len(bundle_res.warnings))

    if bundle_res.counts_by_category:
        cat_cols = st.columns(min(6, len(bundle_res.counts_by_category)))
        for idx, (cat, count) in enumerate(sorted(bundle_res.counts_by_category.items())):
            cat_cols[idx % len(cat_cols)].metric(cat, count)

    # Interactive Warning Resolution
    st.divider()
    st.subheader("Daftar Peringatan & Pembaruan Kamus Cepat")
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
                    )
                    st.rerun()
    else:
        st.success("Tidak ada peringatan angka mengambang tanpa konteks.")

    # Quick Add Missed Term Form
    with st.expander("Tambah Cepat Istilah yang Lolos Sensor ke Kamus", expanded=False):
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
                    )
                    st.success(f"Istilah '{q_canon.strip()}' ditambahkan dan paket disanitasi ulang.")
                    st.rerun()

    # Clean Bundle Markdown Review Preview
    st.divider()
    _render_markdown_review_preview(bundle_res, paths)

    # Dual Export Section
    st.divider()
    st.subheader("Ekspor ke AI Agent Eksternal (Claude / Codex / Antigravity)")
    exp1, exp2 = st.columns(2)

    with exp1:
        st.markdown("#### Metode A: Salin Gabungan (Prompt + Paket Bersih)")
        st.caption("Cocok untuk dokumen ukuran standar. Tempel langsung ke chat AI.")
        _render_clipboard_button(
            "Salin Gabungan (Prompt + Bundle)",
            staging_res.combined_prompt_and_bundle,
            key="copy_combined",
        )
        with st.expander("Lihat / Salin Manual Teks Gabungan", expanded=False):
            st.code(staging_res.combined_prompt_and_bundle, language="markdown")

    with exp2:
        st.markdown("#### Metode B: Lampirkan File + Salin Prompt Ringkas")
        st.caption(f"File staging: `{staging_res.bundle_clean_path}`")
        _render_clipboard_button(
            "Salin Prompt Ringkas",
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


def _render_tab3_restore(paths: AppPaths, store: RelationStore) -> None:
    st.header("3. Tempel Respons AI, Validasi Token & Render Output")
    active_id = st.session_state.get("active_doc_id") or "DOKUMEN"
    default_tpl = st.session_state.get("target_template_type") or "SOP"

    c1, c2 = st.columns([2, 1])
    output_doc_id = c1.text_input("ID Output Dokumen", value=active_id, key="restore_doc_id_input")
    template_type = c2.selectbox(
        "Skema Template Output",
        options=["SOP", "SPK"],
        index=0 if default_tpl == "SOP" else 1,
        key="restore_template_select",
    )

    if "ai_response_text" not in st.session_state:
        st.session_state["ai_response_text"] = ""

    response_input = st.text_area(
        "Tempelkan Respons Lengkap dari AI Agent di Sini",
        key="ai_response_text",
        height=280,
        placeholder="Tempelkan respons AI yang berisi ### [BAGIAN 1: ANALISA & RINGKASAN] dan ### [BAGIAN 2: PAYLOAD_JSON] ...",
    )

    if st.button("Validasi Skema & Integritas Token", type="primary"):
        val_res = validate_ai_response(
            response_input,
            template_type=template_type,
            paths=paths,
        )
        st.session_state["last_validation"] = val_res

    val_res: ResponseValidationResult | None = st.session_state.get("last_validation")
    if val_res is not None:
        for err in val_res.general_errors:
            st.error(err)
        for err in val_res.schema_errors:
            st.error(f"Kesalahan Skema Template: {err}")

        if val_res.token_issues:
            st.error(
                f"Render diblokir: ditemukan {len(val_res.token_issues)} token rusak atau tidak terdaftar "
                "di `mapping.json`. Perbaiki di bawah sebelum melanjutkan:"
            )
            mapping = load_mapping(paths.mapping_path)
            valid_tokens = sorted(mapping.get("tokens", {}).keys()) + ["[PERLU DIISI MANUAL]"]

            for idx, issue in enumerate(val_res.token_issues):
                with st.container(border=True):
                    i1, i2, i3 = st.columns([2, 3, 3])
                    i1.markdown(f"**Token Asing/Rusak:** `{issue.token}`")
                    i1.caption(f"Lokasi: {', '.join(issue.locations)}")

                    # One-click suggested fix buttons
                    with i2:
                        if issue.suggestions:
                            st.caption("Perbaikan 1-Klik:")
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
                            )
                            st.rerun()

        if val_res.is_valid:
            st.success("Validasi JSON, skema template, dan integritas token LULUS!")
            if st.button("Proses De-Sanitasi & Render Output (.md + _draft.docx)", type="primary"):
                try:
                    output: RestorationOutput = restore_and_render_outputs(
                        st.session_state["ai_response_text"],
                        doc_id=output_doc_id.strip() or "DOKUMEN",
                        template_type=template_type,
                        paths=paths,
                    )
                except Exception as exc:
                    st.error(f"Gagal merender output: {exc}")
                else:
                    st.session_state["last_restoration"] = output
                    st.success(
                        f"Output selesai dibuat di `{paths.output_dir}`:\n"
                        f"- `{output.analysis_md_path.name}`\n"
                        f"- `{output.draft_docx_path.name}`"
                    )

    last_out: RestorationOutput | None = st.session_state.get("last_restoration")
    if last_out is not None and last_out.draft_docx_path.exists():
        st.divider()
        st.subheader("Hasil De-Sanitasi & Unduh Draf")
        d1, d2, d3 = st.columns(3)
        d1.download_button(
            f"Unduh {last_out.draft_docx_path.name}",
            data=last_out.draft_docx_path.read_bytes(),
            file_name=last_out.draft_docx_path.name,
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            use_container_width=True,
        )
        d2.download_button(
            f"Unduh {last_out.analysis_md_path.name}",
            data=last_out.analysis_md_path.read_bytes(),
            file_name=last_out.analysis_md_path.name,
            mime="text/markdown",
            use_container_width=True,
        )
        if d3.button("Buka Folder Output", use_container_width=True):
            _open_local_folder(paths.output_dir)

        with st.expander("Pratinjau Analisa Ter-unmask (*_analisa.md)", expanded=True):
            st.markdown(last_out.unmasked_analysis_markdown)


def _render_tab4_archive_dictionary(paths: AppPaths, store: RelationStore) -> None:
    st.header("4. Arsip Dokumen, Kamus Istilah & Backup Lokal")

    # Section A: Archive lifecycle
    st.subheader("A. Pengarsipan Dokumen Final")
    docs = store.list_documents()
    if docs:
        doc_choices = [d["doc_id"] for d in docs]
        sel_doc_id = st.selectbox("Pilih Dokumen untuk Diarsipkan", options=doc_choices, key="archive_doc_sel")
        sel_doc = store.get_document(sel_doc_id)

        a1, a2 = st.columns([2, 1])
        final_upload = a1.file_uploader(
            "Unggah File Final Disetujui (.docx/.pdf) — opsional (kosongkan untuk arsip file sumber saat ini)",
            type=["docx", "pdf"],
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

        st.markdown("**Daftar Dokumen Terindeks (relasi.db)**")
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
    # Section B: Dictionary & Allowlist Manager
    st.subheader("B. Pengelola Kamus Istilah (custom_terms.json) & Allowlist")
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
    # Section C: Mapping Overview & Backups
    st.subheader("C. Tabel Pemetaan Deterministik (mapping.json) & Backup")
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


def main() -> None:
    st.set_page_config(
        page_title="DocSanitizer Airlock",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    paths = get_paths(init=True)
    tpl_results = _ensure_templates_ready(paths)
    store = RelationStore(paths.relasi_db_path)

    _render_sidebar(paths, store, tpl_results)

    tab1, tab2, tab3, tab4 = st.tabs(
        [
            "1. Unggah & Relasi",
            "2. Gerbang Review & Prompt",
            "3. Restore & Output DOCX",
            "4. Arsip & Kamus",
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
