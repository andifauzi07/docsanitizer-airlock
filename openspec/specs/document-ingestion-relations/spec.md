# document-ingestion-relations Specification

## Purpose

Menyediakan kemampuan ekstraksi dokumen dan data evaluasi manajerial perusahaan (`.pdf` digital, `.docx`, `.xlsx`, `.csv`, `.tsv`, `.md`, dan `.txt`) menjadi Markdown terstruktur, pencatatan metadata serta grafik relasi antar-dokumen secara lokal, perakitan paket konteks lintas dokumen, dan pengarsipan dokumen final.

## Requirements

### Requirement: Document upload and structured text extraction
Sistem MUST menerima unggahan atau pemilihan file `.pdf` (teks digital) dan `.docx` lalu mengekstrak struktur judul, klausul, tabel, serta metadata awal pada header dokumen menjadi Markdown terstruktur dengan membersihkan header dan footer halaman yang berulang pada dokumen multi-halaman.

#### Scenario: Successful DOCX extraction including tables and header metadata
- **WHEN** pengguna mengunggah file `.docx` yang berisi paragraf bernomor, tabel rincian biaya, dan tabel metadata pada header halaman
- **THEN** sistem mengekstrak seluruh paragraf, tabel dalam format tabel Markdown, serta informasi header halaman pertama tanpa melewatkan isi tabel

#### Scenario: Multi-page digital PDF deduplicates repeating headers and footers
- **WHEN** pengguna mengunggah file `.pdf` teks digital multi-halaman yang memiliki kop surat atau nomor halaman berulang di setiap halaman
- **THEN** sistem mempertahankan konteks halaman pertama dan menghapus pengulangan header atau footer pada halaman berikutnya dalam hasil Markdown terstruktur

#### Scenario: Multi-sheet Excel spreadsheet preserves currency, percentages, and tabular profile
- **WHEN** manajer mengunggah file `.xlsx` multi-sheet yang berisi tabel evaluasi KPI (format persentase), realisasi anggaran (format Rupiah), dan tanggal evaluasi
- **THEN** sistem mengekstrak seluruh worksheet non-kosong menjadi tabel Markdown terstruktur lengkap dengan profil jumlah baris dan daftar kolom serta mempertahankan semantik mata uang (`Rp ...`), persentase (`...%`), dan tanggal ISO (`YYYY-MM-DD`) agar siap disanitasi dan dianalisis AI

#### Scenario: Delimited CSV/TSV and plain-text notes extract cleanly across encodings
- **WHEN** manajer mengunggah file `.csv` (termasuk pembatas titik-koma `;` dari Excel Windows atau BOM UTF-8), `.tsv`, `.md`, atau `.txt`
- **THEN** sistem mendeteksi pembatas serta pengodean karakter secara otomatis dan mengonversinya menjadi Markdown terstruktur tanpa merusak isi sel

### Requirement: Early rejection of scanned image PDFs
Sistem MUST mendeteksi file `.pdf` hasil pindaian gambar yang hampir tidak memiliki teks terekstrak dibandingkan keberadaan gambar halaman, dan MUST menolak file tersebut dengan pesan non-teknis yang jelas bahwa PDF scan belum didukung pada versi v1.0.

#### Scenario: Image-only scanned PDF is rejected before sanitization
- **WHEN** pengguna mengunggah file `.pdf` yang hanya berisi gambar hasil scan tanpa lapisan teks yang memadai
- **THEN** sistem menghentikan proses sebelum tahap sanitasi dan menampilkan peringatan jelas bahwa dokumen merupakan PDF scan yang belum didukung

### Requirement: Document metadata and relationship persistence
Sistem MUST menyimpan dan memperbarui metadata dokumen (`doc_id`, `judul`, `tipe`, `versi`, `tanggal_berlaku`) beserta relasi (`prev_doc_id`, `next_doc_id`, `ref_docs`) di penyimpanan relasional lokal, menjaga konsistensi dua arah untuk relasi berurutan (`prev`/`next`), serta mendukung banyak dokumen referensi (`ref_docs`).

#### Scenario: Linking a previous document updates bidirectional sequence
- **WHEN** pengguna menyimpan metadata dokumen baru dengan menetapkan `prev_doc_id` ke dokumen yang sudah terdaftar
- **THEN** sistem mencatat tautan tersebut secara konsisten sehingga dokumen baru melihat dokumen sebelumnya sebagai `prev` dan dokumen lama mengenali dokumen baru sebagai `next`

#### Scenario: Multiple reference documents are attached to one document
- **WHEN** pengguna memilih lebih dari satu dokumen pada field `ref_docs` untuk satu dokumen aktif
- **THEN** sistem menyimpan seluruh tautan referensi tersebut dan menampilkannya kembali saat dokumen aktif dimuat ulang

### Requirement: Automatic relation discovery across documents and datasets
Sistem MUST secara otomatis mendeteksi dan menautkan relasi antar-dokumen (`NEXT` maupun `REF`) tanpa merusak relasi manual yang sudah ditetapkan pengguna, berdasarkan penyebutan eksplisit `doc_id` atau kode surat resmi, kemiripan rantai versi/kronologi dokumen bertipe sama, serta kesamaan entitas organisasi/mitra yang dibahas lintas dokumen dan dataset evaluasi.

#### Scenario: Upload-order-independent automatic linking between Excel dataset and SPK contract
- **WHEN** manajer mengunggah dataset evaluasi `.xlsx` yang menyebut kode `SPK-LOG-2026-01` sebelum maupun sesudah dokumen `SPK-LOG-2026-01` diunggah, lalu sistem menjalankan penemuan relasi otomatis
- **THEN** sistem otomatis mencatat relasi `REF` dari dataset evaluasi ke kontrak `SPK-LOG-2026-01` beserta alasan penautannya, dan paket konteks `SPK-LOG-2026-01` otomatis menyertakan dataset tersebut melalui rujukan balik (`REFERENCED_BY`)

#### Scenario: Automatic version lineage chaining preserves manual overrides
- **WHEN** dua dokumen dengan tipe dan pokok judul yang sama memiliki versi serta tanggal berlaku berurutan (misalnya `v1.0` dan `v2.0`)
- **THEN** sistem otomatis menautkan keduanya dalam rantai `PREV -> NEXT` selama belum ada relasi `NEXT` manual yang bertentangan

### Requirement: Cross-document bundle assembly and archive lifecycle
Sistem MUST merakit paket konteks lintas dokumen yang mencakup dokumen aktif dan dokumen terkait yang dipilih pengguna (secara bawaan relasi 1 tingkat), men-sanitasi ulang dokumen arsip dari sumber teks lokal ter-ekstrak terbarunya agar aturan kamus terkini tetap berlaku, serta MUST mendukung pemindahan dokumen final ke penyimpanan arsip lokal dan pengindeksan ulangnya untuk rantai analisis berikutnya.

#### Scenario: Bundling archived relation applies newly added dictionary terms
- **WHEN** pengguna menambahkan istilah sensitif baru ke kamus lalu merakit paket konteks yang menyertakan dokumen lama dari arsip
- **THEN** sistem men-sanitasi ulang dokumen arsip tersebut menggunakan kamus terbaru sehingga istilah baru ikut tersensor di paket keluaran

#### Scenario: Approving a final document moves and indexes it in archive
- **WHEN** pengguna menandai dokumen final sebagai disetujui pada alur pengarsipan
- **THEN** sistem memindahkan atau menyimpan dokumen final ke direktori arsip lokal dan memperbarui status serta indeksnya agar dapat dipilih sebagai relasi dokumen berikutnya
