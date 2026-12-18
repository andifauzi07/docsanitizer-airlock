# prompt-and-review-gate Specification

## Purpose

Menyediakan gerbang tinjauan manusia interaktif untuk memverifikasi teks hasil sanitasi, menyelesaikan peringatan, memperbarui kamus atau daftar abaikan secara langsung, serta mengekspor paket konteks bersih dan instruksi prompt untuk AI Agent eksternal.

## Requirements

### Requirement: Sanitization preview and detection summary
Sistem MUST menampilkan gerbang tinjauan sebelum pengguna menyalin atau mengekspor teks keluar, yang memuat ringkasan jumlah temuan per kategori token, seluruh daftar peringatan yang terdeteksi, serta pratinjau **Markdown Review** terformat secara langsung (tanpa toggle mode teks polos) yang menyorot visual token hasil sanitasi, peringatan angka tanpa konteks, kandidat istilah sensitif potensial, dan hasil pencarian agar pengguna mudah melacak kata sensitif; seluruh markup visual tinjauan MUST hanya tampil pada antarmuka tinjauan dan MUST NOT mengubah isi paket bersih yang disimpan atau diekspor keluar.

#### Scenario: User views summary counts, warnings, and clean preview
- **WHEN** proses sanitasi selesai dijalankan pada paket dokumen
- **THEN** sistem menampilkan jumlah entitas yang disamarkan per kategori, daftar peringatan angka tanpa konteks, dan pratinjau Markdown Review lengkap yang merender struktur heading, daftar, dan tabel secara langsung tanpa toggle teks polos

#### Scenario: Masked tokens and unanchored warnings are visually highlighted with original-value traceability
- **WHEN** pratinjau Markdown Review dirender untuk paket bersih yang memuat token kategori dan angka peringatan
- **THEN** sistem menampilkan setiap token tersensor sebagai penanda visual sesuai kategorinya dengan keterlacakan nilai asli saat diarahkan (*hover*) dan opsi menyembunyikan nilai asli tersebut, serta menyorot angka peringatan secara mencolok tepat di dalam konteks kalimat atau tabelnya

#### Scenario: Reviewer tracks missed sensitive words via soft-hints, search, and document filters
- **WHEN** pengguna menelusuri pratinjau dengan mengetik kata kunci pencarian, menyaring dokumen atau jenis sorotan tertentu, atau memeriksa teks tidak tersensor yang cocok dengan pola kandidat sensitif
- **THEN** sistem menyorot kecocokan pencarian serta kandidat sensitif potensial secara terpisah dari token terkonfirmasi dan membatasi tampilan sesuai filter dokumen atau sorotan yang dipilih

#### Scenario: Document markup characters are safely escaped and exports stay pure Markdown
- **WHEN** teks dokumen sumber memuat karakter khusus seperti `<`, `>`, atau `&` sementara pratinjau Markdown Review menampilkan penanda visual berwarna
- **THEN** sistem meng-escape karakter konten dokumen agar tidak merusak tata letak pratinjau, dan tetap menjaga file paket bersih di staging, unduhan, serta salinan clipboard bebas dari markup HTML review

### Requirement: Interactive dictionary and warning resolution
Sistem MUST memungkinkan pengguna di dalam gerbang tinjauan untuk menambahkan istilah yang lolos sensor atau angka pada daftar peringatan ke kamus istilah lokal maupun daftar abaikan (*allowlist*), lalu menjalankan sanitasi ulang secara langsung pada paket aktif tanpa menyunting file konfigurasi secara manual.

#### Scenario: Adding a missed entity or warning value re-sanitizes the preview
- **WHEN** pengguna memilih satu peringatan atau mengetik istilah yang belum tersensor lalu memasukkannya ke kamus istilah dan memicu sanitasi ulang
- **THEN** sistem memperbarui kamus istilah persisten dan menyegarkan pratinjau paket bersih dengan token baru pada istilah tersebut

#### Scenario: Ignoring a false-positive warning updates the allowlist
- **WHEN** pengguna menandai satu item peringatan sebagai pengecualian aman
- **THEN** sistem menyimpannya ke daftar abaikan sehingga item tersebut tidak memicu peringatan lagi pada pemrosesan berikutnya

### Requirement: Dual-mode prompt and clean bundle export
Sistem MUST menghasilkan file paket bersih dan file prompt terstruktur untuk mode *Analisa + Draf Baru* (menginstruksikan AI mempertahankan seluruh token, mengisi placeholder `[PERLU DIISI MANUAL]` bila data belum tersedia, serta menyusun blok Analisa Markdown dan blok Payload JSON sesuai skema template), dan MUST mendukung baik tombol salin gabungan (*prompt + paket bersih*) ke clipboard maupun salin prompt ringkas disertai akses langsung file paket bersih untuk dilampirkan ke AI Agent eksternal.

#### Scenario: Combined clipboard export provides full prompt and clean bundle
- **WHEN** pengguna memilih aksi salin gabungan di gerbang tinjauan
- **THEN** sistem menyediakan salinan teks lengkap yang menggabungkan instruksi prompt terstruktur beserta isi paket dokumen bersih dan menyimpan file staging lokal

#### Scenario: Attachment export provides short prompt and downloadable clean bundle file
- **WHEN** pengguna memilih alur lampiran file di gerbang tinjauan
- **THEN** sistem menyediakan salinan prompt terstruktur ringkas sekaligus akses unduh atau lokasi langsung file paket bersih di direktori staging lokal

### Requirement: Managerial task modes and automatic question sanitization
Sistem MUST menyediakan mode tugas manajerial siap pakai (*Tarik & Bandingkan Data*, *Evaluasi Kinerja & Kepatuhan*, *Rekomendasi & Matriks Keputusan*, *Pertanyaan Lanjutan Cepat*, serta *Analisa + Draf Dokumen*), dan MUST secara otomatis menyamarkan entitas sensitif yang diketik manajer di dalam kolom pertanyaan/instruksi menggunakan kamus dan tabel pemetaan aktif sebelum digabungkan ke prompt keluar.

#### Scenario: Manager question containing real vendor name and contract amount is auto-sanitized
- **WHEN** manajer mengetik pertanyaan dalam bahasa alami yang menyebut nama perusahaan asli, kode dokumen terdaftar, atau nominal Rupiah pada mode evaluasi maupun tarik data
- **THEN** sistem mengganti entitas tersebut menjadi token pseudonim yang konsisten dengan isi paket dokumen sehingga pertanyaan tetap terhubung ke data tanpa membocorkan identitas asli ke AI Agent

#### Scenario: Custom template metadata containing organization names is sanitized before building external AI prompt
- **WHEN** manajer memilih template Word (`.docx`) kustom perusahaan yang judul atau deskripsi skemanya memuat nama organisasi terdaftar di kamus/pemetaan pada mode *Analisa + Draf Dokumen*
- **THEN** sistem menyamarkan nama organisasi pada metadata judul dan deskripsi skema menjadi token pseudonim sebelum merakit prompt untuk AI Agent eksternal
