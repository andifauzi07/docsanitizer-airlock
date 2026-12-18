"""Staging generator for *_bundle_clean.md and managerial task prompts."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.paths import AppPaths, atomic_write_text
from src.sanitize import (
    load_custom_terms,
    load_mapping,
    sanitize_text_with_state,
    save_mapping,
)
from src.template_schema import load_schema_for_type

MANAGERIAL_TASK_MODES: dict[str, dict[str, Any]] = {
    "DATA_QUERY": {
        "label": "Tarik, Rekap & Bandingkan Data",
        "requires_json_payload": False,
        "default_placeholder": (
            "Contoh: Tarik seluruh metrik capaian SLA, realisasi biaya, dan keterlambatan "
            "dari tabel evaluasi lalu bandingkan dengan target kontrak."
        ),
    },
    "EVALUATION_AUDIT": {
        "label": "Evaluasi Kinerja, SLA & Kepatuhan",
        "requires_json_payload": False,
        "default_placeholder": (
            "Contoh: Evaluasi apakah kinerja vendor pada data Q1 sudah mematuhi standar SOP "
            "dan klausul penalti di SPK."
        ),
    },
    "DECISION_BRIEF": {
        "label": "Rekomendasi & Matriks Keputusan Manajerial",
        "requires_json_payload": False,
        "default_placeholder": (
            "Contoh: Berikan 3 opsi keputusan apakah kontrak ini layak diperpanjang, "
            "direnegosiasi, atau dihentikan beserta dampak biaya dan risikonya."
        ),
    },
    "FOLLOWUP_QUESTION": {
        "label": "Pertanyaan Lanjutan Cepat (Chat Lanjutan)",
        "requires_json_payload": False,
        "default_placeholder": (
            "Contoh: Fokus pada temuan keterlambatan rute kedua, berapa estimasi penalti maksimalnya?"
        ),
    },
    "DRAFT_DOCUMENT": {
        "label": "Analisa + Buat Draf Dokumen Resmi (.docx)",
        "requires_json_payload": True,
        "default_placeholder": (
            "Contoh: Bandingkan klausul penalti dengan dokumen sebelumnya dan susun draf revisi baru."
        ),
    },
}


@dataclass(frozen=True)
class PromptStagingResult:
    """Generated staging file paths and prompt contents for clipboard or file attachment."""

    doc_id: str
    template_type: str
    bundle_clean_path: Path
    prompt_template_path: Path
    short_prompt: str
    combined_prompt_and_bundle: str
    task_mode: str = "DRAFT_DOCUMENT"
    requires_json_payload: bool = True
    sanitized_objective: str = ""
    objective_masked_count: int = 0


def _sanitize_doc_id_filename(doc_id: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in doc_id.strip())
    return cleaned.strip("_") or "DOKUMEN"


def _build_json_skeleton(schema: dict[str, Any]) -> dict[str, Any]:
    skeleton: dict[str, Any] = {}
    for field in schema.get("fields", []):
        name = str(field["name"])
        ftype = str(field.get("type", "string"))
        if ftype == "array":
            item_fields = [str(k) for k in field.get("item_fields", [])]
            if item_fields:
                skeleton[name] = [{sub: f"<{sub}>" for sub in item_fields}]
            else:
                skeleton[name] = ["<isi item>"]
        elif ftype == "object":
            item_fields = [str(k) for k in field.get("item_fields", [])]
            skeleton[name] = {sub: f"<{sub}>" for sub in item_fields} if item_fields else {"kunci": "<isi>"}
        else:
            skeleton[name] = f"<isi {name} atau [PERLU DIISI MANUAL]>"
    return skeleton


def sanitize_manager_objective(
    user_objective: str,
    *,
    paths: AppPaths,
    persist_mapping: bool = True,
) -> tuple[str, int]:
    """Sanitize the manager's own natural-language question using active mapping & dictionary."""
    raw = user_objective.strip()
    if not raw:
        return "", 0

    custom_terms = load_custom_terms(paths.custom_terms_path)
    mapping = load_mapping(paths.mapping_path)

    # First replace explicit mentions of already-minted DOC_REF canonical doc_ids (longest first)
    doc_ref_pairs: list[tuple[str, str]] = []
    for tok, info in mapping.get("tokens", {}).items():
        if info.get("category") == "DOC_REF":
            canon = str(info.get("canonical_value") or "").strip()
            if len(canon) >= 4:
                doc_ref_pairs.append((canon, tok))
    doc_ref_pairs.sort(key=lambda item: len(item[0]), reverse=True)

    pre_masked = raw
    doc_ref_hits = 0
    for canon, tok in doc_ref_pairs:
        pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(canon)}(?![A-Za-z0-9])", re.IGNORECASE)
        pre_masked, n_subs = pat.subn(tok, pre_masked)
        doc_ref_hits += n_subs

    san_res, changed = sanitize_text_with_state(
        pre_masked,
        custom_terms=custom_terms,
        mapping=mapping,
    )
    if persist_mapping and changed:
        save_mapping(paths.mapping_path, mapping)

    return san_res.clean_text, len(san_res.matches) + doc_ref_hits


