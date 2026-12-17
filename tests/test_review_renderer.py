"""Unit tests for the pure-Python HTML-safe Markdown Review renderer."""

from __future__ import annotations

from src.review_renderer import render_review_markdown
from src.sanitize import WarningItem


def test_renders_markdown_blocks_lists_code_and_gfm_tables() -> None:
    md = """# Judul Utama
## Subjudul **Tebal** dan *Miring*

Paragraf pembuka dengan `kode_inline` dan snake_case_identifier.

---

- Item satu
  - Subitem bersarang
1. Langkah pertama
2. Langkah kedua

> Catatan penting kontrak

| Kolom A | Kolom \\| B | Multi |
| :--- | :---: | ---: |
| **Nilai** | `x|y` | Baris 1 <br> Baris 2 |
| Biasa | Teks | 100 |

Baris | bukan | tabel karena tanpa pemisah.

Kolom1 | Kolom2
--- | ---
Isi1 | Isi2

```json
{"kunci": "nilai"}

{"baris_kedua": true}
```
"""
    res = render_review_markdown(md, warnings=[])

    assert "<h1>Judul Utama</h1>" in res.html
    assert "<h2>Subjudul <strong>Tebal</strong> dan <em>Miring</em></h2>" in res.html
    assert "<code>kode_inline</code>" in res.html
    assert "snake_case_identifier" in res.html
    assert "<em>case</em>" not in res.html
    assert "<hr />" in res.html
    assert "<ul><li>Item satu<ul><li>Subitem bersarang</li></ul></li></ul>" in res.html
    assert "<ol><li>Langkah pertama</li><li>Langkah kedua</li></ol>" in res.html
    assert "<blockquote><p>Catatan penting kontrak</p></blockquote>" in res.html
    assert "<table><thead><tr>" in res.html
    assert '<th style="text-align:center;">Kolom | B</th>' in res.html
    assert '<td style="text-align:center;"><code>x|y</code></td>' in res.html
    assert '<td style="text-align:right;">Baris 1<br />Baris 2</td>' in res.html
    assert "<th>Kolom1</th><th>Kolom2</th>" in res.html
    assert "<td>Isi1</td><td>Isi2</td>" in res.html
    assert "<p>Baris | bukan | tabel karena tanpa pemisah.</p>" in res.html
    assert '<pre><code data-lang="json">' in res.html
    # Never emit blank lines that would exit CommonMark/Streamlit HTML block mode
    assert "\n\n" not in res.html


def test_html_escapes_document_markup_and_tooltips() -> None:
    md = (
        "# Heading <script>alert(1)</script>\n\n"
        "Paragraf <img src=x onerror=alert(1)> & <nama_field> serta <br> literal.\n\n"
        "| Kolom | Isi |\n"
        "| --- | --- |\n"
        "| [ORG_01] | a < b & c > d `<br>` <script>x</script> |\n"
    )
    mapping = {
        "tokens": {
            "[ORG_01]": {
                "category": "ORG",
                "canonical_value": 'PT "Maju" & <Sentosa>',
            }
        }
    }
    res = render_review_markdown(md, mapping=mapping, warnings=[])

    assert "<script>" not in res.html
    assert "<img " not in res.html
    assert "<nama_field>" not in res.html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in res.html
    assert "&lt;img src=x onerror=alert(1)&gt; &amp; &lt;nama_field&gt;" in res.html
    assert "serta &lt;br&gt; literal." in res.html
    assert "<code>&lt;br&gt;</code>" in res.html
    assert 'title="Kategori: ORG | Nilai asli: PT &quot;Maju&quot; &amp; &lt;Sentosa&gt;"' in res.html


def test_token_badges_categories_and_tooltip_visibility_toggle() -> None:
    md = (
        "Pihak: [ORG_01], PIC: [PERSON_01], Email: [EMAIL_01], Telp: [PHONE_01], "
        "NPWP: [NPWP_01], NIK: [NIK_01], Rek: [BANK_ACCT_01], Nilai: [AMOUNT_01] "
        "([AMOUNT_WORDS_01]), Ref: [DOC_REF_01], Tgl: [DATE_01_D-30]."
    )
    mapping = {
        "tokens": {
            "[ORG_01]": {"category": "ORG", "canonical_value": "PT Vendor Utama"},
            "[PERSON_01]": {"category": "PERSON", "canonical_value": "Andi Wijaya"},
            "[DATE_01_D-30]": {"category": "DATE", "canonical_value": "16 Desember 2025"},
        }
    }

    res_visible = render_review_markdown(
        md,
        mapping=mapping,
        warnings=[],
        show_original_tooltip=True,
    )
    assert res_visible.token_count == 11
    assert res_visible.token_counts_by_category["ORG"] == 1
    assert res_visible.token_counts_by_category["DATE"] == 1
    assert "airlock-cat-ORG" in res_visible.html
    assert "airlock-cat-BANK_ACCT" in res_visible.html
    assert "airlock-cat-AMOUNT_WORDS" in res_visible.html
    assert "airlock-cat-DATE" in res_visible.html
    assert "PT Vendor Utama" in res_visible.html
    assert "Andi Wijaya" in res_visible.html
    assert "16 Desember 2025" in res_visible.html

    res_hidden = render_review_markdown(
        md,
        mapping=mapping,
        warnings=[],
        show_original_tooltip=False,
    )
    assert res_hidden.token_count == 11
    assert "PT Vendor Utama" not in res_hidden.html
    assert "Andi Wijaya" not in res_hidden.html
    assert "16 Desember 2025" not in res_hidden.html
    assert 'title="Kategori: ORG"' in res_hidden.html

    res_disabled = render_review_markdown(md, mapping=mapping, warnings=[], highlight_tokens=False)
    assert res_disabled.token_count == 0
    assert "airlock-badge" not in res_disabled.html
    assert "[ORG_01]" in res_disabled.html


