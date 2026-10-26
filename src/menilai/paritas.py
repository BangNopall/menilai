"""Registri paritas CLI -> web (spec 2026-10-25 §3) dan fungsi pemeriksanya.

``PETA`` memetakan nama perintah CLI ke pola path rute utama di aplikasi web (path persis seperti
terdaftar di FastAPI, tanpa penanda tipe ``:int``). ``METODE`` memuat metode HTTP yang diharapkan
untuk rute itu. Perintah CLI baru tanpa entri di sini membuat ``tests/test_paritas.py`` gagal.
"""
from __future__ import annotations

import re

import typer
import typer.main

PETA: dict[str, str] = {
    "grade": "/batch",
    "log": "/api/konsol/job/{job_id}/stream",
    "status": "/",
    "review": "/tinjau/{batch_id}",
    "export": "/ekspor/modul/{modul}.{fmt}",
    "calibrate": "/kalibrasi",
    "rubric check": "/rubrik",
    "doctor": "/sistem",
    # `serve` adalah proses host web itu sendiri, jadi tidak punya halaman: padanannya ialah
    # pengaturan (--timeout dapat ditimpa oleh pengaturan web di data/settings.json bila diisi; kosong = ikuti --timeout); --port tetap dari CLI.
    "serve": "/pengaturan",
}

METODE: dict[str, str] = {
    "grade": "POST", "log": "GET", "status": "GET", "review": "GET", "export": "GET",
    "calibrate": "GET", "rubric check": "GET", "doctor": "GET", "serve": "GET",
}

# Rute pendamping yang juga harus ada (validasi langsung rubrik, kalibrasi unggah, dst.).
PENDAMPING: list[tuple[str, str]] = [
    ("POST", "/api/rubrik/{modul}/validasi"),
    ("POST", "/kalibrasi"),
    ("POST", "/pengaturan"),
    ("GET", "/batch/{batch_id}/log"),
]


def nama_perintah(app: typer.Typer) -> set[str]:
    """Semua nama perintah (sub-grup dipisah spasi, mis. ``rubric check``), via click."""
    akar = typer.main.get_command(app)
    hasil: set[str] = set()

    def jalan(cmd, awalan: str) -> None:
        anak = getattr(cmd, "commands", None)
        if anak is None:
            hasil.add(awalan)
            return
        for nama in cmd.list_commands(None):
            jalan(cmd.get_command(None, nama), f"{awalan} {nama}".strip())

    jalan(akar, "")
    return hasil


def perintah_tanpa_padanan(app: typer.Typer, peta: dict[str, str] | None = None) -> list[str]:
    """Perintah CLI yang tidak punya entri di peta."""
    peta = PETA if peta is None else peta
    return sorted(nama_perintah(app) - set(peta))


def entri_yatim(app: typer.Typer, peta: dict[str, str] | None = None) -> list[str]:
    """Entri peta untuk perintah yang tidak ada lagi di CLI."""
    peta = PETA if peta is None else peta
    return sorted(set(peta) - nama_perintah(app))


def _norm(path: str) -> str:
    return re.sub(r"\{(\w+)(:[^}]*)?\}", r"{\1}", path)


def rute_terdaftar(app) -> set[tuple[str, str]]:
    """Himpunan (METODE, path) seluruh rute aplikasi, termasuk router yang di-include."""
    hasil: set[tuple[str, str]] = set()

    def jalan(routes) -> None:
        for r in routes:
            if hasattr(r, "original_router"):
                jalan(r.original_router.routes)
            elif hasattr(r, "routes") and not hasattr(r, "methods"):
                jalan(r.routes)
            elif getattr(r, "methods", None):
                for m in r.methods:
                    hasil.add((m, _norm(r.path)))

    jalan(app.routes)
    return hasil


def rute_hilang(app, peta: dict[str, str] | None = None) -> list[str]:
    peta = PETA if peta is None else peta
    ada = rute_terdaftar(app)
    for c in peta:
        assert c in METODE, f"perintah {c!r} ada di PETA tetapi tidak punya metode di METODE"
    hilang = [f"{c}: {METODE[c]} {p}" for c, p in peta.items() if (METODE[c], _norm(p)) not in ada]
    hilang += [f"{m} {p}" for m, p in PENDAMPING if (m, _norm(p)) not in ada]
    return hilang
