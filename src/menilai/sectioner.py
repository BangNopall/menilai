"""Sectioner: memetakan blok dokumen ke butir rubrik.

Strategi (spec 5.2):
- Heading bagian: "Tugas Praktikum", "Latihan Praktikum", "Soal Latihan" menentukan
  awalan id butir (huruf pertama id bagian rubrik, mis. t / l).
- Heading "Soal N" -> butir ``<awalan>N`` bila ada di rubrik (gaya Modul 2).
- Tanpa itu, baris bernomor "N." setelah "Jawab:" -> butir ``<awalan>N`` (gaya
  Modul 5). Nomor yang tidak ada di rubrik (langkah pendukung) tidak jadi butir;
  gambar di bawahnya dibawa maju ke butir terpetakan berikutnya dalam seksi yang sama.
- Gambar masuk ke butir yang heading-nya mendahului posisinya (urutan halaman, y0).
- Butir yang tidak ditemukan -> ``terpetakan=False`` dengan teks/gambar kosong
  (tidak pernah diam-diam bernilai nol).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from menilai.ingest import Dokumen
from menilai.rubrik import Rubrik

_RE_SOAL = re.compile(r"^Soal\s*(\d+)\b", re.I)
_RE_SOAL_LATIHAN = re.compile(r"^Soal\s+Latihan\b", re.I)
_RE_BAGIAN = re.compile(r"^(Latihan|Tugas)\s+Praktik(?:um)?\b", re.I)
_RE_NOMOR = re.compile(r"^(\d+)\s*[.)]")
_RE_JAWAB = re.compile(r"^Jawab\s*:?", re.I)
_RE_HEADER = re.compile(r"^Laporan\s+Praktikum\s+Modul\b", re.I)
_RE_HALAMAN = re.compile(r"^\d{1,3}$")


@dataclass
class JawabanButir:
    butir_id: str
    teks: str
    gambar: list[Path] = field(default_factory=list)
    terpetakan: bool = True


def _kosong(rubrik: Rubrik) -> dict[str, JawabanButir]:
    return {b.id: JawabanButir(b.id, "", [], False) for b in rubrik.semua_butir()}


def _awalan(rubrik: Rubrik) -> dict[str, str]:
    """kata kunci bagian ('latihan'/'tugas') -> awalan id butir."""
    hasil: dict[str, str] = {}
    for bag in rubrik.bagian:
        for kunci in ("latihan", "tugas"):
            if kunci in bag.id.lower() or kunci in bag.judul.lower():
                if bag.butir:
                    hasil.setdefault(kunci, re.match(r"[A-Za-z]+", bag.butir[0].id).group(0))
    return hasil


def _segment_heading(dok: Dokumen, rubrik: Rubrik) -> dict[str, JawabanButir]:
    ada = {b.id for b in rubrik.semua_butir()}
    awalan = _awalan(rubrik)
    hasil = _kosong(rubrik)
    teks: dict[str, list[str]] = {}
    gambar: dict[str, list[Path]] = {}

    prefix: str | None = None
    kunci: str | None = None     # butir aktif
    dari_soal = False            # kunci berasal dari heading "Soal N"
    wilayah_jawab = False        # sedang di area jawaban (setelah "Jawab:")
    tertunda: list[Path] = []    # gambar di bawah nomor tak terpetakan

    def mulai(k: str):
        nonlocal tertunda
        teks.setdefault(k, [])
        gambar.setdefault(k, [])
        if tertunda:
            gambar[k].extend(tertunda)
            tertunda = []

    for b in dok.blok:
        if b.jenis == "gambar":
            if prefix is None or b.gambar is None:
                continue
            if kunci is not None:
                gambar[kunci].append(b.gambar)
            else:
                tertunda.append(b.gambar)
            continue
        t = (b.teks or "").strip()
        if not t or _RE_HEADER.match(t) or _RE_HALAMAN.match(t):
            continue
        baris = t.splitlines()
        pertama = baris[0].strip()

        if _RE_SOAL_LATIHAN.match(pertama):
            prefix, kunci, dari_soal, wilayah_jawab, tertunda = awalan.get("latihan"), None, False, True, []
            continue
        m = _RE_BAGIAN.match(pertama)
        if m:
            prefix, kunci, dari_soal, wilayah_jawab, tertunda = awalan.get(m.group(1).lower()), None, False, False, []
            continue
        if prefix is None:
            continue
        m = _RE_SOAL.match(pertama)
        if m:
            k = f"{prefix}{int(m.group(1))}"
            kunci, dari_soal, wilayah_jawab, tertunda = (k if k in ada else None), k in ada, False, []
            if kunci:
                mulai(kunci)
            continue
        if _RE_JAWAB.match(pertama):
            wilayah_jawab = True
            sisa = "\n".join(baris[1:]).strip() if len(baris) > 1 else pertama[pertama.find(":") + 1:].strip()
            if sisa and kunci:
                teks[kunci].append(sisa)
            continue
        m = _RE_NOMOR.match(pertama)
        if m and wilayah_jawab and not dari_soal:
            k = f"{prefix}{int(m.group(1))}"
            kunci = k if k in ada else None
            if kunci:
                mulai(kunci)
                teks[kunci].append(t)
            continue
        if kunci and (wilayah_jawab or dari_soal):
            teks[kunci].append(t)

    for k, ts in teks.items():
        gs = gambar.get(k, [])
        if ts or gs:
            hasil[k] = JawabanButir(k, "\n".join(ts).strip(), gs, True)
    return hasil


def segment(
    dok: Dokumen,
    rubrik: Rubrik,
    fallback: Callable[[Dokumen, Rubrik], dict[str, JawabanButir]] | None = None,
) -> dict[str, JawabanButir]:
    hasil = _segment_heading(dok, rubrik)
    n_ok = sum(1 for j in hasil.values() if j.terpetakan)
    if fallback is not None and n_ok * 2 < len(hasil):
        alt = fallback(dok, rubrik)
        gabung = _kosong(rubrik)
        for k, j in alt.items():
            if k in gabung:
                gabung[k] = j
        return gabung
    return hasil
