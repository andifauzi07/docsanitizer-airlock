"""Cross-document bundle assembly with fresh re-sanitization and DOC_REF relation headers."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.extractor import extract_document
from src.paths import AppPaths, atomic_write_text
from src.relations import RelationStore
from src.sanitize import (
    SanitizationResult,
    SanitizedMatch,
    WarningItem,
    _build_key_index,
    get_or_mint_token,
    load_custom_terms,
    load_mapping,
    sanitize_text_with_state,
    save_mapping,
)


@dataclass
class BundleDocumentEntry:
    """One document included in a cross-document sanitization bundle."""

    doc_id: str
    doc_ref_token: str
    role: str  # "ACTIVE", "PREV", "NEXT", "REF", "REFERENCED_BY"
    judul: str
    tipe: str
    versi: str
    tanggal_berlaku: str
    status: str
    raw_markdown: str
    clean_markdown: str
    sanitization: SanitizationResult


@dataclass
class BundleAssemblyResult:
    """Assembled clean cross-document bundle and aggregated review metrics."""

    active_doc_id: str
    bundle_markdown: str
    documents: list[BundleDocumentEntry] = field(default_factory=list)
    counts_by_category: dict[str, int] = field(default_factory=dict)
    warnings: list[WarningItem] = field(default_factory=list)
    matches: list[SanitizedMatch] = field(default_factory=list)
    total_masked: int = 0


def _load_latest_raw_markdown(doc: dict[str, Any], paths: AppPaths) -> str:
    """Load local raw extracted Markdown, or re-extract from source_path if missing."""
    extracted_path_str = str(doc.get("extracted_md_path") or "").strip()
    if extracted_path_str:
        extracted_path = Path(extracted_path_str)
        if extracted_path.exists():
            return extracted_path.read_text(encoding="utf-8")

    source_path_str = str(doc.get("source_path") or "").strip()
    if source_path_str:
        source_path = Path(source_path_str)
        if source_path.exists():
            result = extract_document(source_path)
            safe_id = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in doc["doc_id"])
            md_dest = paths.extracted_dir / f"{safe_id}.md"
            atomic_write_text(md_dest, result.markdown, create_backup=False)
            return result.markdown

    raise FileNotFoundError(
        f"Teks mentah untuk dokumen '{doc['doc_id']}' tidak ditemukan di extracted/ maupun source_path."
    )


def assemble_sanitized_bundle(
    active_doc_id: str,
    *,
    store: RelationStore,
    paths: AppPaths,
    selected_related_ids: list[str] | None = None,
    default_hops: int = 1,
    include_reverse_ref: bool = True,
    persist_mapping: bool = True,
) -> BundleAssemblyResult:
    """Re-sanitize active and selected related documents from local raw Markdown and build bundle."""
    active_doc = store.get_document(active_doc_id)
    if active_doc is None:
        raise ValueError(f"Dokumen aktif '{active_doc_id}' tidak ditemukan.")

    related_candidates = store.get_related_documents(
        active_doc_id,
        hops=default_hops,
        include_reverse_ref=include_reverse_ref,
    )
    related_by_id = {doc["doc_id"]: doc for doc in related_candidates}

    if selected_related_ids is None:
        ordered_related = related_candidates
    else:
        ordered_related = []
        for rel_id in selected_related_ids:
            if rel_id == active_doc_id:
                continue
            if rel_id in related_by_id:
                ordered_related.append(related_by_id[rel_id])
            else:
                fetched = store.get_document(rel_id)
                if fetched is not None:
                    fetched["relation_role"] = "REF"
                    ordered_related.append(fetched)

    custom_terms = load_custom_terms(paths.custom_terms_path)
    mapping = load_mapping(paths.mapping_path)
    key_index = _build_key_index(mapping)
    mapping_changed = False

    docs_to_process: list[tuple[str, dict[str, Any]]] = [("ACTIVE", active_doc)]
    for rel_doc in ordered_related:
        docs_to_process.append((str(rel_doc.get("relation_role", "REF")), rel_doc))

    # Assign or retrieve deterministic [DOC_REF_xx] token for every document in the bundle
    doc_ref_tokens: dict[str, str] = {}
    for _, doc_meta in docs_to_process:
        doc_id_str = str(doc_meta["doc_id"]).strip()
        token, minted = get_or_mint_token(
            mapping,
            key_index,
            category="DOC_REF",
            normalized_key=f"docref:{doc_id_str.upper()}",
            canonical_value=doc_id_str,
            raw_variant=doc_id_str,
        )
        if minted:
            mapping_changed = True
        doc_ref_tokens[doc_id_str] = token

    entries: list[BundleDocumentEntry] = []
    agg_counts: dict[str, int] = {}
    agg_warnings: list[WarningItem] = []
    agg_matches: list[SanitizedMatch] = []

    for role, doc_meta in docs_to_process:
        raw_md = _load_latest_raw_markdown(doc_meta, paths)
        san_res, body_changed = sanitize_text_with_state(
            raw_md,
            custom_terms=custom_terms,
            mapping=mapping,
        )
        if body_changed:
            mapping_changed = True

        # Sanitize judul and tanggal_berlaku too so no sensitive name/date leaks in bundle headers
        judul_res, j_changed = sanitize_text_with_state(
            str(doc_meta.get("judul", "")),
            custom_terms=custom_terms,
            mapping=mapping,
        )
        tgl_res, t_changed = sanitize_text_with_state(
            str(doc_meta.get("tanggal_berlaku", "")),
            custom_terms=custom_terms,
            mapping=mapping,
        )
        if j_changed or t_changed:
            mapping_changed = True

        for cat, cnt in san_res.counts_by_category.items():
            agg_counts[cat] = agg_counts.get(cat, 0) + cnt
        agg_warnings.extend(san_res.warnings)
        agg_matches.extend(san_res.matches)

        entries.append(
            BundleDocumentEntry(
                doc_id=doc_meta["doc_id"],
                doc_ref_token=doc_ref_tokens[doc_meta["doc_id"]],
                role=role,
                judul=judul_res.clean_text,
                tipe=str(doc_meta.get("tipe", "")),
                versi=str(doc_meta.get("versi", "")),
                tanggal_berlaku=tgl_res.clean_text,
                status=str(doc_meta.get("status", "")),
                raw_markdown=raw_md,
                clean_markdown=san_res.clean_text,
                sanitization=san_res,
            )
        )

    if persist_mapping and (mapping_changed or not paths.mapping_path.exists()):
        save_mapping(paths.mapping_path, mapping)

    # Assemble structured clean bundle Markdown with relational chain header
    active_entry = entries[0]
    lines: list[str] = [
        "# PAKET KONTEKS DOKUMEN BERSIH (DOCSANITIZER AIRLOCK)",
        "",
        "## Peta Relasi Dokumen",
        f"- **Dokumen Aktif (Utama):** {active_entry.doc_ref_token} | Tipe: {active_entry.tipe} | Versi: {active_entry.versi} | Judul: {active_entry.judul}",
    ]

    if len(entries) == 1:
        lines.append("- **Dokumen Terkait:** Tidak ada dokumen terkait yang disertakan.")
    else:
        for rel in entries[1:]:
            lines.append(
                f"- **Relasi ({rel.role}):** {rel.doc_ref_token} | Tipe: {rel.tipe} | Versi: {rel.versi} | "
                f"Status: {rel.status} | Judul: {rel.judul}"
            )

    lines.extend(["", "---", ""])

    for entry in entries:
        role_label = "DOKUMEN AKTIF" if entry.role == "ACTIVE" else f"DOKUMEN TERKAIT ({entry.role})"
        lines.extend(
            [
                f"## [{role_label}] {entry.doc_ref_token} — {entry.judul}",
                f"- **Tipe:** {entry.tipe} | **Versi:** {entry.versi} | **Tanggal Berlaku:** {entry.tanggal_berlaku or '-'} | **Status:** {entry.status}",
                "",
                entry.clean_markdown.strip(),
                "",
                "---",
                "",
            ]
        )

    bundle_markdown = "\n".join(lines).rstrip() + "\n"
    return BundleAssemblyResult(
        active_doc_id=active_doc_id,
        bundle_markdown=bundle_markdown,
        documents=entries,
        counts_by_category=agg_counts,
        warnings=agg_warnings,
        matches=agg_matches,
        total_masked=len(agg_matches),
    )
