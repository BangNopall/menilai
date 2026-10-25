from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from starlette.background import BackgroundTask

from menilai.export import export_rows, ringkas_laporan, tulis_csv, tulis_xlsx
from menilai.jejak import Jejak, baca_log, format_baris, ringkas_event
from menilai.penilai import AgyError
from menilai.service import grade_folder
from menilai.web.keamanan import _nama_aman
from menilai.web.umum import (MODEL_DEFAULT, MODEL_LAIN, STATUS_MASALAH, _MODEL_OK, _cetak_event,
                              _terima_jejak, perintah_lanjut)

router = APIRouter()


def _halaman_batch(request: Request, status_code: int = 200, galat: str | None = None,
                   pilihan: dict | None = None):
    s = request.app.state
    return s.render(request, "batch.html", status_code, batches=list(reversed(s.store.daftar_batch())),
                    rubrics=s.rubrics, model_default=MODEL_DEFAULT, model_lain=MODEL_LAIN,
                    daftar_model=s.model_tersedia(), galat=galat, pilihan=pilihan or {})


# ---- beranda & batch ----
@router.get("/")
def beranda(request: Request):
    return _halaman_batch(request)


def _jalankan(s, bid: int, folder: Path, modul: int, model: str, jobs: int, paksa: bool = False):
    store, kunci, progres = s.store, s.kunci, s.progres

    def cb(done: int, total: int):
        with kunci:
            progres[bid].update(done=done, total=total)
    # Jalur log dicatat ke DB pada event pertama (path Jejak sudah terisi saat tampil dipanggil);
    # id batch sudah diketahui di sini, jadi tak perlu menunggu batch_mulai.
    dicatat = []
    jejak: Jejak | None = None

    def tampil(e: dict):
        _cetak_event(e)
        if not dicatat and jejak is not None and jejak.path is not None and jejak.path.exists():
            # tandai berhasil hanya setelah tulis DB sukses; bila raise, event berikutnya mencoba lagi
            store.set_batch_log(bid, str(jejak.path))
            dicatat.append(True)
    jejak = Jejak(s.log_dir, tampil=tampil)
    try:
        factory = s.penilai_factory
        penilai = factory(model, jejak) if _terima_jejak(factory) else factory(model)
        # grade_folder menulis status 'selesai' beserta ringkasan laporan bermasalah
        grade_folder(folder, modul, store, penilai, s.rubrics, s.kerja, model,
                     jobs=jobs, progress=cb, batch_id=bid, paksa_modul=paksa, jejak=jejak)
        with kunci:
            progres[bid]["state"] = "selesai"
    except Exception as e:
        pesan = str(e) or type(e).__name__
        try:
            store.set_batch_status(bid, "gagal", pesan)
        finally:
            with kunci:
                progres[bid].update(state="gagal", pesan=pesan)


@router.post("/batch")
def buat_batch(request: Request, modul: int = Form(...), model: str = Form(MODEL_DEFAULT),
               model_lain: str = Form(""), jobs: int = Form(4),
               paksa_modul: str = Form(""), files: list[UploadFile] = File(default=[])):
    try:
        return _proses_batch(request.app.state, modul, model, model_lain, jobs, paksa_modul, files)
    except HTTPException as e:
        if e.status_code != 400:
            raise
        # galat unggahan tampil di dalam form (status tetap 400), bukan halaman kosong
        return _halaman_batch(request, 400, str(e.detail),
                              {"modul": modul, "model": model, "model_lain": model_lain,
                               "jobs": jobs, "paksa": bool(paksa_modul)})


