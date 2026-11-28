"""Halaman Kalibrasi: sampel kalibrasi per batch, nilai buta, dan impor gold set (CSV) ke nilai buta.

Semua POST di sini mengubah data (pilih/ganti sampel, simpan nilai buta, impor gold), jadi wajib
header X-Menilai; pemeriksaan origin global tetap berlaku. Gold dibaca dari berkas sementara yang
langsung dihapus.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from menilai import operasi
from menilai.dokumen import cari_pdf
from menilai.kalibrasi import MIN_SAMPEL, RASIO_BERMASALAH
from menilai.operasi import OperasiGalat
from menilai.web.keamanan import wajib_header
from menilai.web.umum import _bisa_float, perintah_lanjut

router = APIRouter()

BATAS_GOLD = 2 * 1024 * 1024
TAMBAHAN_MULTIPART = 64 * 1024  # ruang untuk batas/header multipart di atas isi berkas
BATAS_ID = 2**63  # id SQLite INTEGER
PESAN_BESAR = "Berkas gold lebih dari 2 MB. Gold set cukup memuat NIM dan skor per butir."


def _sampel(s, batch_id: int | None) -> dict:
    """Konteks bagian sampel; ``batch_id`` None berarti batch terbaru."""
    daftar = s.store.daftar_batch()
    if batch_id is None and daftar:
        batch_id = daftar[-1]["id"]
    sampel, bisa_ganti = operasi.sampel_kalibrasi(s.store, batch_id) if batch_id is not None else ([], False)
    modul = next((b["modul"] for b in daftar if b["id"] == batch_id), None)
    rubrik = s.rubrics.get(modul)
    mae = petunjuk = None
    if rubrik is not None:
        sampel = operasi.progres_sampel(s.store, rubrik, sampel)
        _, lap = operasi.kalibrasi(None, s.store, rubrik, modul, batch_id)
        bobot = {b.id: b.bobot for b in rubrik.semua_butir()}
        mae = [{"id": b, "mae": m, "bobot": bobot[b], "n": lap.n_per_butir[b],
                "bermasalah": b in lap.butir_bermasalah} for b, m in lap.mae_per_butir.items()]
        petunjuk = operasi.petunjuk_kalibrasi(s.store, rubrik, batch_id)
    return {"batch": batch_id, "daftar_batch": daftar, "laporan": sampel, "bisa_ganti": bisa_ganti,
            "mae": mae, "petunjuk": petunjuk, "ambang_persen": f"{RASIO_BERMASALAH:.0%}", "min_sampel": MIN_SAMPEL}


def _form(request: Request, status_code: int = 200, galat: str | None = None, pilihan: dict | None = None,
          batch_id: int | None = None):
    s = request.app.state
    return s.render(request, "kalibrasi.html", status_code, rubrics=s.rubrics, galat=galat,
                    pilihan=pilihan or {}, hasil=None, bisa_terapkan=s.rubrics_dir is not None,
                    sampel=_sampel(s, batch_id))


def _batch_ada(s, batch_id: int) -> None:
    if s.store.get_batch(batch_id) is None:
        raise HTTPException(404, f"Batch {batch_id} tidak ditemukan.")


@router.get("/kalibrasi")
def halaman_kalibrasi(request: Request, batch: str = ""):
    if not batch.strip():
        return _form(request)
    try:
        batch_id = int(batch.strip())
    except ValueError:
        raise HTTPException(400, "Nomor batch harus berupa angka.")
    _batch_ada(request.app.state, batch_id)
    return _form(request, batch_id=batch_id)


def _ke_halaman(batch_id: int):
    return RedirectResponse(f"/kalibrasi?batch={batch_id}#sampel", status_code=303)


@router.post("/kalibrasi/batch/{batch_id}/sampel", dependencies=[Depends(wajib_header)])
def pilih_sampel(request: Request, batch_id: int):
    s = request.app.state
    _batch_ada(s, batch_id)
    try:
        operasi.pilih_sampel(s.store, batch_id)
    except OperasiGalat as e:
        raise HTTPException(400, str(e))
    return _ke_halaman(batch_id)


@router.post("/kalibrasi/batch/{batch_id}/sampel/{laporan_id}/ganti", dependencies=[Depends(wajib_header)])
def ganti_sampel(request: Request, batch_id: int, laporan_id: int):
    s = request.app.state
    _batch_ada(s, batch_id)
    try:
        operasi.ganti_sampel(s.store, batch_id, laporan_id)
    except OperasiGalat as e:
        raise HTTPException(400, str(e))
    return _ke_halaman(batch_id)


@router.post("/kalibrasi", dependencies=[Depends(wajib_header)])
async def jalankan_kalibrasi(request: Request):
    """Content-Length yang jelas melebihi batas ditolak 413 sebelum body dibaca/di-spool;
    selebihnya (header hilang/dusta) dijaga pemeriksaan setelah baca di _proses."""
    try:
        panjang = int(request.headers.get("content-length", ""))
    except ValueError:
        panjang = None
    if panjang is not None and panjang > BATAS_GOLD + TAMBAHAN_MULTIPART:
        return _form(request, 413, PESAN_BESAR)
    try:
        form = await request.form()
    except Exception:
        return _form(request, 400, "Permintaan tidak terbaca. Muat ulang halaman lalu unggah lagi.")
    return await run_in_threadpool(_proses, request, form)


def _proses(request: Request, form):
    s = request.app.state
    try:
        modul = int(str(form.get("modul", "")).strip())
    except ValueError:
        modul = None
    batch = str(form.get("batch", ""))
    gold = form.get("gold")
    pilihan = {"modul": modul, "batch": batch}

    def galat(pesan: str):
        return _form(request, 400, pesan, pilihan)

    if modul not in s.rubrics:
        return galat(f"Modul {modul if modul is not None else ''} tidak dikenal. Pilih salah satu modul di daftar.")
    batch_id = None
    if batch.strip():
        try:
            batch_id = int(batch.strip())
        except ValueError:
            return galat("Nomor batch harus berupa angka, atau kosongkan untuk memakai batch terakhir.")
        if not 0 < batch_id < BATAS_ID:
            return galat("Nomor batch tidak valid. Pakai nomor batch yang ada di halaman Batch.")
    if gold is None or not hasattr(gold, "filename") or not (gold.filename or "").strip():
        return galat("Pilih berkas CSV gold terlebih dahulu.")
    if not (gold.filename or "").lower().endswith(".csv"):
        return galat("Berkas gold harus berformat .csv. Simpan ulang dari Excel sebagai CSV UTF-8.")
    isi = gold.file.read(BATAS_GOLD + 1)
    if len(isi) > BATAS_GOLD:
        return galat(PESAN_BESAR)
    fd, tmp = tempfile.mkstemp(suffix=".csv")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(isi)
        try:
            batch_id = operasi.batch_kalibrasi(s.store, modul, batch_id)
            impor = operasi.impor_gold_csv(Path(tmp), s.store, s.rubrics[modul])
            bid, lap = operasi.kalibrasi(None, s.store, s.rubrics[modul], modul, batch_id)
        except OperasiGalat as e:
            return galat(str(e))
        except ValueError as e:  # jaring pengaman: gold rusak tidak boleh jadi 500
            return galat(f"Gold tidak valid: {e}")
    finally:
        Path(tmp).unlink(missing_ok=True)
    bobot = {b.id: b.bobot for b in s.rubrics[modul].semua_butir()}
    baris = [{"id": b, "mae": m, "bobot": bobot.get(b), "bermasalah": b in lap.butir_bermasalah}
             for b, m in lap.mae_per_butir.items()]
    hasil = {"batch": bid, "modul": modul, "baris": baris, "lap": lap, "impor": impor,
             "ambang_persen": f"{RASIO_BERMASALAH:.0%}"}
    return s.render(request, "kalibrasi.html", rubrics=s.rubrics, galat=None, pilihan=pilihan, hasil=hasil,
                    bisa_terapkan=s.rubrics_dir is not None, sampel=_sampel(s, bid))


def _buta(s, batch_id: int, laporan_id: int):
    """(batch, rubrik) untuk laporan sampel; 404 bila bukan sampel batch itu atau rubriknya tidak dimuat."""
    try:
        batch, _ = operasi.laporan_sampel(s.store, batch_id, laporan_id)
    except OperasiGalat as e:
        raise HTTPException(404, str(e))
    rubrik = s.rubrics.get(batch["modul"])
    if rubrik is None:
        raise HTTPException(404, f"Rubrik modul {batch['modul']} tidak dimuat.")
    return batch, rubrik


@router.get("/kalibrasi/batch/{batch_id}/sampel/{laporan_id}")
def layar_buta(request: Request, batch_id: int, laporan_id: int):
    s = request.app.state
    batch, rubrik = _buta(s, batch_id, laporan_id)
    data = operasi.layar_buta(s.store, rubrik, batch_id, laporan_id)
    pdf_path, pdf_alasan = cari_pdf(data["laporan"], batch, s.kerja)
    halaman = [b["halaman"] for b in data["butir"] if b["halaman"]]
    return s.render(request, "nilai_buta.html", **data, pdf_ada=pdf_path is not None, pdf_alasan=pdf_alasan,
                    pdf_url=f"/dokumen/{laporan_id}.pdf", halaman_awal=min(halaman, default=1),
                    tanpa_halaman=False, ada_halaman=False, perintah=perintah_lanjut(batch, s.data_dir))


@router.post("/kalibrasi/batch/{batch_id}/sampel/{laporan_id}/butir/{butir_id}",
             dependencies=[Depends(wajib_header)])
def simpan_buta(request: Request, batch_id: int, laporan_id: int, butir_id: str,
                kriteria: list[str] = Form([]), skor: str = Form("")):
    s = request.app.state
    _, rubrik = _buta(s, batch_id, laporan_id)
    angka = None
    if skor.strip():
        try:
            angka = _bisa_float(skor)
        except ValueError:
            raise HTTPException(400, "Skor harus berupa angka, atau dikosongkan agar dihitung dari kriteria.")
    try:
        operasi.simpan_nilai_buta(s.store, rubrik, batch_id, laporan_id, butir_id, kriteria, angka)
    except OperasiGalat as e:
        raise HTTPException(400, str(e))
    return RedirectResponse(f"/kalibrasi/batch/{batch_id}/sampel/{laporan_id}#b-{butir_id}", status_code=303)
