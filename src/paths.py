"""Path resolution, workspace/case isolation, working directory initialization, and atomic file writes."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR_ENV_VAR = "DOCSANITIZER_DATA_DIR"

DEFAULT_WORKSPACE_SLUG = "default"
DEFAULT_WORKSPACE_NAME = "Workspace Utama (Default)"
_WORKSPACE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")

DEFAULT_CUSTOM_TERMS: dict[str, Any] = {
    "version": 1,
    "terms": [],
    "ignore_terms": [],
}

TOKEN_CATEGORIES = (
    "ORG",
    "PERSON",
    "EMAIL",
    "PHONE",
    "NPWP",
    "NIK",
    "BANK_ACCT",
    "AMOUNT",
    "AMOUNT_WORDS",
    "DOC_REF",
    "DATE",
)


def default_mapping_data() -> dict[str, Any]:
    """Return an empty initial mapping structure."""
    return {
        "version": 1,
        "anchor_date": None,
        "counters": {category: 0 for category in TOKEN_CATEGORIES},
        "tokens": {},
    }


def normalize_workspace_slug(name_or_slug: str) -> str:
    """Normalize a user-provided case/workspace name into a safe filesystem slug."""
    raw = str(name_or_slug or "").strip()
    if not raw:
        raise ValueError("Nama atau kode workspace tidak boleh kosong.")
    if ".." in raw or "/" in raw or "\\" in raw:
        raise ValueError("Nama workspace mengandung karakter path yang tidak diizinkan.")

    lowered = raw.lower()
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", lowered)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-_")
    cleaned = cleaned[:48].rstrip("-_")
    if not cleaned or not _WORKSPACE_SLUG_RE.match(cleaned):
        raise ValueError(
            f"Nama workspace '{raw}' tidak valid. Gunakan huruf atau angka (contoh: 'Audit Logistik Q2')."
        )
    return cleaned


@dataclass(frozen=True)
class AppPaths:
    """Resolved application and operational data paths (scoped to an isolated workspace)."""

    app_root: Path
    data_root: Path
    templates_dir: Path
    inbox_dir: Path
    arsip_dir: Path
    config_dir: Path
    extracted_dir: Path
    staging_dir: Path
    output_dir: Path
    custom_terms_path: Path
    mapping_path: Path
    relasi_db_path: Path
    custom_terms_example_path: Path
    mapping_example_path: Path
    base_data_root: Path
    workspace_slug: str = DEFAULT_WORKSPACE_SLUG
    workspaces_root_dir: Path = APP_ROOT / "workspaces"
    workspaces_registry_path: Path = APP_ROOT / "config" / "workspaces.json"
    custom_templates_dir: Path = APP_ROOT / "config" / "custom_templates"


def get_data_root(data_dir: str | Path | None = None) -> Path:
    """Resolve the base operational data root, honoring DOCSANITIZER_DATA_DIR."""
    if data_dir is not None and str(data_dir).strip():
        return Path(data_dir).expanduser().resolve()
    env_dir = os.environ.get(DATA_DIR_ENV_VAR, "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return APP_ROOT


def build_paths(
    data_dir: str | Path | None = None,
    workspace: str | None = None,
) -> AppPaths:
    """Build all application and workspace-scoped operational paths without side effects."""
    base_root = get_data_root(data_dir)
    if workspace is None or not str(workspace).strip():
        slug = DEFAULT_WORKSPACE_SLUG
    else:
        slug = normalize_workspace_slug(str(workspace))

    workspaces_root = (base_root / "workspaces").resolve()
    if slug == DEFAULT_WORKSPACE_SLUG:
        ws_root = base_root
    else:
        ws_root = (workspaces_root / slug).resolve()
        if not ws_root.is_relative_to(workspaces_root):
            raise ValueError(f"Lokasi workspace '{slug}' berada di luar direktori workspaces yang diizinkan.")

    config_dir = ws_root / "config"
    return AppPaths(
        app_root=APP_ROOT,
        data_root=ws_root,
        templates_dir=APP_ROOT / "templates",
        inbox_dir=ws_root / "inbox",
        arsip_dir=ws_root / "arsip",
        config_dir=config_dir,
        extracted_dir=config_dir / "extracted",
        staging_dir=ws_root / "staging",
        output_dir=ws_root / "output",
        custom_terms_path=config_dir / "custom_terms.json",
        mapping_path=config_dir / "mapping.json",
        relasi_db_path=config_dir / "relasi.db",
        custom_terms_example_path=APP_ROOT / "config" / "custom_terms.example.json",
        mapping_example_path=APP_ROOT / "config" / "mapping.example.json",
        base_data_root=base_root,
        workspace_slug=slug,
        workspaces_root_dir=workspaces_root,
        workspaces_registry_path=base_root / "config" / "workspaces.json",
        custom_templates_dir=config_dir / "custom_templates",
    )


def backup_path_for(target: Path) -> Path:
    """Return the .bak sibling path for a target file."""
    return target.with_name(f"{target.name}.bak")


def _write_temp_and_replace(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent),
        prefix=f".{target.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def atomic_write_bytes(target: Path | str, data: bytes, create_backup: bool = True) -> Path:
    """Atomically write bytes to target using a temp file, os.replace, and optional .bak."""
    target_path = Path(target)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    if create_backup and target_path.exists():
        bak_path = backup_path_for(target_path)
        _write_temp_and_replace(bak_path, target_path.read_bytes())

    _write_temp_and_replace(target_path, data)
    return target_path


def atomic_write_text(
    target: Path | str,
    content: str,
    encoding: str = "utf-8",
    create_backup: bool = True,
) -> Path:
    """Atomically write UTF-8 text to target with optional .bak backup."""
    return atomic_write_bytes(
        target,
        content.encode(encoding),
        create_backup=create_backup,
    )


def atomic_write_json(
    target: Path | str,
    payload: Any,
    create_backup: bool = True,
) -> Path:
    """Atomically serialize JSON to target with optional .bak backup."""
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    return atomic_write_text(target, serialized, create_backup=create_backup)


def ensure_data_dirs(paths: AppPaths) -> AppPaths:
    """Create operational directories and default config files if absent."""
    for directory in (
        paths.inbox_dir,
        paths.arsip_dir,
        paths.config_dir,
        paths.extracted_dir,
        paths.custom_templates_dir,
        paths.staging_dir,
        paths.output_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    if not paths.custom_terms_path.exists():
        atomic_write_json(
            paths.custom_terms_path,
            DEFAULT_CUSTOM_TERMS,
            create_backup=False,
        )
    if not paths.mapping_path.exists():
        atomic_write_json(
            paths.mapping_path,
            default_mapping_data(),
            create_backup=False,
        )
    return paths


def get_paths(
    data_dir: str | Path | None = None,
    init: bool = True,
    workspace: str | None = None,
) -> AppPaths:
    """Resolve and optionally initialize all application and workspace-scoped data paths."""
    paths = build_paths(data_dir=data_dir, workspace=workspace)
    if init:
        ensure_data_dirs(paths)
    return paths


def _default_workspace_entry() -> dict[str, str]:
    return {
        "slug": DEFAULT_WORKSPACE_SLUG,
        "name": DEFAULT_WORKSPACE_NAME,
        "description": "Ruang kerja utama bawaan aplikasi",
        "created_at": "",
    }


def load_workspaces_registry(data_dir: str | Path | None = None) -> dict[str, Any]:
    """Load the workspace registry from <base_data_root>/config/workspaces.json (or return default)."""
    base_paths = build_paths(data_dir=data_dir, workspace=DEFAULT_WORKSPACE_SLUG)
    reg_path = base_paths.workspaces_registry_path

    raw_data: dict[str, Any] = {}
    if reg_path.exists():
        try:
            loaded = json.loads(reg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw_data = loaded
        except (OSError, json.JSONDecodeError):
            raw_data = {}

    entries_by_slug: dict[str, dict[str, str]] = {
        DEFAULT_WORKSPACE_SLUG: _default_workspace_entry(),
    }
    raw_list = raw_data.get("workspaces", [])
    if isinstance(raw_list, list):
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            raw_slug = str(item.get("slug") or "").strip()
            if not raw_slug:
                continue
            try:
                slug = normalize_workspace_slug(raw_slug)
            except ValueError:
                continue
            if slug == DEFAULT_WORKSPACE_SLUG:
                entries_by_slug[DEFAULT_WORKSPACE_SLUG] = {
                    "slug": DEFAULT_WORKSPACE_SLUG,
                    "name": str(item.get("name") or DEFAULT_WORKSPACE_NAME).strip() or DEFAULT_WORKSPACE_NAME,
                    "description": str(item.get("description") or "Ruang kerja utama bawaan aplikasi").strip(),
                    "created_at": str(item.get("created_at") or ""),
                }
                continue
            ws_dir = base_paths.workspaces_root_dir / slug
            if ws_dir.exists() and ws_dir.is_dir():
                entries_by_slug[slug] = {
                    "slug": slug,
                    "name": str(item.get("name") or slug).strip() or slug,
                    "description": str(item.get("description") or "").strip(),
                    "created_at": str(item.get("created_at") or ""),
                }

    # Auto-discover valid workspace folders on disk that are not yet in workspaces.json
    if base_paths.workspaces_root_dir.exists():
        for child in sorted(base_paths.workspaces_root_dir.iterdir()):
            if not child.is_dir():
                continue
            try:
                slug = normalize_workspace_slug(child.name)
            except ValueError:
                continue
            if slug != child.name or slug == DEFAULT_WORKSPACE_SLUG or slug in entries_by_slug:
                continue
            entries_by_slug[slug] = {
                "slug": slug,
                "name": slug.replace("-", " ").replace("_", " ").title(),
                "description": "Workspace terdeteksi dari direktori lokal",
                "created_at": "",
            }

    active_raw = str(raw_data.get("active_workspace") or DEFAULT_WORKSPACE_SLUG).strip()
    try:
        active_slug = normalize_workspace_slug(active_raw)
    except ValueError:
        active_slug = DEFAULT_WORKSPACE_SLUG
    if active_slug not in entries_by_slug:
        active_slug = DEFAULT_WORKSPACE_SLUG

    ordered = [entries_by_slug[DEFAULT_WORKSPACE_SLUG]] + [
        entry for s, entry in entries_by_slug.items() if s != DEFAULT_WORKSPACE_SLUG
    ]
    return {
        "version": 1,
        "active_workspace": active_slug,
        "workspaces": ordered,
    }


def list_workspaces(data_dir: str | Path | None = None) -> list[dict[str, Any]]:
    """Return all available workspaces, always starting with 'default'."""
    registry = load_workspaces_registry(data_dir=data_dir)
    return list(registry["workspaces"])


def get_active_workspace_slug(data_dir: str | Path | None = None) -> str:
    """Return the persisted active workspace slug (falls back to 'default')."""
    registry = load_workspaces_registry(data_dir=data_dir)
    return str(registry["active_workspace"])


def set_active_workspace_slug(slug: str, data_dir: str | Path | None = None) -> str:
    """Set and persist the active workspace slug in workspaces.json."""
    norm_slug = normalize_workspace_slug(slug)
    registry = load_workspaces_registry(data_dir=data_dir)
    known_slugs = {str(w["slug"]) for w in registry["workspaces"]}
    if norm_slug not in known_slugs:
        raise ValueError(f"Workspace '{norm_slug}' tidak ditemukan.")

    registry["active_workspace"] = norm_slug
    base_paths = build_paths(data_dir=data_dir, workspace=DEFAULT_WORKSPACE_SLUG)
    atomic_write_json(
        base_paths.workspaces_registry_path,
        registry,
        create_backup=base_paths.workspaces_registry_path.exists(),
    )
    return norm_slug


def create_workspace(
    name: str,
    *,
    description: str = "",
    copy_from_slug: str | None = None,
    copy_custom_terms: bool = True,
    copy_custom_templates: bool = True,
    set_active: bool = True,
    data_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Create a new isolated workspace/case directory without leaking mapping.json or raw documents."""
    display_name = str(name or "").strip()
    if not display_name:
        raise ValueError("Nama workspace/kasus baru wajib diisi.")

    slug = normalize_workspace_slug(display_name)
    if slug == DEFAULT_WORKSPACE_SLUG:
        raise ValueError("Nama 'default' dicadangkan untuk Workspace Utama.")

    registry = load_workspaces_registry(data_dir=data_dir)
    known_slugs = {str(w["slug"]) for w in registry["workspaces"]}
    ws_paths = build_paths(data_dir=data_dir, workspace=slug)
    if slug in known_slugs or ws_paths.data_root.exists():
        raise ValueError(f"Workspace dengan kode '{slug}' sudah ada. Gunakan nama kasus yang berbeda.")

    ensure_data_dirs(ws_paths)

    if copy_from_slug is not None and str(copy_from_slug).strip():
        src_slug = normalize_workspace_slug(str(copy_from_slug))
        if src_slug not in known_slugs:
            raise ValueError(f"Workspace sumber '{src_slug}' tidak ditemukan.")
        src_paths = build_paths(data_dir=data_dir, workspace=src_slug)

        if copy_custom_terms and src_paths.custom_terms_path.exists():
            atomic_write_bytes(
                ws_paths.custom_terms_path,
                src_paths.custom_terms_path.read_bytes(),
                create_backup=False,
            )

        if copy_custom_templates and src_paths.custom_templates_dir.exists():
            ws_paths.custom_templates_dir.mkdir(parents=True, exist_ok=True)
            for item in sorted(src_paths.custom_templates_dir.iterdir()):
                if item.is_file() and (
                    item.name.endswith(".docx") or item.name.endswith(".schema.json")
                ):
                    atomic_write_bytes(
                        ws_paths.custom_templates_dir / item.name,
                        item.read_bytes(),
                        create_backup=False,
                    )

    new_entry = {
        "slug": slug,
        "name": display_name,
        "description": str(description or "").strip(),
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    registry["workspaces"].append(new_entry)
    if set_active:
        registry["active_workspace"] = slug

    base_paths = build_paths(data_dir=data_dir, workspace=DEFAULT_WORKSPACE_SLUG)
    atomic_write_json(
        base_paths.workspaces_registry_path,
        registry,
        create_backup=base_paths.workspaces_registry_path.exists(),
    )
    return new_entry


def delete_workspace(slug: str, *, data_dir: str | Path | None = None) -> None:
    """Delete a non-default isolated workspace directory and update workspaces.json."""
    norm_slug = normalize_workspace_slug(slug)
    if norm_slug == DEFAULT_WORKSPACE_SLUG:
        raise ValueError("Workspace Utama ('default') dilindungi dan tidak dapat dihapus.")

    base_paths = build_paths(data_dir=data_dir, workspace=DEFAULT_WORKSPACE_SLUG)
    ws_paths = build_paths(data_dir=data_dir, workspace=norm_slug)
    workspaces_root = base_paths.workspaces_root_dir.resolve()
    target_dir = ws_paths.data_root.resolve()

    if not target_dir.is_relative_to(workspaces_root) or target_dir == workspaces_root:
        raise ValueError("Penghapusan workspace ditolak oleh penjaga keamanan direktori.")

    registry = load_workspaces_registry(data_dir=data_dir)
    existed_in_reg = any(str(w["slug"]) == norm_slug for w in registry["workspaces"])
    if not existed_in_reg and not target_dir.exists():
        raise ValueError(f"Workspace '{norm_slug}' tidak ditemukan.")

    if target_dir.exists():
        shutil.rmtree(target_dir)

    registry["workspaces"] = [w for w in registry["workspaces"] if str(w["slug"]) != norm_slug]
    if registry.get("active_workspace") == norm_slug:
        registry["active_workspace"] = DEFAULT_WORKSPACE_SLUG

    atomic_write_json(
        base_paths.workspaces_registry_path,
        registry,
        create_backup=base_paths.workspaces_registry_path.exists(),
    )


def is_cloud_synced_path(path: Path) -> bool:
    """Heuristic check for common cloud-sync folders such as OneDrive or Google Drive."""
    normalized = str(path.resolve()).lower()
    markers = ("onedrive", "google drive", "googledrive", "dropbox", "icloud")
    return any(marker in normalized for marker in markers)
