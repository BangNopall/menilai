"""Web UI review (spec 5.8): FastAPI + Jinja2 + JS vanila, hanya 127.0.0.1, tanpa aset eksternal."""
from __future__ import annotations

import inspect
import json
import math
import re
import shlex
import shutil
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.background import BackgroundTask

from menilai.jejak import TAMPIL_LIVE, Jejak, baca_log, format_baris, ringkas_event
from menilai.export import export_rows, ringkas_laporan, tulis_csv, tulis_xlsx
from menilai.penilai import AgyError, Penilai
from menilai.rubrik import Rubrik
from menilai.service import grade_folder
from menilai.store import Store

HERE = Path(__file__).resolve().parent
STATUS_MASALAH = ("gagal-ingest", "modul-berbeda", "gagal-nilai", "sebagian")
EKSTENSI_GAMBAR = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
MODEL_DEFAULT = "gemini-3.8-flash-medium"
MODEL_LAIN = "__lain__"  # nilai opsi "Model lain..." pada select model
CACHE_MODEL_DETIK = 60
CACHE_MODEL_GAGAL_DETIK = 10
_MODEL_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/\-]{0,79}$")
HOST_OK = {"localhost", "127.0.0.1", "[::1]"}
PESAN_TERPUTUS = "proses terhenti, lanjutkan dengan `{perintah}`"
STATUS_PERLU_DICEK = ("perlu_dicek", "menunggu")

# Penjelasan berbahasa biasa untuk flag yang dikeluarkan pipeline (merger.gabung dan
# Store.simpan_laporan untuk nim-ganda). Flag lain tampil apa adanya tanpa penjelasan.
PENJELASAN_FLAG: dict[str, str] = {
    "tidak-terpetakan": "Jawaban untuk butir ini tidak ditemukan di laporan, jadi skornya 0 sampai diperiksa.",
    "mirip-tinggi": "Jawaban sangat mirip dengan laporan lain di batch ini. Skor tidak diubah; periksa kemungkinan salinan.",
    "tanpa-screenshot": "Butir praktik tanpa screenshot. Skor otomatis dibatasi sampai bukti gambar diperiksa.",
    "placeholder": "Jawaban tampak masih berisi teks templat atau isian kosong, bukan jawaban sendiri.",
    "confidence-rendah": "Penilai otomatis kurang yakin dengan skornya. Cocokkan jawaban dengan kriteria.",
    "konflik-heuristik": "Jawaban tampak seperti templat, tetapi penilai otomatis memberi skor tinggi. Salah satunya keliru.",
    "segmentasi-agy": "Judul soal tidak terbaca, jadi potongan jawaban ini ditentukan agy. Pastikan potongannya benar.",
    "agy-gagal": "Penilai otomatis gagal menilai butir ini. Isi skor sendiri atau nilai ulang batch.",
    "nim-ganda": "NIM yang sama muncul di lebih dari satu laporan di batch ini.",
}


def perlu_dicek(r: dict | None) -> bool:
    """Butir masih menunggu keputusan asisten: perlu_dicek/menunggu dan belum disetujui."""
    return bool(r) and r["status"] in STATUS_PERLU_DICEK and not r["disetujui"]


def perintah_lanjut(batch: dict, data_dir: Path | None = None) -> str:
    """Perintah CLI persis untuk melanjutkan batch ini."""
    folder = shlex.quote(batch["folder"]) if batch.get("folder") else "<FOLDER>"
    cmd = f"menilai grade {folder} --modul {batch['modul']} --batch {batch['id']}"
    if batch.get("model"):
        cmd += f" --model {shlex.quote(batch['model'])}"
    if batch.get("paksa"):
        cmd += " --paksa-modul"
    if data_dir is not None:
        cmd += f" --data-dir {shlex.quote(str(Path(data_dir).resolve()))}"
    return cmd


