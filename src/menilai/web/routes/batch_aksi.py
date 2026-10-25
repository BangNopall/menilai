"""Siklus batch di web: folder lokal, menjalankan grade lewat JobManager, lanjut, batal, hapus.

Semua rute di sini memulai job atau mengubah data, jadi wajib header ``X-Menilai: 1``
(form di halaman dikirim lewat fetch oleh app.js; form lintas situs tidak bisa memasang header).
"""
from __future__ import annotations

import inspect
import math
import os
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from menilai import operasi, settings
from menilai.jobs import JobBentrok, JobDibatalkan
from menilai.operasi import OperasiGalat, RencanaGrade
from menilai.penilai import AgyError
from menilai.web.keamanan import wajib_header
from menilai.web.umum import _cetak_event, _terima_jejak

router = APIRouter(dependencies=[Depends(wajib_header)])

EKSTENSI = (".pdf", ".docx")
TIMEOUT_MIN, TIMEOUT_MAKS = 30, 1800


# ---- validasi masukan ----
def periksa_folder_lokal(teks: str) -> Path:
    """Folder lokal yang sah -> path aslinya (resolve). Melempar HTTPException 400 dengan pesan.

    Aturan: path absolut (``~`` boleh); ``..`` dinormalisasi secara leksikal LEBIH DULU, lalu
    hasilnya yang diperiksa: harus ada, berupa folder, dan bukan symlink. Berkas .pdf/.docx di
    dalamnya yang berupa symlink harus menunjuk ke dalam folder itu sendiri. Symlink pada folder
    leluhur (mis. /tmp -> /private/tmp di macOS) dibiarkan; yang disimpan dan dinilai adalah
    path hasil resolve, jadi yang dicek sama dengan yang dipakai."""
    mentah = (teks or "").strip()
    if "\x00" in mentah:
        raise HTTPException(400, "Path folder tidak valid.")
    p = os.path.expanduser(mentah)
    if not os.path.isabs(p):
        raise HTTPException(400, "Tulis path lengkap folder, mulai dari / (atau ~).")
    normal = Path(os.path.normpath(p))
    if normal.is_symlink():
        raise HTTPException(400, f"Folder {normal} adalah symlink. Pilih folder aslinya.")
    if not normal.exists():
        raise HTTPException(400, f"Folder tidak ditemukan: {normal}")
    if not normal.is_dir():
        raise HTTPException(400, f"Bukan folder: {normal}")
    try:
        asli = normal.resolve(strict=True)
        isi = sorted(asli.iterdir())
    except OSError:
        raise HTTPException(400, f"Folder tidak bisa dibaca: {normal}")
    keluar, ada = [], False
    for x in isi:
        if x.suffix.lower() not in EKSTENSI:
            continue
        if x.is_symlink():
            try:
                tujuan = x.resolve(strict=True)
            except OSError:
                keluar.append(x.name)
                continue
            if not tujuan.is_relative_to(asli):
                keluar.append(x.name)
                continue
        ada = ada or x.is_file()
    if keluar:
        raise HTTPException(400, "Folder berisi symlink ke luar folder: " + ", ".join(keluar[:5])
                            + ". Salin berkas aslinya ke folder ini.")
    if not ada:
        raise HTTPException(400, f"Folder tidak berisi berkas .pdf atau .docx: {normal}")
    return asli


def baca_timeout(teks: str) -> float | None:
    """'' -> None (pakai bawaan penilai); selain itu angka 30..1800 detik."""
    teks = (teks or "").strip().replace(",", ".")
    if not teks:
        return None
    try:
        v = float(teks)
    except ValueError:
        v = math.nan
    if not math.isfinite(v) or not TIMEOUT_MIN <= v <= TIMEOUT_MAKS:
        raise HTTPException(400, f"Batas waktu harus {TIMEOUT_MIN} sampai {TIMEOUT_MAKS} detik.")
    return v


# ---- menjalankan grade sebagai job ----
def _terima_timeout(factory) -> bool:
    try:
        ps = inspect.signature(factory).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == "timeout" or p.kind == p.VAR_KEYWORD for p in ps)


