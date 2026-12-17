## Why

Manajer dan admin operasional non-teknis perlu menganalisis keterkaitan dokumen internal perusahaan (SOP, SPK, memo), membuat ringkasan, serta menyusun draf dokumen baru menggunakan model AI *frontier* tanpa membocorkan identitas asli, nominal kontrak, maupun data pribadi (PII) ke layanan eksternal. Di sisi lain, menjalankan LLM lokal memakan sumber daya besar pada laptop kantor biasa dan layanan *enterprise API* berbayar berada di luar anggaran, sehingga dibutuhkan gerbang sanitasi dan de-sanitasi lokal (*Local-First Airlock*) yang aman, deterministik, dan mudah dipakai tanpa terminal.

## What Changes

Membangun aplikasi lokal **DocSanitizer Airlock** (MVP v1.0) berbasis Python & Streamlit dengan alur 3 lapisan (*Lokal Sanitasi → AI Agent Eksternal → Lokal De-sanitasi*):

- **Ekstraksi Dokumen & Graf Relasi SQLite**: Mengekstrak teks `.pdf` digital (`PyMuPDF`) dan `.docx` (`python-docx`, mencakup paragraf, tabel, dan header dokumen) menjadi Markdown terstruktur, menolak PDF hasil scan secara eksplisit di v1.0, mencatat metadata (`doc_id`, `judul`, `tipe`, `versi`, `tanggal_berlaku`) dan relasi antar-dokumen (`prev_doc_id`, `next_doc_id`, `ref_docs`) di `config/relasi.db`, serta merangkai paket konteks (*bundle*) yang disanitasi ulang dari sumber lokal terbaru dan mendukung siklus arsip ke `arsip/`.
- **Mesin Sanitasi Deterministik 2 Lapis (`sanitize.py`)**: Melakukan penyamaran berbasis *span* (mencegah rusaknya pola komposit seperti email atau kata parsial) menggunakan kamus tetap (`config/custom_terms.json` beserta alias dan *allowlist*) dan pola Regex konteks Indonesia. Menggunakan kategori token semantik (`[ORG_xx]`, `[PERSON_xx]`, `[NPWP_xx]`, `[NIK_xx]`, `[BANK_ACCT_xx]`, `[PHONE_xx]`, `[EMAIL_xx]`, `[AMOUNT_xx]`, `[AMOUNT_WORDS_xx]` untuk *terbilang*, `[DOC_REF_xx]` untuk nomor surat dengan pengenal unik relasi, dan `[DATE_xx_D...]` untuk tanggal berlaku kontrak dengan selisih hari relatif) yang dipetakan secara persisten di `config/mapping.json`. Angka 10–16 digit tanpa konteks label tidak dimask otomatis, melainkan ditandai sebagai *warning* untuk diperiksa manusia.
- **Gerbang Review Manusia & Ekspor Prompt**: Menyediakan pratinjau hasil sanitasi, ringkasan jumlah temuan, daftar *warning* interaktif, penambahan cepat istilah ke `custom_terms.json` dengan sanitasi ulang instan, serta mendukung **kedua metode transfer ke AI Agent** dalam mode *Analisa + Draf Baru*: tombol salin gabungan (*prompt + bundle*) ke clipboard maupun unduh/akses cepat file `staging/<DOC_ID>_bundle_clean.md` dan `staging/prompt_template.txt`.
- **Validator, De-sanitasi & Renderer DOCX (`restore.py` + `docxtpl`)**: Memisahkan blok Analisa (Markdown) dan Payload Template (JSON) dari respons AI, memvalidasi struktur JSON dan integritas token *sebelum* unmasking (mengizinkan placeholder aman seperti `[PERLU DIISI MANUAL]`, memblokir/memberi panduan perbaikan untuk token rusak atau asing), mengembalikan token ke nilai kanonik dari `mapping.json`, serta menghasilkan `output/<DOC_ID>_analisa.md` dan `output/<DOC_ID>_draft.docx` menggunakan **template standar generik** `templates/template_sop.docx` dan `templates/template_spk.docx` beserta skema pendamping (template kustom berformat perusahaan detail disiapkan sebagai pengembangan lanjutan).
- **Antarmuka Lokal Non-Teknis & Isolasi Data**: Menyediakan UI web lokal Streamlit dengan pintasan launcher desktop tanpa interaksi CLI harian, serta memisahkan folder data sensitif (`inbox/`, `arsip/`, `config/`, `staging/`, `output/`) dari repositori kode dan sinkronisasi cloud publik.

## Capabilities

### New Capabilities
- `document-ingestion-relations`: Ekstraksi `.pdf`/`.docx` ke Markdown terstruktur (termasuk deteksi dini PDF scan, ekstraksi tabel/header, dan pembersihan header berulang), manajemen metadata dan relasi dokumen di SQLite (`relasi.db`), penyusunan *bundle* lintas dokumen, serta pengarsipan dokumen final ke `arsip/`.
- `airlock-sanitization`: Mesin sanitasi 2 lapis berbasis *span* (`custom_terms.json` + regex konteks Indonesia), kategori token semantik (termasuk *terbilang*, nomor dokumen `[DOC_REF_xx]`, dan tanggal relatif kontrak `[DATE_xx_D...]`), deteksi *warning* angka tanpa konteks, dan penyimpanan pemetaan deterministik di `mapping.json`.
- `prompt-and-review-gate`: Gerbang Review interaktif untuk pratinjau `*_bundle_clean.md`, tinjauan *warning*, pembaruan kamus/allowlist dengan sanitasi ulang, serta ekspor prompt mode *Analisa + Draf Baru* yang mendukung salin clipboard gabungan maupun lampiran file `staging/`.
- `response-restoration-docx`: Pemisahan blok Analisa dan Payload JSON respons AI, validasi skema template dan integritas token sebelum unmasking (termasuk izin placeholder aman `[PERLU DIISI MANUAL]`), de-sanitasi token ke nilai asli, serta rendering `output/*_analisa.md` dan `output/*_draft.docx` via `docxtpl` berbasis template standar generik SOP/SPK.
- `local-airlock-ui`: Antarmuka web lokal Streamlit bertahap untuk pengguna non-teknis, peluncur pintasan desktop tanpa terminal, serta isolasi dan perlindungan folder data sensitif lokal.

### Modified Capabilities
<!-- Tidak ada: proyek ini merupakan implementasi awal (greenfield) tanpa spesifikasi sebelumnya. -->

## Impact

- **Kode & Dependensi Baru**: Implementasi modul Python baru untuk parser dokumen, mesin sanitasi, pengelola SQLite/konfigurasi, validator/renderer output, dan antarmuka Streamlit dengan dependensi open-source lokal (`streamlit`, `pymupdf`, `python-docx`, `docxtpl`).
- **Struktur Direktori & Keamanan Lokal**: Penambahan direktori kerja `inbox/`, `arsip/`, `templates/`, `config/`, `staging/`, dan `output/` beserta aturan `.gitignore` ketat agar file dokumen asli, `mapping.json`, `custom_terms.json`, dan `relasi.db` tidak pernah masuk ke version control atau cloud sync publik.
- **Sistem Eksternal**: Tidak ada panggilan API atau koneksi jaringan otomatis; integrasi dengan Claude, Codex, atau Antigravity dilakukan secara manual melalui *airlock* salin/lampir oleh pengguna.
