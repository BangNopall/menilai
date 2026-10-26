"""Konsol web: jalankan perintah daftar putih sebagai job dan siarkan lognya lewat SSE."""
from __future__ import annotations

import asyncio
import json
import queue
import threading
import time
import types
import typing
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, ValidationError

from menilai import konsol, settings
from menilai.jejak import baca_log, format_baris, ikuti_log
from menilai.web.keamanan import wajib_header
from menilai.web.routes.batch_aksi import buat_dan_mulai_batch, periksa_agy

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


# Teks form halaman Konsol. Isian dibangun dari model pydantic `konsol.PERINTAH`, jadi form tidak
# pernah menawarkan argumen yang tidak diterima server; teks di sini hanya label dan petunjuk.
KETERANGAN_PERINTAH = {
    "grade": "Nilai semua laporan di satu folder (sama dengan halaman Batch).",
    "doctor": "Periksa agy, login, model, pymupdf, dan soffice.",
    "export": "Ekspor nilai satu modul ke CSV atau XLSX.",
    "calibrate": "Bandingkan nilai otomatis dengan nilai gold asisten.",
    "rubric-check": "Tampilkan bobot rubrik per bagian.",
    "log": "Tampilkan log batch atau job sebelumnya.",
}
LABEL_ARG: dict[str, tuple[str, str | None]] = {
    "modul": ("Modul", None),
    "folder": ("Folder laporan", "Path lengkap, mis. /Users/nama/laporan-modul2."),
    "model": ("Model", "Kosongkan untuk memakai model di Pengaturan."),
    "jobs": ("Paralel (jobs)", None),
    "timeout": ("Batas waktu per butir (detik)", "Kosongkan untuk memakai bawaan."),
    "paksa_modul": ("Paksa modul (nilai walau sampul menyebut modul lain)", None),
    "format": ("Format", None),
    "out": ("Berkas keluaran", "Path lengkap; kosongkan untuk lokasi bawaan di folder data."),
    "gold": ("Berkas gold (.csv)", "Path lengkap ke CSV nilai asisten."),
    "batch": ("Batch", "Nomor batch; kosongkan untuk yang terbaru."),
    "job": ("Job", "Nomor job; kosongkan untuk log terbaru."),
    "tail": ("Jumlah baris terakhir", None),
    "errors": ("Hanya peringatan dan galat", None),
}


def _bidang(nama: str, info, modul: list[int]) -> dict:
    """Satu argumen pydantic -> deskripsi isian form (jenis, wajib, bawaan, batas)."""
    tipe = info.annotation
    if typing.get_origin(tipe) in (typing.Union, types.UnionType):
        tipe = next(t for t in typing.get_args(tipe) if t is not type(None))
    label, petunjuk = LABEL_ARG.get(nama, (nama, None))
    wajib = info.is_required()
    bawaan = None if wajib or info.default is None else info.default
    d = {"nama": nama, "label": label, "petunjuk": petunjuk, "wajib": wajib, "bawaan": bawaan,
         "min": next((m.ge for m in info.metadata if hasattr(m, "ge")), None),
         "max": next((m.le for m in info.metadata if hasattr(m, "le")), None)}
    if typing.get_origin(tipe) is typing.Literal:
        d.update(jenis="pilihan", pilihan=[(str(v), str(v)) for v in typing.get_args(tipe)])
    elif nama == "modul":
        d.update(jenis="pilihan", angka=True, pilihan=[(str(m), f"Modul {m}") for m in modul])
        if not wajib:
            d["pilihan"].insert(0, ("", "Semua modul"))
    elif tipe is bool:
        d.update(jenis="centang")
    elif tipe in (int, float):
        d.update(jenis="angka", langkah="1" if tipe is int else "any")
    else:
        d.update(jenis="teks")
    return d


def daftar_perintah(modul: list[int]) -> list[dict]:
    return [{"nama": n, "keterangan": KETERANGAN_PERINTAH.get(n, ""),
             "bidang": [_bidang(f, i, modul) for f, i in m.model_fields.items()]}
            for n, m in konsol.PERINTAH.items()]


def waktu_lokal(iso: str | None) -> str:
    """Stempel ISO job -> "dd/mm/yyyy HH.MM" waktu lokal mesin (server = komputer asisten)."""
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%d/%m/%Y %H.%M")
    except (TypeError, ValueError):
        return iso or ""


@router.get("/konsol")
def halaman_konsol(request: Request):
    s = request.app.state
    return s.render(request, "konsol.html", jobs=s.jobs.daftar(),
                    perintah=daftar_perintah(sorted(s.rubrics)))


class Permintaan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    perintah: str
    argumen: dict = {}


def _mulai_grade(s, a: konsol.ArgGrade) -> int:
    """``a`` = ArgGrade hasil ``konsol.siapkan``: folder sudah tervalidasi dan di-resolve."""
    pengaturan = settings.muat(s.data_dir)
    model = a.model or pengaturan.model
    periksa_agy(s, model)
    with s.kunci_aksi:
        return buat_dan_mulai_batch(
            s, modul=a.modul, model=model, folder=Path(a.folder), paksa=a.paksa_modul, jobs=a.jobs,
            timeout=a.timeout if a.timeout is not None else pengaturan.timeout, tenang=pengaturan.tenang)[1]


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
        return {"job_id": _mulai_grade(s, fungsi)}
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
                    if status == "berjalan" and not s.jobs.aktif(job_id):
                        # tak ada pemilik di proses ini (mis. sisa server lama): baca ulang dulu, siapa tahu
                        # job baru saja selesai; bila masih 'berjalan' anggap terputus agar stream tidak menggantung
                        info = await asyncio.to_thread(s.store.get_job, job_id)
                        status = (info or {}).get("status", "hilang")
                        if status == "berjalan":
                            status = "terputus"
                    if status != "berjalan":  # job sudah menulis semua log sebelum status berubah
                        try:
                            total = len(await asyncio.to_thread(baca_log, path))
                        except OSError:
                            total = 0  # log hilang: tak ada yang bisa dibaca lagi
                        batas = time.monotonic() + BATAS_TUNGGU_TUNTAS_S
                if total is not None and (terkirim >= total or time.monotonic() > batas):
                    yield _sse(json.dumps({"status": status, "job_id": job_id}), "selesai")
                    return
                await asyncio.sleep(0.05)
        finally:
            berhenti.set()

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
