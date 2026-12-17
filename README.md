# DocSanitizer Airlock

**Local-First Privacy Gateway** berbasis Python dan Streamlit untuk mengekstrak, menyamarkan (*sanitasi/pseudonimisasi*), meninjau, dan memulihkan (*de-sanitasi*) dokumen internal perusahaan (**SOP**, **SPK**, memo) agar aman dianalisis menggunakan AI Agent eksternal (**Claude**, **Codex**, **Antigravity**) tanpa membocorkan identitas asli, nominal kontrak, maupun data pribadi (PII) keluar dari perangkat lokal.

---

## Ringkasan & Latar Belakang

Manajer dan admin operasional non-teknis sering perlu menganalisis keterkaitan dokumen (sebelum, sesudah, dan referensi), meninjau risiko klausul, serta menyusun draf dokumen baru. Mengunggah dokumen mentah ke antarmuka AI eksternal berisiko membocorkan data sensitif, sementara menjalankan LLM lokal memakan sumber daya besar di laptop kantor standar.

**DocSanitizer Airlock** menjembatani kebutuhan tersebut dengan arsitektur **3 lapisan lokal-pertama (*airlock*)** tanpa biaya API tambahan dan tanpa panggilan jaringan keluar otomatis:

1. **Lapisan 1 — Ingesti, Relasi & Sanitasi Lokal:** Mengekstrak `.docx` dan `.pdf` digital ke Markdown terstruktur, mencatat graf relasi di SQLite, menyamarkan entitas sensitif secara deterministik, dan menyediakan Gerbang Review Markdown interaktif.
2. **Lapisan 2 — Analisis AI Agent Eksternal (Manual Airlock):** Pengguna menyalin gabungan *prompt + paket bersih* ke clipboard atau melampirkan file staging ke antarmuka Claude / Codex / Antigravity. Prompt menginstruksikan AI mempertahankan seluruh token pseudonim dan menghasilkan blok Analisa Markdown + Payload JSON sesuai skema template.
3. **Lapisan 3 — Validasi, De-sanitasi & Render DOCX Lokal:** Memvalidasi struktur JSON dan keutuhan token *sebelum* unmasking, mengembalikan nilai asli dari pemetaan lokal, lalu menghasilkan ringkasan `*_analisa.md` serta draf dokumen resmi `*_draft.docx` menggunakan `docxtpl`.

---

## Fitur Utama

