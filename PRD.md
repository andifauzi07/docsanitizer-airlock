# Product Requirements Document (PRD): DocSanitizer Airlock

- **Slug**: `docsanitizer-airlock`
- **Status**: `Active (v2.1)`
- **Target Pengguna**: Manajer, Pimpinan Divisi & Admin Operasional (non-teknis)
- **Anggaran**: 0 cost (berjalan lokal dengan library open-source)
- **Model Keamanan**: Local-First Airlock (sanitasi & de-sanitasi 100% offline di perangkat lokal; antarmuka AI Agent eksternal hanya menerima teks pseudonim)

---

## 1. Latar Belakang & Masalah

* Manajer membutuhkan analisis interaktif terhadap dokumen dan dataset internal perusahaan (**SOP**, **SPK**, memo, laporan evaluasi Excel/CSV) untuk menarik data, mengaudit SLA, serta menyusun draf dokumen resmi baru.
* Mengunggah dokumen mentah ke antarmuka AI eksternal menimbulkan risiko kebocoran data klien/vendor, PII, dan rahasia komersial.
* Pada pemakaian lintas proyek atau lintas divisi (mis. Pengadaan, Legal, HR, atau audit vendor berbeda), satu ruang kerja global menyebabkan tabel token (`mapping.json`), kamus istilah, dan daftar dokumen antar-kasus saling bercampur.
* Selain template standar generik (`SOP` dan `SPK`), perusahaan memiliki beragam template Word resmi sendiri (kop surat resmi, Memo Keputusan, Berita Acara, Addendum, Surat Teguran) yang ingin dipakai langsung tanpa harus menulis file konfigurasi JSON secara manual.

## 2. Tujuan Produk

* Memungkinkan analisis dokumen & dataset menggunakan model AI *frontier* (**Claude**, **ChatGPT**, **Codex**, **Antigravity**) tanpa membocorkan identitas asli, nominal kontrak, atau PII keluar dari perangkat lokal.
* Menjaga keterkaitan antar-dokumen (**sebelum / sesudah / referensi**) secara otomatis maupun manual.
* **[Baru di v2.1] Isolasi Kasus / Workspace (`Workspace / Case Isolation`)**: Memisahkan dokumen, grafik relasi SQLite, dan tabel token `mapping.json` per kasus/divisi agar tidak saling tercampur, dengan opsi menyalin kamus istilah & template kustom antar-workspace.
* **[Baru di v2.1] Custom `.docx` Template Uploader**: Memungkinkan pengguna mengunggah template Word perusahaan sendiri (`.docx`), mendeteksi otomatis seluruh tag placeholder Jinja2/`docxtpl` (`{{ field }}` maupun loop tabel/paragraf `{%tr for ... %}` / `{%p for ... %}`), menghasilkan skema JSON otomatis, dan merender draf final berformat kop resmi perusahaan.

## 3. Ruang Lingkup (Scope)

### Baseline Aktif (v1.0 – v2.0)
* [x] Peluncur 1-klik *plug-and-play* (`launch.py`, `.bat`, `.command`, `.sh`) dan paket contoh kasus manajerial 1-klik.
* [x] Ekstraksi multi-format: `.docx`, `.pdf` (teks digital), `.xlsx` (multi-sheet), `.csv`, `.tsv`, `.md`, `.txt`.
* [x] Penemuan relasi otomatis (`auto_relations.py`) & indeks relasi dua arah SQLite (`relasi.db`).
* [x] Sanitasi deterministik 2 lapis (`custom_terms.json` + Regex PII/nominal/tanggal relatif) & Gerbang Review Manusia interaktif.
* [x] 5 Mode Tugas Manajerial + sanitasi otomatis pertanyaan bahasa alami manajer.
* [x] Validasi integritas token, perbaikan token 1-klik, render laporan keputusan Word `.docx` & render template standar `SOP`/`SPK`.

### Ruang Lingkup Iterasi v2.1 (In-Scope)
* [x] **FR-08 (Workspace / Case Isolation)**:
  * Pemilih workspace aktif di sidebar (`default` memetakan langsung ke root data saat ini agar 100% kompatibel mundur; workspace kustom disimpan terisolasi di `<data_root>/workspaces/<slug>/`).
  * Pembuatan workspace baru dengan nama ramah pengguna (mis. `"Audit Vendor Q2"`, `"Divisi Legal"`), dilengkapi opsi menyalin `custom_terms.json` dan/atau template `.docx` kustom dari workspace lain tanpa menyalin `mapping.json` atau dokumen mentah.
  * Penghapusan workspace kustom secara aman (dengan konfirmasi eksplisit; workspace `default` dilindungi agar tidak terhapus tidak sengaja).
