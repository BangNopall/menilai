"""Halaman Pengaturan: ubah data/settings.json dari web.

Pengaturan dibaca ULANG (``settings.muat``) setiap batch/job dibuat, jadi perubahan berlaku untuk
batch berikutnya tanpa memulai ulang server; job yang sedang berjalan tidak terpengaruh.
POST mengubah berkas, jadi wajib header ``X-Menilai: 1`` (dikirim dari JS lewat ``Menilai.kirim``).
"""
from __future__ import annotations

import json
import math
import threading

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from menilai import __version__, settings
from menilai.web.keamanan import wajib_header
from menilai.web.umum import MODEL_LAIN, _MODEL_OK

router = APIRouter()

BATAS_ISI = 16 * 1024
PESAN_BESAR = "Isi permintaan lebih dari 16 KB; pengaturan jauh lebih kecil dari itu."
_KUNCI = threading.Lock()  # dua simpan serentak tidak saling menimpa setengah-setengah


def _angka(x) -> float | None:
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x) if math.isfinite(x) else None
    if isinstance(x, str):
        try:
            v = float(x.strip().replace(",", "."))
        except ValueError:
            return None
        return v if math.isfinite(v) else None
    return None


def periksa(data: dict) -> tuple[settings.Pengaturan | None, dict[str, str]]:
    """Kembalikan (Pengaturan, {}) bila valid, atau (None, {kolom: pesan}) dengan pesan berbahasa Indonesia."""
    galat: dict[str, str] = {}
    model = data.get("model")
    if not isinstance(model, str) or not model.strip():
        galat["model"] = "Nama model wajib diisi."
    elif not _MODEL_OK.match(model.strip()):
        galat["model"] = ("Nama model hanya boleh huruf, angka, titik, garis bawah, titik dua, garis miring, "
                          "dan tanda hubung (maksimal 80 karakter).")
    jobs = _angka(data.get("jobs"))
    if jobs is None or jobs != int(jobs):
        galat["jobs"] = "Jumlah proses harus bilangan bulat."
    elif not 1 <= jobs <= 16:
        galat["jobs"] = "Jumlah proses harus antara 1 dan 16."
    mentah_timeout = data.get("timeout")
    timeout = None  # kosong = ikuti `serve --timeout`
    if mentah_timeout is not None and not (isinstance(mentah_timeout, str) and not mentah_timeout.strip()):
        timeout = _angka(mentah_timeout)
        if timeout is None:
            galat["timeout"] = "Batas waktu harus angka (dalam detik), atau kosong untuk mengikuti serve --timeout."
    if timeout is not None and not 30 <= timeout <= 1800:
        galat["timeout"] = "Batas waktu harus antara 30 dan 1800 detik."
    tenang = data.get("tenang", False)
    if not isinstance(tenang, bool):
        galat["tenang"] = "Pilihan Tenang harus berupa centang atau tidak."
    if galat:
        return None, galat
    return settings.Pengaturan(model=model.strip(), jobs=int(jobs), timeout=timeout, tenang=tenang), {}


@router.get("/pengaturan")
def halaman_pengaturan(request: Request):
    s = request.app.state
    p = settings.muat(s.data_dir)
    daftar = s.model_tersedia()
    lain = bool(daftar) and p.model not in daftar
    return s.render(request, "pengaturan.html", p=p, bawaan=settings.Pengaturan(), daftar_model=daftar,
                    model_lain=MODEL_LAIN, pakai_lain=lain, versi=__version__,
                    data_dir=str(s.data_dir.resolve()),
                    rubrik_dir=str(s.rubrics_dir.resolve()) if s.rubrics_dir is not None else "tidak diketahui",
                    port=request.url.port or (443 if request.url.scheme == "https" else 80))


@router.post("/pengaturan", dependencies=[Depends(wajib_header)])
async def simpan_pengaturan(request: Request):
    try:
        panjang = int(request.headers.get("content-length", ""))
    except ValueError:
        panjang = None
    if panjang is not None and panjang > BATAS_ISI:
        return JSONResponse({"ok": False, "pesan": PESAN_BESAR}, status_code=413)
    mentah = await request.body()
    if len(mentah) > BATAS_ISI:
        return JSONResponse({"ok": False, "pesan": PESAN_BESAR}, status_code=413)
    try:
        data = json.loads(mentah)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return JSONResponse({"ok": False, "galat": {}, "pesan": "Isi permintaan bukan JSON berisi pengaturan."},
                            status_code=400)
    p, galat = periksa(data)
    if p is None:
        return JSONResponse({"ok": False, "galat": galat, "pesan": "Ada isian yang belum benar. Tidak ada yang disimpan."},
                            status_code=400)

    def _tulis():
        with _KUNCI:
            settings.simpan(request.app.state.data_dir, p)

    try:
        await run_in_threadpool(_tulis)
    except OSError:
        return JSONResponse({"ok": False, "galat": {}, "pesan": "Gagal menulis settings.json. Periksa izin folder data."},
                            status_code=500)
    return {"ok": True, "nilai": p.model_dump()}
