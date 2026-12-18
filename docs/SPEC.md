# Technical Specification: DocSanitizer Airlock (v2.1)

- **Slug**: `docsanitizer-airlock`
- **PRD Referensi**: `specs/active/docsanitizer-airlock-PRD.md` (`apps/docsanitizer-airlock/PRD.md`)
- **Tanggal**: `2026-12-18`

---

## 1. Tech Stack & Runtime
- **Bahasa / Runtime**: Python 3.11+ (`3.11` & `3.12` teruji di CI)
- **Framework UI**: Streamlit (4-tab local web UI)
- **Pemrosesan Dokumen**: `PyMuPDF` (`fitz`), `python-docx`, `docxtpl` (`Jinja2`), `openpyxl`
- **Database & Storage**: SQLite3 (`relasi.db` per workspace) + JSON atomik dengan backup `.bak` (`mapping.json`, `custom_terms.json`, `workspaces.json`, `*.schema.json`)
- **Deployment Target**: Local-first (`127.0.0.1:8501` via `launch.py`) / Port alokasi VPS Software Factory: `3101`

---

## 2. Arsitektur & Komponen Baru (v2.1)

```mermaid
flowchart TD
    UI["Streamlit UI (app.py - Sidebar & 4 Tabs)"] --> WM["Workspace Manager (src/paths.py)"]
    WM --> WS_DEF["Default Workspace (<base_data_root>/)"]
    WM --> WS_CASE["Isolated Case Workspaces (<base_data_root>/workspaces/<slug>/)"]
    UI --> TM["Template & AST Schema Engine (src/template_schema.py)"]
    TM --> BUILTIN["Built-in Templates (APP_ROOT/templates: SOP, SPK)"]
    TM --> CUSTOM["Workspace Custom Templates (<workspace>/config/custom_templates/)"]
    TM --> PB["Prompt Builder (src/prompt_builder.py)"]
    TM --> RS["Response Validator & DocxTemplate Renderer (src/restore.py)"]
```

### Invarian Privasi & Kompatibilitas
1. **Zero Outbound Network Calls**: Seluruh ekstraksi AST Jinja2, manajemen workspace, sanitasi, dan render `.docx` berjalan 100% offline.
2. **Kompatibilitas Mundur Penuh (`default` workspace)**:
   - Pemanggilan `get_paths(data_dir=..., init=True)` tanpa parameter `workspace` (atau `workspace="default"`) tetap memetakan `data_root` ke `<base_data_root>` seperti v2.0.
   - Jumlah tab utama di `app.py` tetap **4 tab** (`1. Unggah Data & Relasi`, `2. Tanya Agent & Review`, `3. Restore & Laporan Keputusan`, `4. Arsip, Template & Kamus`).
3. **Perlindungan Kop Surat & Data Operasional**:
   - Template `.docx` kustom disimpan di `<workspace_data_root>/config/custom_templates/` (bukan di `APP_ROOT/templates/`), sehingga kop surat perusahaan tidak pernah terlacak oleh Git dan file biner `.docx` tidak pernah dikirim ke AI Agent eksternal.
   - Judul dan deskripsi field pada skema template kustom disanitasi melalui `sanitize_manager_objective` saat merakit prompt AI di `generate_staging_files` agar nama organisasi yang tertulis di judul template tetap berubah menjadi token `[ORG_xx]`.

---

## 3. Model Data & Struktur Penyimpanan

### 3.1 Registri Workspace (`<base_data_root>/config/workspaces.json`)
```json
{
  "version": 1,
  "active_workspace": "default",
  "workspaces": [
    {
      "slug": "default",
      "name": "Workspace Utama (Default)",
      "description": "Ruang kerja bawaan aplikasi",
      "created_at": "2026-12-18T20:00:00"
    },
    {
      "slug": "audit-logistik-q2",
      "name": "Audit Logistik Q2",
      "description": "Evaluasi kontrak & SLA vendor distribusi Q2",
      "created_at": "2026-12-18T20:30:00"
    }
  ]
}
```

### 3.2 Tata Letak Direktori per Workspace
- **`workspace == "default"`**:
  - `data_root` = `<base_data_root>`
  - `custom_templates_dir` = `<base_data_root>/config/custom_templates/`
- **`workspace == "<slug>"`** (slug tervalidasi `^[a-z0-9][a-z0-9_-]{0,47}$`, bukan `"default"`):
  - `data_root` = `<base_data_root>/workspaces/<slug>`
  - Memiliki `inbox/`, `arsip/`, `staging/`, `output/`, dan `config/` (`mapping.json`, `custom_terms.json`, `relasi.db`, `extracted/`, `custom_templates/`) yang sepenuhnya terpisah.
