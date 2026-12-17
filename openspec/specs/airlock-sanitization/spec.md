# airlock-sanitization Specification

## Purpose

Menyediakan mesin sanitasi dan pseudonimisasi deterministik dua lapis berbasis kamus tetap lokal dan pola reguler untuk menyamarkan identitas, nominal kontrak, terbilang, nomor surat, dan tanggal berlaku sebelum dokumen dikirim ke AI eksternal.

## Requirements

### Requirement: Non-destructive span-based two-layer sanitization
Sistem MUST mendeteksi kandidat entitas dari kamus istilah lokal (mendukung alias, batas kata utuh, dan prioritas kecocokan terpanjang) serta aturan pola reguler di atas teks asli yang belum dimodifikasi, menyelesaikan tumpang-tindih rentang teks secara deterministik, dan menerapkan seluruh penggantian token dalam satu lintasan.

#### Scenario: Email containing organization and person names stays intact as one email token
- **WHEN** teks asli berisi alamat email yang memuat nama orang atau nama perusahaan dari kamus istilah
- **THEN** sistem mengganti seluruh alamat email menjadi satu token email tunggal tanpa memecahnya dengan token orang atau organisasi

#### Scenario: Whole-word boundary prevents partial word corruption
- **WHEN** kamus istilah berisi alias pendek dan teks mengandung kata Bahasa Indonesia yang memuat rangkaian huruf tersebut di tengah kata
- **THEN** sistem tidak menyensor potongan kata yang tidak berdiri sebagai kata utuh

#### Scenario: Longer dictionary term takes priority over shorter substring match
- **WHEN** kamus istilah memiliki entri panjang dan entri pendek yang merupakan bagian dari entri panjang tersebut
- **THEN** sistem memprioritaskan kecocokan terpanjang dan menghasilkan satu token yang sesuai

### Requirement: Semantic token taxonomy and Indonesian entity coverage
Sistem MUST menyamarkan entitas sensitif memakai prefix token semantik yang mencakup organisasi (`[ORG_xx]`), orang (`[PERSON_xx]`), email (`[EMAIL_xx]`), nomor telepon (`[PHONE_xx]`), NPWP (`[NPWP_xx]`), NIK (`[NIK_xx]`), nomor rekening (`[BANK_ACCT_xx]`), nominal angka (`[AMOUNT_xx]`), nominal terbilang (`[AMOUNT_WORDS_xx]`), nomor dokumen (`[DOC_REF_xx]`), dan tanggal berlaku kontrak dengan jarak hari relatif (`[DATE_xx_D...]`).

#### Scenario: Monetary amount and Indonesian terbilang are both masked separately
- **WHEN** teks kontrak memuat nominal rupiah beserta bentuk terbilangnya di dalam tanda kurung
- **THEN** sistem menyamarkan nominal angka sebagai `[AMOUNT_xx]` dan frasa terbilang sebagai `[AMOUNT_WORDS_xx]`

#### Scenario: Document reference number retains unique relational identity across bundle
- **WHEN** nomor surat atau nomor dokumen muncul di teks dokumen aktif maupun dokumen terkait
- **THEN** sistem menyamarkan nomor dokumen tersebut ke token `[DOC_REF_xx]` yang unik dan konsisten agar AI dapat membedakan dokumen sebelum dan sesudahnya tanpa melihat kode surat asli

#### Scenario: Contract effective dates preserve relative day distance without calendar leakage
- **WHEN** dokumen memuat tanggal berlaku kontrak yang berbeda
- **THEN** sistem menyamarkan masing-masing tanggal menjadi token bertanda selisih hari relatif terhadap tanggal jangkar lokal sehingga AI tetap dapat menghitung durasi dan urutan kronologis tanpa mengetahui tanggal kalender asli

### Requirement: Context-anchored numeric detection and floating-number warnings
Sistem MUST mengklasifikasikan angka 10 hingga 16 digit berdasarkan format khas atau kata kunci konteks di dekatnya (`NIK`, `NPWP`, `Rekening`, `Telp`/`WA`), dan MUST NOT menyensor otomatis angka 10 hingga 16 digit yang muncul tanpa konteks label; sistem MUST menandainya sebagai peringatan tinjauan.

#### Scenario: Context-labeled bank account number is masked automatically
- **WHEN** teks memuat deretan 10 hingga 16 digit yang didahului label konteks rekening bank
- **THEN** sistem otomatis menyamarkannya menjadi token `[BANK_ACCT_xx]`

#### Scenario: Unanchored 12-digit number raises a review warning
- **WHEN** teks memuat deretan 10 hingga 16 digit tanpa kata kunci konteks maupun format khas di sekitarnya
- **THEN** sistem membiarkan angka tetap tampil pada pratinjau dan memunculkannya di daftar peringatan untuk ditinjau pengguna

### Requirement: Deterministic cross-session token persistence and allowlist
Sistem MUST memetakan nilai yang telah dinormalisasi beserta alias terdaftar ke token yang sama lintas sesi dan lintas dokumen selama tabel pemetaan yang sama digunakan, menjaga nomor urut token bersifat monotonik, menulis pembaruan tabel pemetaan secara atomik dengan cadangan lokal, dan mengecualikan istilah yang masuk daftar abaikan (*allowlist*).

#### Scenario: Formatting variants of the same entity reuse the same token across sessions
- **WHEN** dua dokumen atau dua sesi terpisah memuat variasi penulisan dari entitas atau nominal yang sama
- **THEN** sistem menormalisasi keduanya ke kunci yang sama dan mengembalikan token yang identik dari tabel pemetaan persisten

#### Scenario: Allowlisted term is excluded from sanitization
- **WHEN** teks memuat nilai yang cocok dengan pola reguler tetapi tercatat dalam daftar abaikan (*allowlist*) pengguna
- **THEN** sistem melewati nilai tersebut dan tidak menggantinya dengan token