def _token_security_rules_block() -> str:
    return (
        "### Aturan Ketat Keamanan Token (WAJIB DIPATUHI)\n"
        "1. **Pertahankan seluruh token pseudonim apa adanya**: Jangan menerjemahkan, mengubah angka, "
        "menghilangkan garis bawah, atau mengubah huruf kapital pada token seperti `[ORG_01]`, `[PERSON_01]`, "
        "`[DOC_REF_01]`, `[DATE_01_D0]`, `[DATE_02_D365]`, `[AMOUNT_01]`, `[AMOUNT_WORDS_01]`, `[NPWP_01]`, "
        "`[NIK_01]`, `[BANK_ACCT_01]`, `[PHONE_01]`, `[EMAIL_01]`.\n"
        "2. **Jangan mengarang data atau token baru**: Gunakan hanya fakta, angka, dan token yang tersedia "
        "di paket dokumen. Jika suatu data tidak tersedia di dokumen sumber, tulis `[PERLU DIISI MANUAL]`.\n"
        "3. **Pemakaian tanda kurung siku `[...]`**: Gunakan tanda kurung siku `[...]` HANYA untuk token yang "
        "ada di paket dokumen dan `[PERLU DIISI MANUAL]`. Jangan membuat placeholder huruf kapital baru "
        "seperti `[NAMA_VENDOR]` atau `[TANGGAL]`.\n"
        "4. **Keterlacakan relasi dan kronologi**: Selalu sebutkan sumber `[DOC_REF_xx]` saat mengutip angka, "
        "klausul, atau temuan, serta gunakan akhiran `D<selisih_hari>` pada `[DATE_xx_D...]` untuk menghitung "
        "urutan waktu atau selisih hari secara presisi."
    )


