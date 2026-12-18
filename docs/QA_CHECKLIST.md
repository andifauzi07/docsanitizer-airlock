# Quality Gate Checklist: DocSanitizer Airlock (v2.1)

Gunakan daftar periksa ini sebelum menyatakan iterasi v2.1 siap pakai (`Active`) di `CATALOG.md`.

## 1. Fungsionalitas & Spesifikasi
- [x] Seluruh Acceptance Criteria v2.1 pada `PRD.md` dan `docs/SPEC.md` sudah terpenuhi.
- [x] Isolasi penuh antar-workspace (`default` vs workspace kasus kustom) terverifikasi untuk `relasi.db`, `mapping.json`, `custom_terms.json`, `inbox/`, `arsip/`, `staging/`, `output/`, dan `custom_templates/`.
- [x] Uploader template `.docx` kustom berhasil mendeteksi placeholder skalar (`{{ ... }}`) maupun loop tabel/paragraf (`{%tr for ... %}`, `{%p for ... %}`) di body, tabel, header, dan footer, serta merender `*_draft.docx` ter-unmask dengan benar.
- [x] Penanganan gagal (*error handling*) teruji untuk `.docx` rusak, `.docx` tanpa placeholder, sintaks Jinja2 tidak valid, dan percobaan penghapusan workspace `default` / path traversal.

## 2. Kualitas Kode & Pengujian
- [x] Static analysis & lint (`ruff check .`) berjalan bersih tanpa error.
- [x] Seluruh pengujian otomatis lama (v2.0) dan baru (v2.1) lulus (`pytest -v`).
- [x] Health check peluncur (`python launch.py --check`) berjalan lulus.
- [x] Tidak ada file sampah sementara atau state runtime yang ikut terlacak di Git (`git status` bersih dari data sensitif).

## 3. Keamanan & Konfigurasi
- [x] Zero outbound network calls tetap terjaga (100% offline airlock).
- [x] Tidak ada PII asli, API key, atau kredensial hardcoded di kode maupun fixture tes.
- [x] Judul/deskripsi skema template kustom disanitasi saat merakit prompt AI Agent agar tidak membocorkan nama perusahaan.
- [x] `.gitignore` dan `.github/workflows/ci.yml` memblokir `workspaces/` dan file runtime `config/`.

## 4. Kesiapan Operasional VPS & Dokumentasi
- [x] `README.md` diperbarui dengan panduan Workspace/Kasus dan cara membuat/mengunggah Custom Template `.docx`.
- [x] Status versi di `CATALOG.md` diperbarui dan alokasi port VPS (`3101`) tetap konsisten.
