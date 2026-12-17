## Context

Saat ini `_render_tab2_review_gate` di [app.py](file:///D:/Proyek/Skrip/masking-gateway/app.py) merender pratinjau paket bersih (`bundle_res.bundle_markdown`) ke dalam `st.text_area(..., disabled=True)` sehingga seluruh struktur Markdown dan penanda token tampil sebagai teks polos seragam (lihat [proposal.md](file:///D:/Proyek/Skrip/masking-gateway/openspec/changes/tab2-markdown-review-preview/proposal.md) untuk motivasi perubahan).

Di sisi data, backend sudah menyediakan seluruh informasi yang diperlukan tanpa mengubah struktur `mapping.json` atau `relasi.db`:
- `BundleAssemblyResult` (`src/bundle.py`) menyimpan `bundle_markdown`, daftar `BundleDocumentEntry` (masing-masing memiliki `doc_id`, `doc_ref_token`, `role`, `judul`, `tipe`, `versi`, `tanggal_berlaku`, `status`, `clean_markdown`, serta `sanitization: SanitizationResult`), dan agregat `warnings: list[WarningItem]`.
- `load_mapping(paths.mapping_path)` menyediakan `tokens[token] -> {category, canonical_value, variants}`.
- `pyproject.toml` dan `requirements.txt` tidak menyertakan parser Markdown pihak ketiga (`markdown` / `markdown-it-py`), sehingga solusi perlu berjalan murni di atas Python standar dan Streamlit lokal tanpa menambah dependensi eksternal baru.

## Goals / Non-Goals

**Goals:**
- Mengganti langsung kotak teks polos Tab 2 dengan **Markdown Review** terformat tanpa menyertakan toggle mode teks polos (ekspor teks murni tetap ada pada bagian *Ekspor ke AI Agent Eksternal*).
- Merender blok Markdown yang dihasilkan `extractor.py` & `bundle.py` (heading ATX `#`..`######`, horizontal rule `---`, list tak berurut/berurut, blok kode fenced, paragraf, inline bold/italic/code, dan tabel pipa GFM `| ... |`) ke HTML aman di dalam kontainer bergulir (*scrollable*).
- Menyorot token tersensor (`[ORG_xx]`, `[PERSON_xx]`, dsb.) sebagai badge warna per kategori dengan tooltip `title` berisi nilai kanonik asli (yang dapat dimatikan sementara saat *screen-sharing*), menyorot angka peringatan (`WarningItem`) secara mencolok di dalam konteksnya, memberi *soft-hint* pola kandidat sensitif yang belum tersensor, dan menyorot kecocokan pencarian kata.
- Memastikan seluruh teks dokumen non-tag di-escape dengan `html.escape(..., quote=True)` sebelum disisipkan tag sorotan dan menjamin `staging/*_bundle_clean.md`, clipboard, serta file unduhan tetap 100% Markdown bersih.

**Non-Goals:**
- Tidak menambahkan toggle kembali ke teks polos pada area pratinjau Tab 2.
- Tidak membuat editor klik-langsung berbasis JavaScript kustom di dalam HTML pratinjau (aksi **Masking**, **Abaikan**, dan **Tambah Cepat Istilah** tetap berada pada kontrol Streamlit di atas pratinjau).
- Tidak memodifikasi aturan sanitasi otomatis di `src/sanitize.py` untuk *soft-hint*—pola kandidat sensitif di pratinjau murni bersifat petunjuk visual bagi manusia.

## Decisions

### D1: Renderer Markdown Review HTML-Safe Murni Python (`src/review_renderer.py`)
- **Keputusan:** Membuat modul khusus `src/review_renderer.py` yang mengonversi Markdown paket bersih menjadi fragmen HTML terkontrol beserta CSS terlingkup (`.airlock-review-*`) dan ringkasan hitungan sorotan (`ReviewRenderResult`), untuk ditampilkan di `app.py` via `st.markdown(..., unsafe_allow_html=True)`.
- **Struktur Blok yang Didukung:**
  - Heading `#` s.d. `######`, garis pemisah `---` / `***`, daftar `-` / `*` dan bernomor `1.`, blok kode ```` ``` ````, tabel GFM (`| header |` diikuti baris pemisah `| --- |` dan baris isi), serta paragraf multi-baris.
  - Inline formatting dasar (`**bold**`, `*italic*`, `` `code` ``) diproses pada segmen teks setelah resolusi span sorotan sehingga format Markdown tetap rapi sekaligus mempertahankan badge warna di dalam sel tabel maupun teks tebal.
- **Alternatif:** Memasang pustaka eksternal (`markdown-it-py` + plugin tabel) atau memakai `st.markdown(bundle_markdown)` bawaan Streamlit. Ditolak karena pustaka eksternal menambah beban instalasi offline pengguna non-teknis, sedangkan `st.markdown(bundle_markdown)` tidak dapat menyisipkan badge warna per kategori, tooltip nilai asli, sorotan peringatan di dalam sel tabel, ataupun sorotan pencarian.

### D2: Pemindaian Span Non-Tumpang-Tindih Sebelum HTML Escaping
- **Keputusan:** Setiap fragmen teks inline dipindai sekali di atas string teks biasa (sebelum menghasilkan HTML) untuk mengumpulkan kandidat span `(start, end, kind, meta)`:
  1. **Token Tersensor (`TOKEN`, prioritas tertinggi):** Pola `\[([A-Z]+(?:_[A-Z]+)*_\d+(?:_D-?\d+)?)\]` yang dicocokkan terhadap `mapping["tokens"]` (atau kategori token resmi). Badge menampilkan teks token apa adanya dengan kelas kategori (`.airlock-cat-ORG`, `.airlock-cat-PERSON`, `.airlock-cat-AMOUNT`, `.airlock-cat-DATE`, dll.) dan atribut `title` berisi kategori + nilai kanonik asli (kecuali `show_original_tooltip=False`, maka hanya menampilkan kategori).
  2. **Angka Peringatan (`WARNING`, prioritas kedua):** Nilai dari `warnings` aktif (`WarningItem.value`, atau angka 10–16 digit tak berjangkar di luar token) disorot memakai `<mark class="airlock-warn">` dengan tanda peringatan agar pengguna langsung melihat lokasi angka tersebut di dalam paragraf/tabel.
  3. **Kandidat Sensitif Potensial (`HINT`, prioritas ketiga — *soft-hint*):** Pola konservatif untuk entitas yang sering terlewat kamus, misalnya:
     - Awalan badan usaha/lembaga Indonesia diikuti kata kapital (`\b(?:PT|CV|UD|PD|Firma|Yayasan|Koperasi)\b\.?\s+[A-Z][A-Za-z0-9.&'-]*(?:\s+[A-Z][A-Za-z0-9.&'-]*){0,4}`)
     - Sapaan/gelar diikuti nama kapital (`\b(?:Bapak|Ibu|Sdr\.?|Sdri\.?|Bp\.?|Ir\.?|Dr\.?|Prof\.?)\s+[A-Z][A-Za-z'-]+(?:\s+[A-Z][A-Za-z'-]+){0,2}`)
     - Pola email/telepon/nominal yang kebetulan belum bertoken (sebagai jaring pengaman visual)
     Disorot ringan dengan garis bawah putus-putus (`.airlock-hint`) agar jelas terbedakan dari token valid dan peringatan angka.
  4. **Kecocokan Pencarian (`SEARCH`):** Jika pengguna mengisi kata kunci pencarian, pencocokan case-insensitive diterapkan hanya pada potongan teks literal (termasuk teks tampilan di dalam badge/warning tanpa pernah menyentuh atribut HTML atau `title="..."`), dibungkus `<mark class="airlock-search">`.
- **Keamanan HTML:** Seluruh karakter literal teks dokumen melewati `html.escape(text, quote=True)` saat dirakit menjadi HTML, sehingga string seperti `<script>`, `<img>`, atau `<nama_field>` di dokumen sumber ditampilkan sebagai teks aman, bukan dieksekusi browser.
- **Alternatif:** Menjalankan `re.sub` berurutan di atas string HTML. Ditolak karena `re.sub` pencarian kata seperti `"PT"` atau `"ORG"` berisiko mencocokkan dan merusak teks di dalam atribut `class="..."` atau `title="PT Vendor Utama"`.

### D3: Kontrol Filter, Pencarian & Kontainer Review di Tab 2 (`app.py`)
- **Keputusan:** Mengganti blok `st.text_area` di `_render_tab2_review_gate` (`app.py`) dengan:
  - **Toolbar Review** tepat di atas pratinjau:
    - `Cari kata / token di pratinjau` (`st.text_input`)
    - `Filter Dokumen` (`st.selectbox`: `Semua Dokumen (Paket Lengkap)` atau masing-masing dokumen `doc_ref_token — judul`)
    - `Sorotan Aktif` (`st.multiselect` / toggle cepat: `Token Tersensor`, `Peringatan Angka`, `Kandidat Perlu Cek`)
    - `Tampilkan nilai asli di tooltip (hover)` (`st.checkbox`, default `True`)
  - **Legenda & Counter Ringkas**: Menampilkan badge legenda warna dan jumlah temuan yang tersorot di tampilan aktif (termasuk jumlah kecocokan kata pencarian jika kolom cari diisi).
  - **Panel Markdown Review**: Kontainer `div.airlock-review-box` dengan `max-height: 540px; overflow-y: auto` agar pratinjau dokumen panjang tetap ringkas dan tombol ekspor di bawahnya tetap mudah dijangkau.
- **Alternatif:** Menampilkan seluruh dokumen panjang tanpa batas tinggi atau memakai iframe `components.html`. Ditolak karena tinggi tak terbatas menenggelamkan bagian ekspor, sedangkan `components.html` membutuhkan tinggi tetap yang kaku dan memisahkan gaya tema Streamlit.

### D4: Isolasi Ketat antara UI Review dan File Ekspor
- **Keputusan:** `assemble_sanitized_bundle()` dan `generate_staging_files()` tetap menyimpan `bundle_markdown` murni ke `staging/<DOC_ID>_bundle_clean.md` serta membangun `combined_prompt_and_bundle` tanpa perubahan. Renderer review bekerja murni sebagai fungsi baca (`read-only view`) atas `bundle_res` dan `mapping` saat Tab 2 dirender.

## Risks / Trade-offs

- **False-positive pada *soft-hint* kandidat sensitif** (misalnya `"Ibu kota"` atau `"PT"` yang tidak diikuti nama perusahaan) → Mitigasi: Wajibkan kata setelah prefiks (`PT`/`Ibu`) berhuruf awal kapital (case-sensitive untuk kapital awal, bukan `IGNORECASE`), tampilkan gaya visual lembut (garis bawah putus-putus, bukan merah/oranye), dan sediakan filter untuk mematikan sorotan kandidat bila diinginkan.
- **Tabel Markdown kompleks atau karakter pipa `|` di dalam sel** → Mitigasi: Parser tabel di `review_renderer.py` menangani baris pipa dengan/tanpa pemisah akhir dan sel yang memiliki inline formatting; bila suatu baris tidak membentuk blok tabel valid, otomatis jatuh kembali sebagai paragraf aman tanpa kehilangan isi teks.
- **Kebocoran layar (*shoulder surfing* / *screen share*) pada tooltip nilai asli** → Mitigasi: Sediakan checkbox `Tampilkan nilai asli di tooltip (hover)` agar nilai asli pada `title` dapat langsung disembunyikan saat pengguna melakukan presentasi layar.
