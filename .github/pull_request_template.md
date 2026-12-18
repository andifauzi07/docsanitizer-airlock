## Ringkasan Perubahan (Atomic Scope)
<!-- Jelaskan dalam 2-3 poin singkat apa yang diubah dan mengapa -->

## Referensi Spesifikasi / Tiket
- OpenSpec / PRD / Issue: <!-- misal: openspec/specs/... atau #issue -->

## Bukti Verifikasi (*Review Evidence, Not Diffs*)
- [ ] `ruff check .` lulus tanpa error
- [ ] `pytest -v` lulus 100%
- [ ] *(Khusus perubahan UI)* Melampirkan bukti pratinjau / AppTest Streamlit

```text
# Tempelkan ringkasan output verifikasi otomatis di sini
```

## Pagar Keamanan Airlock
- [ ] Tidak ada panggilan jaringan keluar (*zero outbound network calls*) pada runtime aplikasi
- [ ] Tidak ada data PII asli, `mapping.json`, `custom_terms.json`, atau `.env` yang ikut ter-commit
