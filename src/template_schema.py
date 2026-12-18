"""Template schema loading, AST variable introspection, custom .docx template registry, and generic templates."""

from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jinja2
from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml import parse_xml
from docx.shared import Inches, Pt
from docxtpl import DocxTemplate
from jinja2 import meta

from src.paths import atomic_write_bytes, atomic_write_json

TEMPLATE_FILES: dict[str, tuple[str, str]] = {
    "SOP": ("template_sop.docx", "template_sop.schema.json"),
    "SPK": ("template_spk.docx", "template_spk.schema.json"),
}

CUSTOM_TEMPLATE_PREFIX = "CUSTOM:"
_CUSTOM_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_UPPERCASE_ACRONYMS = {
    "sop",
    "spk",
    "nik",
    "npwp",
    "sla",
    "kpi",
    "pic",
    "pt",
    "cv",
    "id",
    "rab",
    "bast",
    "po",
    "hr",
    "it",
}


@dataclass(frozen=True)
class TemplateValidationResult:
    """Result of cross-checking a .docx template against its .schema.json."""

    template_id: str
    docx_path: Path
    schema_path: Path
    is_valid: bool
    template_variables: set[str]
    schema_fields: set[str]
    missing_in_schema: list[str]
    missing_in_template: list[str]


def normalize_custom_template_slug(name_or_id: str) -> str:
    """Normalize a custom template name or CUSTOM:<ID> into a safe lowercase file slug."""
    raw = str(name_or_id or "").strip()
    if raw.upper().startswith(CUSTOM_TEMPLATE_PREFIX):
        raw = raw[len(CUSTOM_TEMPLATE_PREFIX) :].strip()
    if not raw:
        raise ValueError("Nama atau kode template kustom tidak boleh kosong.")
    if ".." in raw or "/" in raw or "\\" in raw:
        raise ValueError("Nama template mengandung karakter path yang tidak diizinkan.")

    lowered = raw.lower()
    cleaned = re.sub(r"[^a-z0-9_-]+", "_", lowered)
    cleaned = re.sub(r"_{2,}", "_", cleaned).strip("-_")
    cleaned = cleaned[:48].rstrip("-_")
    if not cleaned or not _CUSTOM_SLUG_RE.match(cleaned):
        raise ValueError(
            f"Nama template '{name_or_id}' tidak valid. Gunakan huruf atau angka (contoh: 'Berita Acara')."
        )
    return cleaned


def make_custom_template_id(slug_or_name: str) -> str:
    """Build canonical uppercase template ID ('CUSTOM:<UPPER_SLUG>')."""
    slug = normalize_custom_template_slug(slug_or_name)
    return f"{CUSTOM_TEMPLATE_PREFIX}{slug.upper()}"


def is_custom_template_type(template_type: str) -> bool:
    """Return True if template_type refers to a custom uploaded template."""
    return str(template_type or "").strip().upper().startswith(CUSTOM_TEMPLATE_PREFIX)


def normalize_template_type(template_type: str, custom_templates_dir: Path | None = None) -> str:
    """Normalize template type identifier ('sop' -> 'SOP', 'custom:memo' -> 'CUSTOM:MEMO')."""
    raw = str(template_type or "").strip()
    normalized = raw.upper()
    if normalized in TEMPLATE_FILES:
        return normalized

    if normalized.startswith(CUSTOM_TEMPLATE_PREFIX):
        slug = normalize_custom_template_slug(raw)
        canonical_id = f"{CUSTOM_TEMPLATE_PREFIX}{slug.upper()}"
        if custom_templates_dir is not None:
            base_dir = Path(custom_templates_dir).resolve()
            docx_p = (base_dir / f"{slug}.docx").resolve()
            schema_p = (base_dir / f"{slug}.schema.json").resolve()
            if not docx_p.is_relative_to(base_dir) or not schema_p.is_relative_to(base_dir):
                raise ValueError("Lokasi template kustom tidak valid.")
            if not docx_p.exists() or not schema_p.exists():
                raise FileNotFoundError(
                    f"Template kustom '{canonical_id}' tidak ditemukan di workspace aktif."
                )
        return canonical_id

    supported = list(sorted(TEMPLATE_FILES))
    if custom_templates_dir is not None and Path(custom_templates_dir).exists():
        for entry in list_custom_templates(Path(custom_templates_dir)):
            supported.append(str(entry["template_id"]))
    raise ValueError(
        f"Tipe template tidak dikenal: '{template_type}'. Pilihan yang tersedia: {', '.join(supported)}."
    )