def build_managerial_prompt(
    *,
    task_mode: str,
    sanitized_objective: str = "",
    template_type: str = "SOP",
    schema: dict[str, Any] | None = None,
) -> str:
    """Build a tailored Indonesian prompt for any of the 5 Managerial Task Modes."""
    mode = task_mode.strip().upper()
    if mode not in MANAGERIAL_TASK_MODES:
        supported = ", ".join(MANAGERIAL_TASK_MODES)
        raise ValueError(f"Mode tugas manajerial tidak dikenal: '{task_mode}'. Pilihan: {supported}.")

    if mode == "DRAFT_DOCUMENT":
        if schema is None:
            raise ValueError("Parameter schema wajib diisi untuk mode DRAFT_DOCUMENT.")
        return build_analysis_and_draft_prompt(
            template_type=template_type,
            schema=schema,
            user_objective=sanitized_objective,
        )

    rules_block = _token_security_rules_block()
    ask_text = sanitized_objective.strip()

    if mode == "DATA_QUERY":
        ask_section = (
            f"### Permintaan Data Manajer\n{ask_text}\n"
            if ask_text
            else (
                "### Permintaan Data Manajer\n"
                "Rekap seluruh metrik kuantitatif, angka kunci, tanggal penting, dan fakta utama dari "
                "dokumen aktif beserta dokumen/dataset yang berelasi.\n"
            )
        )
        return (
            "Anda adalah **Senior Business & Data Analyst** untuk pimpinan manajerial perusahaan.\n"
            "Tugas Anda adalah menarik, merekapitulasi, dan membandingkan data secara akurat dari paket "
            "dokumen & tabel ter-sanitasi yang diberikan.\n\n"
            f"{ask_section}\n"
            f"{rules_block}\n\n"
            "### Format Laporan Data (Markdown Terstruktur)\n"
            "1. **Jawaban Langsung & Temuan Angka Kunci** (poin ringkas untuk manajer).\n"
            "2. **Tabel Rekapitulasi / Perbandingan Data** (tabel Markdown rapi lengkap dengan kolom Sumber `[DOC_REF_xx]`).\n"
            "3. **Catatan Konsistensi / Selisih Antar-Dokumen** (jika ada perbedaan angka antara laporan/data dengan kontrak/SOP).\n"
        )

    if mode == "EVALUATION_AUDIT":
        ask_section = (
            f"### Fokus Evaluasi Manajer\n{ask_text}\n"
            if ask_text
            else (
                "### Fokus Evaluasi Manajer\n"
                "Lakukan evaluasi menyeluruh atas data kinerja/operasional terhadap standar SOP, target SLA, "
                "dan kewajiban kontrak pada dokumen yang berelasi.\n"
            )
        )
        return (
            "Anda adalah **Senior Operational Auditor & Performance Evaluator** untuk manajer perusahaan.\n"
            "Tugas Anda adalah mengevaluasi capaian data, kepatuhan prosedur, serta potensi pelanggaran SLA/kontrak "
            "berdasarkan paket dokumen & dataset yang saling berelasi.\n\n"
            f"{ask_section}\n"
            f"{rules_block}\n\n"
            "### Format Laporan Evaluasi (Markdown Terstruktur)\n"
            "1. **Ringkasan Eksekutif Evaluasi** (status kepatuhan keseluruhan & kesimpulan utama).\n"
            "2. **Tabel Matriks Evaluasi & Gap** (Kolom: Aspek/Klausul | Acuan `[DOC_REF_xx]` | Realisasi Data | Status | Dampak).\n"
            "3. **Temuan Risiko, Anomali & Potensi Penalti/Biaya**.\n"
            "4. **Rekomendasi Perbaikan Operasional yang Terukur**.\n"
        )

    if mode == "DECISION_BRIEF":
        ask_section = (
            f"### Keputusan yang Sedang Ditimbang Manajer\n{ask_text}\n"
            if ask_text
            else (
                "### Keputusan yang Sedang Ditimbang Manajer\n"
                "Susun kajian pengambilan keputusan manajerial berdasarkan bukti data dan keterkaitan dokumen yang tersedia.\n"
            )
        )
        return (
            "Anda adalah **Executive Decision Advisor** yang membantu manajer mengambil keputusan berbasis data.\n"
            "Gunakan fakta dari seluruh dokumen dan tabel yang berelasi untuk menyusun nota pertimbangan keputusan yang tajam.\n\n"
            f"{ask_section}\n"
            f"{rules_block}\n\n"
            "### Format Nota Pertimbangan Keputusan (Markdown Terstruktur)\n"
            "1. **Ringkasan Situasi & Bukti Data Utama** (kutip `[DOC_REF_xx]`, metrik, dan nominal terkait).\n"
            "2. **Tabel Matriks Opsi Keputusan** (bandingkan minimal 2-3 opsi: Opsi | Kelebihan | Risiko/Kelemahan | Implikasi Biaya & Waktu).\n"
            "3. **Rekomendasi Keputusan Utama** (pilihan terbaik beserta alasan objektif berbasis data).\n"
            "4. **Langkah Tindak Lanjut & Mitigasi Risiko**.\n"
        )

    # FOLLOWUP_QUESTION
    question_body = ask_text or "Berikan penjelasan lebih rinci mengenai temuan paling kritis pada paket dokumen di atas."
    return (
        "Pertanyaan lanjutan manajer atas paket dokumen Airlock yang sedang dianalisis:\n\n"
        f"> {question_body}\n\n"
        "Jawab secara tajam berbasis data dari dokumen `[DOC_REF_xx]` yang sudah diberikan, "
        "sertakan tabel Markdown bila membandingkan angka, dan **WAJIB tetap mempertahankan seluruh token "
        "`[...]` persis apa adanya** tanpa mengarang placeholder huruf kapital baru.\n"
    )


def build_analysis_and_draft_prompt(
    *,
    template_type: str,
    schema: dict[str, Any],
    user_objective: str = "",
) -> str:
    """Build the structured Indonesian Layer-2 prompt for Analisa + Draf Baru mode."""
    fields_desc_lines: list[str] = []
    for field in schema.get("fields", []):
        name = str(field["name"])
        ftype = str(field.get("type", "string"))
        req = "WAJIB" if field.get("required", True) else "opsional"
        desc = str(field.get("description", ""))
        extra = ""
        if ftype == "array" and field.get("item_fields"):
            extra = f" | Kunci tiap objek: {', '.join(field['item_fields'])}"
        elif ftype == "object" and field.get("item_fields"):
            extra = f" | Kunci objek: {', '.join(field['item_fields'])}"
        fields_desc_lines.append(f"- `{name}` ({ftype}, {req}{extra}): {desc}")

    skeleton_json = json.dumps(_build_json_skeleton(schema), indent=2, ensure_ascii=False)
    objective_block = (
        f"\n### Konteks / Instruksi Tambahan Pengguna\n{user_objective.strip()}\n"
        if user_objective.strip()
        else ""
    )
    doc_label = str(schema.get("title") or template_type)

    prompt = f"""Anda adalah asisten analis hukum, operasional, dan penyusun dokumen perusahaan ({doc_label}).
Tugas Anda dalam mode **Analisa + Draf Baru** adalah menganalisis paket dokumen ter-sanitasi yang diberikan dan menyusun payload draf dokumen baru bertipe **{doc_label}**.
{objective_block}
{_token_security_rules_block()}

### Format Keluaran Wajib (Dua Bagian Berurutan)
Tuliskan respons Anda persis mengikuti dua heading berikut:

### [BAGIAN 1: ANALISA & RINGKASAN]
Tuliskan analisa dalam format Markdown terstruktur mencakup:
- Ringkasan eksekutif dokumen aktif.
- Peta keterkaitan dan konsistensi terhadap dokumen sebelumnya / sesudahnya / referensi (`[DOC_REF_xx]`).
- Temuan risiko, ketidaksesuaian klausul, perbedaan nominal/tanggal, atau poin yang perlu ditinjau manajer.

### [BAGIAN 2: PAYLOAD_JSON]
Berikan SATU blok kode ```json ... ``` yang valid secara sintaks JSON dan berisi seluruh field wajib berikut:
{chr(10).join(fields_desc_lines)}

Contoh struktur JSON yang harus dihasilkan:
```json
{skeleton_json}
```
"""
    return prompt.strip() + "\n"


