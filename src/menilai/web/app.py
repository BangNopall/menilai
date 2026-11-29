"""Pabrik aplikasi FastAPI: middleware, state bersama, dan pemasangan router."""
from __future__ import annotations

import mimetypes
import threading
import time
from pathlib import Path
from typing import Callable

from fastapi import Depends, FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, select_autoescape

from menilai.jobs import JobManager
from menilai.penilai import Penilai
from menilai.rubrik import Rubrik
from menilai.store import Store
from menilai.web.keamanan import _cek_origin, _host_ok
from menilai.web.routes import (bandingkan, batch, batch_aksi, cari, dokumen, kalibrasi, konsol, laporan, panduan,
                                pengaturan, rubrik, rubrik_edit, sistem, tinjau)
from menilai.web.umum import (BANTUAN, CACHE_MODEL_DETIK, CACHE_MODEL_GAGAL_DETIK, FITUR_AKTIF, HERE, LABEL_STATUS,
                              _MODEL_OK, PESAN_TERPUTUS, perintah_lanjut)


def create_app(store: Store, rubrics: dict[int, Rubrik], kerja: Path,
               penilai_factory: Callable[..., Penilai], log_dir: Path | None = None,
               daftar_model: Callable[[], list[str]] | None = None,
               jam: Callable[[], float] = time.monotonic,
               jobs: JobManager | None = None, rubrics_dir: Path | None = None) -> FastAPI:
    """``rubrics_dir``: folder ``modulNN.yaml`` yang dimuat; tanpa itu editor rubrik menolak menyimpan.
    ``rubrics`` dipakai bersama: editor mengganti entrinya DI TEMPAT (dict yang sama), sehingga job
    yang sudah memegang objek Rubrik lamanya tidak terpengaruh."""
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
    if jobs is None:  # JobManager milik app ini baru: job 'berjalan' di DB pasti sisa proses lama
        store.tandai_job_terputus()
    # pdf.js dimuat sebagai modul ES (.mjs); registri MIME sebagian sistem tidak mengenalnya, padahal
    # peramban menolak modul tanpa tipe JavaScript.
    mimetypes.add_type("text/javascript", ".mjs")
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    env = Environment(loader=FileSystemLoader(HERE / "templates"),
                      autoescape=select_autoescape(["html"]))
    env.globals["fitur_aktif"] = dict(FITUR_AKTIF)  # salinan per app: tes bisa menyalakan menu
    env.globals["label_status"] = LABEL_STATUS
    env.filters["waktu_lokal"] = konsol.waktu_lokal
    templates = Jinja2Templates(env=env)

    # Daftar model agy di-cache sebentar supaya halaman tidak memanggil agy tiap dimuat.
    cache_model: dict = {"sampai": None, "isi": [], "menyegarkan": False}
    kunci_model = threading.Lock()

    def model_tersedia() -> list[str]:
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

    def segarkan_model() -> None:
        with kunci_model:
            cache_model.update(sampai=None, isi=[])

    def render(request: Request, name: str, status_code: int = 200, **ctx):
        return templates.TemplateResponse(request, name, {"bantuan": BANTUAN, **ctx}, status_code=status_code)

    s = app.state
    s.store, s.rubrics, s.kerja = store, rubrics, kerja
    s.data_dir, s.log_dir = data_dir, log_dir
    s.rubrics_dir = Path(rubrics_dir) if rubrics_dir is not None else None
    s.penilai_factory = penilai_factory
    s.jobs = jobs if jobs is not None else JobManager(store, log_dir)
    s.progres, s.kunci = {}, threading.Lock()
    s.kunci_aksi = threading.Lock()  # cek-lalu-mulai/hapus pada batch tidak saling menyela
    s.render, s.model_tersedia, s.segarkan_model = render, model_tersedia, segarkan_model
    s.templates = templates

    app.include_router(bandingkan.router)
    app.include_router(batch.router)
    app.include_router(cari.router)
    app.include_router(batch_aksi.router)
    app.include_router(dokumen.router)
    app.include_router(kalibrasi.router)
    app.include_router(konsol.router)
    app.include_router(laporan.router)
    app.include_router(panduan.router)
    app.include_router(pengaturan.router)
    app.include_router(rubrik_edit.router)  # /rubrik/baru sebelum rute berparameter lain
    app.include_router(rubrik.router)
    app.include_router(sistem.router)
    app.include_router(tinjau.router)
    return app
