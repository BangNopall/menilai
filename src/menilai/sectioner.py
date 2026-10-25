"""Sectioner: memetakan blok dokumen ke butir rubrik.

Strategi (spec 5.2):
- Heading bagian: "Tugas Praktik(um)", "Latihan Praktik(um)", "Soal Latihan" menentukan
  awalan id butir (huruf pertama id bagian rubrik, mis. t / l). Heading dicocokkan ke
  bagian rubrik lewat ``judul`` bagian ("Latihan Praktik" hanya ke bagian berjudul
  "Latihan Praktik...", dst.). Heading tanpa bagian yang cocok -> isi seksinya dibuang
  (tidak pernah dilekatkan ke bagian lain).
- Semua baris blok diperiksa: heading di tengah blok (mis. "Jawab:Soal Latihan" atau
  "isi\nSoal Latihan") memecah blok. Di luar baris pertama, hanya baris pendek yang
  dianggap heading.
- Heading "Soal N" -> butir ``<awalan>N`` bila ada di rubrik (gaya Modul 2).
- Tanpa itu, baris bernomor "N." setelah "Jawab:" -> butir ``<awalan>N`` (gaya
  Modul 5). Nomor yang tidak ada di rubrik (langkah pendukung) tidak jadi butir;
  gambar di bawahnya dibawa maju ke butir terpetakan berikutnya dalam seksi yang sama.
  Aturan ini disengaja (diputuskan): di Modul 5 langkah 1-6 Latihan semuanya bukti
  praktik dan kriteria l7 memuatnya, jadi semua gambar langkah tak terpetakan dibawa maju.
  Gambar tertunda saat seksi/"Soal N" ditutup dilekatkan ke butir terpetakan terakhir
  seksi itu (bukan dibuang).
- Teks di bawah "Soal N" sebelum "Jawab:" (soal/instruksi yang diulang) bukan jawaban bila
  butir itu memuat penanda "Jawab"; tanpa penanda (Modul 2) seluruh teks dipakai.
- Blok angka-saja dibuang hanya bila nomor halaman (== halaman) di pita atas/bawah halaman.
- Gambar masuk ke butir yang heading-nya mendahului posisinya (urutan halaman, y0).
- Butir yang tidak ditemukan -> ``terpetakan=False`` dengan teks/gambar kosong
  (tidak pernah diam-diam bernilai nol).
- Fallback (segmentasi agy) dipanggil bila ADA butir tak terpetakan; hasilnya hanya mengisi
  butir yang tak terpetakan (butir hasil heading dipertahankan) dengan ``sumber="agy"``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from menilai.ingest import Dokumen
from menilai.rubrik import Rubrik

_RE_SOAL = re.compile(r"^Soal\s*(\d+)\b", re.I)
_RE_SOAL_LATIHAN = re.compile(r"^Soal\s+Latihan\b", re.I)
_RE_BAGIAN = re.compile(r"^(Latihan|Tugas)\s+Praktik(?:um)?\b", re.I)
_RE_NOMOR = re.compile(r"^(\d+)\s*[.)]")
_RE_JAWAB = re.compile(r"^Jawab\b\s*:?", re.I)
_RE_HEADER = re.compile(r"^Laporan\s+Praktikum\s+Modul\b", re.I)
_RE_HALAMAN = re.compile(r"^\d{1,3}$")
_PITA = 0.08
_MAKS_HEADING_DALAM = 40   # panjang maks baris heading di luar baris pertama blok


@dataclass
class JawabanButir:
    butir_id: str
    teks: str
    gambar: list[Path] = field(default_factory=list)
    terpetakan: bool = True
    sumber: str = "heading"   # "heading" | "agy" (dipetakan oleh fallback segmentasi agy)
    halaman: int | None = None   # halaman blok teks/gambar pertama pada butir (untuk penampil PDF)


def jawaban_dari_peta(dok: Dokumen, rubrik: Rubrik,
                      peta: dict[str, list[int]]) -> dict[str, JawabanButir]:
    """Bangun jawaban per butir dari pemetaan butir -> indeks blok (hasil segmentasi agy)."""
    hasil: dict[str, JawabanButir] = {}
    for b in rubrik.semua_butir():
        teks: list[str] = []
        gambar: list[Path] = []
        hal: int | None = None
        for i in peta.get(b.id, []):
            blk = dok.blok[i]
            if blk.jenis == "teks" and (blk.teks or "").strip():
                teks.append(blk.teks.strip())
            elif blk.jenis == "gambar" and blk.gambar is not None:
                gambar.append(blk.gambar)
            else:
                continue
            if hal is None:
                hal = blk.halaman
        hasil[b.id] = JawabanButir(b.id, "\n".join(teks), gambar, bool(teks or gambar), halaman=hal)
    return hasil


def _kosong(rubrik: Rubrik) -> dict[str, JawabanButir]:
    return {b.id: JawabanButir(b.id, "", [], False) for b in rubrik.semua_butir()}


def _awalan_bagian(rubrik: Rubrik, judul_cari: str) -> str | None:
    """Awalan id butir dari bagian yang judulnya memuat ``judul_cari`` (tanpa beda huruf)."""
    for bag in rubrik.bagian:
        if judul_cari in bag.judul.lower() and bag.butir:
            return re.match(r"[A-Za-z]+", bag.butir[0].id).group(0)
    return None


def _awalan(rubrik: Rubrik) -> dict[str, str | None]:
    """jenis heading -> awalan id butir (None bila rubrik tak punya bagian itu)."""
    return {
        "soal latihan": _awalan_bagian(rubrik, "soal latihan"),
        "latihan": _awalan_bagian(rubrik, "latihan praktik"),
        "tugas": _awalan_bagian(rubrik, "tugas praktik"),
    }


def _heading(baris: str, pertama: bool) -> bool:
    s = baris.strip()
    if not (_RE_SOAL_LATIHAN.match(s) or _RE_BAGIAN.match(s) or _RE_SOAL.match(s)):
        return False
    return pertama or len(s) <= _MAKS_HEADING_DALAM


def _seksi(baris: str) -> bool:
    return bool(_RE_SOAL_LATIHAN.match(baris) or _RE_BAGIAN.match(baris))


def _pecah(teks: str) -> list[str]:
    """Pecah teks blok di setiap baris heading (juga "Jawab:<heading>").

    Heading seksi (Soal Latihan / Latihan / Tugas Praktik) selalu menjadi potongan
    tersendiri sehingga baris sesudahnya tetap diproses. Heading "Soal N" di tengah blok
    memulai potongan baru (baris sesudahnya ikut potongan itu, seperti baris pertama).
    """
    hasil: list[str] = []
    cur: list[str] = []

    def flush():
        nonlocal cur
        if cur:
            hasil.append("\n".join(cur))
        cur = []

    for i, ln in enumerate(teks.splitlines()):
        s = ln.strip()
        m = _RE_JAWAB.match(s)
        inti = s[m.end():].strip() if m else s
        if m and inti and _heading(inti, False) and (_seksi(inti) or not _RE_SOAL.match(inti)):
            flush()
            hasil.append(s[:m.end()].strip())
            s = inti
        elif not _heading(s, i == 0):
            cur.append(ln)
            continue
        flush()
        if _seksi(s):
            hasil.append(s)
        else:
            cur = [s]
    flush()
    return [h for h in (x.strip() for x in hasil) if h]


def _segment_heading(dok: Dokumen, rubrik: Rubrik) -> dict[str, JawabanButir]:
    ada = {b.id for b in rubrik.semua_butir()}
    awalan = _awalan(rubrik)
    hasil = _kosong(rubrik)
    ekstent: dict[int, float] = {}
    for b0 in dok.blok:
        ekstent[b0.halaman] = max(ekstent.get(b0.halaman, 0.0), b0.y1)

    def nomor_halaman(b) -> bool:
        t0 = (b.teks or "").strip()
        if not _RE_HALAMAN.match(t0) or t0 != str(b.halaman):
            return False
        tinggi = ekstent.get(b.halaman, 0.0)
        return b.y0 >= (1 - _PITA) * tinggi or b.y1 <= _PITA * tinggi

    teks: dict[str, list[str]] = {}
    pra: dict[str, list[str]] = {}
    ada_jawab: set[str] = set()
    terakhir: str | None = None
    gambar: dict[str, list[Path]] = {}
    hal_jawab: dict[str, int] = {}   # halaman blok pertama (jawaban/gambar) per butir
    hal_pra: dict[str, int] = {}     # halaman blok pertama soal/instruksi (dipakai bila tanpa "Jawab:")
    hal_kini = 0                     # halaman blok yang sedang diproses

    prefix: str | None = None
    kunci: str | None = None     # butir aktif
    dari_soal = False            # kunci berasal dari heading "Soal N"
    wilayah_jawab = False        # sedang di area jawaban (setelah "Jawab:")
    tertunda: list[tuple[Path, int]] = []    # (gambar, halaman) di bawah nomor tak terpetakan

    def tutup():
        nonlocal tertunda
        if tertunda and terakhir is not None:
            for g, h in tertunda:
                gambar[terakhir].append(g)
                hal_jawab.setdefault(terakhir, h)
        tertunda = []

    def mulai(k: str):
        nonlocal tertunda, terakhir
        terakhir = k
        pra.setdefault(k, [])
        teks.setdefault(k, [])
        gambar.setdefault(k, [])
        if tertunda:
            for g, h in tertunda:
                gambar[k].append(g)
                hal_jawab.setdefault(k, h)
            tertunda = []

    def proses(t: str):
        # hal_kini (closure) = halaman blok yang sedang dipecah; diset di loop blok di bawah
        nonlocal prefix, kunci, dari_soal, wilayah_jawab, terakhir
        baris = t.splitlines()
        pertama = baris[0].strip()

        if _RE_SOAL_LATIHAN.match(pertama):
            tutup()
            terakhir = None
            prefix, kunci, dari_soal, wilayah_jawab = awalan["soal latihan"], None, False, True
            return
        m = _RE_BAGIAN.match(pertama)
        if m:
            tutup()
            terakhir = None
            prefix, kunci, dari_soal, wilayah_jawab = awalan[m.group(1).lower()], None, False, False
            return
        if prefix is None:
            return
        m = _RE_SOAL.match(pertama)
        if m:
            k = f"{prefix}{int(m.group(1))}"
            tutup()
            kunci, dari_soal, wilayah_jawab = (k if k in ada else None), k in ada, False
            if kunci:
                mulai(kunci)
            return
        if _RE_JAWAB.match(pertama):
            wilayah_jawab = True
            sisa = "\n".join([pertama[_RE_JAWAB.match(pertama).end():].strip()] + baris[1:]).strip()
            if kunci:
                if dari_soal and kunci not in ada_jawab:
                    pra[kunci] = []  # soal/instruksi yang diulang bukan jawaban
                    hal_pra.pop(kunci, None)
                ada_jawab.add(kunci)
                if sisa:
                    teks[kunci].append(sisa)
                    hal_jawab.setdefault(kunci, hal_kini)
            return
        m = _RE_NOMOR.match(pertama)
        if m and wilayah_jawab and not dari_soal:
            k = f"{prefix}{int(m.group(1))}"
            kunci = k if k in ada else None
            if kunci:
                mulai(kunci)
                teks[kunci].append(t)
                hal_jawab.setdefault(kunci, hal_kini)
            return
        if kunci and wilayah_jawab:
            teks[kunci].append(t)
            hal_jawab.setdefault(kunci, hal_kini)
        elif kunci and dari_soal:
            pra[kunci].append(t)
            hal_pra.setdefault(kunci, hal_kini)

    for b in dok.blok:
        hal_kini = b.halaman
        if b.jenis == "gambar":
            if prefix is None or b.gambar is None:
                continue
            if kunci is not None:
                gambar[kunci].append(b.gambar)
                hal_jawab.setdefault(kunci, b.halaman)
            else:
                tertunda.append((b.gambar, b.halaman))
            continue
        t0 = (b.teks or "").strip()
        if not t0 or _RE_HEADER.match(t0) or nomor_halaman(b):
            continue
        for t in _pecah(t0):
            proses(t)
    tutup()

    for k, ts in teks.items():
        pakai_pra = k not in ada_jawab
        if pakai_pra:
            ts = pra.get(k, []) + ts
        gs = gambar.get(k, [])
        if ts or gs:
            kand = [h for h in (hal_pra.get(k) if pakai_pra and pra.get(k) else None, hal_jawab.get(k))
                    if h is not None]
            hasil[k] = JawabanButir(k, "\n".join(ts).strip(), gs, True,
                                    halaman=min(kand) if kand else None)
    return hasil


def segment(
    dok: Dokumen,
    rubrik: Rubrik,
    fallback: Callable[[Dokumen, Rubrik], dict[str, JawabanButir]] | None = None,
) -> dict[str, JawabanButir]:
    """Segmentasi heading; bila ada butir tak terpetakan dan ``fallback`` diberikan,
    fallback dipanggil dan HANYA mengisi butir yang tak terpetakan (sumber="agy")."""
    hasil = _segment_heading(dok, rubrik)
    if fallback is None or all(j.terpetakan for j in hasil.values()):
        return hasil
    alt = fallback(dok, rubrik) or {}
    for k, j in alt.items():
        if k in hasil and not hasil[k].terpetakan and j.terpetakan:
            hasil[k] = replace(j, butir_id=k, sumber="agy")
    return hasil
