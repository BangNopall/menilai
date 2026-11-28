"""Antrean tinjau: satu butir per layar bersama PDF (padanan `menilai review`).

Indeks `i` (1-based) menunjuk posisi dalam antrean yang dihitung ulang tiap permintaan. Terima dan override
mengeluarkan butir dari antrean, jadi indeks yang sama sekarang menunjuk butir berikutnya; lewati maju satu.
Lewat ujung antrean kembali ke butir pertama (butir yang dilewati masih menunggu).
Rute POST di sini formulir HTML biasa dengan perlindungan sama seperti override di laporan.py: pemeriksaan
origin global (_cek_origin), tanpa X-Menilai; header itu hanya untuk rute pemicu job.
"""
from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from menilai import operasi
from menilai.dokumen import cari_pdf
from menilai.web.routes.laporan import validasi_skor
from menilai.web.umum import PENJELASAN_FLAG, perintah_lanjut

router = APIRouter()
AKSI = ("terima", "override", "lewati")


def _batch_rubrik(s, batch_id: int):
    batch = s.store.get_batch(batch_id)
    if batch is None:
        raise HTTPException(404, "batch tidak ada")
    rubrik = s.rubrics.get(batch["modul"])
    if rubrik is None:
        raise HTTPException(404, "rubrik tidak dimuat")
    return batch, rubrik


def _selesai(request: Request, batch=None):
    return request.app.state.render(request, "tinjau.html", batch=batch, antre=[], jumlah=0, sebagai="selesai")


@router.get("/tinjau")
def tinjau_terakhir(request: Request):
    s = request.app.state
    for b in sorted(s.store.daftar_batch(), key=lambda b: b["id"], reverse=True):
        if s.store.antrean_review(b["id"], operasi.kalibrasi_buruk(s.store, s.rubrics, b)):
            return RedirectResponse(f"/tinjau/{b['id']}", status_code=303)
    return _selesai(request)


def _tampil(request: Request, batch_id: int, i: int, galat: str | None = None, status: int = 200,
            pilih: tuple[int, str] | None = None):
    s = request.app.state
    batch, rubrik = _batch_rubrik(s, batch_id)
    antre = operasi.antrean_tinjau(s.store, rubrik, batch_id)
    n = len(antre)
    if n == 0:
        return s.render(request, "tinjau.html", batch=batch, jumlah=0, sebagai="selesai", status_code=status)
    if pilih is not None:  # setelah galat: butir yang dikirim, bukan butir di indeks (antrean bisa berubah)
        i = next((k for k, a in enumerate(antre, 1) if (a["laporan_id"], a["butir_id"]) == pilih), i)
    i = min(max(i, 1), n)
    r = antre[i - 1]
    lap = s.store.get_laporan(r["laporan_id"])
    jawab = s.store.jawaban_laporan(lap["id"]).get(r["butir_id"])
    desk = {k.id: k.deskripsi for b in rubrik.semua_butir() if b.id == r["butir_id"] for k in b.kriteria}
    krit = [{**k, "deskripsi": desk.get(k.get("id"), "")} for k in r["kriteria"]]
    halaman = (jawab or {}).get("halaman")
    pdf_path, pdf_alasan = cari_pdf(lap, batch, s.kerja)
    return s.render(request, "tinjau.html", status_code=status, sebagai="butir", batch=batch, lap=lap, r=r, krit=krit,
                    jawab=jawab, jumlah=n, i=i, penjelasan_flag=PENJELASAN_FLAG, galat=galat,
                    pdf_ada=pdf_path is not None, pdf_alasan=pdf_alasan, pdf_url=f"/dokumen/{lap['id']}.pdf",
                    halaman_awal=halaman or 1,
                    tanpa_halaman=bool(jawab["terpetakan"] and not halaman) if jawab else True, ada_halaman=False,
                    perintah=perintah_lanjut(batch, s.data_dir))


@router.get("/tinjau/{batch_id}")
def tinjau(request: Request, batch_id: int, i: str = "1"):
    s = request.app.state
    _, rubrik = _batch_rubrik(s, batch_id)
    n = len(operasi.antrean_tinjau(s.store, rubrik, batch_id))
    if n == 0:
        return _tampil(request, batch_id, 1)
    try:
        idx = int(i)
    except ValueError:
        idx = 0
    pas = min(max(idx, 1), n)
    if str(pas) != i:
        return RedirectResponse(f"/tinjau/{batch_id}?i={pas}", status_code=303)
    return _tampil(request, batch_id, pas)


@router.post("/tinjau/{batch_id}/{laporan_id}/{butir_id}")
def aksi(request: Request, batch_id: int, laporan_id: int, butir_id: str, aksi: str = Form(""),
         skor: str = Form(""), i: str = Form("1")):
    s = request.app.state
    _, rubrik = _batch_rubrik(s, batch_id)
    lap = s.store.get_laporan(laporan_id)
    bt = next((b for b in rubrik.semua_butir() if b.id == butir_id), None)
    row = next((b for b in s.store.butir_laporan(laporan_id) if b["butir_id"] == butir_id), None) if lap else None
    if lap is None or lap["batch_id"] != batch_id or bt is None or row is None:
        raise HTTPException(404, "butir tidak ada")
    if aksi not in AKSI:
        raise HTTPException(400, "aksi tidak dikenal")
    try:
        idx = max(int(i), 1)
    except ValueError:
        idx = 1
    try:
        if aksi == "terima":
            if skor.strip():
                raise HTTPException(400, "Skor terisi: kosongkan skor untuk Terima, atau pilih Override")
            if row["skor_akhir"] is None:
                raise HTTPException(400, "Butir belum bernilai; masukkan skor atau lewati")
            s.store.set_override(laporan_id, butir_id, None, None, True)
        elif aksi == "override":
            if not skor.strip():
                raise HTTPException(400, "Isi skor untuk override")
            s.store.set_override(laporan_id, butir_id, validasi_skor(skor, bt.bobot), None, True)
    except HTTPException as e:
        n = len(operasi.antrean_tinjau(s.store, rubrik, batch_id))
        return _tampil(request, batch_id, min(idx, max(n, 1)), galat=e.detail, status=e.status_code,
                       pilih=(laporan_id, butir_id))
    if aksi == "lewati":
        idx += 1
    n = len(operasi.antrean_tinjau(s.store, rubrik, batch_id))
    if idx > n:
        idx = 1
    return RedirectResponse(f"/tinjau/{batch_id}?i={idx}", status_code=303)