def _proses_batch(s, modul, model, model_lain, jobs, paksa_modul, files):
    store, kunci, progres = s.store, s.kunci, s.progres
    if modul not in s.rubrics:
        raise HTTPException(400, f"modul {modul} tidak dikenal")
    model = (model_lain if model == MODEL_LAIN else model).strip() or MODEL_DEFAULT
    if not _MODEL_OK.match(model):
        raise HTTPException(400, "nama model tidak valid")
    # Periksa model/login agy dulu agar kombinasi yang ditolak ketahuan sebelum batch dibuat.
    try:
        cek = getattr(s.penilai_factory(model), "cek_konfigurasi", None)
    except Exception:
        cek = None  # kegagalan pembuatan penilai dilaporkan oleh thread batch (status gagal)
    if cek is not None:
        try:
            cek()
        except AgyError as e:
            raise HTTPException(400, f"agy tidak bisa dipakai: {str(e)[:600]}")
    jobs = max(1, min(jobs, 16))
    valid = [(f, _nama_aman(f.filename)) for f in files]
    valid = [(f, n) for f, n in valid if n]
    if not valid:
        raise HTTPException(400, "unggah minimal satu file .pdf atau .docx")
    folder = s.kerja.parent / "uploads" / uuid.uuid4().hex
    folder.mkdir(parents=True)
    for f, n in valid:
        tujuan, i = folder / n, 1
        while tujuan.exists():
            tujuan = folder / f"{Path(n).stem}-{i}{Path(n).suffix}"
            i += 1
        with open(tujuan, "wb") as out:
            shutil.copyfileobj(f.file, out)
    bid = store.buat_batch(modul, model, folder=str(folder.resolve()), paksa=bool(paksa_modul))
    store.set_batch_status(bid, "berjalan")
    with kunci:
        progres[bid] = {"state": "berjalan", "done": 0, "total": 0, "pesan": ""}
    threading.Thread(target=_jalankan, args=(s, bid, folder, modul, model, jobs, bool(paksa_modul)),
                     daemon=True).start()
    return RedirectResponse(f"/batch/{bid}", status_code=303)


def _log_batch(s, batch: dict | None) -> Path | None:
    """Berkas log batch dari kolom DB; None bila tak ada/di luar log_dir/bukan berkas."""
    lp = (batch or {}).get("log_path")
    if not lp:
        return None
    try:
        p = Path(lp).resolve()
        if p.is_relative_to(s.log_dir.resolve()) and p.is_file():
            return p
    except (OSError, ValueError):
        pass
    return None


def _baca(p: Path, **kw) -> list[dict] | None:
    try:
        return baca_log(p, **kw)
    except OSError:
        return None


@router.get("/batch/{batch_id}/log")
def log_batch(request: Request, batch_id: int, errors: int = 0, tail: int = Query(200, ge=1, le=1000)):
    s = request.app.state
    p = _log_batch(s, s.store.get_batch(batch_id))
    semua = _baca(p) if p else None
    if semua is None:
        raise HTTPException(404, "log batch tidak ada")
    event = [e for e in semua if e.get("level") == "error"] if errors else semua
    event = event[-tail:]
    # `baris`: teks satu baris per event (format sama dengan panel log di server)
    return {"event": event, "baris": [format_baris(e) for e in event],
            "ringkasan": ringkas_event(semua)}


@router.get("/batch/{batch_id}/progress")
def progress(request: Request, batch_id: int):
    s = request.app.state
    kunci, progres = s.kunci, s.progres

    def gen():
        terakhir = None
        while True:
            with kunci:
                st = dict(progres.get(batch_id) or {"state": "selesai", "done": 0, "total": 0})
            data = {"done": st["done"], "total": st["total"]}
            if st["state"] == "gagal":
                yield f"event: gagal\ndata: {json.dumps({**data, 'pesan': st['pesan']})}\n\n"
                return
            if st["state"] == "selesai":
                yield f"event: selesai\ndata: {json.dumps(data)}\n\n"
                return
            if data != terakhir:
                yield f"data: {json.dumps(data)}\n\n"
                terakhir = data
            time.sleep(0.3)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/batch/{batch_id}")