def test_warning_highlights_in_prose_and_tables_respect_filter_and_allowlist() -> None:
    md = (
        "Nomor tiket 998877665544 tercantum di paragraf.\n\n"
        "| Keterangan | Kode |\n"
        "| --- | --- |\n"
        "| Referensi | 998877665544 |\n"
    )
    warn = WarningItem(
        value="998877665544",
        start=12,
        end=24,
        context="Nomor tiket 998877665544 tercantum",
        reason="Angka 10–16 digit tanpa label konteks",
    )

    res = render_review_markdown(md, warnings=[warn])
    assert res.warning_count == 2
    assert '<mark class="airlock-warn" title="Peringatan: Angka 10–16 digit tanpa label konteks">998877665544</mark>' in res.html

    # Empty warnings list (e.g. after allowlist) must not highlight ignored numbers
    res_ignored = render_review_markdown(md, warnings=[])
    assert res_ignored.warning_count == 0
    assert "airlock-warn" not in res_ignored.html

    # Disabled warning toggle suppresses warning markup
    res_off = render_review_markdown(md, warnings=[warn], highlight_warnings=False)
    assert res_off.warning_count == 0
    assert "airlock-warn" not in res_off.html


def test_soft_hints_for_sensitive_candidates_and_non_overlapping_priority() -> None:
    md = (
        "Kontrak antara PT Mitra Abadi, CV. Karya Mandiri, dan Yayasan Harapan Bangsa "
        "ditandatangani oleh Bapak Budi Santoso serta Sdr. Ahmad di Ibu kota.\n"
        "Jaring pengaman: kontak@mitra.co.id, 0812-3456-7890, Rp 25.000.000, "
        "dan perusahaan PT [ORG_01]."
    )
    mapping = {"tokens": {"[ORG_01]": {"category": "ORG", "canonical_value": "PT Alpha"}}}

    res = render_review_markdown(md, mapping=mapping, warnings=[])
    assert '<span class="airlock-hint"' in res.html
    assert ">PT Mitra Abadi</span>" in res.html
    assert ">CV. Karya Mandiri</span>" in res.html
    assert ">Yayasan Harapan Bangsa</span>" in res.html
    assert ">Bapak Budi Santoso</span>" in res.html
    assert ">Sdr. Ahmad</span>" in res.html
    assert ">kontak@mitra.co.id</span>" in res.html
    assert ">0812-3456-7890</span>" in res.html
    assert ">Rp 25.000.000</span>" in res.html
    # Lowercase follow-up 'Ibu kota' and already-tokenized 'PT [ORG_01]' must not be flagged as hints
    assert "Ibu kota" in res.html
    assert ">Ibu kota<" not in res.html
    assert "perusahaan PT <span class=\"airlock-badge" in res.html

    # Ignored term suppresses matching soft-hint
    res_ignored = render_review_markdown(
        md,
        mapping=mapping,
        warnings=[],
        ignore_terms=["PT Mitra Abadi"],
    )
    assert ">PT Mitra Abadi</span>" not in res_ignored.html

    # Disabled hint filter removes all hint spans
    res_off = render_review_markdown(md, mapping=mapping, warnings=[], highlight_hints=False)
    assert res_off.hint_count == 0
    assert "airlock-hint" not in res_off.html


def test_search_highlight_is_case_insensitive_and_never_corrupts_html_attributes() -> None:
    md = (
        "Dokumen class A milik [ORG_01] berisi <script>tag</script> dan PT Mitra Abadi.\n"
        "Nomor peringatan: 998877665544."
    )
    mapping = {
        "tokens": {
            "[ORG_01]": {
                "category": "ORG",
                "canonical_value": "PT Vendor Rahasia",
            }
        }
    }
    warn = WarningItem("998877665544", 0, 12, "", "Angka mengambang")

    # Search 'org' matches visible badge text '[ORG_01]', NOT class='airlock-cat-ORG' or title='Kategori: ORG'
    res_org = render_review_markdown(md, mapping=mapping, warnings=[warn], search_query="org")
    assert res_org.search_match_count == 1
    assert 'class="airlock-badge airlock-cat-ORG"' in res_org.html
    assert 'title="Kategori: ORG | Nilai asli: PT Vendor Rahasia"' in res_org.html
    assert '[<mark class="airlock-search">ORG</mark>_01]' in res_org.html

    # Search 'Rahasia' (only in tooltip title, NOT in visible text) must yield 0 matches
    res_tooltip_only = render_review_markdown(md, mapping=mapping, warnings=[warn], search_query="Rahasia")
    assert res_tooltip_only.search_match_count == 0
    assert "airlock-search" not in res_tooltip_only.html
    assert "Nilai asli: PT Vendor Rahasia" in res_tooltip_only.html

    # Search 'class' only highlights literal text 'class', never HTML attributes class="..."
    res_attr = render_review_markdown(md, mapping=mapping, warnings=[warn], search_query="class")
    assert res_attr.search_match_count == 1
    assert 'Dokumen <mark class="airlock-search">class</mark> A' in res_attr.html
    assert '<span <mark' not in res_attr.html

    # Search '<script>' matches escaped literal tag safely
    res_tag = render_review_markdown(md, mapping=mapping, warnings=[warn], search_query="<script>")
    assert res_tag.search_match_count == 1
    assert '<mark class="airlock-search">&lt;script&gt;</mark>' in res_tag.html