def get_template_paths(
    template_type: str,
    templates_dir: Path,
    custom_templates_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Return (docx_path, schema_path) for built-in SOP/SPK or workspace CUSTOM:<SLUG>."""
    key = normalize_template_type(template_type, custom_templates_dir=custom_templates_dir)
    if key in TEMPLATE_FILES:
        docx_name, schema_name = TEMPLATE_FILES[key]
        return templates_dir / docx_name, templates_dir / schema_name

    if custom_templates_dir is None:
        raise ValueError(
            f"Direktori custom_templates_dir diperlukan untuk memuat template kustom '{key}'."
        )
    slug = normalize_custom_template_slug(key)
    base_dir = Path(custom_templates_dir).resolve()
    docx_p = (base_dir / f"{slug}.docx").resolve()
    schema_p = (base_dir / f"{slug}.schema.json").resolve()
    if not docx_p.is_relative_to(base_dir) or not schema_p.is_relative_to(base_dir):
        raise ValueError("Lokasi file template kustom berada di luar direktori yang diizinkan.")
    return docx_p, schema_p


def load_template_schema(schema_path: Path | str) -> dict[str, Any]:
    """Load a template schema JSON file."""
    path = Path(schema_path)
    if not path.exists():
        raise FileNotFoundError(f"File skema template tidak ditemukan: {path}")
    with path.open("r", encoding="utf-8") as handle:
        schema = json.load(handle)
    if not isinstance(schema, dict) or "fields" not in schema or not isinstance(schema["fields"], list):
        raise ValueError(f"Format skema template tidak valid pada {path}")
    return schema


def load_schema_for_type(
    template_type: str,
    templates_dir: Path,
    custom_templates_dir: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Load both docx path and parsed schema for SOP, SPK, or CUSTOM:<SLUG>."""
    docx_path, schema_path = get_template_paths(
        template_type,
        templates_dir,
        custom_templates_dir=custom_templates_dir,
    )
    return docx_path, load_template_schema(schema_path)


def _humanize_field_label(field_name: str) -> str:
    parts = [p for p in re.split(r"[_\-\s]+", field_name.strip()) if p]
    if not parts:
        return field_name
    words: list[str] = []
    for part in parts:
        low = part.lower()
        if low in _UPPERCASE_ACRONYMS:
            words.append(low.upper())
        else:
            words.append(low.capitalize())
    return " ".join(words)


def _infer_field_description(
    field_name: str,
    label: str,
    field_type: str,
    item_type: str | None = None,
    item_fields: list[str] | None = None,
) -> str:
    if field_type == "array":
        if item_type == "object" and item_fields:
            keys_str = ", ".join(f"'{k}'" for k in item_fields)
            return f"Daftar terstruktur berisi objek dengan kunci: {keys_str}."
        return "Daftar poin teks terstruktur berdasarkan paket dokumen."
    if field_type == "object" and item_fields:
        keys_str = ", ".join(f"'{k}'" for k in item_fields)
        return f"Objek terstruktur dengan kunci: {keys_str}."

    low = field_name.lower()
    if any(tok in low for tok in ("tanggal", "tgl", "date", "waktu_berlaku")):
        return "Tanggal terkait (pertahankan token [DATE_xx_D...] atau isi [PERLU DIISI MANUAL])."
    if any(tok in low for tok in ("nomor", "kode", "no_", "doc_id", "surat")):
        return "Nomor/kode identifikasi dokumen (pertahankan token [DOC_REF_xx] atau isi [PERLU DIISI MANUAL])."
    if any(tok in low for tok in ("nilai", "biaya", "harga", "nominal", "total", "penalti", "anggaran", "plafon")):
        return "Nominal/nilai uang terkait (pertahankan token [AMOUNT_xx] atau isi [PERLU DIISI MANUAL])."
    if "terbilang" in low:
        return "Penulisan nilai dalam kata-kata (pertahankan token [AMOUNT_WORDS_xx] atau [PERLU DIISI MANUAL])."
    if any(tok in low for tok in ("pihak", "vendor", "mitra", "perusahaan", "klien", "kepada", "dari", "pejabat")):
        return "Nama pihak/organisasi/pejabat terkait (pertahankan token [ORG_xx] / [PERSON_xx] atau [PERLU DIISI MANUAL])."
    return f"Isi untuk bagian '{label}' berdasarkan paket dokumen (atau [PERLU DIISI MANUAL] bila belum tersedia)."


def _extract_patched_docx_xml(raw_bytes: bytes) -> str:
    """Extract and patch body, header, and footer XML from raw .docx bytes via DocxTemplate."""
    if not raw_bytes:
        raise ValueError("Berkas Word (.docx) kosong.")
    try:
        temp_doc = Document(io.BytesIO(raw_bytes))
        tpl = DocxTemplate(io.BytesIO(raw_bytes))
    except (zipfile.BadZipFile, PackageNotFoundError, KeyError, ValueError, OSError) as exc:
        raise ValueError(
            "Berkas yang diunggah bukan dokumen Word (.docx) yang valid atau korup."
        ) from exc

    xml_parts: list[str] = []
    body_xml = tpl.xml_to_string(temp_doc._element.body)
    xml_parts.append(tpl.patch_xml(body_xml))

    for uri in (tpl.HEADER_URI, tpl.FOOTER_URI):
        for _rel_key, val in temp_doc._part.rels.items():
            if val.reltype == uri and val.target_part.blob:
                part_xml = tpl.xml_to_string(parse_xml(val.target_part.blob))
                xml_parts.append(tpl.patch_xml(part_xml))

    return "\n".join(xml_parts)


def _collect_attr_accesses(root_node: jinja2.nodes.Node, target_var_name: str) -> list[str]:
    """Collect ordered attribute/key names accessed on target_var_name inside an AST subtree."""
    attrs: list[str] = []
    for sub in root_node.find_all((jinja2.nodes.Getattr, jinja2.nodes.Getitem)):
        if isinstance(sub, jinja2.nodes.Getattr):
            if isinstance(sub.node, jinja2.nodes.Name) and sub.node.name == target_var_name:
                if sub.attr not in attrs:
                    attrs.append(sub.attr)
        elif isinstance(sub, jinja2.nodes.Getitem):
            if (
                isinstance(sub.node, jinja2.nodes.Name)
                and sub.node.name == target_var_name
                and isinstance(sub.arg, jinja2.nodes.Const)
                and isinstance(sub.arg.value, str)
            ):
                if sub.arg.value not in attrs:
                    attrs.append(sub.arg.value)
    return attrs


def inspect_docx_template_variables(docx_source: bytes | Path | str) -> list[dict[str, Any]]:
    """Inspect a .docx template's Jinja2 AST and build an ordered list of schema field definitions."""
    if isinstance(docx_source, (Path, str)):
        path = Path(docx_source)
        if not path.exists():
            raise FileNotFoundError(f"File template DOCX tidak ditemukan: {path}")
        raw_bytes = path.read_bytes()
    else:
        raw_bytes = docx_source

    patched_xml = _extract_patched_docx_xml(raw_bytes)
    env = jinja2.Environment()
    try:
        ast = env.parse(patched_xml)
    except jinja2.TemplateSyntaxError as exc:
        raise ValueError(
            f"Sintaks tag placeholder Jinja2 pada dokumen Word tidak valid: {exc.message}. "
            "Pastikan setiap tag '{{ ... }}' dan '{% ... %}' ditulis dan ditutup dengan benar."
        ) from exc

    undeclared = meta.find_undeclared_variables(ast)
    if not undeclared:
        raise ValueError(
            "Template Word (.docx) belum memiliki tag placeholder Jinja2 seperti '{{ nomor_dokumen }}' "
            "atau '{{ judul }}'. Tambahkan minimal satu tag '{{ nama_field }}' pada dokumen Word."
        )

    # 1. Detect For-loop array variables and their inner item attributes
    loop_arrays: dict[str, list[str]] = {}
    for for_node in ast.find_all(jinja2.nodes.For):
        if isinstance(for_node.iter, jinja2.nodes.Name) and for_node.iter.name in undeclared:
            arr_name = for_node.iter.name
            existing_attrs = loop_arrays.setdefault(arr_name, [])
            if isinstance(for_node.target, jinja2.nodes.Name):
                loop_var = for_node.target.name
                for attr in _collect_attr_accesses(for_node, loop_var):
                    if attr not in existing_attrs:
                        existing_attrs.append(attr)

    # 2. Detect top-level dotted object variables (outside For-loop iterables), e.g. {{ vendor.nama }}
    top_objects: dict[str, list[str]] = {}
    for var_name in undeclared:
        if var_name in loop_arrays:
            continue
        attrs = _collect_attr_accesses(ast, var_name)
        if attrs:
            top_objects[var_name] = attrs

    # 3. Preserve natural document order of variable appearances
    ordered_names: list[str] = []
    for name_node in ast.find_all(jinja2.nodes.Name):
        if name_node.name in undeclared and name_node.name not in ordered_names:
            ordered_names.append(name_node.name)
    for leftover in sorted(undeclared):
        if leftover not in ordered_names:
            ordered_names.append(leftover)

    fields: list[dict[str, Any]] = []
    for name in ordered_names:
        label = _humanize_field_label(name)
        if name in loop_arrays:
            item_attrs = loop_arrays[name]
            if item_attrs:
                fields.append(
                    {
                        "name": name,
                        "label": label,
                        "type": "array",
                        "item_type": "object",
                        "item_fields": item_attrs,
                        "required": True,
                        "description": _infer_field_description(
                            name,
                            label,
                            "array",
                            item_type="object",
                            item_fields=item_attrs,
                        ),
                    }
                )
            else:
                fields.append(
                    {
                        "name": name,
                        "label": label,
                        "type": "array",
                        "item_type": "string",
                        "required": True,
                        "description": _infer_field_description(
                            name,
                            label,
                            "array",
                            item_type="string",
                        ),
                    }
                )
        elif name in top_objects:
            obj_attrs = top_objects[name]
            fields.append(
                {
                    "name": name,
                    "label": label,
                    "type": "object",
                    "item_fields": obj_attrs,
                    "required": True,
                    "description": _infer_field_description(
                        name,
                        label,
                        "object",
                        item_fields=obj_attrs,
                    ),
                }
            )
        else:
            fields.append(
                {
                    "name": name,
                    "label": label,
                    "type": "string",
                    "required": True,
                    "description": _infer_field_description(name, label, "string"),
                }
            )

    return fields


def register_custom_template(
    custom_templates_dir: Path | str,
    *,
    name: str,
    docx_bytes: bytes,
    description: str = "",
    fields_override: list[dict[str, Any]] | None = None,
    overwrite: bool = True,
) -> tuple[Path, Path, dict[str, Any]]:
    """Validate, auto-generate schema, and atomically store a custom .docx template in local workspace."""
    display_title = str(name or "").strip()
    if not display_title:
        raise ValueError("Nama template kustom wajib diisi.")

    slug = normalize_custom_template_slug(display_title)
    template_id = make_custom_template_id(slug)
    target_dir = Path(custom_templates_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    docx_path = (target_dir / f"{slug}.docx").resolve()
    schema_path = (target_dir / f"{slug}.schema.json").resolve()
    if not docx_path.is_relative_to(target_dir) or not schema_path.is_relative_to(target_dir):
        raise ValueError("Nama template menghasilkan path di luar direktori yang diizinkan.")

    if not overwrite and (docx_path.exists() or schema_path.exists()):
        raise ValueError(f"Template kustom '{template_id}' sudah terdaftar di workspace ini.")

    detected_fields = inspect_docx_template_variables(docx_bytes)

    # Merge optional user overrides (labels, required flags, descriptions) while keeping AST field names/types authoritative
    override_by_name: dict[str, dict[str, Any]] = {}
    if fields_override:
        for item in fields_override:
            if isinstance(item, dict) and "name" in item:
                override_by_name[str(item["name"])] = item

    merged_fields: list[dict[str, Any]] = []
    for field in detected_fields:
        fname = str(field["name"])
        updated = dict(field)
        if fname in override_by_name:
            ov = override_by_name[fname]
            if str(ov.get("label") or "").strip():
                updated["label"] = str(ov["label"]).strip()
            if "required" in ov:
                updated["required"] = bool(ov["required"])
            if str(ov.get("description") or "").strip():
                updated["description"] = str(ov["description"]).strip()
        merged_fields.append(updated)

    schema_payload: dict[str, Any] = {
        "template_id": template_id,
        "template_filename": docx_path.name,
        "title": display_title,
        "description": (
            str(description or "").strip()
            or f"Skema payload JSON otomatis untuk template kustom '{display_title}'."
        ),
        "is_custom": True,
        "fields": merged_fields,
    }

    atomic_write_bytes(docx_path, docx_bytes, create_backup=docx_path.exists())
    atomic_write_json(schema_path, schema_payload, create_backup=schema_path.exists())

    val_res = validate_template_variables(docx_path, schema_path, template_id=template_id)
    if not val_res.is_valid:
        raise ValueError(
            f"Sinkronisasi variabel template '{template_id}' gagal: "
            f"hilang di skema={val_res.missing_in_schema}, hilang di docx={val_res.missing_in_template}"
        )

    return docx_path, schema_path, schema_payload


def list_custom_templates(custom_templates_dir: Path | str | None) -> list[dict[str, Any]]:
    """List all valid custom templates stored in custom_templates_dir."""
    if custom_templates_dir is None:
        return []
    base_dir = Path(custom_templates_dir)
    if not base_dir.exists() or not base_dir.is_dir():
        return []

    items: list[dict[str, Any]] = []
    for schema_file in sorted(base_dir.glob("*.schema.json")):
        stem = schema_file.name[: -len(".schema.json")]
        docx_file = base_dir / f"{stem}.docx"
        if not docx_file.exists():
            continue
        try:
            schema = load_template_schema(schema_file)
            slug = normalize_custom_template_slug(stem)
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        tpl_id = make_custom_template_id(slug)
        items.append(
            {
                "template_id": tpl_id,
                "slug": slug,
                "title": str(schema.get("title") or _humanize_field_label(slug)),
                "description": str(schema.get("description") or ""),
                "is_custom": True,
                "field_count": len(schema.get("fields", [])),
                "fields": schema.get("fields", []),
                "docx_path": docx_file,
                "schema_path": schema_file,
            }
        )
    return items


def list_available_templates(
    templates_dir: Path,
    custom_templates_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Return built-in SOP & SPK templates followed by all workspace custom templates."""
    available: list[dict[str, Any]] = []
    for tpl_id in ("SOP", "SPK"):
        docx_p, schema_p = get_template_paths(tpl_id, templates_dir)
        title = tpl_id
        desc = ""
        fields: list[Any] = []
        if schema_p.exists():
            try:
                sch = load_template_schema(schema_p)
                title = str(sch.get("title") or tpl_id)
                desc = str(sch.get("description") or "")
                fields = list(sch.get("fields", []))
            except (OSError, ValueError, json.JSONDecodeError):
                pass
        available.append(
            {
                "template_id": tpl_id,
                "slug": tpl_id.lower(),
                "title": title,
                "description": desc,
                "is_custom": False,
                "field_count": len(fields),
                "fields": fields,
                "docx_path": docx_p,
                "schema_path": schema_p,
            }
        )

    available.extend(list_custom_templates(custom_templates_dir))
    return available


def delete_custom_template(custom_templates_dir: Path | str, template_id_or_slug: str) -> None:
    """Delete a custom .docx template and its .schema.json from the workspace."""
    raw = str(template_id_or_slug or "").strip()
    if raw.upper() in TEMPLATE_FILES:
        raise ValueError("Template standar bawaan (SOP / SPK) tidak dapat dihapus.")

    slug = normalize_custom_template_slug(raw)
    base_dir = Path(custom_templates_dir).resolve()
    docx_p = (base_dir / f"{slug}.docx").resolve()
    schema_p = (base_dir / f"{slug}.schema.json").resolve()
    if not docx_p.is_relative_to(base_dir) or not schema_p.is_relative_to(base_dir):
        raise ValueError("Penghapusan template kustom ditolak oleh penjaga keamanan direktori.")

    if not docx_p.exists() and not schema_p.exists():
        raise FileNotFoundError(f"Template kustom '{slug}' tidak ditemukan.")

    for target in (docx_p, schema_p, docx_p.with_name(f"{docx_p.name}.bak"), schema_p.with_name(f"{schema_p.name}.bak")):
        if target.exists():
            target.unlink()


def validate_template_variables(
    docx_path: Path | str,
    schema_path: Path | str,
    template_id: str = "",
) -> TemplateValidationResult:
    """Verify DocxTemplate undeclared variables match the field names in .schema.json."""
    docx_p = Path(docx_path)
    schema_p = Path(schema_path)
    if not docx_p.exists():
        raise FileNotFoundError(f"File template DOCX tidak ditemukan: {docx_p}")

    schema = load_template_schema(schema_p)
    schema_fields = {str(field["name"]) for field in schema["fields"]}

    doc_tpl = DocxTemplate(str(docx_p))
    template_vars = set(doc_tpl.get_undeclared_template_variables())

    missing_in_schema = sorted(template_vars - schema_fields)
    missing_in_template = sorted(schema_fields - template_vars)
    is_valid = not missing_in_schema and not missing_in_template

    return TemplateValidationResult(
        template_id=template_id or str(schema.get("template_id", "")),
        docx_path=docx_p,
        schema_path=schema_p,
        is_valid=is_valid,
        template_variables=template_vars,
        schema_fields=schema_fields,
        missing_in_schema=missing_in_schema,
        missing_in_template=missing_in_template,
    )


def validate_all_templates(
    templates_dir: Path,
    custom_templates_dir: Path | None = None,
) -> list[TemplateValidationResult]:
    """Validate built-in SOP/SPK templates and (optionally) workspace custom templates."""
    results: list[TemplateValidationResult] = []
    for template_id in TEMPLATE_FILES:
        docx_path, schema_path = get_template_paths(template_id, templates_dir)
        results.append(validate_template_variables(docx_path, schema_path, template_id=template_id))

    for custom in list_custom_templates(custom_templates_dir):
        results.append(
            validate_template_variables(
                custom["docx_path"],
                custom["schema_path"],
                template_id=str(custom["template_id"]),
            )
        )
    return results


def validate_payload_against_schema(payload: Any, schema: dict[str, Any]) -> list[str]:
    """Validate a parsed AI JSON payload against template schema requirements."""
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["Payload JSON harus berupa objek JSON (`{...}`), bukan daftar atau tipe dasar."]

    for field in schema.get("fields", []):
        name = str(field["name"])
        label = str(field.get("label", name))
        required = bool(field.get("required", True))
        expected_type = str(field.get("type", "string"))

        if name not in payload:
            if required:
                errors.append(f"Field wajib '{name}' ({label}) tidak ditemukan di dalam payload JSON.")
            continue

        value = payload[name]
        if value is None:
            if required:
                errors.append(f"Field wajib '{name}' ({label}) bernilai null.")
            continue

        if expected_type == "string":
            if not isinstance(value, str):
                errors.append(f"Field '{name}' ({label}) harus berupa teks (string).")
            elif required and not value.strip():
                errors.append(f"Field wajib '{name}' ({label}) tidak boleh kosong.")
        elif expected_type == "object":
            if not isinstance(value, dict):
                errors.append(f"Field '{name}' ({label}) harus berupa objek JSON (`{{...}}`).")
                continue
            item_fields = [str(k) for k in field.get("item_fields", [])]
            for subkey in item_fields:
                if required and (
                    subkey not in value or not isinstance(value[subkey], str) or not value[subkey].strip()
                ):
                    errors.append(
                        f"Objek pada '{name}' ({label}) harus memiliki teks non-kosong untuk kunci '{subkey}'."
                    )
        elif expected_type == "array":
            if not isinstance(value, list):
                errors.append(f"Field '{name}' ({label}) harus berupa daftar (array).")
                continue
            if required and len(value) == 0:
                errors.append(f"Field wajib '{name}' ({label}) harus berisi minimal satu item.")
                continue

            item_type = str(field.get("item_type", "string"))
            item_fields = [str(k) for k in field.get("item_fields", [])]
            for idx, item in enumerate(value, start=1):
                if item_type == "object":
                    if not isinstance(item, dict):
                        errors.append(
                            f"Item ke-{idx} pada '{name}' harus berupa objek dengan kunci: {', '.join(item_fields)}."
                        )
                        continue
                    for subkey in item_fields:
                        if subkey not in item or not isinstance(item[subkey], str) or not item[subkey].strip():
                            errors.append(
                                f"Item ke-{idx} pada '{name}' harus memiliki teks non-kosong untuk kunci '{subkey}'."
                            )
                elif item_type == "string":
                    if not isinstance(item, str) or not item.strip():
                        errors.append(f"Item ke-{idx} pada '{name}' harus berupa teks non-kosong.")

    return errors


def _set_cell_text(cell: Any, text: str, bold: bool = False) -> None:
    cell.text = ""
    paragraph = cell.paragraphs[0]
    run = paragraph.add_run(text)
    run.bold = bold
    run.font.size = Pt(10)


def _create_base_document() -> Document:
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)
    return doc


def build_starter_custom_template_bytes() -> bytes:
    """Build an editable starter custom .docx template showcasing scalar and table-loop placeholders."""
    doc = _create_base_document()
    header_para = doc.sections[0].header.paragraphs[0]
    header_para.text = "KOP SURAT PERUSAHAAN ANDA — DRAF MEMO / BERITA ACARA KEPUTUSAN"

    doc.add_heading("NOTA KEPUTUSAN / BERITA ACARA EVALUASI", level=1)

    meta_table = doc.add_table(rows=5, cols=2)
    meta_table.style = "Table Grid"
    meta_rows = [
        ("Nomor Dokumen", "{{ nomor_dokumen }}"),
        ("Tanggal", "{{ tanggal_dokumen }}"),
        ("Kepada / Pihak Terkait", "{{ pihak_terkait }}"),
        ("Perihal", "{{ perihal }}"),
        ("Nilai / Dampak Biaya", "{{ nilai_terkait }}"),
    ]
    for row_idx, (label, placeholder) in enumerate(meta_rows):
        _set_cell_text(meta_table.rows[row_idx].cells[0], label, bold=True)
        _set_cell_text(meta_table.rows[row_idx].cells[1], placeholder)

    doc.add_heading("1. Latar Belakang & Ringkasan Evaluasi", level=2)
    doc.add_paragraph("{{ ringkasan_evaluasi }}")

    doc.add_heading("2. Rincian Temuan & Tindak Lanjut", level=2)
    tbl = doc.add_table(rows=4, cols=3)
    tbl.style = "Table Grid"
    _set_cell_text(tbl.rows[0].cells[0], "Aspek", bold=True)
    _set_cell_text(tbl.rows[0].cells[1], "Temuan / Bukti Data", bold=True)
    _set_cell_text(tbl.rows[0].cells[2], "Keputusan / Tindakan", bold=True)
    _set_cell_text(tbl.rows[1].cells[0], "{%tr for baris in daftar_tindak_lanjut %}")
    _set_cell_text(tbl.rows[2].cells[0], "{{ baris.aspek }}")
    _set_cell_text(tbl.rows[2].cells[1], "{{ baris.temuan }}")
    _set_cell_text(tbl.rows[2].cells[2], "{{ baris.tindakan }}")
    _set_cell_text(tbl.rows[3].cells[0], "{%tr endfor %}")

    doc.add_heading("3. Keputusan Akhir & Penutup", level=2)
    doc.add_paragraph("{{ keputusan_akhir }}")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_generic_sop_template(output_path: Path | str) -> Path:
    """Create the generic standard SOP DocxTemplate at output_path."""
    doc = _create_base_document()

    header = doc.sections[0].header
    header_para = header.paragraphs[0]
    header_para.text = "DRAF STANDAR OPERASIONAL PROSEDUR (SOP) — PERLU REVIEW MANUSIA"

    doc.add_heading("STANDAR OPERASIONAL PROSEDUR (SOP)", level=1)

    meta_table = doc.add_table(rows=5, cols=2)
    meta_table.style = "Table Grid"
    meta_rows = [
        ("Nomor Dokumen", "{{ nomor_dokumen }}"),
        ("Judul SOP", "{{ judul }}"),
        ("Versi", "{{ versi }}"),
        ("Tanggal Berlaku", "{{ tanggal_berlaku }}"),
        ("Departemen / Unit Terkait", "{{ departemen_terkait }}"),
    ]
    for row_idx, (label, placeholder) in enumerate(meta_rows):
        _set_cell_text(meta_table.rows[row_idx].cells[0], label, bold=True)
        _set_cell_text(meta_table.rows[row_idx].cells[1], placeholder)

    doc.add_heading("1. Tujuan", level=2)
    doc.add_paragraph("{{ tujuan }}")

    doc.add_heading("2. Ruang Lingkup", level=2)
    doc.add_paragraph("{{ ruang_lingkup }}")

    doc.add_heading("3. Definisi dan Istilah", level=2)
    doc.add_paragraph("{{ definisi_istilah }}")

    doc.add_heading("4. Prosedur / Langkah Kerja", level=2)
    proc_table = doc.add_table(rows=4, cols=3)
    proc_table.style = "Table Grid"
    _set_cell_text(proc_table.rows[0].cells[0], "Tahap", bold=True)
    _set_cell_text(proc_table.rows[0].cells[1], "Pelaksana", bold=True)
    _set_cell_text(proc_table.rows[0].cells[2], "Deskripsi Aktivitas", bold=True)
    _set_cell_text(proc_table.rows[1].cells[0], "{%tr for item in prosedur %}")
    _set_cell_text(proc_table.rows[2].cells[0], "{{ item.tahap }}")
    _set_cell_text(proc_table.rows[2].cells[1], "{{ item.pelaksana }}")
    _set_cell_text(proc_table.rows[2].cells[2], "{{ item.deskripsi }}")
    _set_cell_text(proc_table.rows[3].cells[0], "{%tr endfor %}")

    doc.add_heading("5. Referensi Dokumen Terkait", level=2)
    doc.add_paragraph("{{ referensi_terkait }}")

    doc.add_heading("6. Catatan Persetujuan", level=2)
    doc.add_paragraph("{{ catatan_persetujuan }}")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


def build_generic_spk_template(output_path: Path | str) -> Path:
    """Create the generic standard SPK DocxTemplate at output_path."""
    doc = _create_base_document()

    header = doc.sections[0].header
    header_para = header.paragraphs[0]
    header_para.text = "DRAF SURAT PERINTAH / PERJANJIAN KERJA (SPK) — PERLU REVIEW MANUSIA"

    doc.add_heading("SURAT PERINTAH / PERJANJIAN KERJA (SPK)", level=1)

    meta_table = doc.add_table(rows=4, cols=2)
    meta_table.style = "Table Grid"
    meta_rows = [
        ("Nomor SPK", "{{ nomor_dokumen }}"),
        ("Judul Pekerjaan", "{{ judul }}"),
        ("Tanggal Berlaku", "{{ tanggal_berlaku }}"),
        ("Jangka Waktu", "{{ jangka_waktu }}"),
    ]
    for row_idx, (label, placeholder) in enumerate(meta_rows):
        _set_cell_text(meta_table.rows[row_idx].cells[0], label, bold=True)
        _set_cell_text(meta_table.rows[row_idx].cells[1], placeholder)

    doc.add_heading("1. Para Pihak", level=2)
    doc.add_paragraph("Pihak Pertama: {{ pihak_pertama }}")
    doc.add_paragraph("Pihak Kedua: {{ pihak_kedua }}")

    doc.add_heading("2. Ruang Lingkup Pekerjaan", level=2)
    doc.add_paragraph("{{ ruang_lingkup_pekerjaan }}")

    doc.add_heading("3. Nilai Kontrak dan Ketentuan Pembayaran", level=2)
    doc.add_paragraph("Nilai Kontrak: {{ nilai_kontrak }}")
    doc.add_paragraph("Terbilang: {{ terbilang }}")
    doc.add_paragraph("Ketentuan Pembayaran:\n{{ ketentuan_pembayaran }}")

    doc.add_heading("4. Ketentuan Khusus dan Pasal Perjanjian", level=2)
    doc.add_paragraph("{%p for pasal in ketentuan_khusus %}")
    p_title = doc.add_paragraph()
    title_run = p_title.add_run("{{ pasal.judul_pasal }}")
    title_run.bold = True
    doc.add_paragraph("{{ pasal.isi_pasal }}")
    doc.add_paragraph("{%p endfor %}")

    doc.add_heading("5. Referensi Dokumen Terkait", level=2)
    doc.add_paragraph("{{ referensi_terkait }}")

    doc.add_heading("6. Penutup", level=2)
    doc.add_paragraph("{{ penutup }}")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


def generate_generic_templates(templates_dir: Path) -> tuple[Path, Path]:
    """Generate both generic SOP and SPK .docx templates."""
    sop_path = build_generic_sop_template(templates_dir / "template_sop.docx")
    spk_path = build_generic_spk_template(templates_dir / "template_spk.docx")
    return sop_path, spk_path