def generate_staging_files(
    *,
    doc_id: str,
    template_type: str = "SOP",
    bundle_markdown: str,
    paths: AppPaths,
    user_objective: str = "",
    task_mode: str = "DRAFT_DOCUMENT",
    sanitize_objective: bool = True,
) -> PromptStagingResult:
    """Write staging/<DOC_ID>_bundle_clean.md and staging/prompt_template.txt atomically."""
    mode = task_mode.strip().upper()
    if mode not in MANAGERIAL_TASK_MODES:
        supported = ", ".join(MANAGERIAL_TASK_MODES)
        raise ValueError(f"Mode tugas manajerial tidak dikenal: '{task_mode}'. Pilihan: {supported}.")

    requires_json = bool(MANAGERIAL_TASK_MODES[mode]["requires_json_payload"])
    if sanitize_objective and user_objective.strip():
        clean_objective, obj_masked_count = sanitize_manager_objective(
            user_objective,
            paths=paths,
            persist_mapping=True,
        )
    else:
        clean_objective, obj_masked_count = user_objective.strip(), 0

    schema: dict[str, Any] | None = None
    if requires_json:
        _, loaded_schema = load_schema_for_type(
            template_type,
            paths.templates_dir,
            custom_templates_dir=paths.custom_templates_dir,
        )
        if sanitize_objective and loaded_schema.get("is_custom"):
            sanitized_fields: list[dict[str, Any]] = []
            for fld in loaded_schema.get("fields", []):
                fld_copy = dict(fld)
                raw_desc = str(fld_copy.get("description") or "")
                if raw_desc:
                    clean_desc, _ = sanitize_manager_objective(raw_desc, paths=paths, persist_mapping=True)
                    fld_copy["description"] = clean_desc
                sanitized_fields.append(fld_copy)
            clean_title, _ = sanitize_manager_objective(
                str(loaded_schema.get("title") or template_type),
                paths=paths,
                persist_mapping=True,
            )
            schema = {
                **loaded_schema,
                "title": clean_title,
                "fields": sanitized_fields,
            }
        else:
            schema = loaded_schema

    short_prompt = build_managerial_prompt(
        task_mode=mode,
        sanitized_objective=clean_objective,
        template_type=template_type,
        schema=schema,
    )

    safe_id = _sanitize_doc_id_filename(doc_id)
    bundle_clean_path = paths.staging_dir / f"{safe_id}_bundle_clean.md"
    prompt_template_path = paths.staging_dir / "prompt_template.txt"

    atomic_write_text(bundle_clean_path, bundle_markdown, create_backup=False)
    atomic_write_text(prompt_template_path, short_prompt, create_backup=False)

    if mode == "FOLLOWUP_QUESTION":
        combined = short_prompt
    else:
        combined = (
            f"{short_prompt.rstrip()}\n\n"
            f"---\n\n"
            f"### PAKET DOKUMEN BERSIH\n\n"
            f"{bundle_markdown.strip()}\n"
        )

    return PromptStagingResult(
        doc_id=doc_id,
        template_type=template_type.upper(),
        bundle_clean_path=bundle_clean_path,
        prompt_template_path=prompt_template_path,
        short_prompt=short_prompt,
        combined_prompt_and_bundle=combined,
        task_mode=mode,
        requires_json_payload=requires_json,
        sanitized_objective=clean_objective,
        objective_masked_count=obj_masked_count,
    )