- `AppPaths` diperluas dengan atribut:
  - `base_data_root: Path`
  - `workspace_slug: str`
  - `workspaces_root_dir: Path` (`<base_data_root>/workspaces`)
  - `workspaces_registry_path: Path` (`<base_data_root>/config/workspaces.json`)
  - `custom_templates_dir: Path` (`<workspace_config_dir>/custom_templates`)

### 3.3 Skema Custom Template (`<custom_templates_dir>/<template_slug>.schema.json`)
- ID Template kustom menggunakan format `CUSTOM:<SLUG>` (mis. `CUSTOM:BERITA_ACARA_SERAH_TERIMA`) atau slug ter-normalisasi yang tidak bentrok dengan `SOP` dan `SPK`.
- Struktur `.schema.json` kompatibel penuh dengan skema `SOP`/`SPK`:
  - `template_id`: `"CUSTOM:BERITA_ACARA"`
  - `template_filename`: `"berita_acara.docx"`
  - `title`: `"Berita Acara Serah Terima"`
  - `description`: `"Template kustom perusahaan"`
  - `is_custom`: `true`
  - `fields`: daftar objek `{ "name", "label", "type" ("string" | "array"), "item_type"?, "item_fields"?, "required", "description" }`

---

## 4. Kontrak Modul & Antarmuka