def buat_penilai(factory, model: str, jejak, timeout: float | None):
    kw = {"timeout": timeout} if timeout is not None and _terima_timeout(factory) else {}
    return factory(model, jejak, **kw) if _terima_jejak(factory) else factory(model, **kw)


def mulai_grade(s, bid: int, rencana: RencanaGrade, *, modul: int, jobs: int,
                timeout: float | None, tenang: bool, ekstra: dict | None = None) -> int:
    """Jalankan grade batch ``bid`` lewat JobManager; JobBentrok -> HTTP 409.

    Progres untuk SSE /progress dipasang sebelum job dimulai agar klien yang langsung
    berlangganan tidak melihat 'selesai' palsu."""
    store, kunci, progres = s.store, s.kunci, s.progres
    argumen = {"batch": bid, "modul": modul, "folder": str(rencana.folder), "model": rencana.model,
               "jobs": jobs, "timeout": timeout, "tenang": tenang,
               "paksa_modul": rencana.paksa_modul, **(ekstra or {})}
    dicatat: list[bool] = []
    jejak_ref: dict = {}

    def catat_log():
        j = jejak_ref.get("j")
        if dicatat or j is None or j.path is None:
            return
        try:  # tandai berhasil hanya setelah tulis DB sukses; bila gagal, event berikutnya mencoba lagi
            store.set_batch_log(bid, str(j.path))
            dicatat.append(True)
        except Exception:
            pass

    def tampil(e: dict):
        if not tenang:
            _cetak_event(e)
        catat_log()

    def cb(done: int, total: int):
        with kunci:
            progres[bid].update(done=done, total=total)

    def fungsi(jejak, batal):
        jejak_ref["j"] = jejak
        catat_log()
        try:
            store.set_batch_status(bid, "berjalan")
            penilai = buat_penilai(s.penilai_factory, rencana.model, jejak, timeout)
            operasi.jalankan_grade(rencana, modul=modul, store=store, rubrics=s.rubrics,
                                   penilai=penilai, kerja=s.kerja, jobs=jobs, progress=cb,
                                   jejak=jejak, batal=batal)
        except Exception as e:
            pesan = str(e) or type(e).__name__
            try:
                store.set_batch_status(bid, "gagal", pesan)
            finally:
                with kunci:
                    progres[bid].update(state="gagal", pesan=pesan)
            raise
        info = store.get_batch(bid) or {}
        status = info.get("status")
        with kunci:
            progres[bid]["state"] = "dibatalkan" if status == "dibatalkan" else "selesai"
        if status == "dibatalkan":
            raise JobDibatalkan(info.get("pesan") or "dibatalkan")
        return info.get("pesan")

    with kunci:
        lama = progres.get(bid)
        pasang = not (lama and lama.get("state") == "berjalan")
        if pasang:
            progres[bid] = {"state": "berjalan", "done": 0, "total": 0, "pesan": ""}
    try:
        return s.jobs.mulai("grade", argumen, fungsi, batch_id=bid, tampil=tampil)
    except BaseException as e:
        if pasang:
            with kunci:
                if lama is None:
                    progres.pop(bid, None)
                else:
                    progres[bid] = lama
        if isinstance(e, JobBentrok):
            raise HTTPException(409, "Batch ini sedang dinilai. Tunggu selesai atau batalkan dulu.")
        raise


def periksa_agy(s, model: str) -> None:
    """Periksa model/login agy sebelum batch dibuat; masalahnya -> HTTP 400."""
    try:
        cek = getattr(s.penilai_factory(model), "cek_konfigurasi", None)
    except Exception:
        cek = None  # kegagalan pembuatan penilai dilaporkan oleh job batch (status gagal)
    if cek is not None:
        try:
            cek()
        except AgyError as e:
            raise HTTPException(400, f"agy tidak bisa dipakai: {str(e)[:600]}")


