from __future__ import annotations

import os

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse

from menilai.dokumen import ALASAN_HILANG, cari_pdf

router = APIRouter()


def _tolak(alasan: str) -> JSONResponse:
    return JSONResponse({"alasan": alasan}, status_code=404)


@router.get("/dokumen/{laporan_id}.pdf")
def sajikan(request: Request, laporan_id: int):
    s = request.app.state
    lap = s.store.get_laporan(laporan_id)
    if lap is None:
        return _tolak("Laporan tidak ditemukan")
    batch = s.store.get_batch(lap["batch_id"])
    if batch is None:
        return _tolak("Laporan tidak ditemukan")
    path, alasan = cari_pdf(lap, batch, s.kerja)
    if path is None:
        return _tolak(alasan)
    try:
        st = os.stat(path)  # berkas bisa hilang sejak pengecekan: jawab 404, bukan 500
    except OSError:
        return _tolak(ALASAN_HILANG)
    # FileResponse menangani Range (206) sendiri; tanpa cache agar PDF yang diganti langsung terlihat.
    return FileResponse(path, stat_result=st, media_type="application/pdf",
                        headers={"Accept-Ranges": "bytes", "Content-Disposition": "inline",
                                 "X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"})
