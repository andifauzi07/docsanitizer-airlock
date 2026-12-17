"""Two-layer deterministic span-based sanitization engine and mapping persistence."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from src.paths import (
    DEFAULT_CUSTOM_TERMS,
    TOKEN_CATEGORIES,
    atomic_write_json,
    default_mapping_data,
)

# Priority order for resolving overlapping candidate spans (higher wins).
PRIORITY_EMAIL = 100
PRIORITY_CUSTOM_TERM = 90
PRIORITY_TIER2_CONTEXT = 84
PRIORITY_TIER1_ID = 82
PRIORITY_DOC_REF = 78
PRIORITY_AMOUNT = 76
PRIORITY_DATE = 74

INDONESIAN_MONTHS: dict[str, int] = {
    "januari": 1,
    "jan": 1,
    "january": 1,
    "februari": 2,
    "feb": 2,
    "pebruari": 2,
    "peb": 2,
    "february": 2,
    "maret": 3,
    "mar": 3,
    "march": 3,
    "april": 4,
    "apr": 4,
    "mei": 5,
    "may": 5,
    "juni": 6,
    "jun": 6,
    "june": 6,
    "juli": 7,
    "jul": 7,
    "july": 7,
    "agustus": 8,
    "ags": 8,
    "agu": 8,
    "aug": 8,
    "august": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "oktober": 10,
    "okt": 10,
    "oct": 10,
    "october": 10,
    "november": 11,
    "nov": 11,
    "nop": 11,
    "desember": 12,
    "des": 12,
    "dec": 12,
    "december": 12,
}

_NUMBER_WORDS_PATTERN = (
    r"(?:"
    r"nol|satu|dua|tiga|empat|lima|enam|tujuh|delapan|sembilan|"
    r"sepuluh|sebelas|seratus|seribu|sejuta|semiliar|semilyar|setriliun|"
    r"(?:se|dua|tiga|empat|lima|enam|tujuh|delapan|sembilan)?(?:belas|puluh|ratus|ribu|juta|miliar|milyar|triliun)|"
    r"belas|puluh|ratus|ribu|juta|miliar|milyar|triliun|"
    r"koma|dan|sen"
    r")"
)

_MONTH_NAMES_RE = "|".join(sorted(INDONESIAN_MONTHS.keys(), key=len, reverse=True))

RE_EMAIL = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?!\w)"
)

RE_NPWP_DOTTED = re.compile(
    r"(?<!\d)\d{2}\.\d{3}\.\d{3}\.\d-\d{3}\.\d{3}(?!\d)"
)

RE_NPWP_CONTEXT = re.compile(
    r"(?i)(?:\b(?:No\.?\s*NPWP|Nomor\s*NPWP|NPWP)\b)(?:\s*\([^)]{0,20}\))?[^\d\n]{0,25}?"
    r"(\d{2}\.\d{3}\.\d{3}\.\d-\d{3}\.\d{3}|\d{15,16})(?!\d)"
)

RE_NIK_CONTEXT = re.compile(
    r"(?i)(?:\b(?:NIK|No\.?\s*KTP|Nomor\s*KTP|KTP|Identitas\s+Kependudukan)\b)"
    r"[^\d\n]{0,35}?(\d{16})(?!\d)"
)

RE_BANK_ACCT_CONTEXT = re.compile(
    r"(?i)(?:\b(?:No\.?\s*Rekening|Nomor\s*Rekening|Rekening(?:\s+Bank)?|No\.?\s*Rek|Rek\.?|"
    r"Virtual\s*Account|VA|Account\s*(?:No\.?|Number)|"
    r"Bank\s+[A-Za-z0-9]{2,20}(?:\s+[A-Za-z0-9]{2,20})?)\b)"
    r"[^\d\n]{0,35}?(\d[\d\s-]{8,22}\d)(?!\d)"
)

RE_PHONE_MOBILE = re.compile(
    r"(?<!\d)(?:\+62|62|0)[\s.-]?8\d{1,3}(?:[\s.-]?\d{3,4}){2,3}(?!\d)"
)

RE_PHONE_LANDLINE = re.compile(
    r"(?<!\w)\(0\d{2,3}\)[\s.-]?\d{3,4}(?:[\s.-]?\d{3,4})(?!\d)"
)

RE_PHONE_CONTEXT = re.compile(
    r"(?i)(?:\b(?:Telp\.?|Telepon|No\.?\s*HP|HP|Handphone|WA|WhatsApp|Fax|Faksimili|Phone)\b)"
    r"[^\d+\n]{0,30}?((?:\+62|62|0)\d[\d\s.-]{7,16}\d)(?!\d)"
)

RE_AMOUNT = re.compile(
    r"(?i)(?<!\w)(Rp\.?|IDR|USD)\s*((?:\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,]\d{1,2})?)"
    r"(?:,-)?(?:\s*(ribu|rb|juta|jt|miliar|milyar|triliun))?(?=\s|$|[),.;:!?])"
)

RE_AMOUNT_WORDS_PAREN = re.compile(
    rf"(?i)\(\s*(?:terbilang\s*[:=-]?\s*)?((?:{_NUMBER_WORDS_PATTERN}[\s-]+)+rupiah(?:\s+(?:nol\s+)?sen)?)\s*\)"
)

RE_AMOUNT_WORDS_TEXT = re.compile(
    rf"(?i)(?<!\w)((?:{_NUMBER_WORDS_PATTERN}[\s-]+)+rupiah(?:\s+(?:nol\s+)?sen)?)(?!\w)"
)

RE_DOC_REF_SLASH = re.compile(
    r"(?<![:/\w.-])(?:[A-Z0-9]{1,12}(?:-[A-Z0-9]{1,12})*)(?:/[A-Z0-9.-]{1,16}){2,6}(?![/\w.-])"
)

RE_DOC_REF_HYPHEN = re.compile(
    r"(?<![/\w-])(?:SOP|SPK|PKS|MOU|NDA|MEMO|SK|BAST|INV|DOC|PK|BA|PO|PR)(?:-[A-Z0-9]{1,12}){1,5}(?![/\w-])"
)

RE_DOC_REF_CONTEXT = re.compile(
    r"(?i)(?:\b(?:No\.?|Nomor)\s+(?:Dokumen|Surat|SOP|SPK|Kontrak|Perjanjian|Memo|SK)\s*[:=-]\s*)"
    r"([A-Z0-9][A-Z0-9./-]{3,40})(?![A-Z0-9./-])"
)

RE_DATE_ID_TEXT = re.compile(
    rf"(?i)(?<!\d)(\d{{1,2}})\s+({_MONTH_NAMES_RE})\s+(\d{{4}})(?!\d)"
)

RE_DATE_EN_TEXT = re.compile(
    rf"(?i)(?<!\w)({_MONTH_NAMES_RE})\s+(\d{{1,2}}),?\s+(\d{{4}})(?!\d)"
)

RE_DATE_ISO = re.compile(
    r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)"
)

RE_DATE_DMY = re.compile(
    r"(?<!\d)(\d{1,2})[-/](\d{1,2})[-/](\d{4})(?!\d)"
)

RE_FLOATING_NUMBER = re.compile(r"(?<!\d)\d{10,16}(?!\d)")


@dataclass(frozen=True)
class CandidateSpan:
    """A candidate text span detected by Layer 1 or Layer 2."""

    start: int
    end: int
    category: str
    raw_text: str
    canonical_value: str
    normalized_key: str
    priority: int
    source: str
    iso_date: str | None = None


@dataclass(frozen=True)
class SanitizedMatch:
    """Applied token replacement record for review summaries."""

    start: int
    end: int
    token: str
    category: str
    raw_text: str
    canonical_value: str
    source: str


@dataclass(frozen=True)
class WarningItem:
    """Unanchored 10-16 digit number requiring human review."""

    value: str
    start: int
    end: int
    context: str
    reason: str


@dataclass
class SanitizationResult:
    """Complete result of running the sanitization pipeline on text."""

    clean_text: str
    matches: list[SanitizedMatch] = field(default_factory=list)
    counts_by_category: dict[str, int] = field(default_factory=dict)
    warnings: list[WarningItem] = field(default_factory=list)
    total_masked: int = 0


def load_custom_terms(path: Path | str) -> dict[str, Any]:
    """Load custom_terms.json, returning safe defaults if missing."""
    file_path = Path(path)
    if not file_path.exists():
        return {
            "version": 1,
            "terms": [],
            "ignore_terms": [],
        }
    with file_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)

    if not isinstance(data, dict):
        raise ValueError(f"Format custom_terms.json tidak valid pada {file_path}")

    terms = data.get("terms", [])
    ignore_terms = data.get("ignore_terms", [])
    if not isinstance(terms, list) or not isinstance(ignore_terms, list):
        raise ValueError("Field 'terms' dan 'ignore_terms' pada custom_terms.json harus berupa list.")

    return {
        "version": int(data.get("version", 1)),
        "terms": terms,
        "ignore_terms": [str(item).strip() for item in ignore_terms if str(item).strip()],
    }


def save_custom_terms(path: Path | str, data: dict[str, Any]) -> Path:
    """Atomically persist custom_terms.json with a .bak backup."""
    normalized = {
        "version": int(data.get("version", 1)),
        "terms": list(data.get("terms", [])),
        "ignore_terms": list(data.get("ignore_terms", [])),
    }
    return atomic_write_json(path, normalized, create_backup=True)


def add_custom_term(
    path: Path | str,
    *,
    category: str,
    canonical: str,
    aliases: list[str] | None = None,
    whole_word: bool = True,
) -> dict[str, Any]:
    """Add or merge a custom dictionary entry and remove conflicting allowlist entries."""
    cat = category.strip().upper()
    if cat not in TOKEN_CATEGORIES:
        raise ValueError(f"Kategori token tidak valid: '{category}'.")
    canon = canonical.strip()
    if not canon:
        raise ValueError("Nilai kanonik istilah tidak boleh kosong.")

    data = load_custom_terms(path)
    candidate_aliases = [canon] + [str(a).strip() for a in (aliases or []) if str(a).strip()]
    unique_aliases: list[str] = []
    seen_lower: set[str] = set()
    for alias in candidate_aliases:
        low = alias.lower()
        if low not in seen_lower:
            seen_lower.add(low)
            unique_aliases.append(alias)

    # Remove from ignore_terms if the user explicitly promotes it to custom terms
    data["ignore_terms"] = [
        item for item in data["ignore_terms"] if item.strip().lower() not in seen_lower
    ]

    merged = False
    for entry in data["terms"]:
        if (
            str(entry.get("category", "")).upper() == cat
            and str(entry.get("canonical", "")).strip().lower() == canon.lower()
        ):
            existing_aliases = [str(a).strip() for a in entry.get("aliases", []) if str(a).strip()]
            existing_lower = {a.lower() for a in existing_aliases}
            for alias in unique_aliases:
                if alias.lower() not in existing_lower:
                    existing_aliases.append(alias)
                    existing_lower.add(alias.lower())
            entry["aliases"] = existing_aliases
            entry["whole_word"] = bool(whole_word)
            merged = True
            break

    if not merged:
        next_idx = len(data["terms"]) + 1
        data["terms"].append(
            {
                "id": f"term_{cat.lower()}_{next_idx:03d}",
                "category": cat,
                "canonical": canon,
                "aliases": unique_aliases,
                "whole_word": bool(whole_word),
            }
        )

    save_custom_terms(path, data)
    return data


def add_ignore_term(path: Path | str, term: str) -> dict[str, Any]:
    """Add a value to ignore_terms (allowlist) and persist atomically."""
    clean = term.strip()
    if not clean:
        raise ValueError("Istilah abaikan (allowlist) tidak boleh kosong.")
    data = load_custom_terms(path)
    existing_lower = {item.strip().lower() for item in data["ignore_terms"]}
    if clean.lower() not in existing_lower:
        data["ignore_terms"].append(clean)
        save_custom_terms(path, data)
    return data


def remove_ignore_term(path: Path | str, term: str) -> dict[str, Any]:
    """Remove a value from ignore_terms and persist atomically."""
    clean_lower = term.strip().lower()
    data = load_custom_terms(path)
    data["ignore_terms"] = [
        item for item in data["ignore_terms"] if item.strip().lower() != clean_lower
    ]
    save_custom_terms(path, data)
    return data


def remove_custom_term(path: Path | str, term_id_or_canonical: str) -> dict[str, Any]:
    """Remove a custom dictionary entry by id or canonical name."""
    target = term_id_or_canonical.strip().lower()
    data = load_custom_terms(path)
    data["terms"] = [
        entry
        for entry in data["terms"]
        if str(entry.get("id", "")).strip().lower() != target
        and str(entry.get("canonical", "")).strip().lower() != target
    ]
    save_custom_terms(path, data)
    return data


def load_mapping(path: Path | str) -> dict[str, Any]:
    """Load mapping.json, returning an empty mapping structure if missing."""
    file_path = Path(path)
    if not file_path.exists():
        return default_mapping_data()
    with file_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Format mapping.json tidak valid pada {file_path}")

    counters = {cat: 0 for cat in TOKEN_CATEGORIES}
    for cat, val in dict(data.get("counters", {})).items():
        counters[str(cat).upper()] = int(val)

    return {
        "version": int(data.get("version", 1)),
        "anchor_date": data.get("anchor_date"),
        "counters": counters,
        "tokens": dict(data.get("tokens", {})),
    }


def save_mapping(path: Path | str, data: dict[str, Any]) -> Path:
    """Atomically persist mapping.json with a .bak backup."""
    return atomic_write_json(path, data, create_backup=True)


def _digits_only(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


def normalize_phone(raw: str) -> str:
    """Normalize Indonesian phone variants (+62, 62, 0) to a canonical digits form."""
    digits = _digits_only(raw)
    if digits.startswith("62"):
        digits = "0" + digits[2:]
    return f"phone:{digits}"


_AMOUNT_MULTIPLIERS: dict[str, int] = {
    "ribu": 1_000,
    "rb": 1_000,
    "juta": 1_000_000,
    "jt": 1_000_000,
    "miliar": 1_000_000_000,
    "milyar": 1_000_000_000,
    "triliun": 1_000_000_000_000,
}


def normalize_amount(currency_raw: str, number_raw: str, multiplier_raw: str = "") -> str:
    """Normalize currency, separators, and optional unit words into a consistent key."""
    curr = currency_raw.strip().upper().rstrip(".")
    if curr in ("RP", "IDR"):
        curr_norm = "idr"
    else:
        curr_norm = curr.lower()

    num_str = number_raw.strip()
    integer_part = num_str
    frac_part = ""

    # Indonesian/European style: dots as thousands, comma as decimal (e.g. 150.000.000,00)
    if "." in num_str and "," in num_str:
        if num_str.rfind(",") > num_str.rfind("."):
            integer_part, frac_part = num_str.rsplit(",", 1)
            integer_part = integer_part.replace(".", "")
        else:
            integer_part, frac_part = num_str.rsplit(".", 1)
            integer_part = integer_part.replace(",", "")
    elif "." in num_str:
        parts = num_str.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3):
            integer_part = "".join(parts)
        elif curr_norm == "idr" and len(parts) == 2 and len(parts[1]) == 3:
            integer_part = "".join(parts)
        else:
            integer_part, frac_part = parts[0], parts[1]
    elif "," in num_str:
        parts = num_str.split(",")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3):
            integer_part = "".join(parts)
        else:
            integer_part, frac_part = parts[0], parts[1]

    integer_clean = _digits_only(integer_part).lstrip("0") or "0"
    frac_clean = _digits_only(frac_part).rstrip("0")

    mult = _AMOUNT_MULTIPLIERS.get((multiplier_raw or "").strip().lower(), 1)
    if mult > 1:
        from decimal import Decimal

        val = Decimal(f"{integer_clean}.{frac_clean}" if frac_clean else integer_clean) * mult
        normalized_num = format(val.normalize(), "f")
        if "." in normalized_num:
            normalized_num = normalized_num.rstrip("0").rstrip(".")
        return f"amount:{curr_norm}:{normalized_num}"

    if frac_clean:
        return f"amount:{curr_norm}:{integer_clean}.{frac_clean}"
    return f"amount:{curr_norm}:{integer_clean}"


def _compile_alias_pattern(alias: str, whole_word: bool) -> re.Pattern[str]:
    parts = [re.escape(part) for part in alias.strip().split()]
    body = r"\s+".join(parts)
    if whole_word:
        prefix = r"(?<!\w)" if alias[0].isalnum() or alias[0] == "_" else ""
        suffix = r"(?!\w)" if alias[-1].isalnum() or alias[-1] == "_" else ""
        return re.compile(f"{prefix}{body}{suffix}", re.IGNORECASE)
    return re.compile(body, re.IGNORECASE)


def _collect_custom_term_spans(
    text: str,
    custom_terms: dict[str, Any],
    ignore_lower: set[str],
) -> list[CandidateSpan]:
    spans: list[CandidateSpan] = []
    alias_records: list[tuple[str, str, str, bool]] = []

    for entry in custom_terms.get("terms", []):
        cat = str(entry.get("category", "ORG")).strip().upper()
        if cat not in TOKEN_CATEGORIES:
            continue
        canonical = str(entry.get("canonical", "")).strip()
        if not canonical:
            continue
        whole_word = bool(entry.get("whole_word", True))
        raw_aliases = [canonical] + [str(a).strip() for a in entry.get("aliases", []) if str(a).strip()]
        seen_local: set[str] = set()
        for alias in raw_aliases:
            low = alias.lower()
            if low in seen_local or low in ignore_lower:
                continue
            seen_local.add(low)
            alias_records.append((alias, cat, canonical, whole_word))

    alias_records.sort(key=lambda rec: (-len(rec[0]), rec[0].lower()))

    for alias, cat, canonical, whole_word in alias_records:
        pattern = _compile_alias_pattern(alias, whole_word)
        norm_key = f"{cat.lower()}:{' '.join(canonical.lower().split())}"
        for match in pattern.finditer(text):
            raw = match.group(0)
            if raw.strip().lower() in ignore_lower:
                continue
            spans.append(
                CandidateSpan(
                    start=match.start(),
                    end=match.end(),
                    category=cat,
                    raw_text=raw,
                    canonical_value=canonical,
                    normalized_key=norm_key,
                    priority=PRIORITY_CUSTOM_TERM,
                    source="custom_terms",
                )
            )
    return spans


def _parse_valid_date(year: int, month: int, day: int) -> date | None:
    if not (1900 <= year <= 2100):
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _collect_regex_spans(text: str, ignore_lower: set[str]) -> list[CandidateSpan]:
    spans: list[CandidateSpan] = []

    def add_span(
        start: int,
        end: int,
        category: str,
        raw: str,
        norm_key: str,
        priority: int,
        source: str,
        iso_date: str | None = None,
    ) -> None:
        clean_raw = raw.strip()
        if not clean_raw or clean_raw.lower() in ignore_lower:
            return
        spans.append(
            CandidateSpan(
                start=start,
                end=end,
                category=category,
                raw_text=raw,
                canonical_value=clean_raw,
                normalized_key=norm_key,
                priority=priority,
                source=source,
                iso_date=iso_date,
            )
        )

    # Tier 1: Emails
    for m in RE_EMAIL.finditer(text):
        raw = m.group(0)
        add_span(m.start(), m.end(), "EMAIL", raw, f"email:{raw.lower()}", PRIORITY_EMAIL, "regex_tier1")

    # Tier 1: Dotted NPWP
    for m in RE_NPWP_DOTTED.finditer(text):
        raw = m.group(0)
        add_span(m.start(), m.end(), "NPWP", raw, f"npwp:{_digits_only(raw)}", PRIORITY_TIER1_ID, "regex_tier1")

    # Tier 2: Context-anchored NPWP
    for m in RE_NPWP_CONTEXT.finditer(text):
        raw = m.group(1)
        add_span(m.start(1), m.end(1), "NPWP", raw, f"npwp:{_digits_only(raw)}", PRIORITY_TIER2_CONTEXT, "regex_tier2")

    # Tier 2: Context-anchored NIK
    for m in RE_NIK_CONTEXT.finditer(text):
        raw = m.group(1)
        add_span(m.start(1), m.end(1), "NIK", raw, f"nik:{_digits_only(raw)}", PRIORITY_TIER2_CONTEXT, "regex_tier2")

    # Tier 2: Context-anchored Bank Account / VA
    for m in RE_BANK_ACCT_CONTEXT.finditer(text):
        raw = m.group(1).strip()
        digits = _digits_only(raw)
        if 10 <= len(digits) <= 18:
            add_span(
                m.start(1),
                m.start(1) + len(raw),
                "BANK_ACCT",
                raw,
                f"bank_acct:{digits}",
                PRIORITY_TIER2_CONTEXT,
                "regex_tier2",
            )

    # Tier 1: Indonesian mobile & landline phones
    for m in RE_PHONE_MOBILE.finditer(text):
        raw = m.group(0)
        digits = _digits_only(raw)
        if 9 <= len(digits) <= 15:
            add_span(m.start(), m.end(), "PHONE", raw, normalize_phone(raw), PRIORITY_TIER1_ID, "regex_tier1")

    for m in RE_PHONE_LANDLINE.finditer(text):
        raw = m.group(0)
        digits = _digits_only(raw)
        if 8 <= len(digits) <= 13:
            add_span(m.start(), m.end(), "PHONE", raw, normalize_phone(raw), PRIORITY_TIER1_ID, "regex_tier1")

    # Tier 2: Context-anchored phones
    for m in RE_PHONE_CONTEXT.finditer(text):
        raw = m.group(1).strip()
        digits = _digits_only(raw)
        if 8 <= len(digits) <= 15:
            add_span(
                m.start(1),
                m.start(1) + len(raw),
                "PHONE",
                raw,
                normalize_phone(raw),
                PRIORITY_TIER2_CONTEXT,
                "regex_tier2",
            )

    # Tier 1: Monetary amounts
    for m in RE_AMOUNT.finditer(text):
        raw = m.group(0)
        norm_key = normalize_amount(m.group(1), m.group(2), m.group(3) or "")
        add_span(m.start(), m.end(), "AMOUNT", raw, norm_key, PRIORITY_AMOUNT, "regex_tier1")

    # Tier 1: Terbilang (parenthesized and standalone)
    for m in RE_AMOUNT_WORDS_PAREN.finditer(text):
        raw = m.group(1).strip()
        norm_key = f"amount_words:{' '.join(raw.lower().split())}"
        add_span(m.start(1), m.end(1), "AMOUNT_WORDS", raw, norm_key, PRIORITY_AMOUNT, "regex_tier1")

    for m in RE_AMOUNT_WORDS_TEXT.finditer(text):
        raw = m.group(1).strip()
        norm_key = f"amount_words:{' '.join(raw.lower().split())}"
        add_span(m.start(1), m.end(1), "AMOUNT_WORDS", raw, norm_key, PRIORITY_AMOUNT - 1, "regex_tier1")

    # Tier 1: Dates (Indonesian month names, English month names, ISO, DMY)
    for m in RE_DATE_ID_TEXT.finditer(text):
        day = int(m.group(1))
        month = INDONESIAN_MONTHS.get(m.group(2).lower())
        year = int(m.group(3))
        if month:
            parsed = _parse_valid_date(year, month, day)
            if parsed:
                raw = m.group(0)
                iso = parsed.isoformat()
                add_span(m.start(), m.end(), "DATE", raw, f"date:{iso}", PRIORITY_DATE, "regex_tier1", iso_date=iso)

    for m in RE_DATE_EN_TEXT.finditer(text):
        month = INDONESIAN_MONTHS.get(m.group(1).lower())
        day = int(m.group(2))
        year = int(m.group(3))
        if month:
            parsed = _parse_valid_date(year, month, day)
            if parsed:
                raw = m.group(0)
                iso = parsed.isoformat()
                add_span(m.start(), m.end(), "DATE", raw, f"date:{iso}", PRIORITY_DATE, "regex_tier1", iso_date=iso)

    for m in RE_DATE_ISO.finditer(text):
        parsed = _parse_valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if parsed:
            raw = m.group(0)
            iso = parsed.isoformat()
            add_span(m.start(), m.end(), "DATE", raw, f"date:{iso}", PRIORITY_DATE, "regex_tier1", iso_date=iso)

    for m in RE_DATE_DMY.finditer(text):
        parsed = _parse_valid_date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if parsed:
            raw = m.group(0)
            iso = parsed.isoformat()
            add_span(m.start(), m.end(), "DATE", raw, f"date:{iso}", PRIORITY_DATE, "regex_tier1", iso_date=iso)

    # Tier 1 / Tier 2: Document reference numbers
    for m in RE_DOC_REF_SLASH.finditer(text):
        raw = m.group(0)
        if any(ch.isdigit() for ch in raw) and any("A" <= ch <= "Z" for ch in raw):
            add_span(m.start(), m.end(), "DOC_REF", raw, f"docref:{raw.upper()}", PRIORITY_DOC_REF, "regex_tier1")

    for m in RE_DOC_REF_HYPHEN.finditer(text):
        raw = m.group(0)
        if any(ch.isdigit() for ch in raw):
            add_span(m.start(), m.end(), "DOC_REF", raw, f"docref:{raw.upper()}", PRIORITY_DOC_REF, "regex_tier1")

    for m in RE_DOC_REF_CONTEXT.finditer(text):
        raw = m.group(1).strip()
        if any(ch.isdigit() for ch in raw) and not RE_DATE_DMY.fullmatch(raw) and not RE_DATE_ISO.fullmatch(raw):
            add_span(
                m.start(1),
                m.start(1) + len(raw),
                "DOC_REF",
                raw,
                f"docref:{raw.upper()}",
                PRIORITY_DOC_REF,
                "regex_tier2",
            )

    return spans


def resolve_non_overlapping_spans(candidates: list[CandidateSpan]) -> list[CandidateSpan]:
    """Select non-overlapping spans ordered by (priority DESC, length DESC, start ASC)."""
    ordered = sorted(
        candidates,
        key=lambda sp: (-sp.priority, -(sp.end - sp.start), sp.start),
    )
    accepted: list[CandidateSpan] = []
    for cand in ordered:
        if cand.end <= cand.start:
            continue
        overlaps = any(not (cand.end <= ex.start or cand.start >= ex.end) for ex in accepted)
        if not overlaps:
            accepted.append(cand)

    accepted.sort(key=lambda sp: sp.start)
    return accepted


def _build_key_index(mapping: dict[str, Any]) -> dict[str, str]:
    index: dict[str, str] = {}
    for token, entry in mapping.get("tokens", {}).items():
        norm_key = str(entry.get("normalized_key", "")).strip()
        if norm_key:
            index[norm_key] = token
    return index


def get_or_mint_token(
    mapping: dict[str, Any],
    key_index: dict[str, str],
    *,
    category: str,
    normalized_key: str,
    canonical_value: str,
    raw_variant: str | None = None,
    iso_date: str | None = None,
) -> tuple[str, bool]:
    """Look up an existing deterministic token or mint a new monotonic token."""
    existing_token = key_index.get(normalized_key)
    if existing_token and existing_token in mapping["tokens"]:
        entry = mapping["tokens"][existing_token]
        variants = entry.setdefault("variants", [])
        variant_val = (raw_variant or canonical_value).strip()
        if variant_val and variant_val not in variants:
            variants.append(variant_val)
            return existing_token, True
        return existing_token, False

    counters = mapping.setdefault("counters", {})
    next_num = int(counters.get(category, 0)) + 1
    counters[category] = next_num

    token_entry: dict[str, Any] = {
        "category": category,
        "canonical_value": canonical_value,
        "normalized_key": normalized_key,
        "variants": [canonical_value],
    }
    if raw_variant and raw_variant.strip() and raw_variant.strip() != canonical_value:
        token_entry["variants"].append(raw_variant.strip())

    if category == "DATE":
        if not iso_date:
            raise ValueError("iso_date wajib ada saat membuat token DATE.")
        if not mapping.get("anchor_date"):
            mapping["anchor_date"] = iso_date
        anchor = date.fromisoformat(str(mapping["anchor_date"]))
        current = date.fromisoformat(iso_date)
        offset_days = (current - anchor).days
        token = f"[DATE_{next_num:02d}_D{offset_days}]"
        token_entry["iso_date"] = iso_date
        token_entry["offset_days"] = offset_days
    else:
        token = f"[{category}_{next_num:02d}]"

    mapping.setdefault("tokens", {})[token] = token_entry
    key_index[normalized_key] = token
    return token, True


def _scan_floating_number_warnings(
    text: str,
    accepted_spans: list[CandidateSpan],
    ignore_lower: set[str],
) -> list[WarningItem]:
    warnings: list[WarningItem] = []
    for m in RE_FLOATING_NUMBER.finditer(text):
        start, end = m.start(), m.end()
        val = m.group(0)
        if val.lower() in ignore_lower:
            continue
        overlaps_masked = any(not (end <= sp.start or start >= sp.end) for sp in accepted_spans)
        if overlaps_masked:
            continue
        snippet_start = max(0, start - 35)
        snippet_end = min(len(text), end + 35)
        snippet = " ".join(text[snippet_start:snippet_end].split())
        warnings.append(
            WarningItem(
                value=val,
                start=start,
                end=end,
                context=snippet,
                reason="Angka 10–16 digit tanpa label konteks (NIK/NPWP/Rekening/Telp)",
            )
        )
    return warnings


def sanitize_text_with_state(
    text: str,
    *,
    custom_terms: dict[str, Any],
    mapping: dict[str, Any],
) -> tuple[SanitizationResult, bool]:
    """Sanitize text in-memory using loaded custom_terms and mapping dicts."""
    ignore_lower = {
        str(item).strip().lower()
        for item in custom_terms.get("ignore_terms", [])
        if str(item).strip()
    }

    candidates = _collect_custom_term_spans(text, custom_terms, ignore_lower)
    candidates.extend(_collect_regex_spans(text, ignore_lower))
    accepted = resolve_non_overlapping_spans(candidates)

    key_index = _build_key_index(mapping)
    mapping_changed = False
    matches: list[SanitizedMatch] = []
    counts: dict[str, int] = {}
    out_parts: list[str] = []
    cursor = 0

    for span in accepted:
        token, changed = get_or_mint_token(
            mapping,
            key_index,
            category=span.category,
            normalized_key=span.normalized_key,
            canonical_value=span.canonical_value,
            raw_variant=span.raw_text,
            iso_date=span.iso_date,
        )
        if changed:
            mapping_changed = True
        out_parts.append(text[cursor:span.start])
        out_parts.append(token)
        cursor = span.end

        matches.append(
            SanitizedMatch(
                start=span.start,
                end=span.end,
                token=token,
                category=span.category,
                raw_text=span.raw_text,
                canonical_value=span.canonical_value,
                source=span.source,
            )
        )
        counts[span.category] = counts.get(span.category, 0) + 1

    out_parts.append(text[cursor:])
    warnings = _scan_floating_number_warnings(text, accepted, ignore_lower)

    return (
        SanitizationResult(
            clean_text="".join(out_parts),
            matches=matches,
            counts_by_category=counts,
            warnings=warnings,
            total_masked=len(matches),
        ),
        mapping_changed,
    )


def sanitize_text(
    text: str,
    *,
    custom_terms_path: Path | str,
    mapping_path: Path | str,
    persist: bool = True,
) -> SanitizationResult:
    """Load custom_terms.json and mapping.json, sanitize text, and persist mapping atomically."""
    custom_terms = load_custom_terms(custom_terms_path)
    mapping = load_mapping(mapping_path)
    result, changed = sanitize_text_with_state(
        text,
        custom_terms=custom_terms,
        mapping=mapping,
    )
    if persist and (changed or not Path(mapping_path).exists()):
        save_mapping(mapping_path, mapping)
    return result
