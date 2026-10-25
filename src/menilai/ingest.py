"""Ingest laporan PDF/DOCX menjadi urutan blok teks dan gambar."""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import pymupdf

_ROMAWI = {"I": 1, "V": 5, "X": 10}
_RE_MODUL = re.compile(r"laporan\s+praktikum\s+modul\s+([0-9]+|[IVX]+)\b", re.I)
_RE_NIM_FILE = re.compile(r"^(\d{15})(?!\d)")
_RE_NIM_TEKS = re.compile(r"^\s*(\d{15})\s*$")


class GagalIngest(Exception):
    def __init__(self, alasan: str):
        super().__init__(alasan)
        self.alasan = alasan


@dataclass
class Blok:
    jenis: Literal["teks", "gambar"]
    halaman: int
    y0: float
    y1: float
    teks: str | None = None
    gambar: Path | None = None


@dataclass
class Dokumen:
    path: Path
    nim: str | None
    nama: str | None
    modul: int | None
    blok: list[Blok] = field(default_factory=list)
    peringatan: list[str] = field(default_factory=list)


def parse_nim(filename: str) -> str | None:
    m = _RE_NIM_FILE.match(Path(filename).name)
    return m.group(1) if m else None


def _romawi(s: str) -> int | None:
    total = 0
    nilai = [_ROMAWI[c] for c in s.upper()]
    for i, v in enumerate(nilai):
        total += -v if i + 1 < len(nilai) and v < nilai[i + 1] else v
    return total or None


def deteksi_modul(teks: str) -> int | None:
    m = _RE_MODUL.search(teks)
    if not m:
        return None
    tok = m.group(1)
    return int(tok) if tok.isdigit() else _romawi(tok)


def _slug(nama: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", nama).strip("-")
    return s or "dokumen"


def _dir_unik(path: Path) -> str:
    h = hashlib.sha1(str(Path(path).resolve()).encode("utf-8", "surrogateescape")).hexdigest()[:8]
    return f"{_slug(path.name)}-{h}"


def pdf_konversi(path: Path, kerja: Path) -> Path:
    """Lokasi PDF hasil konversi DOCX (dipakai ingest_docx dan penyaji dokumen web)."""
    path = Path(path)
    return Path(kerja) / ("docx-" + _dir_unik(path)) / f"{_slug(path.stem)}.pdf"


def _nama_dari_cover(teks_cover: str) -> tuple[str | None, str | None]:
    baris = [b.strip() for b in teks_cover.splitlines()]
    for i, b in enumerate(baris):
        m = _RE_NIM_TEKS.match(b)
        if m:
            for nxt in baris[i + 1:]:
                if nxt:
                    return m.group(1), nxt
            return m.group(1), None
    return None, None


def ingest_pdf(path: Path, kerja: Path) -> Dokumen:
    path = Path(path)
    try:
        doc = pymupdf.open(path)
    except Exception as e:  # file bukan PDF / korup
        raise GagalIngest(f"PDF tidak bisa dibuka: {e}") from e
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise GagalIngest("PDF terenkripsi (butuh sandi); ekspor ulang tanpa sandi")
        if doc.page_count == 0:
            raise GagalIngest("PDF kosong (0 halaman)")
        out = Path(kerja) / _dir_unik(path)
        out.mkdir(parents=True, exist_ok=True)
        blok: list[Blok] = []
        ada_teks = False
        peringatan: list[str] = []
        teks_hal: list[str] = []
        try:
            for hal, page in enumerate(doc, start=1):
                teks_hal.append(page.get_text())
                n_gbr = 0
                for b in page.get_text("dict")["blocks"]:
                    y0, y1 = b["bbox"][1], b["bbox"][3]
                    if b["type"] == 0:
                        t = "\n".join(
                            "".join(s["text"] for s in ln["spans"]) for ln in b["lines"]
                        ).strip()
                        if t:
                            ada_teks = True
                            blok.append(Blok("teks", hal, y0, y1, teks=t))
                    elif b["type"] == 1:
                        n_gbr += 1
                        f = out / f"h{hal:03d}-g{n_gbr:02d}.png"
                        try:
                            pix = pymupdf.Pixmap(b["image"])
                            if pix.alpha or (pix.colorspace and pix.colorspace.n > 3):
                                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                            pix.save(f)
                        except Exception:
                            peringatan.append(f"gambar h{hal:03d} tidak bisa didekode")
                            continue
                        blok.append(Blok("gambar", hal, y0, y1, gambar=f))
        except GagalIngest:
            raise
        except Exception as e:
            raise GagalIngest(f"PDF korup saat dibaca: {e}") from e
        if not ada_teks:
            raise GagalIngest("PDF tanpa teks (scan?)")
        blok.sort(key=lambda b: (b.halaman, b.y0))
        cover = teks_hal[0] if teks_hal else ""
        nim_cover, nama = _nama_dari_cover(cover)
        modul = deteksi_modul(cover) or deteksi_modul("\n".join(teks_hal))
        return Dokumen(path, parse_nim(path.name) or nim_cover, nama, modul, blok, peringatan)
    finally:
        doc.close()


def ingest_docx(path: Path, kerja: Path) -> Dokumen:
    path = Path(path)
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise GagalIngest(
            "LibreOffice (soffice) tidak ditemukan; ekspor laporan ke PDF dari Word "
            "lalu unggah PDF-nya"
        )
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        try:
            r = subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp_p), str(path)],
                capture_output=True, text=True, timeout=180,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise GagalIngest(f"Konversi DOCX gagal ({e}); ekspor ke PDF secara manual") from e
        hasil = list(tmp_p.glob("*.pdf"))
        if r.returncode != 0 or not hasil:
            raise GagalIngest("Konversi DOCX ke PDF gagal; ekspor ke PDF secara manual")
        kerja_p = Path(kerja)
        pdf = pdf_konversi(path, kerja_p)
        konv = pdf.parent
        konv.mkdir(parents=True, exist_ok=True)
        shutil.copy(hasil[0], pdf)
    d = ingest_pdf(pdf, konv)
    d.path = path
    d.nim = parse_nim(path.name) or d.nim
    return d
