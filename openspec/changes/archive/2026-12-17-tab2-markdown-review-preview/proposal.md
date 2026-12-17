## Why

Pada implementasi saat ini, pratinjau teks paket bersih (`*_bundle_clean.md`) di **Tab 2: Gerbang Review** masih ditampilkan memakai kotak teks polos (`st.text_area(..., disabled=True)`). Format Markdown seperti tabel dan heading tampil mentah, sementara token hasil sensor (`[ORG_01]`, `[AMOUNT_01]`), angka peringatan 10–16 digit tanpa konteks, maupun kata sensitif yang berpotensi lolos dari kamus menyatu dengan teks biasa sehingga pengguna sulit melacak dan mengaudit keamanan isi paket sebelum dikirim ke AI eksternal.

## What Changes

Mengganti panel pratinjau teks area polos di **Tab 2** langsung dengan tampilan **Markdown Review** interaktif tanpa toggle teks polos (salinan/unduhan teks bersih murni tetap tersedia di bagian ekspor di bawahnya):

- **Rendering Markdown Terformat & Aman**: Merender struktur heading, paragraf, daftar, garis pemisah, dan tabel Markdown dari paket dokumen ke tampilan review visual yang rapi dan mudah dipindai, dengan *escaping* HTML penuh atas isi dokumen agar karakter `<`, `>`, `&` tidak merusak tata letak.
- **Pelacakan Token Tersensor & Nilai Asli**: Menampilkan seluruh token (`[ORG_xx]`, `[PERSON_xx]`, `[EMAIL_xx]`, `[PHONE_xx]`, `[NPWP_xx]`, `[NIK_xx]`, `[BANK_ACCT_xx]`, `[AMOUNT_xx]`, `[AMOUNT_WORDS_xx]`, `[DOC_REF_xx]`, `[DATE_xx_D...]`) sebagai *badge* berwarna sesuai kategori dengan keterlacakan nilai asli saat di-*hover* (serta opsi untuk menyembunyikan nilai asli pada *tooltip* saat berbagi layar).
- **Sorotan Peringatan & Kandidat Sensitif di Dalam Konteks**: Menyorot angka peringatan 10–16 digit (`WarningItem`) secara mencolok tepat di dalam kalimat/tabelnya, serta memberi sorotan kandidat visual ringan (*soft-hint*) untuk pola teks yang belum tersensor namun patut dicek manusia (seperti awalan badan usaha `PT`/`CV`/`UD`/`Yayasan` atau sapaan/gelar orang yang tidak berada di dalam token).
- **Filter & Pencarian Pelacakan Cepat**: Menyediakan kotak pencarian kata/token di dalam pratinjau, filter tampilan per dokumen dalam paket (`ACTIVE` maupun relasi), serta filter jenis sorotan agar pengguna dapat menelusuri istilah sensitif secara terarah.
- **Isolasi Batas Ekspor Bersih**: Memastikan seluruh tag/gaya HTML sorotan hanya hidup di antarmuka review Tab 2 dan tidak pernah masuk ke `staging/<DOC_ID>_bundle_clean.md`, teks clipboard, maupun file unduhan.

## Capabilities

### New Capabilities
<!-- Tidak ada: perubahan ini memodifikasi kapabilitas Gerbang Review yang sudah ada. -->

### Modified Capabilities
- `prompt-and-review-gate`: Mengubah requirement `Sanitization preview and detection summary` agar pratinjau di Tab 2 langsung menampilkan Markdown Review terformat dengan sorotan visual token, peringatan, kandidat kata sensitif, keterlacakan nilai asli, dan pencarian/filter tanpa toggle teks polos serta tetap menjaga ekspor `*_bundle_clean.md` bebas markup review.

## Impact

- **Antarmuka & Modul Review (`app.py`, `src/`)**: Penambahan modul/helper renderer Markdown Review di `src/` (tanpa dependensi eksternal baru) dan pembaruan `_render_tab2_review_gate` di [app.py](file:///D:/Proyek/Skrip/masking-gateway/app.py).
- **Pengujian (`tests/`)**: Penambahan unit & UI test untuk rendering tabel/Markdown, *HTML escaping*, sorotan token/warning/kandidat/pencarian, serta verifikasi bahwa `staging/*_bundle_clean.md` tetap bersih tanpa HTML.
- **Dependensi & Privasi**: Tidak menambah paket pihak ketiga baru maupun panggilan jaringan keluar; tetap 100% lokal dan offline.
