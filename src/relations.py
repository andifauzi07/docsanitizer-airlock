"""SQLite document registry, bidirectional relation graph, and archive lifecycle."""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.extractor import SUPPORTED_EXTENSIONS, extract_document
from src.paths import AppPaths, atomic_write_text

VALID_STATUSES = ("inbox", "archived")
VALID_RELATION_TYPES = ("NEXT", "REF")
_UNSET = object()


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _sanitize_filename_part(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in value.strip())
    return cleaned.strip("._") or "dokumen"


class RelationStore:
    """Manage documents and NEXT/REF relations in config/relasi.db."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Create SQLite tables if they do not yet exist."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    judul TEXT NOT NULL,
                    tipe TEXT NOT NULL,
                    versi TEXT NOT NULL DEFAULT '1.0',
                    tanggal_berlaku TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL CHECK(status IN ('inbox', 'archived')) DEFAULT 'inbox',
                    source_filename TEXT NOT NULL DEFAULT '',
                    source_path TEXT NOT NULL DEFAULT '',
                    extracted_md_path TEXT NOT NULL DEFAULT '',
                    analysis_md_path TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS document_relations (
                    source_doc_id TEXT NOT NULL,
                    target_doc_id TEXT NOT NULL,
                    relation_type TEXT NOT NULL CHECK(relation_type IN ('NEXT', 'REF')),
                    auto_detected INTEGER NOT NULL DEFAULT 0,
                    relation_reason TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (source_doc_id, target_doc_id, relation_type),
                    FOREIGN KEY (source_doc_id) REFERENCES documents(doc_id) ON DELETE CASCADE,
                    FOREIGN KEY (target_doc_id) REFERENCES documents(doc_id) ON DELETE CASCADE
                );
                """
            )
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(document_relations)").fetchall()
            }
            if "auto_detected" not in cols:
                conn.execute(
                    "ALTER TABLE document_relations ADD COLUMN auto_detected INTEGER NOT NULL DEFAULT 0"
                )
            if "relation_reason" not in cols:
                conn.execute(
                    "ALTER TABLE document_relations ADD COLUMN relation_reason TEXT NOT NULL DEFAULT ''"
                )

    def upsert_document(
        self,
        *,
        doc_id: str,
        judul: str,
        tipe: str,
        versi: str = "1.0",
        tanggal_berlaku: str = "",
        status: str = "inbox",
        source_filename: str = "",
        source_path: str = "",
        extracted_md_path: str = "",
        analysis_md_path: str = "",
    ) -> dict[str, Any]:
        """Insert or update document metadata without altering existing relations."""
        clean_id = doc_id.strip()
        if not clean_id:
            raise ValueError("doc_id tidak boleh kosong.")
        if status not in VALID_STATUSES:
            raise ValueError(f"Status dokumen tidak valid: '{status}'. Harus 'inbox' atau 'archived'.")

        now = _utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT doc_id FROM documents WHERE doc_id = ?",
                (clean_id,),
            ).fetchone()

            if existing is None:
                conn.execute(
                    """
                    INSERT INTO documents (
                        doc_id, judul, tipe, versi, tanggal_berlaku, status,
                        source_filename, source_path, extracted_md_path, analysis_md_path,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clean_id,
                        judul.strip() or clean_id,
                        tipe.strip().upper() or "SOP",
                        versi.strip() or "1.0",
                        tanggal_berlaku.strip(),
                        status,
                        source_filename,
                        source_path,
                        extracted_md_path,
                        analysis_md_path,
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE documents
                    SET judul = ?,
                        tipe = ?,
                        versi = ?,
                        tanggal_berlaku = ?,
                        status = ?,
                        source_filename = CASE WHEN ? != '' THEN ? ELSE source_filename END,
                        source_path = CASE WHEN ? != '' THEN ? ELSE source_path END,
                        extracted_md_path = CASE WHEN ? != '' THEN ? ELSE extracted_md_path END,
                        analysis_md_path = CASE WHEN ? != '' THEN ? ELSE analysis_md_path END,
                        updated_at = ?
                    WHERE doc_id = ?
                    """,
                    (
                        judul.strip() or clean_id,
                        tipe.strip().upper() or "SOP",
                        versi.strip() or "1.0",
                        tanggal_berlaku.strip(),
                        status,
                        source_filename,
                        source_filename,
                        source_path,
                        source_path,
                        extracted_md_path,
                        extracted_md_path,
                        analysis_md_path,
                        analysis_md_path,
                        now,
                        clean_id,
                    ),
                )

        doc = self.get_document(clean_id)
        assert doc is not None
        return doc

    def _ensure_doc_exists(self, conn: sqlite3.Connection, doc_id: str) -> None:
        row = conn.execute("SELECT doc_id FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
        if row is None:
            raise ValueError(f"Dokumen '{doc_id}' belum terdaftar di database relasi.")

    def set_document_relations(
        self,
        doc_id: str,
        *,
        prev_doc_id: str | object | None = _UNSET,
        next_doc_id: str | object | None = _UNSET,
        ref_docs: list[str] | object | None = _UNSET,
    ) -> dict[str, Any]:
        """Update prev/next (bidirectional NEXT edge) and REF edges for doc_id."""
        clean_id = doc_id.strip()
        with self._connect() as conn:
            self._ensure_doc_exists(conn, clean_id)

            if prev_doc_id is not _UNSET:
                prev_clean = (str(prev_doc_id).strip() if prev_doc_id else "") or None
                if prev_clean == clean_id:
                    raise ValueError("Dokumen tidak dapat menautkan dirinya sendiri sebagai dokumen sebelumnya.")
                conn.execute(
                    "DELETE FROM document_relations WHERE target_doc_id = ? AND relation_type = 'NEXT'",
                    (clean_id,),
                )
                if prev_clean is not None:
                    self._ensure_doc_exists(conn, prev_clean)
                    conn.execute(
                        "DELETE FROM document_relations WHERE source_doc_id = ? AND relation_type = 'NEXT'",
                        (prev_clean,),
                    )
                    conn.execute(
                        "INSERT INTO document_relations (source_doc_id, target_doc_id, relation_type) VALUES (?, ?, 'NEXT')",
                        (prev_clean, clean_id),
                    )

            if next_doc_id is not _UNSET:
                next_clean = (str(next_doc_id).strip() if next_doc_id else "") or None
                if next_clean == clean_id:
                    raise ValueError("Dokumen tidak dapat menautkan dirinya sendiri sebagai dokumen sesudahnya.")
                conn.execute(
                    "DELETE FROM document_relations WHERE source_doc_id = ? AND relation_type = 'NEXT'",
                    (clean_id,),
                )
                if next_clean is not None:
                    self._ensure_doc_exists(conn, next_clean)
                    conn.execute(
                        "DELETE FROM document_relations WHERE target_doc_id = ? AND relation_type = 'NEXT'",
                        (next_clean,),
                    )
                    conn.execute(
                        "INSERT INTO document_relations (source_doc_id, target_doc_id, relation_type) VALUES (?, ?, 'NEXT')",
                        (clean_id, next_clean),
                    )

            if ref_docs is not _UNSET:
                conn.execute(
                    "DELETE FROM document_relations WHERE source_doc_id = ? AND relation_type = 'REF'",
                    (clean_id,),
                )
                seen_refs: set[str] = set()
                for raw_ref in list(ref_docs or []):  # type: ignore[arg-type]
                    ref_clean = str(raw_ref).strip()
                    if not ref_clean or ref_clean in seen_refs:
                        continue
                    if ref_clean == clean_id:
                        raise ValueError("Dokumen tidak dapat mereferensikan dirinya sendiri.")
                    self._ensure_doc_exists(conn, ref_clean)
                    conn.execute(
                        "INSERT INTO document_relations (source_doc_id, target_doc_id, relation_type) VALUES (?, ?, 'REF')",
                        (clean_id, ref_clean),
                    )
                    seen_refs.add(ref_clean)

            conn.execute(
                "UPDATE documents SET updated_at = ? WHERE doc_id = ?",
                (_utc_now_iso(), clean_id),
            )

        doc = self.get_document(clean_id)
        assert doc is not None
        return doc

    def _hydrate_document(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        doc_id = row["doc_id"]
        prev_row = conn.execute(
            "SELECT source_doc_id FROM document_relations WHERE target_doc_id = ? AND relation_type = 'NEXT'",
            (doc_id,),
        ).fetchone()
        next_row = conn.execute(
            "SELECT target_doc_id FROM document_relations WHERE source_doc_id = ? AND relation_type = 'NEXT'",
            (doc_id,),
        ).fetchone()
        ref_rows = conn.execute(
            "SELECT target_doc_id FROM document_relations WHERE source_doc_id = ? AND relation_type = 'REF' ORDER BY target_doc_id",
            (doc_id,),
        ).fetchall()

        data = dict(row)
        data["prev_doc_id"] = prev_row["source_doc_id"] if prev_row else None
        data["next_doc_id"] = next_row["target_doc_id"] if next_row else None
        data["ref_docs"] = [r["target_doc_id"] for r in ref_rows]
        return data

    def get_document(self, doc_id: str) -> dict[str, Any] | None:
        """Fetch a single document along with its prev, next, and ref relations."""
        clean_id = doc_id.strip()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE doc_id = ?",
                (clean_id,),
            ).fetchone()
            if row is None:
                return None
            return self._hydrate_document(conn, row)

    def list_documents(self, status: str | None = None) -> list[dict[str, Any]]:
        """List registered documents, optionally filtered by status ('inbox' or 'archived')."""
        with self._connect() as conn:
            if status is not None:
                if status not in VALID_STATUSES:
                    raise ValueError(f"Status filter tidak valid: '{status}'.")
                rows = conn.execute(
                    "SELECT * FROM documents WHERE status = ? ORDER BY updated_at DESC, doc_id ASC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM documents ORDER BY updated_at DESC, doc_id ASC"
                ).fetchall()
            return [self._hydrate_document(conn, row) for row in rows]

    def get_related_documents(
        self,
        doc_id: str,
        *,
        hops: int = 1,
        include_reverse_ref: bool = False,
    ) -> list[dict[str, Any]]:
        """Collect related documents starting from doc_id (default 1-hop: PREV, NEXT, REF)."""
        if hops < 1:
            return []
        clean_id = doc_id.strip()
        root = self.get_document(clean_id)
        if root is None:
            raise ValueError(f"Dokumen '{clean_id}' tidak ditemukan.")

        visited: set[str] = {clean_id}
        frontier: list[str] = [clean_id]
        results: list[dict[str, Any]] = []

        with self._connect() as conn:
            for hop in range(1, hops + 1):
                next_frontier: list[str] = []
                for current_id in frontier:
                    neighbors: list[tuple[str, str, bool, str]] = []
                    prev_rows = conn.execute(
                        "SELECT source_doc_id, auto_detected, relation_reason FROM document_relations WHERE target_doc_id = ? AND relation_type = 'NEXT'",
                        (current_id,),
                    ).fetchall()
                    for r in prev_rows:
                        neighbors.append(
                            (r["source_doc_id"], "PREV", bool(r["auto_detected"]), str(r["relation_reason"] or ""))
                        )

                    next_rows = conn.execute(
                        "SELECT target_doc_id, auto_detected, relation_reason FROM document_relations WHERE source_doc_id = ? AND relation_type = 'NEXT'",
                        (current_id,),
                    ).fetchall()
                    for r in next_rows:
                        neighbors.append(
                            (r["target_doc_id"], "NEXT", bool(r["auto_detected"]), str(r["relation_reason"] or ""))
                        )

                    ref_rows = conn.execute(
                        "SELECT target_doc_id, auto_detected, relation_reason FROM document_relations WHERE source_doc_id = ? AND relation_type = 'REF' ORDER BY target_doc_id",
                        (current_id,),
                    ).fetchall()
                    for r in ref_rows:
                        neighbors.append(
                            (r["target_doc_id"], "REF", bool(r["auto_detected"]), str(r["relation_reason"] or ""))
                        )

                    if include_reverse_ref:
                        rev_rows = conn.execute(
                            "SELECT source_doc_id, auto_detected, relation_reason FROM document_relations WHERE target_doc_id = ? AND relation_type = 'REF' ORDER BY source_doc_id",
                            (current_id,),
                        ).fetchall()
                        for r in rev_rows:
                            neighbors.append(
                                (
                                    r["source_doc_id"],
                                    "REFERENCED_BY",
                                    bool(r["auto_detected"]),
                                    str(r["relation_reason"] or ""),
                                )
                            )

                    for neighbor_id, role, is_auto, reason in neighbors:
                        if neighbor_id in visited:
                            continue
                        visited.add(neighbor_id)
                        neighbor_doc = self.get_document(neighbor_id)
                        if neighbor_doc is not None:
                            neighbor_doc["relation_role"] = role
                            neighbor_doc["hop"] = hop
                            neighbor_doc["auto_detected"] = is_auto
                            neighbor_doc["relation_reason"] = reason
                            results.append(neighbor_doc)
                            next_frontier.append(neighbor_id)
                frontier = next_frontier
                if not frontier:
                    break

        return results

    def _would_create_next_cycle(
        self,
        conn: sqlite3.Connection,
        source_doc_id: str,
        target_doc_id: str,
    ) -> bool:
        """Return True if target_doc_id already leads to source_doc_id via NEXT edges."""
        cur = target_doc_id
        seen: set[str] = set()
        while cur and cur not in seen:
            if cur == source_doc_id:
                return True
            seen.add(cur)
            row = conn.execute(
                "SELECT target_doc_id FROM document_relations WHERE source_doc_id = ? AND relation_type = 'NEXT'",
                (cur,),
            ).fetchone()
            cur = str(row["target_doc_id"]) if row else ""
        return False

    def add_relation_if_absent(
        self,
        source_doc_id: str,
        target_doc_id: str,
        relation_type: str,
        *,
        auto_detected: bool = True,
        reason: str = "",
    ) -> bool:
        """Non-destructively insert a NEXT or REF relation without overwriting existing edges."""
        src = source_doc_id.strip()
        dst = target_doc_id.strip()
        rel = relation_type.strip().upper()
        if not src or not dst or src == dst:
            return False
        if rel not in VALID_RELATION_TYPES:
            raise ValueError(f"Tipe relasi tidak valid: '{relation_type}'.")

        with self._connect() as conn:
            self._ensure_doc_exists(conn, src)
            self._ensure_doc_exists(conn, dst)

            # Skip if any direct edge already connects src and dst in either direction
            existing_pair = conn.execute(
                """
                SELECT 1 FROM document_relations
                WHERE (source_doc_id = ? AND target_doc_id = ?)
                   OR (source_doc_id = ? AND target_doc_id = ?)
                """,
                (src, dst, dst, src),
            ).fetchone()
            if existing_pair is not None:
                return False

            if rel == "NEXT":
                out_exists = conn.execute(
                    "SELECT 1 FROM document_relations WHERE source_doc_id = ? AND relation_type = 'NEXT'",
                    (src,),
                ).fetchone()
                in_exists = conn.execute(
                    "SELECT 1 FROM document_relations WHERE target_doc_id = ? AND relation_type = 'NEXT'",
                    (dst,),
                ).fetchone()
                if out_exists is not None or in_exists is not None:
                    return False
                if self._would_create_next_cycle(conn, src, dst):
                    return False

            conn.execute(
                """
                INSERT INTO document_relations (
                    source_doc_id, target_doc_id, relation_type, auto_detected, relation_reason
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (src, dst, rel, 1 if auto_detected else 0, reason.strip()),
            )
            return True

    def list_all_relations(self) -> list[dict[str, Any]]:
        """List all relation edges in SQLite ordered deterministically."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT source_doc_id, target_doc_id, relation_type, auto_detected, relation_reason
                FROM document_relations
                ORDER BY source_doc_id ASC, relation_type ASC, target_doc_id ASC
                """
            ).fetchall()
            return [
                {
                    "source_doc_id": r["source_doc_id"],
                    "target_doc_id": r["target_doc_id"],
                    "relation_type": r["relation_type"],
                    "auto_detected": bool(r["auto_detected"]),
                    "relation_reason": str(r["relation_reason"] or ""),
                }
                for r in rows
            ]

    def delete_document(self, doc_id: str) -> bool:
        """Delete a document and its relation edges from SQLite."""
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id.strip(),))
            return cursor.rowcount > 0

    def archive_document(
        self,
        doc_id: str,
        paths: AppPaths,
        *,
        final_file_path: Path | str | None = None,
        analysis_md_path: Path | str | None = None,
        new_version: str | None = None,
        extract_fn: Callable[[Path | str], Any] = extract_document,
    ) -> dict[str, Any]:
        """Move or copy an approved final document into arsip/ and re-index it in SQLite."""
        clean_id = doc_id.strip()
        doc = self.get_document(clean_id)
        if doc is None:
            raise ValueError(f"Dokumen '{clean_id}' tidak ditemukan di indeks relasi.")

        paths.arsip_dir.mkdir(parents=True, exist_ok=True)
        paths.extracted_dir.mkdir(parents=True, exist_ok=True)

        source_candidate = Path(final_file_path) if final_file_path else (
            Path(doc["source_path"]) if doc.get("source_path") else None
        )
        archived_source_path = doc.get("source_path", "")
        archived_filename = doc.get("source_filename", "")
        extracted_md_path = doc.get("extracted_md_path", "")

        if source_candidate is not None:
            if not source_candidate.exists():
                raise FileNotFoundError(f"File final yang akan diarsipkan tidak ditemukan: {source_candidate}")

            safe_id = _sanitize_filename_part(clean_id)
            target_name = source_candidate.name
            if not target_name.startswith(f"{safe_id}_"):
                target_name = f"{safe_id}_{target_name}"
            dest_path = paths.arsip_dir / target_name

            if source_candidate.resolve() != dest_path.resolve():
                # Move if inside inbox/ or output/, otherwise copy to preserve external source
                in_managed_dir = False
                for managed_dir in (paths.inbox_dir.resolve(), paths.output_dir.resolve()):
                    try:
                        source_candidate.resolve().relative_to(managed_dir)
                        in_managed_dir = True
                        break
                    except ValueError:
                        continue
                if in_managed_dir:
                    shutil.move(str(source_candidate), str(dest_path))
                else:
                    shutil.copy2(str(source_candidate), str(dest_path))

            archived_source_path = str(dest_path)
            archived_filename = dest_path.name

            # Re-extract clean local raw markdown from the archived document if supported
            if dest_path.suffix.lower() in SUPPORTED_EXTENSIONS:
                extraction = extract_fn(dest_path)
                md_dest = paths.extracted_dir / f"{safe_id}.md"
                atomic_write_text(md_dest, extraction.markdown, create_backup=False)
                extracted_md_path = str(md_dest)

        archived_analysis_path = doc.get("analysis_md_path", "")
        if analysis_md_path:
            analysis_src = Path(analysis_md_path)
            if analysis_src.exists():
                safe_id = _sanitize_filename_part(clean_id)
                analysis_dest = paths.arsip_dir / f"{safe_id}_analisa.md"
                if analysis_src.resolve() != analysis_dest.resolve():
                    shutil.copy2(str(analysis_src), str(analysis_dest))
                archived_analysis_path = str(analysis_dest)

        return self.upsert_document(
            doc_id=clean_id,
            judul=doc["judul"],
            tipe=doc["tipe"],
            versi=new_version.strip() if new_version and new_version.strip() else doc["versi"],
            tanggal_berlaku=doc["tanggal_berlaku"],
            status="archived",
            source_filename=archived_filename,
            source_path=archived_source_path,
            extracted_md_path=extracted_md_path,
            analysis_md_path=archived_analysis_path,
        )
