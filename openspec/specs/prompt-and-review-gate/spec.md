# prompt-and-review-gate Specification

## Purpose

Menyediakan gerbang tinjauan manusia interaktif untuk memverifikasi teks hasil sanitasi, menyelesaikan peringatan, memperbarui kamus atau daftar abaikan secara langsung, serta mengekspor paket konteks bersih dan instruksi prompt untuk AI Agent eksternal.

## Requirements

### Requirement: Sanitization preview and detection summary
Sistem MUST menampilkan gerbang tinjauan sebelum pengguna menyalin atau mengekspor teks keluar, yang memuat pratinjau teks paket bersih, ringkasan jumlah temuan per kategori token, dan seluruh daftar peringatan yang terdeteksi.

#### Scenario: User views summary counts, warnings, and clean preview
- **WHEN** proses sanitasi selesai dijalankan pada paket dokumen
- **THEN** sistem menampilkan jumlah entitas yang disamarkan per kategori, daftar peringatan angka tanpa konteks, dan pratinjau lengkap teks bersih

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
