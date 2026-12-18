# local-airlock-ui Specification

## Purpose

Menyediakan antarmuka web lokal bertahap yang mudah dipakai pengguna non-teknis tanpa perintah terminal harian serta memastikan isolasi ketat dokumen mentah dan konfigurasi sensitif di perangkat lokal.

## Requirements

### Requirement: Non-technical daily workflow and zero-CLI launcher
Sistem MUST menyediakan antarmuka web lokal yang tersusun ke dalam tahapan kerja berurutan (unggah dan relasi, gerbang tinjauan sanitasi, validasi dan de-sanitasi output, serta arsip dan pengelolaan kamus) dan MUST menyediakan peluncur sekali klik lokal sehingga operasional harian tidak memerlukan pengetikan perintah terminal.

#### Scenario: Non-technical user completes workflow without terminal commands
- **WHEN** pengguna menjalankan peluncur lokal dan mengikuti empat tahapan antarmuka dari unggah dokumen hingga unduh atau arsip hasil
- **THEN** seluruh siklus analisis dan pembuatan draf selesai tanpa mengharuskan pengguna mengetik perintah CLI maupun menyunting file JSON secara manual

#### Scenario: Plug-and-play self-bootstrapping launcher prepares local environment automatically
- **WHEN** karyawan manajerial menjalankan peluncur sekali klik (`launch_app.bat` di Windows, `launch_app.command` di macOS, `launch_app.sh` di Linux, atau `python launch.py`) pada komputer yang memiliki Python 3.11+ tanpa `.venv` awal
- **THEN** peluncur otomatis menyiapkan `.venv`, memasang seluruh dependensi, memverifikasi kesiapan modul dan template lokal, lalu membuka aplikasi di `127.0.0.1` tanpa perintah instalasi manual

#### Scenario: Built-in managerial sample case and batch upload with automatic relations
- **WHEN** manajer menekan tombol muat contoh kasus manajerial atau mengunggah beberapa file data dan dokumen sekaligus
- **THEN** sistem mengekstrak seluruh berkas, menghubungkan relasi antar-dokumen secara otomatis, dan menampilkan peta jaringan relasi siap evaluasi di antarmuka

### Requirement: Local-first privacy boundary and sensitive directory isolation
Sistem MUST menjalankan seluruh proses sanitasi, penyimpanan relasi, dan de-sanitasi secara lokal tanpa panggilan jaringan keluar, mengecualikan direktori data sensitif (`inbox/`, `arsip/`, `config/`, `staging/`, `output/`, `workspaces/`) dari pelacakan version control, dan mendukung pengaturan lokasi direktori data agar terpisah dari sinkronisasi cloud publik.

#### Scenario: Full workflow executes offline without external API requests
- **WHEN** sistem memproses dokumen dari tahap ekstraksi hingga de-sanitasi output akhir
- **THEN** sistem tidak melakukan koneksi jaringan keluar ke layanan AI maupun penyimpanan eksternal apa pun

#### Scenario: Repository ignore rules protect sensitive local directories
- **WHEN** status version control proyek diperiksa setelah aplikasi digunakan memproses dokumen
- **THEN** file dokumen mentah, tabel pemetaan, kamus istilah, basis data relasi, staging, workspace kasus, template kustom perusahaan, dan output ter-unmask tidak masuk ke area pelacakan repositori

### Requirement: Multi-workspace and case isolation
Sistem MUST mendukung pemisahan ruang kerja (*Workspace / Case Isolation*) di mana setiap workspace kasus memiliki basis data relasi SQLite, tabel pemetaan token `mapping.json`, kamus istilah, template kustom, serta direktori dokumen yang terisolasi satu sama lain, sambil menjaga workspace `default` tetap kompatibel penuh dengan tata letak data bawaan.

#### Scenario: Creating an isolated case workspace copies dictionary without leaking tokens or raw documents
- **WHEN** pengguna membuat workspace kasus baru dengan opsi menyalin kamus istilah dan template Word kustom dari workspace aktif sebelumnya
- **THEN** sistem menyiapkan direktori workspace baru dengan salinan kamus istilah dan template kustom tersebut, namun memulai `mapping.json` serta `relasi.db` dalam keadaan kosong tanpa membawa dokumen mentah maupun token dari kasus lain

#### Scenario: Default workspace is protected from accidental deletion and path traversal is rejected
- **WHEN** pengguna mencoba menghapus workspace `default` atau memasukkan nama workspace yang memuat pola path traversal seperti `../`
- **THEN** sistem menolak aksi tersebut dengan pesan kesalahan yang jelas dan menjaga keutuhan seluruh data lokal
