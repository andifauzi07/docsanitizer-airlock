## Context

Proyek berada pada kondisi *greenfield* (baru tersedia [PRD.md](file:///D:/Proyek/Skrip/masking-gateway/PRD.md) dan konfigurasi OpenSpec). Target pengguna adalah manajer dan admin operasional non-teknis di perangkat kantor standar tanpa GPU lokal, dengan anggaran nol dan batas keamanan ketat *Local-First Airlock* (lihat [proposal.md](file:///D:/Proyek/Skrip/masking-gateway/openspec/changes/docsanitizer-airlock-mvp/proposal.md) untuk motivasi dan daftar kapabilitas).

## Goals / Non-Goals

**Goals:**
- Memisahkan inti logika domain Python (`src/`) dari antarmuka Streamlit (`app.py`) agar mesin ekstraksi, sanitasi, relasi SQLite, dan restorasi dapat diuji unit secara terisolasi.
- Menjamin sanitasi deterministik berbasis *span* dan restorasi aman terhadap karakter khusus JSON maupun XML Word (`docxtpl`).
- Menjadikan file skema pendamping template (`templates/*.schema.json`) sebagai *single source of truth* untuk pembuatan prompt Layer 2, validasi payload Layer 3, dan kesesuaian variabel `.docx`.
- Menjaga isolasi ketat antara kode proyek dan data sensitif lokal melalui `DOCSANITIZER_DATA_DIR` dan `.gitignore`.

**Non-Goals:**
- OCR untuk PDF hasil scan gambar (direncanakan untuk v1.1).
- Deteksi NER otomatis (seperti Microsoft Presidio) di luar kamus tetap dan pola regex.
- Server multi-user berbasis jaringan kantor (LAN), autentikasi user, atau enkripsi disk tingkat enterprise.
- Panggilan API keluar otomatis ke penyedia LLM mana pun.
- Penyusunan master template `.docx` kustom ber-kop surat resmi tiap perusahaan (MVP menyediakan template standar generik SOP & SPK).

## Decisions

### D1: Stack Runtime Lokal & Antarmuka (Python + Streamlit + SQLite)
- **Keputusan:** Menggunakan Python 3.11+ dengan `streamlit` untuk UI web lokal, `pymupdf` (`fitz`) untuk PDF, `python-docx` untuk ekstraksi DOCX, `docxtpl` untuk rendering DOCX, `sqlite3` bawaan Python untuk indeks relasi, dan `pytest` untuk pengujian. Peluncuran harian memakai skrip *double-click* (`launch_app.bat` / `launch.py`) yang menjalankan Streamlit di `localhost` dan membuka browser otomatis.
- **Alternatif:** Aplikasi desktop PySide6/Tkinter atau Electron. Ditolak untuk MVP karena Streamlit jauh lebih cepat membangun alur pratinjau Markdown, tabel peringatan, dan editor kamus interaktif tanpa beban *build* binary atau styling kompleks, sementara peluncur `.bat`/`.py` menghilangkan kebutuhan mengetik perintah CLI.

### D2: Pemisahan Kode Aplikasi vs Data Sensitif (`DOCSANITIZER_DATA_DIR`)
- **Keputusan:** Memisahkan kode aplikasi (`app.py`, `src/`, `templates/template_*.docx`, `templates/template_*.schema.json`, `config/*.example.json`, `tests/`) dari direktori operasional (`inbox/`, `arsip/`, `config/custom_terms.json`, `config/mapping.json`, `config/relasi.db`, `config/extracted/`, `staging/`, `output/`). Lokasi root data dapat diarahkan melalui variabel lingkungan `DOCSANITIZER_DATA_DIR` (bawaan ke folder lokal di luar repo atau root kerja yang diabaikan `.gitignore`).
- **Alternatif:** Menyimpan langsung file data di root repo tanpa opsi pemisahan. Ditolak karena berisiko tinggi ikut ter-commit ke git atau tersinkron ke folder OneDrive/Google Drive pengguna.

### D3: Strategi Ekstraksi Dokumen (`src/extractor.py`)
- **Keputusan:**
  - **DOCX:** Mengiterasi child element `doc.element.body` secara berurutan (`CT_P` dan `CT_Tbl`) agar tabel tidak terlewat dan posisi tabel terhadap pasal tetap akurat, serta membaca tabel pada `section.header`/`footer` halaman pertama satu kali untuk menangkap metadata kop surat.
  - **PDF:** Mengekstrak teks berbasis blok (`sort=True`) dan tabel (`page.find_tables()`), lalu mendeteksi blok header/footer berulang di area ~10% atas dan ~10% bawah lintas halaman (jika identik pada ≥3 halaman atau >50% halaman, dipertahankan sekali di halaman 1 dan dibuang di halaman 2..N).
  - **Deteksi PDF Scan:** Jika rata-rata karakter alfabet/numerik terekstrak per halaman `< 50` sementara dokumen memiliki gambar halaman tertanam, ekstraksi langsung ditolak dengan error terstruktur yang ramah pengguna.
- **Alternatif:** Memanggil `doc.paragraphs` atau `page.get_text()` polos. Ditolak karena `doc.paragraphs` melewatkan seluruh tabel Word dan `get_text()` polos mencampur header/footer berulang ke tengah kalimat.

### D4: Skema Graf Relasi SQLite & Sumber Re-Sanitasi (`src/relations.py`)
- **Keputusan:** `config/relasi.db` memakai dua tabel utama:
  - `documents(doc_id PK, judul, tipe, versi, tanggal_berlaku, status ['inbox'|'archived'], source_filename, source_path, extracted_md_path, analysis_md_path, created_at, updated_at)`
  - `document_relations(source_doc_id, target_doc_id, relation_type ['NEXT'|'REF'], PRIMARY KEY(source_doc_id, target_doc_id, relation_type))`
  Dengan model *edge* terpisah, relasi `prev`/`next` adalah kueri dua arah atas satu baris `NEXT`, sehingga tidak pernah terjadi sinkronisasi setengah jalan, sekaligus mendukung banyak `ref_docs` (`REF`). Saat merakit paket di `staging/<DOC_ID>_bundle_clean.md`, sistem membaca Markdown mentah lokal (`extracted_md_path`, atau mengekstrak ulang dari `arsip/`) dan men-sanitasi seluruh dokumen terpilih bersamaan memakai `custom_terms.json` & `mapping.json` terkini.
- **Alternatif:** Menyimpan `prev_doc_id`, `next_doc_id`, dan daftar string `ref_docs` di satu tabel datar serta menyimpan cache `*_clean.md` arsip. Ditolak karena rawan ketidakkonsistenan `prev` vs `next` dan cache `clean.md` lama berpotensi membocorkan istilah sensitif yang baru ditambahkan belakangan.

### D5: Mesin Sanitasi Span-Based & Normalisasi (`src/sanitize.py`)
- **Keputusan:** Pipeline bekerja dalam 4 tahap non-destruktif atas string teks asli:
  1. **Collect Candidate Spans:**
     - Lapis 1 (Kamus `custom_terms.json`): Urutkan alias dari terpanjang ke terpendek; gunakan batas kata `\b` secara default (`whole_word: true`); lewati nilai di `ignore_terms`.
     - Lapis 2 Tier 1 (Regex berformat khas): `EMAIL`, `NPWP` bertitik (`\d{2}\.\d{3}\.\d{3}\.\d-\d{3}\.\d{3}`), `PHONE` berawalan `+62`/`628`/`08`/`(02x)`, `AMOUNT` (`Rp`/`IDR`/`USD`), `AMOUNT_WORDS` (*terbilang* rupiah dalam kurung atau frasa eksplisit `... rupiah`), `DOC_REF` (pola nomor surat seperti `\d+/.../...`), dan `DATE` (format angka maupun nama bulan Indonesia).
     - Lapis 2 Tier 2 (Regex berjangkar konteks ~35 karakter sebelumnya): `NIK` (`NIK|KTP`), `NPWP` 16-digit (`NPWP`), `BANK_ACCT` (`Rekening|No. Rek|VA|Bank ...`), `PHONE` (`Telp|HP|WA|Fax`).
     - Pemindai Peringatan: Angka 10–16 digit yang tidak cocok dengan Tier 1/2 dan tidak berada dalam span terdeteksi masuk ke `warnings` (`WarningItem`) dengan cuplikan konteks—tidak diganti token otomatis.
  2. **Resolve Overlaps:** Urutkan kandidat berdasarkan `(priority DESC, length DESC, start ASC)` dan pilih interval yang tidak saling bertindih (`EMAIL` dan kecocokan kamus eksplisit lebih tinggi daripada fragmen sub-kata).
  3. **Lookup / Mint Token Deterministik (`mapping.json`):**
     - Kunci normalisasi per kategori: mis. `org:<lowercase stripped>`, `amount:idr:<integer>`, `docref:<uppercase stripped>`, `date:<YYYY-MM-DD>`.
     - Tanggal relatif `[DATE_xx_D<offset>]`: `mapping.json` menyimpan `anchor_date` (ISO `YYYY-MM-DD`, diisi otomatis oleh tanggal pertama yang dipetakan). Selisih hari `(date - anchor_date).days` menghasilkan suffix seperti `D0`, `D365`, atau `D-30`.
     - Nomor urut disimpan pada `counters[category]` yang terus naik (monotonik) agar token yang pernah ada tidak pernah dipakai ulang.
     - Penulisan ke `mapping.json` dan `custom_terms.json` dilakukan lewat temp-file + `os.replace()` serta salinan `.bak`.
  4. **Single-Pass Render:** Rakit ulang string dari segmen asli + token terpilih.
- **Alternatif:** `.replace()` berurutan per aturan. Ditolak karena merusak email yang memuat nama orang/PT dan berisiko memindai ulang string token yang sudah disisipkan.

### D6: Kontrak Layer 2 ↔ Layer 3 & Rendering `docxtpl` (`src/prompt_builder.py`, `src/restore.py`, `templates/`)
- **Keputusan:**
  - **Template Generik & Skema Pendamping:** `templates/template_sop.docx` + `template_sop.schema.json`, serta `templates/template_spk.docx` + `template_spk.schema.json`. Saat startup, sistem memverifikasi kesesuaian variabel `DocxTemplate.get_undeclared_template_variables()` dengan field di `.schema.json`.
  - **Delimiter Output AI yang Tahan Copy-Paste:** Prompt meminta AI menulis dua heading Markdown tampak jelas (`### [BAGIAN 1: ANALISA & RINGKASAN]` dan `### [BAGIAN 2: PAYLOAD_JSON]` berisi blok ````json ... ````), dengan parser *fallback* yang mengambil blok kode ````json ... ```` valid terakhir bila heading hilang.
  - **Urutan Restorasi & Validasi Token:**
    1. Pisahkan Analisa Markdown & string JSON.
    2. Parse `json.loads()` *sebelum* unmasking (membersihkan escape Markdown seperti `\[ORG\_01\]` → `[ORG_01]` jika perlu), lalu validasi field wajib terhadap `.schema.json`.
    3. Pindai seluruh kecocokan `\[[A-Z][A-Z0-9_-]{2,}\]` di Analisa dan JSON: token harus ada di `mapping.json` atau termasuk allowlist placeholder aman (`[PERLU DIISI MANUAL]`). Tanda kurung biasa seperti `[x]` atau link `[teks](url)` diabaikan. Jika ada token tak dikenal, blokir render dan hitung saran kemiripan sederhana (mis. `[ORG_1]` → `[ORG_01]`).
    4. Unmask rekursif di dalam struktur dict/list JSON & teks Markdown ke `canonical_value`.
    5. Untuk nilai dikirim ke `docxtpl`, bungkus baris multi-paragraf dan escape XML karakter `&`, `<`, `>` melalui `RichText`/`Listing` atau autoescape Jinja agar dokumen `.docx` tidak korup.
- **Alternatif:** Memakai komentar HTML `<!-- ... -->` sebagai pemisah, atau unmasking string sebelum `json.loads()`. Ditolak karena komentar HTML hilang saat pengguna menyalin teks dengan menyorot di browser, dan unmasking sebelum parsing JSON akan memecah JSON apabila nama asli memuat tanda kutip atau karakter newline.

### D7: Struktur UI Streamlit & Dukungan Ekspor Ganda (`app.py`)
- **Keputusan:** UI 4-tab (*1. Unggah & Relasi*, *2. Gerbang Review & Prompt*, *3. Restore & Validasi Output*, *4. Arsip & Kamus*) menggunakan `st.session_state` untuk menyimpan dokumen aktif, hasil sanitasi, dan status perbaikan token. Pada Tab 2 disediakan dua aksi eksplisit: tombol salin gabungan (*prompt + bundle*) serta tombol salin prompt singkat + unduh/buka `staging/<DOC_ID>_bundle_clean.md`.
- **Alternatif:** Wizard multi-halaman terpisah tanpa state bersama. Ditolak karena manajer sering bolak-balik antara Gerbang Review dan penyusunan daftar relasi atau kamus.

## Risks / Trade-offs

- **Variasi Bahasa Alami *Terbilang* & Tanggal Naratif** → Regex terbilang difokuskan pada pola berpenanda kuat (frasa `... rupiah` dalam kurung setelah angka atau diawali kata kunci nominal/terbilang), sementara kasus naratif tak biasa mengandalkan Gerbang Review manusia untuk ditambah ke kamus.
- **Batas Ukuran Clipboard Browser untuk Paket Relasi Besar** → Disediakan alur alternatif lampiran file `staging/*_bundle_clean.md` plus kontrol centang di UI untuk membatasi jumlah dokumen relasi yang ikut dalam paket.
- **Penyimpanan `mapping.json` Dalam Plaintext Lokal** → Demi kemudahan operasional tanpa *passphrase* bagi pengguna non-teknis, file disimpan lokal tanpa enkripsi; dimitigasi dengan `.gitignore`, dukungan `DOCSANITIZER_DATA_DIR` di luar folder cloud sync, dan backup `.bak` atomik.
- **Ketidaksesuaian Skema Saat Template `.docx` Diedit Manual di Masa Depan** → Pemeriksaan silang antara `DocxTemplate` dan `.schema.json` saat aplikasi dijalankan mencegah error tersembunyi saat proses rendering.

## Migration / Setup Plan

1. Inisialisasi proyek Python (`pyproject.toml` / `requirements.txt`), skrip pembangkit awal template standar generik (`template_sop.docx`, `template_spk.docx`) beserta `.schema.json`-nya, serta file contoh `*.example.json`.
2. Konfigurasi `.gitignore` dan `launch_app.bat` untuk penggunaan satu klik di Windows (serta panduan lokasi `DOCSANITIZER_DATA_DIR` di luar folder sinkronisasi cloud).
3. Tidak ada migrasi data lama karena proyek bersifat *greenfield*.
