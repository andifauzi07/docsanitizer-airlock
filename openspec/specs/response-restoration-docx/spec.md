# response-restoration-docx Specification

## Purpose

Menyediakan pemisahan respons AI Agent eksternal menjadi blok analisa dan payload JSON, validasi struktur serta integritas token sebelum de-sanitasi, pengembalian nilai asli, dan pembuatan draf dokumen DOCX berbasis template standar generik.

## Requirements

### Requirement: Separation and pre-unmasking validation of AI responses
Sistem MUST memisahkan blok Analisa Markdown dan blok Payload JSON dari teks respons AI yang ditempel pengguna, dan MUST mem-parsing serta memvalidasi kelengkapan field wajib JSON terhadap skema template aktif sebelum melakukan de-sanitasi token.

#### Scenario: Well-formed AI response splits into analysis and validated JSON payload
- **WHEN** pengguna menempelkan respons AI yang memuat bagian Analisa Markdown dan blok JSON sesuai skema template SOP atau SPK
- **THEN** sistem memisahkan kedua bagian tersebut dan memvalidasi seluruh field wajib sebelum proses unmasking dimulai

#### Scenario: Invalid JSON or missing required field stops rendering safely
- **WHEN** respons AI yang ditempel memiliki sintaks JSON tidak valid atau kehilangan field wajib pada skema template
- **THEN** sistem menghentikan pembuatan DOCX dan menampilkan pesan kesalahan spesifik yang mudah dipahami pengguna non-teknis

### Requirement: Token integrity enforcement and safe placeholder support
Sistem MUST memeriksa seluruh pola token berhuruf kapital pada blok Analisa maupun Payload JSON terhadap tabel pemetaan aktif sebelum de-sanitasi, memblokir proses apabila ditemukan token rusak atau token asing serta menawarkan saran perbaikan bila mirip dengan token yang ada, dan MUST mengizinkan placeholder aman `[PERLU DIISI MANUAL]` serta tanda kurung siku non-token biasa dalam Markdown.

#### Scenario: Unknown or mistyped uppercase token blocks rendering with repair guidance
- **WHEN** respons AI mengandung token berpola huruf kapital yang tidak terdapat di tabel pemetaan (seperti token terpotong atau karangan AI)
- **THEN** sistem memblokir pembuatan DOCX, menandai token bermasalah, dan menawarkan saran koreksi satu klik bila terdapat kemiripan dengan token valid di tabel pemetaan

#### Scenario: Safe missing-field placeholder passes validation
- **WHEN** payload JSON atau ringkasan berisi placeholder `[PERLU DIISI MANUAL]` dan tanda kurung Markdown biasa seperti `[x]`
- **THEN** sistem meloloskan validasi integritas token dan mempertahankan `[PERLU DIISI MANUAL]` secara utuh pada hasil akhir

### Requirement: Safe unmasking and generic DOCX draft rendering
Sistem MUST mengembalikan seluruh token valid di dalam struktur JSON yang sudah tervalidasi maupun teks Markdown ke nilai kanonik aslinya, menangani karakter khusus secara aman agar tidak merusak struktur JSON atau XML dokumen, serta menghasilkan file ringkasan Markdown ter-unmask dan file draf DOCX berakhiran `_draft` dari template standar generik SOP atau SPK.

#### Scenario: Entity values with quotes or ampersands unmask safely
- **WHEN** nilai asli pada tabel pemetaan mengandung tanda kutip ganda, jeda baris, atau karakter ampersand
- **THEN** sistem melakukan de-sanitasi pada nilai yang telah ter-parsing tanpa memecahkan JSON dan menghasilkan dokumen DOCX yang valid dibuka

#### Scenario: Validated payload produces unmasked analysis and _draft DOCX
- **WHEN** validasi skema dan integritas token berhasil diselesaikan
- **THEN** sistem menulis file analisa Markdown ter-unmask dan file draf DOCX berakhiran `_draft` di direktori output lokal menggunakan template standar generik yang dipilih

### Requirement: Universal restoration and Word executive report generation for managerial responses
Sistem MUST mendukung validasi integritas token, perbaikan token satu klik, de-sanitasi nilai asli, serta pembuatan dokumen laporan Word (`.docx`) terformat lengkap dengan tabel perbandingan untuk respons AI mode analisa/data/keputusan manajerial yang tidak menyertakan blok `PAYLOAD_JSON`.

#### Scenario: Freeform AI decision matrix with Markdown tables renders to unmasked Word report
- **WHEN** manajer menempelkan respons evaluasi atau matriks keputusan dari AI Agent yang memuat tabel Markdown dan token pseudonim tanpa blok `PAYLOAD_JSON`
- **THEN** sistem memeriksa keutuhan seluruh token, memulihkan seluruh token ke nama/angka asli, menyimpan ringkasan Markdown ter-unmask, dan merender dokumen Word `*_laporan_keputusan.docx` yang memuat heading serta tabel Word terformat

### Requirement: Custom company DOCX template upload and automatic Jinja2 AST schema generation
Sistem MUST mengizinkan pengguna mengunggah template Word (`.docx`) perusahaan ke penyimpanan lokal workspace, menginspeksi AST Jinja2 pada body, tabel, header, dan footer dokumen untuk menghasilkan skema JSON otomatis (mencakup variabel skalar, objek bertingkat, serta loop tabel/paragraf), dan merender draf `*_draft.docx` ter-unmask menggunakan template kustom tersebut tanpa pernah mengirimkan berkas `.docx` asli ke AI Agent eksternal.

#### Scenario: Valid custom DOCX template with scalar fields and table loops auto-generates schema and renders unmasked draft
- **WHEN** pengguna mengunggah file `.docx` ber-kop perusahaan yang berisi placeholder skalar `{{ ... }}` dan loop baris tabel `{%tr for ... %}` lalu menempelkan respons JSON ter-token dari AI Agent
- **THEN** sistem mendeteksi seluruh variabel secara otomatis ke dalam `.schema.json` lokal, memvalidasi payload dan integritas token, lalu menghasilkan `*_draft.docx` dengan nilai asli terpulihkan di atas tata letak template perusahaan

#### Scenario: Malformed DOCX or broken Jinja2 tag syntax is rejected cleanly
- **WHEN** pengguna mengunggah file bukan `.docx`, dokumen Word tanpa placeholder Jinja2, atau dokumen dengan tag Jinja2 yang tidak ditutup dengan benar
- **THEN** sistem menolak pendaftaran template dan menampilkan pesan kesalahan bahasa Indonesia yang spesifik tanpa menghentikan jalannya aplikasi