def tabel(request: Request, batch_id: int, perlu_dicek: int = 0, masalah: int = 0,
          urut: str = ""):
    s = request.app.state
    store = s.store
    batch = store.get_batch(batch_id)
    if batch is None:
        raise HTTPException(404, "batch tidak ada")
    rubrik = s.rubrics.get(batch["modul"])
    if rubrik is None:
        raise HTTPException(404, f"rubrik modul {batch['modul']} tidak dimuat")
    antre: dict[int, int] = {}
    for r in store.antrean_review(batch_id):
        antre[r["laporan_id"]] = antre.get(r["laporan_id"], 0) + 1
    semua = store.laporan_batch(batch_id)
    baris = []
    for lap in semua:
        butir = {b["butir_id"]: b for b in store.butir_laporan(lap["id"])}
        sel, mirip = [], False
        for bt in rubrik.semua_butir():
            r = butir.get(bt.id)
            if r is None:
                sel.append({"id": bt.id, "kelas": "kosong", "skor": None})
                continue
            kelas = "override" if r["skor_override"] is not None else r["status"]
            mirip = mirip or "mirip-tinggi" in r["flag"]
            sel.append({"id": bt.id, "kelas": kelas, "skor": r["skor_akhir"],
                        "flag": r["flag"], "disetujui": r["disetujui"]})
        masalah_lap = lap["status"] in STATUS_MASALAH or "nim-ganda" in lap["flag"]
        rk = ringkas_laporan(lap, butir, rubrik)
        baris.append({"lap": lap, "sel": sel,
                      "total": rk["total"] if rk["lengkap"] else rk["total_sementara"],
                      "lengkap": rk["lengkap"],
                      "perlu": antre.get(lap["id"], 0), "mirip": mirip,
                      "masalah": masalah_lap})
    # angka strip ringkasan selalu untuk seluruh batch, sebelum filter
    ringkas = {"laporan": len(baris), "perlu": sum(1 for b in baris if b["perlu"]),
               "masalah": sum(1 for b in baris if b["masalah"])}
    if perlu_dicek:
        baris = [b for b in baris if b["perlu"]]
    if masalah:
        baris = [b for b in baris if b["masalah"]]
    if urut == "kemiripan":
        baris.sort(key=lambda b: not b["mirip"])
    with s.kunci:
        p = dict(s.progres.get(batch_id) or {})
    log = None
    lp = _log_batch(s, batch)
    semua_log = _baca(lp) if lp else None
    if semua_log is not None:
        log = {"ringkasan": ringkas_event(semua_log),
               "masalah": [dict(e, baris=format_baris(e)) for e in semua_log
                           if e.get("level") in ("warn", "error")][-20:]}
    return s.render(request, "tabel.html", log=log, batch=batch, rubrik=rubrik, baris=baris,
                    filt={"perlu_dicek": perlu_dicek, "masalah": masalah, "urut": urut},
                    ringkas=ringkas, progres=p if p.get("state") == "berjalan" else None,
                    perintah=perintah_lanjut(batch, s.data_dir))


def _berkas(s, batch_id: int, ext: str):
    batch = s.store.get_batch(batch_id)
    if batch is None or batch["modul"] not in s.rubrics:
        raise HTTPException(404, "batch tidak ada")
    rows = export_rows(s.store, batch["modul"], s.rubrics[batch["modul"]], batch_id)
    if not rows:
        raise HTTPException(404, "batch kosong")
    fd, tmp = tempfile.mkstemp(suffix="." + ext)
    os.close(fd)
    (tulis_csv if ext == "csv" else tulis_xlsx)(rows, Path(tmp))
    mt = "text/csv; charset=utf-8" if ext == "csv" else \
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return FileResponse(tmp, media_type=mt, filename=f"modul{batch['modul']}-batch{batch_id}.{ext}",
                        background=BackgroundTask(lambda: Path(tmp).unlink(missing_ok=True)))


@router.get("/batch/{batch_id}/export.csv")
def export_csv(request: Request, batch_id: int):
    return _berkas(request.app.state, batch_id, "csv")


@router.get("/batch/{batch_id}/export.xlsx")
def export_xlsx(request: Request, batch_id: int):
    return _berkas(request.app.state, batch_id, "xlsx")
