from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from starlette.background import BackgroundTask

from menilai import operasi, settings
from menilai.export import (STATUS_TANPA_NILAI, butir_belum_selesai, export_rows, ringkas_laporan, tulis_csv,
                            tulis_xlsx)
from menilai.jejak import baca_log, format_baris, ringkas_event
from menilai.store import FLAG_KALIBRASI_BURUK
from menilai.web.keamanan import _nama_aman, wajib_header
from menilai.web.routes.batch_aksi import (baca_timeout, buat_dan_mulai_batch, periksa_agy,
                                                 periksa_folder_lokal)
from menilai.web.umum import MODEL_DEFAULT, MODEL_LAIN, STATUS_MASALAH, _MODEL_OK, _bisa_float, perintah_lanjut

router = APIRouter()


def _halaman_batch(request: Request, status_code: int = 200, galat: str | None = None,
                   pilihan: dict | None = None):
    s = request.app.state
    bawaan = settings.muat(s.data_dir)
    job_terakhir: dict[int, dict] = {}
    for j in s.store.daftar_job(500):  # terbaru dulu: simpan yang pertama per batch
        if j.get("batch_id") is not None:
            job_terakhir.setdefault(j["batch_id"], j)
    ringkas = operasi.ringkas_status(s.store, s.rubrics)
    langkah = operasi.langkah_berikutnya(ringkas)
    ringkas.reverse()
    for b in ringkas:
        b["job"] = job_terakhir.get(b["id"])
    return s.render(request, "batch.html", status_code, batches=ringkas, langkah=langkah,
                    rubrics=s.rubrics, model_default=bawaan.model or MODEL_DEFAULT, model_lain=MODEL_LAIN,
                    daftar_model=s.model_tersedia(), galat=galat, pilihan=pilihan or {}, bawaan=bawaan)


# ---- beranda & batch ----
@router.get("/")
def beranda(request: Request):
    return _halaman_batch(request)


@router.post("/batch", dependencies=[Depends(wajib_header)])
def buat_batch(request: Request, modul: int = Form(...), model: str = Form(MODEL_DEFAULT),
               model_lain: str = Form(""), jobs: int = Form(4),
               paksa_modul: str = Form(""), folder_lokal: str = Form(""), timeout: str = Form(""),
               tenang: str = Form(""), files: list[UploadFile] = File(default=[])):
    try:
        return _proses_batch(request.app.state, modul, model, model_lain, jobs, paksa_modul, files,
                             folder_lokal, timeout, bool(tenang))
    except HTTPException as e:
        if e.status_code != 400:
            raise
        # galat unggahan tampil di dalam form (status tetap 400), bukan halaman kosong
        return _halaman_batch(request, 400, str(e.detail),
                              {"modul": modul, "model": model, "model_lain": model_lain,
                               "jobs": jobs, "paksa": bool(paksa_modul), "folder_lokal": folder_lokal,
                               "timeout": timeout, "tenang": bool(tenang),
                               "sumber": "folder" if folder_lokal.strip() else "unggah"})


def _proses_batch(s, modul, model, model_lain, jobs, paksa_modul, files, folder_lokal="",
                  timeout="", tenang=False):
    if modul not in s.rubrics:
        raise HTTPException(400, f"modul {modul} tidak dikenal")
    model = (model_lain if model == MODEL_LAIN else model).strip() or MODEL_DEFAULT
    if not _MODEL_OK.match(model):
        raise HTTPException(400, "nama model tidak valid")
    batas = baca_timeout(timeout)
    valid = [(f, _nama_aman(f.filename)) for f in files]
    valid = [(f, n) for f, n in valid if n]
    lokal = None
    if folder_lokal.strip():
        if valid:
            raise HTTPException(400, "Pilih salah satu: unggah berkas atau folder di komputer ini.")
        lokal = periksa_folder_lokal(folder_lokal, s.data_dir)
    # Periksa model/login agy dulu agar kombinasi yang ditolak ketahuan sebelum batch dibuat.
    periksa_agy(s, model)
    jobs = max(1, min(jobs, 16))
    if lokal is not None:
        folder = lokal
    else:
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
    bid, _ = buat_dan_mulai_batch(s, modul=modul, model=model, folder=folder, paksa=bool(paksa_modul),
                               jobs=jobs, timeout=batas, tenang=tenang)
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
            if st["state"] != "berjalan":  # selesai atau dibatalkan
                yield f"event: selesai\ndata: {json.dumps({**data, 'status': st['state']})}\n\n"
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
    buruk = operasi.kalibrasi_buruk(store, s.rubrics, batch)
    for r in store.antrean_review(batch_id, buruk):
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
                        "flag": r["flag"] + ([FLAG_KALIBRASI_BURUK] if bt.id in buruk else []),
                        "disetujui": r["disetujui"]})
        masalah_lap = lap["status"] in STATUS_MASALAH or "nim-ganda" in lap["flag"]
        rk = ringkas_laporan(lap, butir, rubrik)
        baris.append({"lap": lap, "sel": sel,
                      "total": rk["total"] if rk["lengkap"] else rk["total_sementara"],
                      "lengkap": rk["lengkap"],
                      "belum": next((bt.id for bt in rubrik.semua_butir()
                                     if lap["status"] not in STATUS_TANPA_NILAI and butir_belum_selesai(butir.get(bt.id))), None),
                      "perlu": antre.get(lap["id"], 0), "mirip": mirip,
                      "masalah": masalah_lap})
    # angka strip ringkasan selalu untuk seluruh batch, sebelum filter
    baris_semua = list(baris)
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
    berjalan = s.jobs.aktif_untuk_batch(batch_id) is not None
    n_tunggu = sum(1 for b in baris_semua for x in b["sel"] if x["kelas"] == "menunggu")
    aksi = {"berjalan": berjalan, "menunggu": n_tunggu,
            "lanjut": not berjalan and batch["status"] in ("dibatalkan", "terputus", "gagal")
            and bool(batch.get("folder"))}
    langkah = operasi.langkah_tabel([{"id": b["lap"]["id"], "lengkap": b["lengkap"], "belum": b["belum"]}
                                     for b in baris_semua])
    return s.render(request, "tabel.html", log=log, langkah=langkah, batch=batch, rubrik=rubrik, baris=baris, aksi=aksi,
                    filt={"perlu_dicek": perlu_dicek, "masalah": masalah, "urut": urut},
                    ringkas=ringkas, progres=p if p.get("state") == "berjalan" else None,
                    perintah=perintah_lanjut(batch, s.data_dir))


