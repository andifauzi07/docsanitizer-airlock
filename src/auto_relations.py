"""Automatic local relation discovery across uploaded documents and datasets."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.paths import AppPaths
from src.relations import RelationStore
from src.sanitize import (
    RE_DOC_REF_CONTEXT,
    RE_DOC_REF_HYPHEN,
    RE_DOC_REF_SLASH,
    load_custom_terms,
)

# Priority order when deciding REF direction (evaluative/operational -> governing/foundational)
_TYPE_GOVERNANCE_RANK: dict[str, int] = {
    "DATA_EVALUASI": 10,
    "LAPORAN": 20,
    "MEMO": 30,
    "LAINNYA": 40,
    "SPK": 70,
    "SOP": 80,
    "KEBIJAKAN": 90,
}

_INDONESIAN_ORG_RE = re.compile(
    r"\b(PT|CV|Yayasan|Koperasi|Perum|Perusda|UD)\.?\s+"
    r"([A-Z][A-Za-z0-9&.-]*(?:\s+[A-Z][A-Za-z0-9&.-]*){1,4})\b"
)

_VERSION_NOISE_RE = re.compile(
    r"(?i)\b(?:versi|ver|rev|revisi|draft|final|edisi|tahun)\b[\s._-]*\d*(?:[._]\d+)*"
    r"|\bv\d+(?:[._]\d+)*\b"
    r"|\b20\d{2}\b"
)

_STOPWORDS_STEM = {
    "dokumen",
    "file",
    "baru",
    "lama",
    "data",
    "internal",
    "perusahaan",
    "dan",
    "atau",
    "untuk",
    "pada",
    "dari",
}


@dataclass(frozen=True)
class AutoDiscoveredRelation:
    """A single automatically detected relation between two documents."""

    source_doc_id: str
    target_doc_id: str
    relation_type: str  # "NEXT" or "REF"
    confidence: float
    reason: str
    applied: bool = False


@dataclass
class AutoRelationReport:
    """Summary of discovered and newly persisted automatic document relations."""

    discovered: list[AutoDiscoveredRelation] = field(default_factory=list)
    applied_count: int = 0


@dataclass
class _DocProfile:
    doc_id: str
    judul: str
    tipe: str
    versi: str
    tanggal_berlaku: str
    source_filename: str
    raw_text: str
    combined_upper: str
    normalized_alnum_text: str
    id_alnum_key: str
    filename_stem_key: str
    doc_codes: set[str]
    org_entities: dict[str, str]  # norm_org -> display_org
    lineage_stem: str


def _alnum_upper(text: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "", text.upper())


def _extract_doc_codes(text: str) -> set[str]:
    codes: set[str] = set()
    for regex in (RE_DOC_REF_SLASH, RE_DOC_REF_HYPHEN):
        for m in regex.finditer(text):
            raw = m.group(0).strip().upper()
            if any(ch.isdigit() for ch in raw) and any("A" <= ch <= "Z" for ch in raw):
                codes.add(_alnum_upper(raw))
    for m in RE_DOC_REF_CONTEXT.finditer(text):
        raw = m.group(1).strip().upper()
        if any(ch.isdigit() for ch in raw) and any("A" <= ch <= "Z" for ch in raw):
            codes.add(_alnum_upper(raw))
    return {c for c in codes if len(c) >= 6}


def _extract_org_entities(text: str, custom_terms: dict[str, Any]) -> dict[str, str]:
    orgs: dict[str, str] = {}
    for m in _INDONESIAN_ORG_RE.finditer(text):
        prefix = m.group(1).upper().rstrip(".")
        body_words = m.group(2).strip().split()
        # Trim trailing capitalized stopwords if accidentally captured
        while body_words and body_words[-1].lower() in {"dan", "atau", "Pada", "pada", "Untuk", "untuk", "Nomor"}:
            body_words.pop()
        if not body_words:
            continue
        body = " ".join(body_words)
        display = f"{prefix} {body}"
        norm_key = re.sub(r"[^a-z0-9]+", " ", body.lower()).strip()
        if len(norm_key) >= 5:
            orgs.setdefault(norm_key, display)

    # Also match registered ORG/PERSON entries from custom_terms.json
    lower_text = text.lower()
    for term in custom_terms.get("terms", []):
        cat = str(term.get("category", "")).upper()
        if cat not in ("ORG", "PERSON"):
            continue
        canonical = str(term.get("canonical", "")).strip()
        if not canonical:
            continue
        candidates = [canonical] + [str(a).strip() for a in term.get("aliases", []) if str(a).strip()]
        for cand in candidates:
            if len(cand) >= 4 and cand.lower() in lower_text:
                norm_key = f"dict:{canonical.lower()}"
                orgs.setdefault(norm_key, canonical)
                break
    return orgs


def _compute_lineage_stem(judul: str, tipe: str) -> str:
    cleaned = _VERSION_NOISE_RE.sub(" ", judul.lower())
    # Strip leading document type word if redundant (e.g., "SOP Pengadaan" -> "pengadaan")
    tokens = [tok for tok in re.split(r"[^a-z0-9]+", cleaned) if tok]
    tipe_low = tipe.lower()
    filtered = [
        tok
        for tok in tokens
        if tok != tipe_low and tok not in _STOPWORDS_STEM and not tok.isdigit()
    ]
    if len(filtered) < 2 and sum(len(t) for t in filtered) < 7:
        return ""
    return " ".join(filtered)


def _parse_version_tuple(versi: str) -> tuple[int, ...]:
    nums = [int(n) for n in re.findall(r"\d+", versi)]
    return tuple(nums) if nums else (0,)


def _load_doc_text(doc: dict[str, Any], paths: AppPaths) -> str:
    md_path_str = str(doc.get("extracted_md_path") or "").strip()
    if md_path_str:
        md_path = Path(md_path_str)
        if md_path.exists():
            return md_path.read_text(encoding="utf-8", errors="replace")
    safe_id = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in doc["doc_id"])
    fallback = paths.extracted_dir / f"{safe_id}.md"
    if fallback.exists():
        return fallback.read_text(encoding="utf-8", errors="replace")
    return ""


def _build_profile(doc: dict[str, Any], paths: AppPaths, custom_terms: dict[str, Any]) -> _DocProfile:
    doc_id = str(doc["doc_id"]).strip()
    judul = str(doc.get("judul") or "").strip()
    tipe = str(doc.get("tipe") or "SOP").strip().upper()
    versi = str(doc.get("versi") or "1.0").strip()
    tanggal = str(doc.get("tanggal_berlaku") or "").strip()
    src_filename = str(doc.get("source_filename") or "").strip()
    raw_text = _load_doc_text(doc, paths)

    combined = f"{judul}\n{raw_text}"
    combined_upper = combined.upper()

    id_key = _alnum_upper(doc_id)
    stem_raw = Path(src_filename).stem if src_filename else ""
    stem_key = _alnum_upper(stem_raw) if any(ch.isdigit() for ch in stem_raw) and len(stem_raw) >= 6 else ""

    codes = _extract_doc_codes(combined)
    if len(id_key) >= 6 and any(ch.isdigit() for ch in id_key) and any("A" <= ch <= "Z" for ch in id_key):
        codes.add(id_key)

    return _DocProfile(
        doc_id=doc_id,
        judul=judul,
        tipe=tipe,
        versi=versi,
        tanggal_berlaku=tanggal,
        source_filename=src_filename,
        raw_text=raw_text,
        combined_upper=combined_upper,
        normalized_alnum_text=_alnum_upper(combined),
        id_alnum_key=id_key,
        filename_stem_key=stem_key,
        doc_codes=codes,
        org_entities=_extract_org_entities(combined, custom_terms),
        lineage_stem=_compute_lineage_stem(judul, tipe),
    )


def _mentions_target_id(source: _DocProfile, target: _DocProfile) -> str | None:
    """Return matched identifier label if source explicitly mentions target's doc_id or coded filename."""
    t_id = target.doc_id.upper()
    if len(t_id) >= 4:
        escaped = re.escape(t_id)
        if re.search(rf"(?<![A-Z0-9]){escaped}(?![A-Z0-9])", source.combined_upper):
            return target.doc_id

    # Separator-insensitive match for structured alphanumeric IDs containing digits (e.g. SOP_PROC_2025_01 vs SOP-PROC-2025-01)
    if (
        len(target.id_alnum_key) >= 6
        and any(ch.isdigit() for ch in target.id_alnum_key)
        and any("A" <= ch <= "Z" for ch in target.id_alnum_key)
    ):
        parts = [re.escape(p) for p in re.split(r"[^A-Z0-9]+", t_id) if p]
        if len(parts) >= 2:
            flex_pat = r"[\s/_.-]{0,2}".join(parts)
            if re.search(rf"(?<![A-Z0-9]){flex_pat}(?![A-Z0-9])", source.combined_upper):
                return target.doc_id

    if target.filename_stem_key and len(target.filename_stem_key) >= 7:
        stem_upper = Path(target.source_filename).stem.upper()
        parts = [re.escape(p) for p in re.split(r"[^A-Z0-9]+", stem_upper) if p]
        if len(parts) >= 2:
            flex_pat = r"[\s/_.-]{0,2}".join(parts)
            if re.search(rf"(?<![A-Z0-9]){flex_pat}(?![A-Z0-9])", source.combined_upper):
                return Path(target.source_filename).stem

    return None


