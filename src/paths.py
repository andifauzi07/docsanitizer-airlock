"""Path resolution, working directory initialization, and atomic file writes."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR_ENV_VAR = "DOCSANITIZER_DATA_DIR"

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


@dataclass(frozen=True)
class AppPaths:
    """Resolved application and operational data paths."""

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


def get_data_root(data_dir: str | Path | None = None) -> Path:
    """Resolve the operational data root, honoring DOCSANITIZER_DATA_DIR."""
    if data_dir is not None and str(data_dir).strip():
        return Path(data_dir).expanduser().resolve()
    env_dir = os.environ.get(DATA_DIR_ENV_VAR, "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return APP_ROOT


def build_paths(data_dir: str | Path | None = None) -> AppPaths:
    """Build all application and operational paths without side effects."""
    data_root = get_data_root(data_dir)
    config_dir = data_root / "config"
    return AppPaths(
        app_root=APP_ROOT,
        data_root=data_root,
        templates_dir=APP_ROOT / "templates",
        inbox_dir=data_root / "inbox",
        arsip_dir=data_root / "arsip",
        config_dir=config_dir,
        extracted_dir=config_dir / "extracted",
        staging_dir=data_root / "staging",
        output_dir=data_root / "output",
        custom_terms_path=config_dir / "custom_terms.json",
        mapping_path=config_dir / "mapping.json",
        relasi_db_path=config_dir / "relasi.db",
        custom_terms_example_path=APP_ROOT / "config" / "custom_terms.example.json",
        mapping_example_path=APP_ROOT / "config" / "mapping.example.json",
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


def get_paths(data_dir: str | Path | None = None, init: bool = True) -> AppPaths:
    """Resolve and optionally initialize all application and data paths."""
    paths = build_paths(data_dir=data_dir)
    if init:
        ensure_data_dirs(paths)
    return paths


def is_cloud_synced_path(path: Path) -> bool:
    """Heuristic check for common cloud-sync folders such as OneDrive or Google Drive."""
    normalized = str(path.resolve()).lower()
    markers = ("onedrive", "google drive", "googledrive", "dropbox", "icloud")
    return any(marker in normalized for marker in markers)
