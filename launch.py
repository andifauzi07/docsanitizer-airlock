"""Plug-and-play zero-CLI self-bootstrapping desktop launcher for DocSanitizer Airlock."""

from __future__ import annotations

import argparse
import hashlib
import os
import socket
import subprocess
import sys
import time
import urllib.request
import venv
import webbrowser
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
APP_FILE = APP_DIR / "app.py"
REQ_FILE = APP_DIR / "requirements.txt"
VENV_DIR = APP_DIR / ".venv"
STAMP_FILE = VENV_DIR / ".requirements.sha256"
MIN_PYTHON = (3, 11)


def _venv_python_path(venv_dir: Path = VENV_DIR) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _compute_requirements_hash(req_file: Path = REQ_FILE) -> str:
    if not req_file.exists():
        return "no-requirements"
    return hashlib.sha256(req_file.read_bytes()).hexdigest()


def _check_python_version() -> bool:
    if sys.version_info < MIN_PYTHON:
        cur = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        print(
            f"[ERROR] Versi Python saat ini ({cur}) terlalu lama. "
            "DocSanitizer Airlock membutuhkan Python 3.11 atau lebih baru."
        )
        print("Silakan unduh Python terbaru dari https://www.python.org/downloads/ (centang 'Add Python to PATH').")
        return False
    return True


def _verify_runtime_imports(python_exe: Path) -> bool:
    probe = (
        "import streamlit, pymupdf, docx, docxtpl, openpyxl; "
        "from src.paths import get_paths; "
        "from src.template_schema import generate_generic_templates, TEMPLATE_FILES; "
        "p = get_paths(init=True); "
        "missing = any(not (p.templates_dir / d).exists() for d, _ in TEMPLATE_FILES.values()); "
        "generate_generic_templates(p.templates_dir) if missing else None"
    )
    res = subprocess.run(
        [str(python_exe), "-c", probe],
        cwd=str(APP_DIR),
        capture_output=True,
        text=True,
    )
    return res.returncode == 0


def ensure_environment_ready(*, force_reinstall: bool = False) -> Path:
    """Ensure local .venv (or active virtual environment) has all dependencies ready."""
    venv_py = _venv_python_path(VENV_DIR)
    expected_hash = _compute_requirements_hash(REQ_FILE)
    current_hash = STAMP_FILE.read_text(encoding="utf-8").strip() if STAMP_FILE.exists() else ""

    # Fast path 1: local .venv already bootstrapped and matches requirements.txt
    if venv_py.exists() and not force_reinstall and current_hash == expected_hash:
        if _verify_runtime_imports(venv_py):
            return venv_py

    # Fast path 2: already running inside an activated external virtual environment with all packages ready
    current_py = Path(sys.executable)
    if not venv_py.exists() and not force_reinstall and sys.prefix != sys.base_prefix:
        if _verify_runtime_imports(current_py):
            return current_py

    if not venv_py.exists():
        print("[1/3] Menyiapkan lingkungan aplikasi lokal (.venv) untuk pertama kali...")
        builder = venv.EnvBuilder(with_pip=True)
        builder.create(str(VENV_DIR))

    if force_reinstall or current_hash != expected_hash or not _verify_runtime_imports(venv_py):
        print("[2/3] Memasang komponen aplikasi secara otomatis (hanya diperlukan pada pembukaan pertama)...")
        subprocess.run(
            [str(venv_py), "-m", "pip", "install", "--disable-pip-version-check", "--quiet", "--upgrade", "pip"],
            cwd=str(APP_DIR),
            check=False,
        )
        install_cmd = [
            str(venv_py),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "-r",
            str(REQ_FILE),
        ]
        subprocess.run(install_cmd, cwd=str(APP_DIR), check=True)

        print("[3/3] Memverifikasi kesiapan modul dan ruang kerja lokal...")
        if not _verify_runtime_imports(venv_py):
            raise RuntimeError("Verifikasi komponen pasca-instalasi gagal. Periksa koneksi internet untuk unduhan awal pip.")
        STAMP_FILE.write_text(expected_hash + "\n", encoding="utf-8")

    return venv_py


def _find_free_port(preferred: int = 8501) -> int:
    for port in range(preferred, preferred + 25):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


def _wait_for_server(url: str, timeout_seconds: float = 25.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status < 500:
                    return True
        except Exception:
            time.sleep(0.4)
    return False


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Peluncur Plug-and-Play DocSanitizer Airlock")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verifikasi kesiapan Python, .venv, dependensi, dan template tanpa membuka browser.",
    )
    parser.add_argument(
        "--bootstrap-only",
        action="store_true",
        help="Siapkan .venv dan pasang seluruh dependensi lalu keluar.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8501,
        help="Port awal lokal yang dicoba (default: 8501).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Jalankan server lokal tanpa membuka tab browser otomatis.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)

    if not _check_python_version():
        return 2
    if not APP_FILE.exists():
        print(f"[ERROR] File aplikasi tidak ditemukan: {APP_FILE}")
        return 1

    try:
        venv_py = ensure_environment_ready()
    except Exception as exc:
        print(f"[ERROR] Gagal menyiapkan lingkungan aplikasi otomatis: {exc}")
        return 1

    if args.check or args.bootstrap_only:
        print(f"[OK] DocSanitizer Airlock siap dijalankan menggunakan: {venv_py}")
        return 0

    port = _find_free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    cmd = [
        str(venv_py),
        "-m",
        "streamlit",
        "run",
        str(APP_FILE),
        "--server.address=127.0.0.1",
        f"--server.port={port}",
        "--server.headless=true",
        "--browser.gatherUsageStats=false",
    ]

    print("==================================================")
    print("  DocSanitizer Airlock — Managerial Data Airlock")
    print(f"  Alamat Lokal : {url}")
    print("  Mode Privasi : 100% Lokal (127.0.0.1)")
    print("  (Tekan Ctrl+C atau tutup jendela untuk berhenti)")
    print("==================================================")

    process = subprocess.Popen(cmd, cwd=str(APP_DIR))
    try:
        _wait_for_server(url)
        if not args.no_browser:
            webbrowser.open(url)
        return process.wait()
    except KeyboardInterrupt:
        process.terminate()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
