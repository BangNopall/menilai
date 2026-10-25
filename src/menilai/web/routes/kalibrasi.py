"""Halaman Kalibrasi: bandingkan skor otomatis satu batch dengan gold set (CSV) dari asisten.

POST di sini tidak mengubah data apa pun (gold dibaca dari berkas sementara yang langsung
dihapus), jadi tidak butuh header X-Menilai; pemeriksaan origin global tetap berlaku.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Form, Request, UploadFile

from menilai import operasi
from menilai.kalibrasi import RASIO_BERMASALAH
from menilai.operasi import OperasiGalat

router = APIRouter()

BATAS_GOLD = 2 * 1024 * 1024


def _form(request: Request, status_code: int = 200, galat: str | None = None, pilihan: dict | None = None):
    s = request.app.state
    return s.render(request, "kalibrasi.html", status_code, rubrics=s.rubrics, galat=galat,
                    pilihan=pilihan or {}, hasil=None)


@router.get("/kalibrasi")
def halaman_kalibrasi(request: Request):
    return _form(request)


@router.post("/kalibrasi")
def jalankan_kalibrasi(request: Request, modul: int = Form(...), batch: str = Form(""),
                       gold: UploadFile | None = File(default=None)):
    s = request.app.state
    pilihan = {"modul": modul, "batch": batch}

    def galat(pesan: str):
        return _form(request, 400, pesan, pilihan)

    if modul not in s.rubrics:
        return galat(f"Modul {modul} tidak dikenal. Pilih salah satu modul di daftar.")
    batch_id = None
    if batch.strip():
        try:
            batch_id = int(batch.strip())
        except ValueError:
            return galat("Nomor batch harus berupa angka, atau kosongkan untuk memakai batch terakhir.")
    if gold is None or not (gold.filename or "").strip():
        return galat("Pilih berkas CSV gold terlebih dahulu.")
    if not (gold.filename or "").lower().endswith(".csv"):
        return galat("Berkas gold harus berformat .csv. Simpan ulang dari Excel sebagai CSV UTF-8.")
    isi = gold.file.read(BATAS_GOLD + 1)
    if len(isi) > BATAS_GOLD:
        return galat("Berkas gold lebih dari 2 MB. Gold set cukup memuat NIM dan skor per butir.")
    fd, tmp = tempfile.mkstemp(suffix=".csv")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(isi)
        try:
            bid, lap = operasi.kalibrasi(Path(tmp), s.store, s.rubrics[modul], modul, batch_id)
        except OperasiGalat as e:
            return galat(str(e))
        except ValueError as e:  # jaring pengaman: gold rusak tidak boleh jadi 500
            return galat(f"Gold tidak valid: {e}")
    finally:
        Path(tmp).unlink(missing_ok=True)
    bobot = {b.id: b.bobot for b in s.rubrics[modul].semua_butir()}
    baris = [{"id": b, "mae": m, "bobot": bobot.get(b), "bermasalah": b in lap.butir_bermasalah}
             for b, m in lap.mae_per_butir.items()]
    hasil = {"batch": bid, "modul": modul, "baris": baris, "lap": lap,
             "ambang_persen": f"{RASIO_BERMASALAH:.0%}"}
    return s.render(request, "kalibrasi.html", rubrics=s.rubrics, galat=None, pilihan=pilihan, hasil=hasil)
