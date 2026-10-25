"""Konsol web: jalankan perintah daftar putih sebagai job dan siarkan lognya lewat SSE."""
from __future__ import annotations

import asyncio
import json
import queue
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, ValidationError

from menilai import konsol, settings
from menilai.jejak import baca_log, format_baris, ikuti_log
from menilai.operasi import RencanaGrade
from menilai.web.keamanan import wajib_header
from menilai.web.routes.batch_aksi import mulai_grade

router = APIRouter()

WARNA = {"error": "\x1b[31m", "warn": "\x1b[33m"}
ABU, RESET = "\x1b[90m", "\x1b[0m"
# Hanya kolom ini yang boleh sampai ke klien; kolom lain (mis. teks laporan, prompt, stderr) dibuang.
KOLOM_AMAN = frozenset({
    "t", "level", "jenis", "konteks", "berkas", "butir", "laporan", "batch", "modul", "n_berkas",
    "alasan", "n_terpetakan", "via", "percobaan", "detik_berjalan", "tunggu_s", "kelas", "hasil",
    "skor", "status", "ringkasan", "perintah", "job", "pesan",
})
BATAS_TUNGGU_TUNTAS_S = 3.0


def ke_ansi(event: dict) -> str:
    """Event Jejak -> satu baris berwarna (info abu, warn kuning, error merah) tanpa kolom bebas."""
    aman = {k: v for k, v in event.items() if k in KOLOM_AMAN}
    baris = format_baris(aman)
    baris = "".join(ch if ch.isprintable() else " " for ch in baris)  # buang ESC dan kontrol lain
    return f"{WARNA.get(str(event.get('level', 'info')), ABU)}{baris}{RESET}"


class Permintaan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    perintah: str
    argumen: dict = {}


def _mulai_grade(s, a_dict: dict) -> int:
    a = konsol.ArgGrade.model_validate(a_dict)
    pengaturan = settings.muat(s.data_dir)
    folder = Path(a.folder)
    model = a.model or pengaturan.model
    with s.kunci_aksi:
        bid = s.store.buat_batch(a.modul, model, folder=str(folder), paksa=a.paksa_modul)
        s.store.set_batch_status(bid, "berjalan")
        rencana = RencanaGrade(folder=folder, batch_id=bid, model=model, paksa_modul=a.paksa_modul)
        try:
            return mulai_grade(s, bid, rencana, modul=a.modul, jobs=a.jobs,
                               timeout=a.timeout if a.timeout is not None else pengaturan.timeout,
                               tenang=pengaturan.tenang)
        except Exception as e:
            s.store.set_batch_status(bid, "gagal", f"gagal memulai: {e}")
            raise


@router.post("/api/konsol/jalankan", dependencies=[Depends(wajib_header)])
def jalankan(request: Request, body: Permintaan):
    s = request.app.state
    if body.perintah not in konsol.PERINTAH:
        raise HTTPException(400, f"perintah tidak ada dalam daftar putih: {body.perintah[:40]!r}")
    try:
        jenis, fungsi = konsol.siapkan(body.perintah, body.argumen, s)
    except ValidationError as e:
        raise HTTPException(422, "argumen tidak valid: " + "; ".join(
            f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if jenis == "grade":
        return {"job_id": _mulai_grade(s, body.argumen)}
    return {"job_id": s.jobs.mulai(jenis, dict(body.argumen), fungsi)}


@router.get("/api/konsol/job")
def daftar(request: Request):
    return request.app.state.jobs.daftar()


def _job(s, job_id: int) -> dict:
    j = s.store.get_job(job_id)
    if j is None:
        raise HTTPException(404, "job tidak ada")
    return j


@router.post("/api/konsol/job/{job_id}/batal", dependencies=[Depends(wajib_header)])
def batal(request: Request, job_id: int):
    s = request.app.state
    _job(s, job_id)
    if not s.jobs.batalkan(job_id):
        raise HTTPException(409, "job tidak sedang berjalan")
    return {"job_id": job_id, "batal": True}


def _sse(data: str, event: str | None = None) -> str:
    return (f"event: {event}\n" if event else "") + f"data: {data}\n\n"


@router.get("/api/konsol/job/{job_id}/stream")
async def stream(request: Request, job_id: int):
    s = request.app.state
    _job(s, job_id)
    path = s.jobs.log_path(job_id)
    if path is None:
        raise HTTPException(404, "job tidak punya log")

    async def gen():
        berhenti = threading.Event()
        antre: queue.Queue = queue.Queue()

        def baca():  # satu thread per stream; berhenti saat `berhenti` diset
            for e in ikuti_log(path, berhenti, 0.05):
                antre.put(e)

        pekerja = threading.Thread(target=baca, name=f"konsol-stream-{job_id}", daemon=True)
        pekerja.start()
        terkirim = 0
        total: int | None = None
        batas: float | None = None
        status = "berjalan"
        try:
            while True:
                if await request.is_disconnected():
                    return
                try:
                    while True:
                        e = antre.get_nowait()
                        terkirim += 1
                        yield _sse(json.dumps(ke_ansi(e), ensure_ascii=False))
                except queue.Empty:
                    pass
                if total is None:
                    info = await asyncio.to_thread(s.store.get_job, job_id)
                    status = (info or {}).get("status", "hilang")
                    if status != "berjalan":  # job sudah menulis semua log sebelum status berubah
                        total = len(await asyncio.to_thread(baca_log, path))
                        batas = time.monotonic() + BATAS_TUNGGU_TUNTAS_S
                if total is not None and (terkirim >= total or time.monotonic() > batas):
                    yield _sse(json.dumps({"status": status, "job_id": job_id}), "selesai")
                    return
                await asyncio.sleep(0.05)
        finally:
            berhenti.set()

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
