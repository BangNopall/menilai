"""Heuristik lokal murni (spec 5.3): sinyal per butir, kemiripan, kelengkapan cover.

Semua fungsi deterministik dan tanpa I/O. ``kemiripan`` hanyalah sinyal, bukan vonis.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations

from menilai.ingest import Dokumen
from menilai.rubrik import Butir
from menilai.sectioner import JawabanButir

# Frasa stub dari "Format Laporan Praktikum PSO 26_27 - TEKKOM" (huruf kecil, spasi dinormalisasi).
FRASA_PLACEHOLDER: tuple[str, ...] = (
    "lampirkan screenshot beserta penjelasan anda di sini",
    "tuliskan jawaban/penjelasan anda di sini",
    "tulis tugas praktikum",
    "tulis langkah praktikum (jika ada)",
    "soal latihan",  # "Soal latihan N": nomor menyusul
)

UKURAN_SHINGLE = 5


def _norm(teks: str) -> str:
    return re.sub(r"\s+", " ", teks).strip().lower()


_RE_PLACEHOLDER = re.compile(
    "|".join(
        re.escape(f) + (r"(?:\s*\d+)?" if f == "soal latihan" else "")
        for f in sorted(FRASA_PLACEHOLDER, key=len, reverse=True)
    )
)


def hanya_placeholder(teks: str) -> bool:
    """True bila teks kosong atau sisanya hanya frasa stub template."""
    sisa = _RE_PLACEHOLDER.sub(" ", _norm(teks))
    return not re.search(r"\w", sisa)


@dataclass
class Sinyal:
    n_gambar: int
    placeholder: bool
    panjang_kata: int
    keyword_hit: list[str] = field(default_factory=list)


def hitung_sinyal(jawaban: JawabanButir, butir: Butir) -> Sinyal:
    norm = _norm(jawaban.teks)
    hit = [k for k in butir.keyword if _norm(k) and _norm(k) in norm]
    return Sinyal(
        n_gambar=len(jawaban.gambar),
        placeholder=hanya_placeholder(jawaban.teks) and not jawaban.gambar,  # screenshot saja = jawaban
        panjang_kata=len(norm.split()),
        keyword_hit=hit,
    )


def _shingles(teks: str) -> set[tuple[str, ...]]:
    kata = _norm(teks).split()
    if not kata:
        return set()
    if len(kata) < UKURAN_SHINGLE:
        return {tuple(kata)}
    return {tuple(kata[i:i + UKURAN_SHINGLE]) for i in range(len(kata) - UKURAN_SHINGLE + 1)}


def kemiripan(teks_per_nim: dict[str, str]) -> dict[tuple[str, str], float]:
    """Jaccard shingle 5 kata untuk tiap pasangan NIM (kunci terurut, sekali per pasangan)."""
    sh = {nim: _shingles(t) for nim, t in teks_per_nim.items()}
    hasil: dict[tuple[str, str], float] = {}
    for a, b in combinations(sorted(sh), 2):
        gabung = sh[a] | sh[b]
        hasil[(a, b)] = len(sh[a] & sh[b]) / len(gabung) if gabung else 0.0
    return hasil


def cover_lengkap(dok: Dokumen) -> bool:
    return bool(dok.nim) and bool(dok.nama)
