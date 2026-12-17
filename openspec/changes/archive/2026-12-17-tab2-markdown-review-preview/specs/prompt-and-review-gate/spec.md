## MODIFIED Requirements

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