### 4.1 `src/paths.py` (Manajemen Path & Workspace)
- `normalize_workspace_slug(name_or_slug: str) -> str`: Mengubah nama kasus menjadi slug aman (`"Audit Vendor Q2!"` -> `"audit-vendor-q2"`), menolak path traversal (`..`, `/`, `\`).
- `build_paths(data_dir=None, workspace="default") -> AppPaths` & `get_paths(data_dir=None, workspace="default", init=True) -> AppPaths`.
- `list_workspaces(data_dir=None) -> list[dict[str, Any]]`, `get_active_workspace_slug(data_dir=None) -> str`, `set_active_workspace_slug(slug, data_dir=None) -> None`.
- `create_workspace(name, *, description="", copy_from_slug=None, copy_custom_terms=True, copy_custom_templates=True, data_dir=None) -> dict[str, Any]`:
  - Membuat direktori workspace terisolasi dengan `mapping.json` kosong dan `relasi.db` baru.
  - Bila `copy_from_slug` dipilih, menyalin `custom_terms.json` dan/atau isi `custom_templates/` secara atomik tanpa menyalin `mapping.json` maupun dokumen mentah.
- `delete_workspace(slug, *, data_dir=None) -> None`: Menolak penghapusan `"default"`; menghapus folder `<base_data_root>/workspaces/<slug>` dan memperbarui `workspaces.json`.

### 4.2 `src/template_schema.py` (AST Introspection & Custom Template Registry)
- `inspect_docx_template_variables(docx_bytes_or_path: bytes | Path) -> list[dict[str, Any]]`:
  - Membuka dokumen via `python-docx` & `DocxTemplate`, menggabungkan XML body + header + footer yang sudah melewati `patch_xml()`.
  - Mem-parse AST Jinja2 (`jinja2.Environment().parse(xml)`).
  - Mendeteksi loop `jinja2.nodes.For`:
    - Jika variabel iterasi diakses dengan atribut (`{{ item.uraian }}`, `{{ item['jumlah'] }}`), hasilkan field `type="array"`, `item_type="object"`, `item_fields=[...]` sesuai urutan kemunculan di dokumen.
    - Jika variabel target loop dipakai langsung (`{{ item }}`), hasilkan `type="array"`, `item_type="string"`.
  - Variabel `meta.find_undeclared_variables(ast)` lainnya menghasilkan `type="string"`.
  - Menghasilkan label manusiawi otomatis (`nomor_berita_acara` -> `"Nomor Berita Acara"`) dan petunjuk deskripsi token otomatis (mis. field mengandung `tanggal` disarankan mempertahankan `[DATE_xx_D...]`).
- `register_custom_template(custom_templates_dir, *, name, docx_bytes, description="", fields_override=None) -> tuple[Path, Path, dict[str, Any]]`:
  - Memvalidasi `.docx` bukan file rusak, sintaks Jinja2 valid, dan memiliki minimal 1 variabel placeholder.
  - Menyimpan `<slug>.docx` dan `<slug>.schema.json` secara atomik, lalu memverifikasi kecocokan penuh dengan `validate_template_variables()`.
- `list_available_templates(templates_dir, custom_templates_dir=None) -> list[dict[str, Any]]`: Mengembalikan daftar gabungan `SOP`, `SPK`, dan seluruh `CUSTOM:<SLUG>` beserta judulnya.
- `load_schema_for_type(template_type, templates_dir, custom_templates_dir=None)` & `get_template_paths(...)`: Mendukung baik `SOP`/`SPK` maupun `CUSTOM:<SLUG>` tanpa memutus pemanggil lama.
- `build_starter_custom_template_bytes() -> bytes`: Menghasilkan contoh `.docx` kustom siap edit berisi placeholder skalar dan tabel loop `{%tr for ... %}` sebagai panduan pengguna.

### 4.3 `src/prompt_builder.py` & `src/restore.py`
- `generate_staging_files` meneruskan `paths.custom_templates_dir` ke `load_schema_for_type`, serta menyamarkan `title` dan `description` skema kustom dengan kamus/mapping workspace aktif sebelum membuat prompt.
- `validate_ai_response`, `restore_and_render_outputs`, dan `detect_response_has_json_payload` mendukung `custom_templates_dir` serta mengenali kunci field dari skema kustom saat mode `AUTO`.

### 4.4 Perubahan UI (`app.py`)
- **Sidebar**:
  - Pemilih **Kasus / Workspace Aktif** (`selectbox`) + expander **"+ Kasus / Workspace Baru"** (input nama, deskripsi singkat, checkbox salin kamus istilah & template kustom).
  - Saat berpindah workspace, state sesi dokumen/bundle/validasi di-reset bersih agar tidak terjadi lintas-konteks.
- **Tab 2 & Tab 3**:
  - Dropdown template otomatis menampilkan `SOP`, `SPK`, serta seluruh template kustom terdaftar di workspace aktif.
  - Pintasan info di Tab 2 (saat mode `DRAFT_DOCUMENT`) yang menunjukkan cara menambah template `.docx` perusahaan di Tab 4.
- **Tab 4 (`4. Arsip, Template & Kamus`)**:
  - Seksi baru **Pengelola Template Word (`.docx`) Kustom Perusahaan**: tombol unduh starter `.docx`, uploader `.docx`, pratinjau variabel hasil deteksi otomatis + editor ringkas label/wajib/opsional, serta daftar template kustom aktif dengan tombol hapus.
  - Seksi kelola/hapus workspace kustom (untuk workspace selain `default`).

---

## 5. Keamanan, Error Handling & Edge Cases
- **Path Traversal Guard**: Slug workspace dan slug template kustom divalidasi ketat dengan whitelist karakter alfanumerik + `-`/`_` dan pemeriksaan `.resolve().is_relative_to(...)`.
- **Broken `.docx` / Invalid Jinja2 Tags**: Jika pengguna mengunggah file bukan `.docx`, file kosong tanpa tag `{{ ... }}`, atau tag Jinja2 tidak ditutup (`{{ judul`), sistem menangkap `BadZipFile` / `PackageNotFoundError` / `jinja2.TemplateSyntaxError` dan menampilkan pesan perbaikan yang spesifik.
- **Git & CI Data Hygiene**: `.gitignore` dan `.github/workflows/ci.yml` diperbarui untuk memblokir pelacakan folder `workspaces/` maupun berkas runtime baru di `config/`.

---

## 6. Rencana Implementasi (Task Breakdown)
- [x] **Fase 1 — Workspace & Case Isolation (`src/paths.py`, `.gitignore`, `ci.yml`)**: Ekstensi `AppPaths`, CRUD `workspaces.json`, kloning opsional kamus/template kustom, dan guard keamanan path.
- [x] **Fase 2 — Custom `.docx` Template AST Engine (`src/template_schema.py`, `src/prompt_builder.py`, `src/restore.py`)**: Deteksi otomatis placeholder skalar & loop tabel/paragraf, registrasi & validasi template kustom, sanitasi metadata skema pada prompt, dan dukungan render di `restore.py`.
- [x] **Fase 3 — Integrasi Antarmuka Streamlit (`app.py` & `README.md`)**: Pemilih/pembuat workspace di sidebar, pengelola & uploader template `.docx` kustom di Tab 4, serta dropdown dinamis di Tab 2 & Tab 3.
- [x] **Fase 4 — Pengujian Otomatis & Quality Gate (`tests/`, `ruff`, `pytest`, `QA_CHECKLIST.md`)**: Unit test isolasi workspace, unit test AST parser berbagai pola template Word (header/footer, split runs, `{%tr for %}`, error Jinja2), E2E + Streamlit `AppTest`, dan verifikasi `QA_CHECKLIST.md`.
