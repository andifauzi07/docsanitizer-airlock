# Product Requirements Document (PRD): DocSanitizer Airlock

**Status:** Draft MVP (v1.0)  
**Target Pengguna:** Manajer & Admin Operasional (non-teknis)  
**Anggaran:** 0 cost (berjalan lokal dengan library open-source)  
**Model Keamanan:** Local-First Airlock (sanitasi & de-sanitasi di perangkat lokal; antarmuka AI Agent hanya menerima teks pseudonim)

---

## 1. Latar Belakang & Masalah

* Manajer membutuhkan analisis interaktif terhadap dokumen internal perusahaan (**SOP**, **SPK**, memo) untuk memahami keterkaitan dokumen sebelum dan sesudahnya, membuat ringkasan, serta menyusun draf dokumen baru.
* Mengunggah dokumen mentah ke antarmuka AI konsumen (termasuk paket Pro) menimbulkan kekhawatiran privasi, kebocoran data klien/vendor, dan risiko penggunaan data untuk pelatihan model.
* Menjalankan LLM lokal (seperti Ollama) membutuhkan GPU atau waktu proses yang lambat pada laptop kantor biasa.

## 2. Tujuan Produk

* Memungkinkan analisis dokumen SOP/SPK menggunakan kualitas model *frontier* (Claude, Codex, Antigravity) tanpa mengirimkan identitas asli, nominal kontrak, atau PII secara mentah.
* Menjaga keterkaitan antar dokumen (**sebelum / sesudah / referensi**) secara konsisten lintas sesi.
* Menghasilkan draf dokumen baru (`.docx`) yang tetap mempertahankan kop surat, format, dan layout resmi perusahaan.
* Memberikan alur kerja harian yang mudah dipahami pengguna non-teknis tanpa harus memakai terminal.

## 3. Ruang Lingkup (Scope)

### Termasuk dalam MVP (v1.0)
* Ekstraksi teks dari `.pdf` (teks digital) dan `.docx` ke format Markdown terstruktur.
* Indeks relasi dokumen lokal berbasis SQLite (`prev_doc_id`, `next_doc_id`, `ref_docs`).
* Sanitasi/pseudonimisasi 2 lapis: **kamus tetap lokal** (`custom_terms.json`) + **pola Regex** (rekening, NPWP, NIK, email, nomor HP, nominal uang).
* Penyimpanan tabel pemetaan token konsisten di lokal (`mapping.json`).
* **Gerbang Review Manusia** (*preview* sebelum teks disalin/dikirim ke AI Agent).
* De-sanitasi (pengembalian nilai asli) dari respons AI Agent dan pengisian template `.docx` menggunakan `docxtpl`.
* Antarmuka lokal sederhana (UI web lokal berbasis Streamlit) atau launcher pintas Desktop.

### Di luar MVP (Pengembangan Lanjutan)
* OCR otomatis untuk PDF hasil scan (opsional: integrasi Tesseract OCR lokal pada v1.1).
* Deteksi NER lokal otomatis (misalnya Microsoft Presidio) untuk nama entitas yang belum ada di kamus.
* Multi-user berbasis jaringan kantor (LAN) dengan manajemen hak akses dan enkripsi disk lanjutan.
* Migrasi penuh ke LLM lokal (Ollama) atau Enterprise Private API (Vertex AI / Azure OpenAI) bila kebijakan keamanan kelak melarang teks klausul keluar sepenuhnya.

---

## 4. Arsitektur Sistem & Alur Data

### Lapisan 1 — Input & Sanitasi (Lokal)
* **Input:** File asli `.pdf` / `.docx` dari folder `inbox/` atau *drag-and-drop*.
* **Parser:** `PyMuPDF` (PDF) dan `python-docx` (Word) mengekstrak struktur judul, klausul, dan tabel ke Markdown.
* **Relasi:** Query **SQLite** untuk menarik dokumen terkait (sebelum/sesudah/referensi) ke dalam satu paket konteks.
* **Mesin Sanitasi (`sanitize.py`):** Mengganti entitas sensitif menjadi token deterministik (contoh: `[ENTITY_01]`, `[AMOUNT_01]`) dan menyimpan padanannya di `mapping.json`.
* **Output staging:** `staging/<DOC_ID>_bundle_clean.md` + `staging/prompt_template.txt`.

### Lapisan 2 — Proses Analisis (AI Agent Eksternal)
* Pengguna menyalin atau melampirkan file `*_clean.md` beserta prompt terstruktur ke UI Claude, Codex, atau Antigravity.
* Prompt menginstruksikan AI untuk mempertahankan seluruh token `[...]` tanpa mengubahnya, lalu menghasilkan:
  1. Blok **Analisa & Ringkasan** (Markdown).
  2. Blok **Payload Template** (JSON sesuai placeholder template `.docx`).

