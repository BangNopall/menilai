"""Pencarian PDF laporan yang aman untuk disajikan lewat web."""
from __future__ import annotations

from pathlib import Path

from menilai.ingest import pdf_konversi

ALASAN_HILANG = "PDF sumber tidak ditemukan; mungkin folder dipindahkan"
ALASAN_DOCX = "Laporan DOCX belum dikonversi ke PDF; jalankan penilaian dulu"
ALASAN_TIDAK_AMAN = "Berkas tidak dapat disajikan karena tidak aman"


def _aman(p: Path, akar: Path) -> bool:
    try:
        r = p.resolve()
        return r.is_file() and r.suffix.lower() == ".pdf" and r.is_relative_to(akar.resolve())
    except (OSError, RuntimeError, ValueError):
        return False


def cari_pdf(laporan: dict, batch: dict, kerja: Path) -> tuple[Path | None, str]:
    """(path, "") bila ada dan aman; (None, alasan) bila tidak."""
    nama = str(laporan.get("file") or "")
    if not nama or "\x00" in nama or "/" in nama or "\\" in nama or nama in (".", "..") or ".." in nama:
        return None, ALASAN_TIDAK_AMAN
    folder = str(batch.get("folder") or "")
    if not folder:
        return None, ALASAN_HILANG
    asal = Path(folder) / nama
    sufiks = Path(nama).suffix.lower()
    if sufiks == ".pdf":
        kandidat, akar, kosong = asal, Path(folder), ALASAN_HILANG
    elif sufiks == ".docx":
        kandidat, akar, kosong = pdf_konversi(asal, kerja), Path(kerja), ALASAN_DOCX
    else:
        return None, ALASAN_TIDAK_AMAN
    try:
        ada = kandidat.exists()
    except OSError:
        ada = False
    if not ada:
        return None, kosong
    if not _aman(kandidat, akar):
        return None, ALASAN_TIDAK_AMAN
    return kandidat.resolve(), ""


def berkas_pdf(laporan: dict, batch: dict, kerja: Path) -> Path | None:
    return cari_pdf(laporan, batch, kerja)[0]