def _choose_ref_direction(a: _DocProfile, b: _DocProfile) -> tuple[_DocProfile, _DocProfile]:
    """Order (source, target) so evaluative/downstream docs point REF -> governing/upstream docs."""
    rank_a = _TYPE_GOVERNANCE_RANK.get(a.tipe, 50)
    rank_b = _TYPE_GOVERNANCE_RANK.get(b.tipe, 50)
    if rank_a != rank_b:
        return (a, b) if rank_a < rank_b else (b, a)
    # Same governance rank: newer document references older document
    key_a = (a.tanggal_berlaku or "9999-99-99", _parse_version_tuple(a.versi), a.doc_id)
    key_b = (b.tanggal_berlaku or "9999-99-99", _parse_version_tuple(b.versi), b.doc_id)
    return (b, a) if key_b >= key_a else (a, b)


def discover_and_apply_relations(
    store: RelationStore,
    paths: AppPaths,
    *,
    focus_doc_ids: list[str] | None = None,
    apply: bool = True,
) -> AutoRelationReport:
    """Discover automatic NEXT and REF relations across indexed documents and optionally persist them."""
    docs = store.list_documents()
    if len(docs) < 2:
        return AutoRelationReport()

    custom_terms = load_custom_terms(paths.custom_terms_path) if paths.custom_terms_path.exists() else {}
    profiles = [_build_profile(d, paths, custom_terms) for d in docs]
    focus_set = {fid.strip() for fid in focus_doc_ids if fid.strip()} if focus_doc_ids is not None else None

    def _in_scope(id_a: str, id_b: str) -> bool:
        if focus_set is None:
            return True
        return id_a in focus_set or id_b in focus_set

    candidates: list[AutoDiscoveredRelation] = []
    pair_seen: set[tuple[str, str]] = set()

    # 1. Version & Chronological Lineage (PREV -> NEXT) within same tipe + lineage_stem
    lineage_groups: dict[tuple[str, str], list[_DocProfile]] = {}
    for prof in profiles:
        if prof.lineage_stem:
            lineage_groups.setdefault((prof.tipe, prof.lineage_stem), []).append(prof)

    for (_tipe, stem), group in lineage_groups.items():
        if len(group) < 2:
            continue
        ordered = sorted(
            group,
            key=lambda p: (
                p.tanggal_berlaku if re.match(r"^\d{4}-\d{2}-\d{2}$", p.tanggal_berlaku) else "0000-00-00",
                _parse_version_tuple(p.versi),
                p.doc_id,
            ),
        )
        for idx in range(len(ordered) - 1):
            older = ordered[idx]
            newer = ordered[idx + 1]
            if not _in_scope(older.doc_id, newer.doc_id):
                continue
            pair_key = tuple(sorted((older.doc_id, newer.doc_id)))
            pair_seen.add(pair_key)  # type: ignore[arg-type]
            candidates.append(
                AutoDiscoveredRelation(
                    source_doc_id=older.doc_id,
                    target_doc_id=newer.doc_id,
                    relation_type="NEXT",
                    confidence=0.92,
                    reason=f"Auto: kelanjutan versi v{older.versi} -> v{newer.versi} ({stem})",
                )
            )

    # 2. Explicit doc_id / filename mention (A mentions B -> A REF B)
    for src in profiles:
        for dst in profiles:
            if src.doc_id == dst.doc_id or not _in_scope(src.doc_id, dst.doc_id):
                continue
            pair_key = (min(src.doc_id, dst.doc_id), max(src.doc_id, dst.doc_id))
            if pair_key in pair_seen:
                continue
            matched_label = _mentions_target_id(src, dst)
            if matched_label:
                pair_seen.add(pair_key)
                candidates.append(
                    AutoDiscoveredRelation(
                        source_doc_id=src.doc_id,
                        target_doc_id=dst.doc_id,
                        relation_type="REF",
                        confidence=0.95,
                        reason=f"Auto: menyebut kode dokumen '{matched_label}'",
                    )
                )

    # 3. Shared official document reference codes & 4. Shared named organizations
    for idx_a in range(len(profiles)):
        for idx_b in range(idx_a + 1, len(profiles)):
            prof_a = profiles[idx_a]
            prof_b = profiles[idx_b]
            if not _in_scope(prof_a.doc_id, prof_b.doc_id):
                continue
            pair_key = (min(prof_a.doc_id, prof_b.doc_id), max(prof_a.doc_id, prof_b.doc_id))
            if pair_key in pair_seen:
                continue

            shared_codes = sorted(prof_a.doc_codes & prof_b.doc_codes)
            if shared_codes:
                src, dst = _choose_ref_direction(prof_a, prof_b)
                pair_seen.add(pair_key)
                candidates.append(
                    AutoDiscoveredRelation(
                        source_doc_id=src.doc_id,
                        target_doc_id=dst.doc_id,
                        relation_type="REF",
                        confidence=0.90,
                        reason=f"Auto: memuat nomor referensi surat/kontrak yang sama ({shared_codes[0]})",
                    )
                )
                continue

            shared_org_keys = sorted(set(prof_a.org_entities.keys()) & set(prof_b.org_entities.keys()))
            if shared_org_keys:
                src, dst = _choose_ref_direction(prof_a, prof_b)
                org_display = prof_a.org_entities[shared_org_keys[0]]
                pair_seen.add(pair_key)
                candidates.append(
                    AutoDiscoveredRelation(
                        source_doc_id=src.doc_id,
                        target_doc_id=dst.doc_id,
                        relation_type="REF",
                        confidence=0.82,
                        reason=f"Auto: terkait entitas/mitra yang sama ({org_display})",
                    )
                )

    final_items: list[AutoDiscoveredRelation] = []
    applied_total = 0
    for cand in candidates:
        was_applied = False
        if apply:
            was_applied = store.add_relation_if_absent(
                cand.source_doc_id,
                cand.target_doc_id,
                cand.relation_type,
                auto_detected=True,
                reason=cand.reason,
            )
            if was_applied:
                applied_total += 1
        final_items.append(
            AutoDiscoveredRelation(
                source_doc_id=cand.source_doc_id,
                target_doc_id=cand.target_doc_id,
                relation_type=cand.relation_type,
                confidence=cand.confidence,
                reason=cand.reason,
                applied=was_applied,
            )
        )

    return AutoRelationReport(discovered=final_items, applied_count=applied_total)


