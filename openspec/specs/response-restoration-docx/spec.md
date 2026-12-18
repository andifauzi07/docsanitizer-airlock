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