### Lapisan 3 — Output & De-sanitasi (Lokal)
* **Input:** Respons teks/JSON dari AI Agent yang ditempel pengguna ke aplikasi lokal.
* **Parser & Validator (`restore.py`):** Memisahkan ringkasan & JSON, memvalidasi kelengkapan field wajib, serta memberi peringatan bila ditemukan token rusak/tidak dikenal.
* **Unmasking:** Membalik semua token menjadi nilai asli berdasarkan `mapping.json`.
* **Renderer (`docxtpl`):** Mengisi `templates/template_sop.docx` atau `templates/template_spk.docx`.
* **Output akhir:**
  * `output/<DOC_ID>_analisa.md` (ringkasan dengan data asli).
  * `output/<DOC_ID>_draft.docx` (draf dokumen resmi siap review).

---

## 5. Kebutuhan Fungsional (Functional Requirements)

* **FR-01 (Ingestion & Metadata):** Pengguna dapat mengunggah file PDF/DOCX dan mencatat metadata: `doc_id`, `judul`, `tipe`, `versi`, `tanggal_berlaku`, `prev_doc_id`, `next_doc_id`, dan `ref_docs`.
* **FR-02 (Sanitasi Deterministik):** Entitas yang sama umumnya dipetakan ke token yang sama di seluruh sesi dan dokumen selama `mapping.json` yang sama digunakan.
* **FR-03 (Gerbang Review):** Aplikasi menampilkan ringkasan jumlah temuan dan pratinjau teks hasil sanitasi agar pengguna bisa memeriksa ulang atau menambahkan istilah ke `custom_terms.json` sebelum dikirim.
* **FR-04 (Ekspor Prompt):** Satu tombol untuk menyalin teks dokumen bersih sekaligus instruksi prompt siap pakai ke AI Agent.
* **FR-05 (Validasi & De-sanitasi):** Aplikasi mendeteksi format JSON tidak valid atau token asing sebelum merender `.docx` agar tidak terjadi salah isi.
* **FR-06 (Generate DOCX):** Draf `.docx` dihasilkan dari master template perusahaan dengan label `_draft` untuk menandakan perlunya persetujuan manusia.
* **FR-07 (Arsip & Siklus Ulang):** File final yang sudah disetujui dapat dipindahkan ke `arsip/` dan diindeks ulang ke SQLite untuk rantai analisis berikutnya.

---

## 6. Kebutuhan Non-Fungsional & Keamanan

* **Privasi & Penyimpanan:** File asli, `custom_terms.json`, `mapping.json`, dan master template tetap tersimpan di komputer lokal; hindari sinkronisasi folder `config/` ke cloud publik.
* **Kemudahan Pakai:** Pemasangan awal cukup sekali oleh IT/admin; operasional harian berbasis tombol/UI lokal tanpa mengetik perintah CLI.
* **Keterbatasan yang Diterima:** Pendekatan pseudonimisasi tidak menyembunyikan logika bisnis/rahasia dagang yang tertulis secara deskriptif, dan tetap menyisakan risiko *re-identification* melalui konteks spesifik jika tidak ditinjau pada tahap Gerbang Review.
* **Transparansi Token:** Token tidak boleh diterjemahkan atau dihilangkan oleh AI Agent; pelanggaran format wajib ditandai oleh `restore.py`.

---

## 7. Struktur Folder Proyek

```text
DocSanitizer/
├── inbox/          # Dokumen baru yang akan dianalisis
├── arsip/          # Dokumen final yang sudah terindeks di SQLite
├── templates/      # Master template_sop.docx & template_spk.docx (tag Jinja2)
├── config/         # custom_terms.json, mapping.json, dan relasi.db (SQLite)
├── staging/        # Paket *_bundle_clean.md dan prompt_template.txt
└── output/         # Hasil *_analisa.md dan *_draft.docx
```

---

## 8. Metrik Keberhasilan MVP

* Waktu pemrosesan dari unggah dokumen hingga siap salin ke AI Agent: di bawah ~1 menit untuk dokumen teks standar.
* Tingkat keberhasilan render template `.docx` dari output JSON AI Agent tanpa merusak kop/tabel perusahaan.
* Berkurangnya paparan PII/identitas sensitif (nomor rekening, NPWP, nama klien/vendor terdaftar) pada sampel audit manual di file `*_clean.md`.
* Manajer dapat menyelesaikan satu siklus analisis dan pembuatan draf dokumen secara mandiri setelah satu kali demo singkat.
