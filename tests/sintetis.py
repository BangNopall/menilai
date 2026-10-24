"""Pembuat PDF laporan sintetis untuk tes (tanpa data mahasiswa, tidak butuh tests/fixtures).

Diimpor dari tes sebagai ``from sintetis import ...`` (pytest menaruh folder tests/ di sys.path).
"""
from __future__ import annotations

from pathlib import Path

import pymupdf


def _gambar(page, y: float, warna: tuple[int, int, int]) -> None:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    pix.set_rect(pix.irect, warna)
    page.insert_image(pymupdf.Rect(72, y, 172, y + 100), pixmap=pix)


def _sampul(doc, modul: int | str, nim: str, nama: str) -> None:
    pg = doc.new_page()
    pg.insert_text((72, 100), f"Laporan Praktikum Modul {modul}", fontsize=14)
    pg.insert_text((72, 140), nim, fontsize=12)
    pg.insert_text((72, 160), nama, fontsize=12)


def _jawaban(i: int) -> str:
    return (f"Jawaban soal nomor {i}: skrip dijalankan di terminal lalu keluaran "
            f"diperiksa dan dijelaskan langkah demi langkah sesuai perintah soal {i}.")


def pdf_modul2(path: Path, nim: str = "255150301111009", nama: str = "Budi Test") -> Path:
    """Laporan Modul 2 lengkap: Tugas Praktikum Soal 1-8 (teks + 1 gambar tiap soal) dan
    Soal Latihan 1-3 (teks bernomor). Semua 11 butir rubrik modul02 terpetakan."""
    doc = pymupdf.open()
    _sampul(doc, 2, nim, nama)
    for i in range(1, 9):
        pg = doc.new_page()
        if i == 1:
            pg.insert_text((72, 60), "Tugas Praktikum", fontsize=13)
        pg.insert_text((72, 90), f"Soal {i}", fontsize=12)
        pg.insert_text((72, 115), "Jawab:", fontsize=11)
        pg.insert_text((72, 140), _jawaban(i), fontsize=9)
        _gambar(pg, 170, (20 * i, 200 - 20 * i, 90))
    pg = doc.new_page()
    pg.insert_text((72, 60), "Soal Latihan", fontsize=13)
    for j in range(1, 4):
        pg.insert_text((72, 70 + 60 * j), f"{j}. Pertanyaan latihan {j}?", fontsize=11)
        pg.insert_text((72, 90 + 60 * j), _jawaban(10 + j), fontsize=9)
    doc.save(path)
    doc.close()
    return Path(path)


def pdf_modul4(path: Path, nim: str = "255150301111009", nama: str = "Budi") -> Path:
    """Laporan Modul 4 gaya nyata: sub bab 4.4.x tanpa heading yang bisa dipetakan
    (l_mutex/l_join/l_condvar), Tugas Praktikum Soal 1-3 terpetakan."""
    doc = pymupdf.open()
    pg = doc.new_page()
    baris = ["Laporan Praktikum Modul 4", nim, nama, "Latihan Praktikum", "4.4.1 Mutex", "Jawab:",
             "hasil mutex ...", "4.4.2 Join", "Jawab: join", "4.4.3 Condition Variable", "Jawab: cv",
             "Tugas Praktikum", "Soal 1", "Jawab: t1 jawab", "Soal 2", "Jawab: t2 jawab",
             "Soal 3", "Jawab: t3 jawab"]
    y = 60
    for b in baris:
        pg.insert_text((72, y), b, fontsize=11)
        y += 22
    doc.save(path)
    doc.close()
    return Path(path)