def _host_ok(host: str) -> bool:
    """Host header tanpa port harus loopback (menangkis DNS rebinding)."""
    if host.startswith("["):
        nama = host[:host.find("]") + 1]
    else:
        nama = host.rsplit(":", 1)[0] if ":" in host else host
    return nama.lower() in HOST_OK


def uvicorn_args(port: int) -> dict:
    """Argumen uvicorn: selalu loopback."""
    return {"host": "127.0.0.1", "port": port}


def _cek_origin(request: Request) -> None:
    """CSRF-lite: POST harus same-origin (Origin cocok dengan Host) atau tanpa Origin."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "permintaan lintas situs ditolak")
    if origin is None:
        return
    if origin == "null" or urlparse(origin).netloc != request.headers.get("host", ""):
        raise HTTPException(403, "origin tidak cocok")


def _nama_aman(nama: str | None) -> str | None:
    dasar = (nama or "").replace("\\", "/").rsplit("/", 1)[-1]
    dasar = re.sub(r"[^\w.\- ()]", "_", dasar).lstrip(". ").strip()
    if Path(dasar).suffix.lower() not in (".pdf", ".docx") or len(dasar) <= 4:
        return None
    return dasar[:150]


def _bisa_float(s: str) -> float:
    v = float(s.strip().replace(",", "."))
    if not math.isfinite(v):
        raise ValueError
    return v


def _cetak_event(e: dict) -> None:
    """Baris live ke terminal server (gaya non-TTY seperti CLI: satu baris per event)."""
    if e.get("level") not in ("warn", "error") and e.get("jenis") not in TAMPIL_LIVE:
        return
    print(format_baris(e), file=sys.stderr, flush=True)


def _terima_jejak(factory) -> bool:
    """True bila factory menerima argumen kedua (jejak); factory lama satu argumen tetap jalan."""
    try:
        params = inspect.signature(factory).parameters.values()
    except (TypeError, ValueError):
        return False
    posisi = [p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    return len(posisi) >= 2 or any(p.kind == p.VAR_POSITIONAL for p in params)


def create_app(store: Store, rubrics: dict[int, Rubrik], kerja: Path,
               penilai_factory: Callable[..., Penilai], log_dir: Path | None = None,
               daftar_model: Callable[[], list[str]] | None = None,
               jam: Callable[[], float] = time.monotonic) -> FastAPI:
    kerja = Path(kerja)
    log_dir = Path(log_dir) if log_dir is not None else kerja.parent / "log"
    app = FastAPI(title="MENILAI", docs_url=None, redoc_url=None, openapi_url=None,
                  dependencies=[Depends(_cek_origin)])

    @app.middleware("http")
    async def _host_allowlist(request: Request, call_next):
        if not _host_ok(request.headers.get("host", "")):
            return PlainTextResponse("Host tidak diizinkan", status_code=400)
        return await call_next(request)

    data_dir = kerja.parent
    store.tandai_terputus(lambda b: PESAN_TERPUTUS.format(perintah=perintah_lanjut(b, data_dir)))
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    env = Environment(loader=FileSystemLoader(HERE / "templates"),
                      autoescape=select_autoescape(["html"]))
    templates = Jinja2Templates(env=env)
    progres: dict[int, dict] = {}
    kunci = threading.Lock()

    def render(request: Request, name: str, status_code: int = 200, **ctx):
        return templates.TemplateResponse(request, name, ctx, status_code=status_code)

    # Daftar model agy di-cache sebentar supaya halaman tidak memanggil agy tiap dimuat.
    cache_model: dict = {"sampai": None, "isi": [], "menyegarkan": False}
    kunci_model = threading.Lock()

    def _model_tersedia() -> list[str]:
        """Kunci hanya menjaga entri cache; daftar_model() (bisa puluhan detik) dipanggil di luar kunci.
        Satu pemanggil menyegarkan, yang lain langsung memakai nilai lama (atau kosong = fallback)."""
        if daftar_model is None:
            return []
        with kunci_model:
            if cache_model["sampai"] is not None and jam() < cache_model["sampai"]:
                return cache_model["isi"]
            if cache_model["menyegarkan"]:
                return cache_model["isi"]
            cache_model["menyegarkan"] = True
        try:
            try:
                isi = [m for m in daftar_model() if isinstance(m, str) and _MODEL_OK.match(m)]
            except Exception:
                isi = []
        finally:
            with kunci_model:
                cache_model["menyegarkan"] = False
        with kunci_model:
            # sukses 60 s; gagal/kosong hanya 10 s agar cepat pulih
            cache_model.update(sampai=jam() + (CACHE_MODEL_DETIK if isi else CACHE_MODEL_GAGAL_DETIK), isi=isi)
        return isi

    def _halaman_batch(request: Request, status_code: int = 200, galat: str | None = None,
                       pilihan: dict | None = None):
        return render(request, "batch.html", status_code, batches=list(reversed(store.daftar_batch())),
                      rubrics=rubrics, model_default=MODEL_DEFAULT, model_lain=MODEL_LAIN,
                      daftar_model=_model_tersedia(), galat=galat, pilihan=pilihan or {})

    # ---- beranda & batch ----
    @app.get("/")
    def beranda(request: Request):
        return _halaman_batch(request)

    def _jalankan(bid: int, folder: Path, modul: int, model: str, jobs: int, paksa: bool = False):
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
        jejak = Jejak(log_dir, tampil=tampil)
        try:
            penilai = penilai_factory(model, jejak) if _terima_jejak(penilai_factory) else penilai_factory(model)
            # grade_folder menulis status 'selesai' beserta ringkasan laporan bermasalah
            grade_folder(folder, modul, store, penilai, rubrics, kerja, model,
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

    @app.post("/batch")
    def buat_batch(request: Request, modul: int = Form(...), model: str = Form(MODEL_DEFAULT),
                   model_lain: str = Form(""), jobs: int = Form(4),
                   paksa_modul: str = Form(""), files: list[UploadFile] = File(default=[])):
        try:
            return _proses_batch(modul, model, model_lain, jobs, paksa_modul, files)
        except HTTPException as e:
            if e.status_code != 400:
                raise
            # galat unggahan tampil di dalam form (status tetap 400), bukan halaman kosong
            return _halaman_batch(request, 400, str(e.detail),
                                  {"modul": modul, "model": model, "model_lain": model_lain,
                                   "jobs": jobs, "paksa": bool(paksa_modul)})

    def _proses_batch(modul, model, model_lain, jobs, paksa_modul, files):
        if modul not in rubrics:
            raise HTTPException(400, f"modul {modul} tidak dikenal")
        model = (model_lain if model == MODEL_LAIN else model).strip() or MODEL_DEFAULT
        if not _MODEL_OK.match(model):
            raise HTTPException(400, "nama model tidak valid")
        # Periksa model/login agy dulu agar kombinasi yang ditolak ketahuan sebelum batch dibuat.
        try:
            cek = getattr(penilai_factory(model), "cek_konfigurasi", None)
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
        folder = kerja.parent / "uploads" / uuid.uuid4().hex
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
        threading.Thread(target=_jalankan, args=(bid, folder, modul, model, jobs, bool(paksa_modul)),
                         daemon=True).start()
        return RedirectResponse(f"/batch/{bid}", status_code=303)

    def _log_batch(batch: dict | None) -> Path | None:
        """Berkas log batch dari kolom DB; None bila tak ada/di luar log_dir/bukan berkas."""
        lp = (batch or {}).get("log_path")
        if not lp:
            return None
        try:
            p = Path(lp).resolve()
            if p.is_relative_to(log_dir.resolve()) and p.is_file():
                return p
        except (OSError, ValueError):
            pass
        return None

    def _baca(p: Path, **kw) -> list[dict] | None:
        try:
            return baca_log(p, **kw)
        except OSError:
            return None

    @app.get("/batch/{batch_id}/log")
    def log_batch(batch_id: int, errors: int = 0, tail: int = Query(200, ge=1, le=1000)):
        p = _log_batch(store.get_batch(batch_id))
        semua = _baca(p) if p else None
        if semua is None:
            raise HTTPException(404, "log batch tidak ada")
        event = [e for e in semua if e.get("level") == "error"] if errors else semua
        event = event[-tail:]
        # `baris`: teks satu baris per event (format sama dengan panel log di server)
        return {"event": event, "baris": [format_baris(e) for e in event],
                "ringkasan": ringkas_event(semua)}

    @app.get("/batch/{batch_id}/progress")
    def progress(batch_id: int):
        def gen():
            terakhir = None
            while True:
                with kunci:
                    s = dict(progres.get(batch_id) or {"state": "selesai", "done": 0, "total": 0})
                data = {"done": s["done"], "total": s["total"]}
                if s["state"] == "gagal":
                    yield f"event: gagal\ndata: {json.dumps({**data, 'pesan': s['pesan']})}\n\n"
                    return
                if s["state"] == "selesai":
                    yield f"event: selesai\ndata: {json.dumps(data)}\n\n"
                    return
                if data != terakhir:
                    yield f"data: {json.dumps(data)}\n\n"
                    terakhir = data
                time.sleep(0.3)
        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/batch/{batch_id}")
    def tabel(request: Request, batch_id: int, perlu_dicek: int = 0, masalah: int = 0,
              urut: str = ""):
        batch = store.get_batch(batch_id)
        if batch is None:
            raise HTTPException(404, "batch tidak ada")
        rubrik = rubrics.get(batch["modul"])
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
        with kunci:
            p = dict(progres.get(batch_id) or {})
        log = None
        lp = _log_batch(batch)
        semua_log = _baca(lp) if lp else None
        if semua_log is not None:
            log = {"ringkasan": ringkas_event(semua_log),
                   "masalah": [dict(e, baris=format_baris(e)) for e in semua_log
                               if e.get("level") in ("warn", "error")][-20:]}
        return render(request, "tabel.html", log=log, batch=batch, rubrik=rubrik, baris=baris,
                      filt={"perlu_dicek": perlu_dicek, "masalah": masalah, "urut": urut},
                      ringkas=ringkas, progres=p if p.get("state") == "berjalan" else None,
                      perintah=perintah_lanjut(batch, data_dir))

    def _berkas(batch_id: int, ext: str):
        batch = store.get_batch(batch_id)
        if batch is None or batch["modul"] not in rubrics:
            raise HTTPException(404, "batch tidak ada")
        rows = export_rows(store, batch["modul"], rubrics[batch["modul"]], batch_id)
        if not rows:
            raise HTTPException(404, "batch kosong")
        fd, tmp = tempfile.mkstemp(suffix="." + ext)
        import os
        os.close(fd)
        (tulis_csv if ext == "csv" else tulis_xlsx)(rows, Path(tmp))
        mt = "text/csv; charset=utf-8" if ext == "csv" else \
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return FileResponse(tmp, media_type=mt, filename=f"modul{batch['modul']}-batch{batch_id}.{ext}",
                            background=BackgroundTask(lambda: Path(tmp).unlink(missing_ok=True)))

    @app.get("/batch/{batch_id}/export.csv")
    def export_csv(batch_id: int):
        return _berkas(batch_id, "csv")

    @app.get("/batch/{batch_id}/export.xlsx")
    def export_xlsx(batch_id: int):
        return _berkas(batch_id, "xlsx")

    # ---- detail & override ----
    def _lap_rubrik(laporan_id: int):
        lap = store.get_laporan(laporan_id)
        if lap is None:
            raise HTTPException(404, "laporan tidak ada")
        batch = store.get_batch(lap["batch_id"])
        rubrik = rubrics.get(batch["modul"])
        if rubrik is None:
            raise HTTPException(404, "rubrik tidak dimuat")
        return lap, batch, rubrik

    @app.get("/laporan/{laporan_id}")
    def detail(request: Request, laporan_id: int):
        lap, batch, rubrik = _lap_rubrik(laporan_id)
        butir = {b["butir_id"]: b for b in store.butir_laporan(laporan_id)}
        jawaban = store.jawaban_laporan(laporan_id)
        item = []
        for bag in rubrik.bagian:
            for bt in bag.butir:
                r = butir.get(bt.id)
                desk = {k.id: k.deskripsi for k in bt.kriteria}
                krit = [{**k, "deskripsi": desk.get(k.get("id"), "")} for k in (r["kriteria"] if r else [])]
                item.append({"butir": bt, "bagian": bag.judul, "r": r, "krit": krit,
                             "jawab": jawaban.get(bt.id), "perlu": perlu_dicek(r)})
        perlu = [x["butir"].id for x in item if x["perlu"]]
        ids = [x["id"] for x in store.laporan_batch(lap["batch_id"])]
        i = ids.index(laporan_id)
        return render(request, "detail.html", lap=lap, batch=batch, rubrik=rubrik, item=item,
                      ringkas=ringkas_laporan(lap, butir, rubrik),
                      prev_id=ids[i - 1] if i > 0 else None,
                      next_id=ids[i + 1] if i + 1 < len(ids) else None,
                      next_perlu=perlu[0] if perlu else None, jumlah_perlu=len(perlu),
                      penjelasan_flag=PENJELASAN_FLAG,
                      galat=request.query_params.get("galat"))

    def _butir_ada(laporan_id: int, butir_id: str):
        lap, batch, rubrik = _lap_rubrik(laporan_id)
        bt = next((b for b in rubrik.semua_butir() if b.id == butir_id), None)
        row = next((b for b in store.butir_laporan(laporan_id) if b["butir_id"] == butir_id), None)
        if bt is None or row is None:
            raise HTTPException(404, "butir tidak ada")
        return bt, row

    @app.post("/laporan/{laporan_id}/butir/{butir_id}")
    def override(laporan_id: int, butir_id: str, skor: str = Form(""), feedback: str = Form(""),
                 disetujui: str = Form("")):
        bt, row = _butir_ada(laporan_id, butir_id)
        nilai = None
        if skor.strip():
            try:
                nilai = _bisa_float(skor)
            except ValueError:
                raise HTTPException(400, "skor harus angka")
            if not 0 <= nilai <= bt.bobot:
                raise HTTPException(400, f"skor harus 0..{bt.bobot:g}")
        if disetujui and nilai is None and row["skor_akhir"] is None:
            raise HTTPException(400, "butir belum bernilai; isi skor override untuk menyetujui")
        efektif = row["feedback_override"] if row["feedback_override"] is not None else row["feedback"]
        fb = feedback.replace("\r\n", "\n")
        fb_baru = fb if fb != (efektif or "") else None
        store.set_override(laporan_id, butir_id, nilai, fb_baru, bool(disetujui))
        return RedirectResponse(f"/laporan/{laporan_id}#b-{butir_id}", status_code=303)

    @app.post("/laporan/{laporan_id}/butir/{butir_id}/reset")
    def reset(laporan_id: int, butir_id: str):
        _butir_ada(laporan_id, butir_id)
        store.hapus_override(laporan_id, butir_id)
        return RedirectResponse(f"/laporan/{laporan_id}#b-{butir_id}", status_code=303)

    # ---- gambar (hanya di dalam kerja) ----
    @app.get("/gambar/{path:path}")
    def gambar(path: str):
        try:
            dasar = kerja.resolve()
            target = (dasar / path).resolve()
            ok = target.is_relative_to(dasar) and target.is_file()
        except (OSError, ValueError):
            ok = False
        if not ok or target.suffix.lower() not in EKSTENSI_GAMBAR:
            raise HTTPException(404, "tidak ada")
        return FileResponse(target, media_type=EKSTENSI_GAMBAR[target.suffix.lower()])

    @app.get("/rubrik")
    def halaman_rubrik(request: Request):
        return render(request, "rubrik.html", rubrics=sorted(rubrics.items()))

    return app
