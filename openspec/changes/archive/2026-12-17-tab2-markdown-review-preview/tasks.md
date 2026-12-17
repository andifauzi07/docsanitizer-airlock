## 1. Renderer Markdown Review HTML-Safe (`src/review_renderer.py`)

- [x] 1.1 Buat modul `src/review_renderer.py` dengan struktur hasil (`ReviewRenderResult`) serta parser blok Markdown murni Python (heading ATX, horizontal rule, list tak berurut/bernomor, blok kode fenced, paragraf, dan tabel pipa GFM) yang meng-escape konten dokumen memakai `html.escape(..., quote=True)`
- [x] 1.2 Implementasikan pemindai span non-tumpang-tindih untuk menyisipkan badge warna per kategori token (`[ORG_xx]`, `[PERSON_xx]`, `[AMOUNT_xx]`, `[DATE_xx_D...]`, dll.) lengkap dengan tooltip nilai kanonik asli dari `mapping.json` dan opsi `show_original_tooltip`
- [x] 1.3 Implementasikan sorotan inline untuk angka peringatan 10–16 digit (`WarningItem`), *soft-hint* kandidat kata sensitif yang belum tersensor (prefiks `PT`/`CV`/`UD`/`Yayasan`, sapaan/gelar + nama kapital), serta sorotan kecocokan pencarian case-insensitive tanpa menyentuh atribut tag HTML

## 2. Integrasi Gerbang Review Tab 2 (`app.py`)

- [x] 2.1 Tambahkan toolbar review di `_render_tab2_review_gate` (`app.py`) berisi input pencarian kata/token, filter dokumen dalam paket (`Semua Dokumen` atau per dokumen), filter jenis sorotan (`Token Tersensor`, `Peringatan Angka`, `Kandidat Perlu Cek`), serta checkbox `Tampilkan nilai asli di tooltip (hover)`
- [x] 2.2 Ganti widget `st.text_area` polos pada bagian pratinjau paket bersih di Tab 2 dengan legenda warna, ringkasan jumlah temuan tersorot, dan panel kontainer bergulir yang merender hasil `src/review_renderer.py` secara langsung tanpa toggle mode teks polos
- [x] 2.3 Pastikan ekspor di bawah pratinjau (`staging/<DOC_ID>_bundle_clean.md`, `Salin Gabungan (Prompt + Bundle)`, dan `Unduh *_bundle_clean.md`) tetap memakai `bundle_res.bundle_markdown` murni tanpa markup HTML review

## 3. Pengujian Unit & Integrasi UI (`tests/`)

- [x] 3.1 Tambahkan unit test di `tests/test_review_renderer.py` untuk rendering blok Markdown/tabel, HTML escaping karakter `<`/`>`/`&`, sorotan token + tooltip nilai asli (dan mode tersembunyi), sorotan angka peringatan, *soft-hint* kandidat sensitif, serta pencarian kata tanpa merusak tag HTML
- [x] 3.2 Perbarui/tambahkan test integrasi Streamlit (`AppTest`) di `tests/test_e2e_workflow.py` untuk memverifikasi Tab 2 merender pratinjau Markdown Review dengan kontrol pencarian/filter tanpa toggle teks polos dan file `staging/*_bundle_clean.md` tetap bebas HTML, lalu jalankan seluruh suite `pytest`
