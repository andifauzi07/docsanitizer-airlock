## 1. Setup Proyek, Isolasi Data, dan Template Standar

- [x] 1.1 Buat struktur proyek Python (`pyproject.toml` / `requirements.txt` dengan `streamlit`, `pymupdf`, `python-docx`, `docxtpl`, `pytest`) beserta struktur modul `src/` dan direktori `templates/`
- [x] 1.2 Konfigurasikan `.gitignore` untuk mengecualikan `inbox/`, `arsip/`, `config/custom_terms.json`, `config/mapping.json`, `config/relasi.db`, `config/extracted/`, `staging/`, dan `output/`, serta tambahkan template contoh `config/custom_terms.example.json` dan `config/mapping.example.json`
- [x] 1.3 Implementasikan modul resolusi path (`src/paths.py`) yang mendukung `DOCSANITIZER_DATA_DIR`, menginisialisasi direktori kerja secara otomatis, dan menyediakan utilitas penulisan file atomik (`temp file + os.replace + .bak`)
- [x] 1.4 Buat template `.docx` standar generik `templates/template_sop.docx` dan `templates/template_spk.docx` beserta skema pendamping `templates/template_sop.schema.json` dan `templates/template_spk.schema.json`, lengkap dengan fungsi validasi kesesuaian variabel `DocxTemplate` terhadap skema

## 2. Ekstraksi Dokumen dan Graf Relasi SQLite

- [x] 2.1 Implementasikan ekstraktor `.docx` di `src/extractor.py` yang mengiterasi paragraf dan tabel secara berurutan (`CT_P`/`CT_Tbl`) serta mengekstrak metadata tabel pada header halaman pertama ke Markdown terstruktur
- [x] 2.2 Implementasikan ekstraktor `.pdf` berbasis `PyMuPDF` di `src/extractor.py` mencakup ekstraksi blok dan tabel (`find_tables`), penghapusan header/footer berulang lintas halaman (dengan mempertahankan halaman pertama), dan deteksi penolakan dini PDF scan gambar
- [x] 2.3 Implementasikan pengelola SQLite `src/relations.py` (`config/relasi.db`) dengan tabel `documents` dan `document_relations` (`NEXT`, `REF`) untuk menyimpan metadata (`doc_id`, `judul`, `tipe`, `versi`, `tanggal_berlaku`), menjaga konsistensi dua arah `prev`/`next`, dan mendukung banyak `ref_docs`
- [x] 2.4 Implementasikan fungsi perakitan daftar dokumen terkait (bawaan 1-hop) dan siklus arsip di `src/relations.py` (memindahkan file final ke `arsip/` dan memperbarui indeks SQLite)
- [x] 2.5 Tambahkan unit test di `tests/test_extractor_relations.py` untuk ekstraksi tabel DOCX, deduplikasi header PDF, penolakan PDF scan, konsistensi relasi dua arah, dan siklus arsip

## 3. Mesin Sanitasi Span-Based dan Persistensi Mapping

- [x] 3.1 Implementasikan pemuat dan pengelola kamus `custom_terms.json` di `src/sanitize.py` (normalisasi alias, prioritas kecocokan terpanjang, opsi `whole_word`, dan pengecualian `ignore_terms`)
- [x] 3.2 Implementasikan detektor Regex Tier-1 dan Tier-2 konteks Indonesia di `src/sanitize.py` untuk `[EMAIL_xx]`, `[PHONE_xx]`, `[NPWP_xx]`, `[NIK_xx]`, `[BANK_ACCT_xx]`, `[AMOUNT_xx]`, `[AMOUNT_WORDS_xx]` (*terbilang*), `[DOC_REF_xx]`, dan `[DATE_xx_D<offset>]` (relatif terhadap `anchor_date`)
- [x] 3.3 Implementasikan resolver *span* tanpa tumpang-tindih, pemindai *warning* angka 10–16 digit tanpa label konteks, serta penerbitan/pencarian token deterministik monotonik pada `config/mapping.json` dengan penulisan atomik dan `.bak`
- [x] 3.4 Implementasikan fungsi perakitan *bundle* lintas dokumen (`src/bundle.py`) yang men-sanitasi ulang dokumen aktif dan dokumen arsip terpilih dari sumber Markdown ter-ekstrak lokal menggunakan kamus dan `mapping.json` terbaru serta menyisipkan header rantai relasi `[DOC_REF_xx]`
- [x] 3.5 Tambahkan unit test di `tests/test_sanitize.py` untuk proteksi email komposit, batas kata utuh, *terbilang*, nomor dokumen unik, tanggal relatif `D<offset>`, warning angka mengambang, allowlist, dan konsistensi lintas sesi

## 4. Pembuat Prompt, Validator, De-sanitasi, dan Renderer DOCX

- [x] 4.1 Implementasikan generator file staging di `src/prompt_builder.py` untuk menulis `staging/<DOC_ID>_bundle_clean.md` dan `staging/prompt_template.txt` (mode *Analisa + Draf Baru*, instruksi penjagaan token, placeholder aman `[PERLU DIISI MANUAL]`, serta delimiter heading Markdown + blok JSON sesuai skema template)
- [x] 4.2 Implementasikan pemisah respons AI dan validasi pra-unmasking di `src/restore.py` (ekstraksi blok Analisa & JSON dengan fallback blok kode ````json````, normalisasi escape ringan token, dan validasi field wajib terhadap `.schema.json`)
- [x] 4.3 Implementasikan pemeriksa integritas token di `src/restore.py` yang memblokir token kapital rusak/asing, mengizinkan `[PERLU DIISI MANUAL]` serta kurung Markdown biasa, dan menghasilkan saran perbaikan untuk typo token
- [x] 4.4 Implementasikan unmasking rekursif dan renderer `docxtpl` di `src/restore.py` dengan penanganan karakter aman JSON/XML (`"`, `\n`, `&`, `<`, `>`) untuk menghasilkan `output/<DOC_ID>_analisa.md` dan `output/<DOC_ID>_draft.docx`
- [x] 4.5 Tambahkan unit & integration test di `tests/test_restore.py` untuk pemisahan blok AI, kegagalan JSON, pemblokiran token asing & saran typo, izin `[PERLU DIISI MANUAL]`, unmasking karakter khusus, serta validasi file `.docx` hasil render

## 5. Antarmuka Web Streamlit dan Peluncur Lokal

- [x] 5.1 Implementasikan kerangka aplikasi 4-tab di `app.py` (Tab 1: Unggah, Metadata & Pilih Relasi; Tab 2: Gerbang Review, Peringatan & Ekspor Prompt/Bundle; Tab 3: Tempel Respons AI, Perbaikan Token & Render Output; Tab 4: Arsip & Pengelola Kamus/Backup)
- [x] 5.2 Implementasikan aksi interaktif Gerbang Review di `app.py` (tambah cepat istilah/warning ke `custom_terms.json` atau `ignore_terms` + sanitasi ulang instan, tombol salin gabungan clipboard, tombol salin prompt singkat + unduh/akses `*_bundle_clean.md`)
- [x] 5.3 Implementasikan antarmuka perbaikan typo token 1-klik dan unduh/buka `output/*_analisa.md` serta `output/*_draft.docx` pada Tab 3 `app.py`
- [x] 5.4 Buat skrip peluncur tanpa CLI (`launch_app.bat` dan `launch.py`) serta verifikasi seluruh alur end-to-end dan suite `pytest` tanpa koneksi jaringan eksternal