def buat_dan_mulai_batch(s, *, modul: int, model: str, folder: Path, paksa: bool, jobs: int,
                         timeout: float | None, tenang: bool) -> tuple[int, int]:
    """Buat batch baru untuk ``folder`` lalu jalankan grade; gagal memulai -> batch 'gagal'.

    Mengembalikan (id batch, id job). Satu-satunya pintu pembuatan batch baru (halaman Batch dan konsol)."""
    store = s.store
    bid = store.buat_batch(modul, model, folder=str(folder.resolve()), paksa=bool(paksa))
    store.set_batch_status(bid, "berjalan")
    rencana = RencanaGrade(folder=folder, batch_id=bid, model=model, paksa_modul=bool(paksa))
    try:
        job_id = mulai_grade(s, bid, rencana, modul=modul, jobs=jobs, timeout=timeout, tenang=tenang)
    except Exception as e:
        store.set_batch_status(bid, "gagal", f"gagal memulai: {e}")
        raise
    return bid, job_id


# ---- aksi pada batch yang sudah ada ----
def _batch(s, batch_id: int) -> dict:
    b = s.store.get_batch(batch_id)
    if b is None:
        raise HTTPException(404, "batch tidak ada")
    return b


def n_menunggu(store, batch_id: int) -> int:
    return sum(1 for lap in store.laporan_batch(batch_id)
               for r in store.butir_laporan(lap["id"]) if r["status"] == "menunggu")


def _lanjutkan(request: Request, batch_id: int, ekstra: dict | None = None):
    s = request.app.state
    with s.kunci_aksi:
        b = _batch(s, batch_id)
        if ekstra and n_menunggu(s.store, batch_id) == 0 and s.jobs.aktif_untuk_batch(batch_id) is None:
            raise HTTPException(400, "Tidak ada butir yang menunggu di batch ini.")
        try:
            rencana = operasi.siapkan_grade(s.store, s.rubrics, folder=None, modul=b["modul"], model=None,
                                            resume=False, batch=batch_id, paksa_modul=False)
        except OperasiGalat as e:
            raise HTTPException(400, str(e))
        p = settings.muat(s.data_dir)  # --resume di CLI juga memakai jobs/timeout bawaan
        mulai_grade(s, batch_id, rencana, modul=b["modul"], jobs=p.jobs, timeout=p.timeout,
                    tenang=p.tenang, ekstra=ekstra)
    return RedirectResponse(f"/batch/{batch_id}", status_code=303)


@router.post("/batch/{batch_id}/lanjut")
def lanjut(request: Request, batch_id: int):
    return _lanjutkan(request, batch_id)


@router.post("/batch/{batch_id}/nilai-ulang-menunggu")
def nilai_ulang_menunggu(request: Request, batch_id: int):
    # grade_folder melewati butir yang sudah otomatis/perlu_dicek, jadi yang dinilai ulang
    # hanyalah butir 'menunggu' (gagal agy, terlewat karena batal/terputus).
    return _lanjutkan(request, batch_id, {"nilai_ulang_menunggu": True})


@router.post("/batch/{batch_id}/batal")
def batal(request: Request, batch_id: int):
    s = request.app.state
    _batch(s, batch_id)
    job = s.jobs.aktif_untuk_batch(batch_id)
    if job is None or not s.jobs.batalkan(job):
        raise HTTPException(409, "Batch ini tidak sedang dinilai.")
    return RedirectResponse(f"/batch/{batch_id}", status_code=303)


@router.post("/batch/{batch_id}/hapus")
def hapus(request: Request, batch_id: int, konfirmasi: str = Form("")):
    s = request.app.state
    with s.kunci_aksi:
        _batch(s, batch_id)
        if konfirmasi.strip() != "HAPUS":
            raise HTTPException(400, "Ketik HAPUS untuk menghapus batch ini.")
        if s.jobs.aktif_untuk_batch(batch_id) is not None:
            raise HTTPException(409, "Batch ini sedang dinilai. Batalkan dulu sebelum menghapus.")
        s.store.hapus_batch(batch_id, uploads=s.data_dir / "uploads")
        with s.kunci:
            s.progres.pop(batch_id, None)
    return RedirectResponse("/", status_code=303)
