# DocSanitizer Airlock v2.1

**Plug-and-Play Local-First Managerial Data, Evaluation & Decision Airlock** — aplikasi desktop/web lokal berbasis Python & Streamlit bagi **manajer dan pimpinan operasional** untuk mengunggah banyak dokumen serta tabel data (`.xlsx`, `.csv`, `.tsv`, `.docx`, `.pdf`, `.md`, `.txt`), mengisolasi data per kasus/divisi (**Workspace Isolation**), mengunggah template Word (`.docx`) resmi perusahaan sendiri, menghubungkan keterkaitan antar-dokumen secara otomatis, dan meminta AI Agent (**Claude**, **ChatGPT**, **Codex**, **Antigravity**) menarik data, mengevaluasi kinerja/SLA, serta menyusun draf dokumen/rekomendasi keputusan **tanpa pernah membocorkan nama perusahaan, nama orang, kop surat, nominal kontrak, maupun PII asli keluar dari komputer lokal**.

---

## Instalasi & Menjalankan Secara Plug-and-Play (Tanpa Terminal!)

Anda **tidak perlu** mengetik perintah `venv` atau `pip install` secara manual. Pastikan komputer memiliki **Python 3.11+** (unduh dari https://www.python.org/downloads/ dan centang *"Add Python to PATH"*), lalu unduh/ekstrak folder proyek ini dan jalankan peluncur 1-klik sesuai sistem operasi:

- **Windows:** Klik ganda **[`launch_app.bat`](launch_app.bat)**
- **macOS:** Klik ganda **[`launch_app.command`](launch_app.command)**
- **Linux:** Jalankan `./launch_app.sh` (atau `python3 launch.py`)

> **Apa yang terjadi saat dibuka pertama kali?**
> `launch.py` otomatis membuat `.venv` lokal, memasang seluruh komponen (`streamlit`, `pymupdf`, `python-docx`, `docxtpl`, `openpyxl`), menyiapkan template standar, memverifikasi kesehatan modul, dan membuka browser di `http://127.0.0.1:8501`. Pembukaan kedua dan seterusnya langsung menyala dalam hitungan detik!

Untuk uji kesiapan otomatis (tanpa membuka browser, misalnya oleh tim IT):

```bash
python launch.py --check
```

---

## Cara Kerja Harian untuk Manajer (3 Langkah)

> **Ingin langsung mencoba dalam 30 detik?** Klik tombol **"Muat Contoh Kasus Manajerial"** di panel kiri aplikasi! Sistem akan membuat paket contoh berisi *SOP Evaluasi Vendor*, *Kontrak SPK Logistik*, dan *Spreadsheet Excel KPI Q1* yang langsung saling berelasi otomatis.

### Langkah 1 — Unggah Banyak Data & Peta Relasi Otomatis (Tab 1)
- Drag-and-drop **banyak berkas sekaligus** (tabel Excel `.xlsx` multi-sheet, ekspor `.csv`/`.tsv`, dokumen `.docx`, `.pdf` digital, maupun memo `.md`/`.txt`).
- **Mesin Relasi Otomatis (`src/auto_relations.py`)** langsung menghubungkan dokumen yang berkaitan tanpa bergantung urutan unggah:
  - Menautkan tabel evaluasi Excel/CSV ke kontrak SPK atau SOP yang kodenya disebut di dalam sel/teks,
  - Menyambung rantai versi dokumen (`v1.0 -> v2.0`),
  - Menautkan dokumen yang membahas nomor surat resmi atau mitra/organisasi (`PT/CV/Yayasan ...`) yang sama.

### Langkah 2 — Pilih Tugas Manajerial & Tanya AI Agent (Tab 2)
- Pilih apa yang ingin Anda minta dari AI Agent:
  1. **Evaluasi Kinerja, SLA & Kepatuhan** (audit realisasi tabel data terhadap aturan SOP/SPK),
  2. **Tarik, Rekap & Bandingkan Data** (ekstraksi angka & tabel perbandingan lintas dokumen),
  3. **Rekomendasi & Matriks Keputusan Manajerial** (perbandingan Opsi A/B/C, risiko, implikasi biaya, & rencana tindak lanjut),
  4. **Pertanyaan Lanjutan Cepat** (diskusi lanjutan atas paket dokumen yang sudah dilampirkan),
  5. **Analisa + Buat Draf Dokumen Resmi (`.docx`)** (`SOP` / `SPK` standar maupun **Template `.docx` Kustom Perusahaan**).
- **Ketik pertanyaan secara alami** (boleh menyebut nama PT, kode kontrak, atau nominal Rupiah asli — sistem **otomatis menyamarkan pertanyaan Anda** menjadi token yang cocok dengan isi paket dokumen!).
- Gunakan tombol **Sensor Cepat 1-Klik** jika ada kandidat nama PT/orang atau angka peringatan yang ingin ikut disamarkan, lalu klik **Salin Gabungan (Prompt + Paket Data Bersih)** dan tempel (`Ctrl+V`) ke AI Agent favorit Anda.

### Langkah 3 — Buka Sensor Jawaban AI & Unduh Laporan Keputusan Word `.docx` (Tab 3)
- Tempel jawaban dari AI Agent (baik berupa laporan tabel bebas, matriks keputusan, maupun payload JSON draf).
- Aplikasi memvalidasi keutuhan seluruh token (dilengkapi perbaikan 1-klik bila AI salah mengetik token), memulihkan seluruh nama perusahaan, nominal Rupiah, tanggal, dan kode dokumen asli, lalu menyediakan unduhan 1-klik:
  - **Laporan Keputusan / Evaluasi Word (`*_laporan_keputusan.docx`)** lengkap dengan heading dan tabel Word terformat, atau **Draf Ber-Kop Resmi (`*_draft.docx`)** sesuai template `SOP`/`SPK`/Kustom perusahaan Anda,
  - **Ringkasan Markdown (`*_analisa.md`)**.

---

## Fitur Baru v2.1: Workspace / Case Isolation & Custom Template (`.docx`)

### 1. Isolasi Kasus / Divisi (`Workspace / Case Isolation`)
- Pilih atau buat workspace baru langsung dari panel kiri (**Kasus / Workspace Aktif** -> **+ Buat Kasus / Workspace Baru**), misalnya `Audit Logistik Q2` atau `Divisi Legal`.
- Setiap workspace memiliki `inbox/`, `arsip/`, `relasi.db`, `mapping.json`, `staging/`, dan `output/` yang **100% terpisah** sehingga token maupun dokumen antar-proyek tidak saling tercampur.
- Saat membuat workspace baru, Anda dapat menyalin **kamus istilah (`custom_terms.json`)** dan **template `.docx` kustom** dari workspace sebelumnya tanpa menyalin `mapping.json` maupun dokumen mentah.

### 2. Custom Template Word (`.docx`) Perusahaan dengan Auto-Schema
- Buka **Tab 4 -> B. Template Word (`.docx`) Kustom Perusahaan** (tersedia tombol **Unduh Contoh Starter Template `.docx`** siap edit).
- Tambahkan tag placeholder di Microsoft Word / LibreOffice Writer:
  - Isian tunggal: `{{ nomor_surat }}`, `{{ tanggal_dokumen }}`, `{{ pihak_terkait }}`
  - Baris tabel berulang: `{%tr for item in rincian %}` ... `{{ item.uraian }}` ... `{%tr endfor %}`
  - Paragraf berulang: `{%p for pasal in daftar_pasal %}` ... `{{ pasal.isi }}` ... `{%p endfor %}`
- Saat diunggah, mesin inspeksi AST Jinja2 otomatis mendeteksi seluruh variabel di body, tabel, header, dan footer, membuat `.schema.json` di folder lokal workspace (`config/custom_templates/`), dan langsung menghadirkannya di pilihan template **Tab 2** & **Tab 3** tanpa pernah mengirim file kop surat `.docx` Anda ke AI eksternal.

---

## Arsitektur & Struktur Proyek

```text
docsanitizer-airlock/
├── app.py                              # Antarmuka web lokal Streamlit (4 tab manajerial)
├── launch.py                           # Peluncur self-bootstrapping tanpa CLI (.venv + health check)
├── launch_app.bat                      # Peluncur 1-klik Windows
├── launch_app.command                  # Peluncur 1-klik macOS Finder
├── launch_app.sh                       # Peluncur 1-klik Linux
├── PRD.md                              # Product Requirements Document
├── pyproject.toml & requirements.txt   # Konfigurasi proyek, dependensi, & aturan Ruff
├── docs/                               # Technical Spec (SPEC.md) & QA_CHECKLIST.md
├── src/
│   ├── paths.py                        # Isolasi DOCSANITIZER_DATA_DIR, multi-workspace & atomic write (.bak)
│   ├── extractor.py                    # Ekstraktor .docx, .pdf, .xlsx, .csv, .tsv, .md, .txt
│   ├── relations.py                    # Graf relasi SQLite dua arah & siklus arsip
│   ├── auto_relations.py               # Penemuan relasi dokumen otomatis & diagram Mermaid
│   ├── sanitize.py                     # Mesin sanitasi deterministik 2 lapis & mapping.json
│   ├── bundle.py                       # Perakitan paket konteks lintas dokumen (1-hop / 2-hop)
│   ├── review_renderer.py              # Pratinjau Markdown Review HTML-safe & deteksi kandidat 1-klik
│   ├── prompt_builder.py               # 5 Mode Tugas Manajerial & sanitasi otomatis pertanyaan/skema
│   ├── restore.py                      # Validasi token, unmasking, render docxtpl & laporan Word .docx
│   ├── template_schema.py              # AST inspector, custom .docx template registry & validator SOP/SPK
│   └── demo_seed.py                    # Generator kasus contoh manajerial 1-klik (SOP + SPK + Excel KPI)
├── templates/                          # Master template_sop.docx, template_spk.docx & *.schema.json
├── openspec/                           # Spesifikasi hidup & aturan arsitektur (OpenSpec)
└── tests/                              # Suite pengujian otomatis unit, integrasi, & Streamlit AppTest
```

### Isolasi Data Privasi Lokal
Seluruh berkas operasional sensitif (`inbox/`, `arsip/`, `config/mapping.json`, `config/custom_terms.json`, `config/relasi.db`, `staging/`, `output/`) tetap tersimpan 100% di komputer lokal, diabaikan oleh `.gitignore`, dan dijaga oleh **Airlock Data Hygiene Check** pada GitHub Actions CI. Untuk menempatkan data operasional di luar folder sinkronisasi cloud (OneDrive/Google Drive/Dropbox), setel variabel lingkungan `DOCSANITIZER_DATA_DIR` ke folder lokal pilihan Anda.

---

## Verifikasi & Quality Gate (`ruff` + `pytest`)

```bash
ruff check .
pytest -v
```