@router.post("/batch/{batch_id}/setujui-massal", dependencies=[Depends(wajib_header)])
async def setujui_massal(request: Request, batch_id: int):
    """Setujui sekaligus butir ber-confidence di atas ambang tanpa flag berbahaya (Store.setujui_massal).

    Isian ``ambang`` (0..1; form atau JSON) dan ``pratinjau`` (1 = hanya hitung). Selalu JSON ``{jumlah}``."""
    s = request.app.state
    batch = s.store.get_batch(batch_id)
    if batch is None:
        raise HTTPException(404, "batch tidak ada")
    if batch["modul"] not in s.rubrics:  # tanpa rubrik flag kalibrasi-buruk tak terhitung: jangan setujui buta
        raise HTTPException(404, f"rubrik modul {batch['modul']} tidak dimuat")
    buruk = operasi.kalibrasi_buruk(s.store, s.rubrics, batch)
    try:
        if "json" in request.headers.get("content-type", ""):
            isi = await request.json()
            if not isinstance(isi, dict):
                raise ValueError
        else:
            isi = dict(await request.form())
    except ValueError:
        raise HTTPException(400, "isian tidak terbaca")
    try:
        ambang = _bisa_float(str(isi.get("ambang", "")))
    except ValueError:
        raise HTTPException(400, "ambang harus angka 0 sampai 1")
    if not 0 <= ambang <= 1:
        raise HTTPException(400, "ambang harus angka 0 sampai 1")
    pratinjau = str(isi.get("pratinjau", "")).strip().lower() in ("1", "true", "on", "ya")
    if not pratinjau and s.jobs.aktif_untuk_batch(batch_id) is not None:
        raise HTTPException(409, "Batch sedang dinilai; tunggu selesai atau batalkan dulu.")
    if not pratinjau and str(isi.get("harap", "")).strip() != "":
        try:
            harap = int(str(isi["harap"]).strip())
        except ValueError:
            raise HTTPException(400, "harap harus bilangan bulat")
        if s.store.setujui_massal(batch_id, ambang, hanya_hitung=True, kalibrasi_buruk=buruk) != harap:
            raise HTTPException(409, "Jumlah butir berubah sejak dihitung; hitung ulang.")
    return {"jumlah": s.store.setujui_massal(batch_id, ambang, hanya_hitung=pratinjau, kalibrasi_buruk=buruk)}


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


# Ekspor per modul: batch terakhir modul itu. Berkas ditulis ke path sementara (bukan data_dir/export
# seperti CLI) supaya folder data tidak dipenuhi salinan; dihapus setelah respons terkirim.
_TIPE_EKSPOR = {"csv": "text/csv; charset=utf-8",
                "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


@router.get("/ekspor/modul/{modul:int}.{fmt}")
def ekspor_modul(request: Request, modul: int, fmt: str):
    s = request.app.state
    if fmt not in _TIPE_EKSPOR:
        raise HTTPException(404, "Format ekspor tidak dikenal. Pakai .csv atau .xlsx.")
    if modul not in s.rubrics:
        raise HTTPException(404, f"Modul {modul} tidak dikenal.")
    fd, tmp = tempfile.mkstemp(suffix="." + fmt)
    os.close(fd)
    try:
        operasi.ekspor_modul(s.store, modul, s.rubrics[modul], fmt, Path(tmp), s.data_dir)
    except operasi.OperasiGalat:
        Path(tmp).unlink(missing_ok=True)
        raise HTTPException(404, f"Belum ada batch untuk modul {modul}. Nilai laporan dulu, lalu ekspor.")
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return FileResponse(tmp, media_type=_TIPE_EKSPOR[fmt], filename=f"modul{modul}.{fmt}",
                        background=BackgroundTask(lambda: Path(tmp).unlink(missing_ok=True)))