def build_relation_mermaid(store: RelationStore, focus_doc_id: str | None = None) -> str:
    """Build a Mermaid flowchart string visualizing the document relation graph."""
    docs = store.list_documents()
    edges = store.list_all_relations()
    if not docs:
        return ""

    node_ids: dict[str, str] = {}
    lines = ["flowchart LR"]
    for idx, doc in enumerate(docs, start=1):
        nid = f"D{idx}"
        node_ids[doc["doc_id"]] = nid
        safe_id = str(doc["doc_id"]).replace('"', "'")
        safe_tipe = str(doc["tipe"]).replace('"', "'")
        lines.append(f'    {nid}["{safe_id} ({safe_tipe} v{doc["versi"]})"]')
        if focus_doc_id and doc["doc_id"] == focus_doc_id:
            lines.append(f"    style {nid} stroke-width:3px")

    for edge in edges:
        src_nid = node_ids.get(edge["source_doc_id"])
        dst_nid = node_ids.get(edge["target_doc_id"])
        if not src_nid or not dst_nid:
            continue
        if edge["relation_type"] == "NEXT":
            lines.append(f'    {src_nid} -->|"Versi Lanjut"| {dst_nid}')
        else:
            tag = "Auto-Ref" if edge["auto_detected"] else "Ref"
            lines.append(f'    {src_nid} -.->|"{tag}"| {dst_nid}')

    return "\n".join(lines)