### 1. Ekstraksi Dokumen & Graf Relasi SQLite (`src/extractor.py`, `src/relations.py`)
- **Ekstraksi `.docx` (`python-docx`):** Mengiterasi paragraf dan tabel (`CT_P` dan `CT_Tbl`) secara berurutan agar posisi tabel terhadap pasal tetap akurat, serta membaca tabel pada *header* halaman pertama.
- **Ekstraksi `.pdf` Digital (`PyMuPDF`):** Mengekstrak blok teks (`sort=True`) dan tabel (`find_tables()`), serta membersihkan *header*/*footer* berulang lintas halaman (dipertahankan sekali pada halaman pertama).
- **Penolakan Dini PDF Scan:** Mendeteksi PDF berbasis gambar dengan teks terekstrak minim dan menolaknya dengan pesan yang jelas (OCR dijadwalkan sebagai pengembangan lanjutan).
- **Graf Relasi & Siklus Arsip (`config/relasi.db`):** Menyimpan metadata dokumen (`doc_id`, `judul`, `tipe`, `versi`, `tanggal_berlaku`, `status`) serta relasi berurutan dua arah (`NEXT` untuk `prev_doc_id`/`next_doc_id`) dan banyak rujukan (`REF` untuk `ref_docs`).
- **Perakitan Paket Lintas Dokumen (`src/bundle.py`):** Menyertakan dokumen aktif dan dokumen terkait (bawaan 1-hop), lalu melakukan **sanitasi ulang** dari teks mentah lokal terbaru (`config/extracted/`) agar istilah kamus yang baru ditambahkan ikut menyensor dokumen arsip.

### 2. Mesin Sanitasi Deterministik 2 Lapis (`src/sanitize.py`)
- **Berbasis *Span* Non-Destruktif:** Mengumpulkan kandidat rentang teks, menyelesaikan tumpang-tindih secara deterministik (mencegah rusaknya email yang mengandung nama PT/orang atau terpotongnya sub-kata), lalu merakit teks hasil sanitasi dalam satu lintasan.
- **Lapis 1 — Kamus Tetap (`config/custom_terms.json`):** Mendukung nilai kanonik, daftar alias, prioritas kecocokan terpanjang, opsi batas kata utuh (`whole_word`), dan daftar abaikan (*allowlist* `ignore_terms`).
- **Lapis 2 — Regex Konteks Indonesia (Tier 1 & Tier 2):** Menyamarkan entitas sensitif dengan kategori token semantik:
  - `[ORG_xx]`, `[PERSON_xx]`
  - `[EMAIL_xx]`, `[PHONE_xx]` (`+62`/`08`/telepon lokal & jangkar konteks `Telp`/`WA`/`Fax`)
  - `[NPWP_xx]`, `[NIK_xx]`, `[BANK_ACCT_xx]` (jangkar konteks `NIK`, `KTP`, `NPWP`, `Rekening`, `VA`, `Bank ...`)
  - `[AMOUNT_xx]` (`Rp`/`IDR`/`USD`) dan `[AMOUNT_WORDS_xx]` (*terbilang* rupiah)
  - `[DOC_REF_xx]` (nomor surat/dokumen yang menjaga identitas unik relasi antar dokumen)
  - `[DATE_xx_D<offset>]` (tanggal berlaku relatif terhadap `anchor_date` lokal, misalnya `D0`, `D365`, `D-30`, sehingga AI dapat menghitung durasi tanpa mengetahui tanggal kalender asli)
- **Deteksi Peringatan Angka Mengambang:** Deretan angka 10–16 digit tanpa label konteks tidak dimask otomatis, melainkan dimunculkan sebagai `WarningItem` agar manusia memutuskan (*Masking* atau *Abaikan*).
- **Pemetaan Persisten & Atomik (`config/mapping.json`):** Nomor urut token bersifat monotonik (tidak pernah dipakai ulang) dan seluruh pembaruan konfigurasi ditulis secara atomik melalui file sementara + `os.replace()` disertai cadangan `.bak`.

### 3. Gerbang Review Markdown & Ekspor Prompt (`app.py`, `src/review_renderer.py`, `src/prompt_builder.py`)
- **Pratinjau Markdown Review Interaktif:** Merender heading, paragraf, daftar, blok kode, dan tabel Markdown dari paket bersih secara langsung dalam kontainer bergulir yang aman terhadap HTML (*escaping* penuh atas karakter `<`, `>`, `&`).
- **Sorotan Visual & Keterlacakan:**
  - *Badge* warna per kategori token lengkap dengan *tooltip* nilai kanonik asli saat *hover* (dengan opsi menyembunyikan nilai asli saat berbagi layar).
  - Sorotan mencolok untuk angka peringatan 10–16 digit langsung di dalam kalimat/tabel.
  - *Soft-hint* visual (garis bawah putus-putus) untuk kandidat sensitif yang berpotensi lolos sensor (misalnya prefiks badan usaha `PT`/`CV`/`UD`/`Yayasan` atau sapaan/gelar + nama kapital).
  - Kotak pencarian kata/token, filter per dokumen dalam paket, dan filter jenis sorotan aktif.
- **Pembaruan Kamus Cepat:** Menambahkan angka peringatan atau istilah yang lolos langsung ke `custom_terms.json` atau `ignore_terms` dan menyegarkan sanitasi seketika dari Tab 2.
- **Ekspor Ganda Bersih (`staging/`):** Menyediakan tombol **Salin Gabungan (Prompt + Bundle)** maupun alur **Salin Prompt Ringkas + Unduh/Buka `staging/<DOC_ID>_bundle_clean.md`** dan `staging/prompt_template.txt` tanpa membawa markup HTML review.

### 4. Validasi Pra-Unmasking, De-sanitasi & Render DOCX (`src/restore.py`, `src/template_schema.py`)
- **Pemisahan & Validasi Skema (`templates/*.schema.json`):** Memisahkan bagian `### [BAGIAN 1: ANALISA & RINGKASAN]` dan `### [BAGIAN 2: PAYLOAD_JSON]` (dengan *fallback* blok kode ````json```` valid terakhir), lalu mem-parsing dan memvalidasi seluruh field wajib terhadap skema `SOP` atau `SPK` *sebelum* unmasking.
- **Penjagaan Integritas Token:** Memeriksa token berhuruf kapital di Analisa dan Payload JSON terhadap `mapping.json`. Token rusak atau karangan AI memblokir rendering dan menampilkan tombol perbaikan 1-klik, sedangkan placeholder aman `[PERLU DIISI MANUAL]` dan tanda kurung Markdown biasa (seperti `[x]`) tetap diizinkan.
- **Unmasking & Rendering `docxtpl`:** Mengembalikan seluruh token ke nilai asli dengan penanganan karakter khusus JSON/XML (`"`, `\n`, `&`, `<`, `>`), lalu menghasilkan `output/<DOC_ID>_analisa.md` dan `output/<DOC_ID>_draft.docx` dari template standar generik (`templates/template_sop.docx` atau `templates/template_spk.docx`).

---

## Alur Kerja di Antarmuka Web (4 Tab)

1. **Tab 1 — `1. Unggah & Relasi`:** Unggah file `.docx`/`.pdf` digital (atau muat dokumen terdaftar), isi metadata (`doc_id`, `judul`, `tipe`, `versi`, `tanggal_berlaku`), tautkan `prev_doc_id` / `next_doc_id` / `ref_docs`, lalu simpan dan jalankan sanitasi.
2. **Tab 2 — `2. Gerbang Review & Prompt`:** Atur template target (`SOP`/`SPK`), opsional isi *Tujuan / Instruksi Tambahan ke AI* (lalu klik **Sanitasi Ulang & Segarkan Paket**), tinjau pratinjau Markdown Review beserta peringatan/kandidat, perbarui kamus bila perlu, dan salin gabungan prompt atau lampirkan file `*_bundle_clean.md` ke AI Agent eksternal.
3. **Tab 3 — `3. Restore & Output DOCX`:** Tempelkan respons lengkap AI Agent, validasi skema JSON & keutuhan token (perbaiki jika ada token rusak), lalu jalankan proses de-sanitasi untuk mengunduh `*_analisa.md` dan `*_draft.docx`.
4. **Tab 4 — `4. Arsip & Kamus`:** Arsipkan dokumen final ke `arsip/`, lihat tabel dokumen terindeks (`relasi.db`), kelola entri `custom_terms.json` & `ignore_terms`, serta pantau `mapping.json` dan status backup `.bak`.

---

## Persyaratan & Instalasi

- **Python:** `>= 3.11`
- **Dependensi (`requirements.txt`):**
  - `streamlit>=1.35.0`
  - `pymupdf>=1.24.0`
  - `python-docx>=1.1.0`
  - `docxtpl>=0.18.0`
  - `pytest>=8.0.0`

### Langkah Instalasi

```powershell
# 1. Buat dan aktifkan virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Pasang seluruh dependensi
pip install -r requirements.txt
```

---

## Menjalankan Aplikasi

### Opsi 1: Peluncur Sekali Klik / Tanpa CLI (Disarankan untuk Pengguna Harian)
- **Windows:** Klik ganda file [`launch_app.bat`](launch_app.bat)
- **Lintas platform:** Jalankan:
  ```powershell
  python launch.py
  ```
  Peluncur otomatis mencari port kosong mulai `8501`, menjalankan Streamlit secara lokal (`127.0.0.1`), menonaktifkan telemetri penggunaan (`--browser.gatherUsageStats=false`), dan membuka aplikasi di browser.

### Opsi 2: Langsung via Streamlit CLI
```powershell
streamlit run app.py
```

---

## Struktur Proyek & Isolasi Data Lokal

Aplikasi memisahkan **kode sumber/template** dari **direktori data operasional sensitif** (`src/paths.py`):

```text
masking-gateway/
├── app.py                              # Antarmuka web lokal Streamlit (4 tab)
├── launch.py                           # Peluncur Python tanpa perlu perintah CLI Streamlit
├── launch_app.bat                      # Pintasan klik-ganda Windows
├── PRD.md                              # Product Requirements Document
├── pyproject.toml & requirements.txt   # Konfigurasi proyek dan dependensi
├── src/
│   ├── paths.py                        # Resolusi path, DOCSANITIZER_DATA_DIR, & atomic write
│   ├── extractor.py                    # Parser terstruktur .docx dan .pdf digital (PyMuPDF)
│   ├── relations.py                    # Penyimpanan SQLite relasi.db & siklus arsip
│   ├── sanitize.py                     # Mesin sanitasi span-based 2 lapis & mapping.json
│   ├── bundle.py                       # Perakitan *_bundle_clean.md lintas dokumen
│   ├── review_renderer.py              # Renderer Markdown Review HTML-safe untuk Tab 2
│   ├── prompt_builder.py               # Generator prompt Analisa + Draf Baru & staging/
│   ├── template_schema.py              # Validator & generator template generik SOP/SPK
│   └── restore.py                      # Validator respons AI, unmasking, & render docxtpl
├── templates/
│   ├── template_sop.docx               # Master template generik SOP (tag Jinja2 docxtpl)
│   ├── template_sop.schema.json        # Skema payload JSON SOP (single source of truth)
│   ├── template_spk.docx               # Master template generik SPK (tag Jinja2 docxtpl)
│   └── template_spk.schema.json        # Skema payload JSON SPK (single source of truth)
├── config/
│   ├── custom_terms.example.json       # Contoh struktur kamus istilah & allowlist
│   └── mapping.example.json            # Contoh struktur tabel pemetaan token
├── openspec/                           # Spesifikasi & arsip perubahan proyek (OpenSpec)
└── tests/                              # Suite pengujian unit, UI (AppTest), & E2E
```

### Direktori Data Operasional (Diabaikan oleh `.gitignore`)
Saat aplikasi berjalan, direktori dan berkas kerja berikut dibuat secara otomatis di `DOCSANITIZER_DATA_DIR` (bawaan: root proyek):
- `inbox/` — File unggahan sumber `.docx` / `.pdf`
- `arsip/` — Dokumen final yang sudah disetujui dan diarsipkan
- `config/custom_terms.json`, `config/mapping.json`, `config/relasi.db`, `config/extracted/`, dan cadangan `*.bak`
- `staging/` — `*_bundle_clean.md` dan `prompt_template.txt`
- `output/` — Hasil akhir `*_analisa.md` dan `*_draft.docx`

> **Tips Privasi:** Untuk memastikan file sensitif (`mapping.json`, `relasi.db`, dokumen asli, dan output ter-unmask) tidak ikut tersinkron ke OneDrive, Google Drive, atau Dropbox, setel variabel lingkungan **`DOCSANITIZER_DATA_DIR`** ke direktori lokal di luar folder sinkronisasi cloud sebelum menjalankan aplikasi:
> ```powershell
> $env:DOCSANITIZER_DATA_DIR = "C:\LocalData\DocSanitizer"
> python launch.py
> ```
> Sidebar aplikasi akan menampilkan peringatan otomatis jika lokasi data aktif terdeteksi berada di dalam folder sinkronisasi cloud.

---

## Pengujian (`pytest`)

Seluruh logika domain dan alur antarmuka diuji secara lokal tanpa koneksi jaringan melalui `pytest`:
- `tests/test_extractor_relations.py` — Ekstraksi tabel DOCX, deduplikasi header PDF, penolakan PDF scan, relasi SQLite dua arah, dan siklus arsip
- `tests/test_sanitize.py` — Proteksi email komposit, batas kata utuh, *terbilang*, `[DOC_REF_xx]`, tanggal relatif `D<offset>`, *warning* angka mengambang, allowlist, dan persistensi token lintas sesi
- `tests/test_review_renderer.py` — Rendering blok/tabel Markdown, *HTML escaping*, badge token + tooltip, *warning*, *soft-hint*, dan pencarian kata
- `tests/test_restore.py` — Pemisahan respons AI, validasi skema JSON, pemblokiran & saran perbaikan token asing, izin `[PERLU DIISI MANUAL]`, unmasking karakter khusus, dan render `.docx`
- `tests/test_e2e_workflow.py` — Pengujian alur penuh lintas tab termasuk Streamlit `AppTest`

Jalankan seluruh suite pengujian dengan:

```powershell
python -m pytest -q
```

---

## Batasan v1.0 & Pengembangan Lanjutan

- **PDF Hasil Scan (OCR):** Belum didukung pada v1.0 dan akan ditolak secara eksplisit saat unggah (direncanakan untuk v1.1 melalui integrasi OCR lokal).
- **Deteksi NER Otomatis:** Di luar kamus tetap (`custom_terms.json`) dan pola regex konteks Indonesia, penyaringan entitas unik/naratif mengandalkan pemeriksaan manusia pada Gerbang Review Tab 2.
- **Keterbatasan Pseudonimisasi:** Penyensoran menyamarkan identitas, angka, dan penanda eksplisit, namun tidak menyembunyikan logika bisnis deskriptif secara penuh; tinjau pratinjau di Tab 2 sebelum menyalin keluar.
- **Template Perusahaan Kustom:** v1.0 menyertakan template standar generik **SOP** dan **SPK** yang dapat diganti atau disesuaikan selama variabel Jinja2 di `.docx` sinkron dengan `.schema.json` pendampingnya.
- **Dokumentasi Tambahan:** Lihat [PRD.md](PRD.md) serta arsip spesifikasi dan keputusan desain di [`openspec/changes/archive/`](openspec/changes/archive/).
