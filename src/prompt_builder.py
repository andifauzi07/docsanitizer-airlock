"""Staging generator for *_bundle_clean.md and prompt_template.txt (Analisa + Draf Baru)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.paths import AppPaths, atomic_write_text
from src.template_schema import load_schema_for_type


@dataclass(frozen=True)
class PromptStagingResult:
    """Generated staging file paths and prompt contents for clipboard or file attachment."""

    doc_id: str
    template_type: str
    bundle_clean_path: Path
    prompt_template_path: Path
    short_prompt: str
    combined_prompt_and_bundle: str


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
        else:
            skeleton[name] = f"<isi {name} atau [PERLU DIISI MANUAL]>"
    return skeleton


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
        fields_desc_lines.append(f"- `{name}` ({ftype}, {req}{extra}): {desc}")

    skeleton_json = json.dumps(_build_json_skeleton(schema), indent=2, ensure_ascii=False)
    objective_block = (
        f"\n### Konteks / Instruksi Tambahan Pengguna\n{user_objective.strip()}\n"
        if user_objective.strip()
        else ""
    )

    prompt = f"""Anda adalah asisten analis hukum, operasional, dan penyusun dokumen perusahaan ({template_type.upper()}).
Tugas Anda dalam mode **Analisa + Draf Baru** adalah menganalisis paket dokumen ter-sanitasi yang diberikan dan menyusun payload draf dokumen baru bertipe **{schema.get('title', template_type)}**.
{objective_block}
### Aturan Ketat Keamanan Token (WAJIB DIPATUHI)
1. **Pertahankan seluruh token pseudonim apa adanya**: Jangan menerjemahkan, mengubah angka, menghilangkan garis bawah, atau mengubah huruf kapital pada token seperti `[ORG_01]`, `[PERSON_01]`, `[DOC_REF_01]`, `[DATE_01_D0]`, `[DATE_02_D365]`, `[AMOUNT_01]`, `[AMOUNT_WORDS_01]`, `[NPWP_01]`, `[NIK_01]`, `[BANK_ACCT_01]`, `[PHONE_01]`, `[EMAIL_01]`.
2. **Jangan mengarang data atau token baru**: Gunakan hanya token yang tersedia di paket dokumen. Jika informasi untuk suatu field tidak tersedia di dokumen sumber, isi persis dengan `[PERLU DIISI MANUAL]`.
3. **Pemakaian tanda kurung siku `[...]`**: Gunakan tanda kurung siku `[...]` HANYA untuk token yang ada di dokumen sumber dan placeholder `[PERLU DIISI MANUAL]`. Jangan membuat placeholder huruf kapital baru seperti `[NAMA_VENDOR]` atau `[TANGGAL]`.
4. **Analisis relasi dan kronologi**: Gunakan token `[DOC_REF_xx]` untuk membedakan dokumen aktif, sebelumnya (`PREV`), sesudahnya (`NEXT`), dan rujukan (`REF`), serta gunakan akhiran `D<selisih_hari>` pada token `[DATE_xx_D...]` untuk menilai urutan waktu dan durasi kontrak.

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
    template_type: str,
    bundle_markdown: str,
    paths: AppPaths,
    user_objective: str = "",
) -> PromptStagingResult:
    """Write staging/<DOC_ID>_bundle_clean.md and staging/prompt_template.txt atomically."""
    _, schema = load_schema_for_type(template_type, paths.templates_dir)
    short_prompt = build_analysis_and_draft_prompt(
        template_type=template_type,
        schema=schema,
        user_objective=user_objective,
    )

    safe_id = _sanitize_doc_id_filename(doc_id)
    bundle_clean_path = paths.staging_dir / f"{safe_id}_bundle_clean.md"
    prompt_template_path = paths.staging_dir / "prompt_template.txt"

    atomic_write_text(bundle_clean_path, bundle_markdown, create_backup=False)
    atomic_write_text(prompt_template_path, short_prompt, create_backup=False)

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
    )