* [x] **FR-09 (Custom `.docx` Template Uploader & Auto-Schema)**:
  * Unggah berkas `.docx` ber-tag Jinja2/`docxtpl` ke penyimpanan lokal workspace (`config/custom_templates/`) sehingga kop surat asli perusahaan tidak pernah teracak ke repositori Git maupun terkirim ke AI Agent eksternal.
  * Inspeksi AST Jinja2 otomatis pada body, tabel, header, dan footer `.docx` untuk mendeteksi field teks (`{{ nama_field }}`) serta field tabel/daftar berulang (`{%tr for item in rincian %} ... {{ item.kolom }} ... {%tr endfor %}`, `{%p for ... %}`, `{% for ... %}`).
  * Generator otomatis `<slug>.schema.json` beserta antarmuka edit label/deskripsi/status wajib, unduhan contoh starter template Word kustom, dan integrasi langsung ke pemilih template di **Tab 2** & **Tab 3**.
  * Sanitasi metadata judul/deskripsi template kustom saat merakit prompt AI agar nama perusahaan pada judul template tidak bocor ke prompt eksternal.

### Batasan Eksplisit (Out-of-Scope / Non-Goals v2.1)
* OCR otomatis untuk PDF hasil scan atau gambar (`.png`/`.jpg`) — direncanakan untuk iterasi terpisah.
* Kolaborasi multi-user berbasis server jaringan/cloud dengan autentikasi pengguna.
* Editor visual drag-and-drop tata letak halaman Word di dalam browser (tata letak tetap diedit di Microsoft Word / LibreOffice Writer menggunakan tag `{{ placeholder }}`).

## 4. Alur Pengguna Utama v2.1 (Core User Flow)

1. **Pilih / Buat Workspace Kasus**: Manajer memilih workspace aktif di sidebar (atau membuat workspace baru `"Evaluasi Logistik Q2"` dengan menyalin kamus istilah dari workspace utama).
2. **Unggah Template Word Perusahaan (Opsional)**: Manajer mengunggah `Template_Berita_Acara.docx` milik divisinya; sistem otomatis mendeteksi seluruh tag `{{ ... }}` dan loop tabel, membuat skema JSON, dan mendaftarkannya ke daftar template.
3. **Unggah Dokumen & Tanya AI (Tab 1 & Tab 2)**: Manajer mengunggah dokumen/Excel kasus tersebut, memilih mode **Analisa + Buat Draf Dokumen Resmi (`.docx`)** dengan template `Berita Acara (Kustom)`, lalu menyalin paket bersih ke AI Agent.
4. **Restore & Render Kop Resmi (Tab 3)**: Manajer menempel respons AI; sistem memvalidasi skema kustom & keutuhan token di dalam workspace aktif, memulihkan nilai asli, dan menghasilkan file `.docx` matang sesuai kop/layout template perusahaan.

## 5. Kriteria Sukses (Acceptance Criteria v2.1)

* [x] Berpindah antar-workspace mengisolasi `relasi.db`, `mapping.json`, `custom_terms.json`, `inbox/`, `arsip/`, `staging/`, dan `output/` tanpa kebocoran token atau dokumen lintas kasus.
* [x] Workspace `default` tetap membaca struktur folder root yang sudah ada tanpa memutus kompatibilitas data maupun seluruh suite tes v2.0.
* [x] Mengunggah file `.docx` valid dengan variabel skalar (`{{ nomor_surat }}`) dan loop tabel/paragraf (`{%tr for row in item_biaya %}{{ row.uraian }}{%tr endfor %}`) menghasilkan `.schema.json` akurat secara otomatis dan berhasil dirender menjadi `*_draft.docx` di Tab 3.
* [x] Mengunggah file `.docx` dengan sintaks tag Jinja2 rusak atau tanpa placeholder menampilkan pesan kesalahan bahasa Indonesia yang jelas tanpa crash.
* [x] Seluruh template kustom dan data workspace diabaikan oleh Git (`.gitignore`) dan dijaga oleh **Airlock Data Hygiene Check** pada CI.
