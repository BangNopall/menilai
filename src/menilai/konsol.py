"""Konsol web: perintah DAFTAR PUTIH yang memanggil ``operasi.*`` langsung.

Tidak ada shell dan tidak ada subprocess yang dibangun dari string klien: ``perintah`` hanya
kunci ``PERINTAH``, ``argumen`` divalidasi model pydantic (``extra="forbid"``), dan pekerjaannya
fungsi Python yang sudah ada. Keluaran ditulis sebagai event Jejak (``konsol_*``) lalu disiarkan
oleh rute SSE. (``doctor`` memanggil ``cek_agy`` yang menjalankan ``agy`` dengan argv tetap;
itu perilaku ``menilai doctor`` yang sudah ada, bukan hasil rakitan dari masukan klien.)
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from menilai import operasi
from menilai.folder import periksa_folder_lokal
from menilai.jejak import Jejak, baca_log, format_baris
from menilai.operasi import OperasiGalat

MAKS_GOLD_BYTE = 5_000_000
_SUFIKS = {"csv": ".csv", "xlsx": ".xlsx"}


class _Dasar(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _path_absolut(teks: str) -> Path:
    if not isinstance(teks, str) or not teks.strip() or "\x00" in teks or len(teks) > 4096:
        raise ValueError("path tidak valid")
    p = os.path.expanduser(teks.strip())
    if not os.path.isabs(p):
        raise ValueError("tulis path lengkap, mulai dari / (atau ~)")
    return Path(os.path.normpath(p))


class ArgGrade(_Dasar):
    modul: int
    folder: str
    model: str | None = None
    jobs: int = Field(default=4, ge=1, le=16)
    timeout: float | None = Field(default=None, ge=30, le=1800)
    paksa_modul: bool = False

    @field_validator("model")
    @classmethod
    def _model(cls, v):
        from menilai.web.umum import _MODEL_OK
        if v is not None and not _MODEL_OK.match(v):
            raise ValueError("nama model tidak valid")
        return v


class ArgDoctor(_Dasar):
    pass


class ArgExport(_Dasar):
    modul: int
    format: Literal["csv", "xlsx"] = "csv"
    out: str | None = None

    @field_validator("out")
    @classmethod
    def _out(cls, v):
        return v if v is None else str(_path_absolut(v))


def _jalur_out(a: ArgExport) -> Path | None:
    if a.out is None:
        return None
    p = Path(a.out)
    if p.suffix.lower() != _SUFIKS[a.format]:
        raise ValueError(f"berkas keluaran harus berakhiran {_SUFIKS[a.format]}")
    if not p.parent.is_dir() or p.is_dir() or p.is_symlink():
        raise ValueError("folder tujuan tidak ada, atau tujuan berupa folder/symlink")
    return p


class ArgCalibrate(_Dasar):
    modul: int
    gold: str | None = None  # None: nilai buta di DB
    batch: int | None = None

    @field_validator("gold")
    @classmethod
    def _gold(cls, v):
        if v is None:
            return v
        p = _path_absolut(v)
        if p.suffix.lower() != ".csv":
            raise ValueError("gold harus berkas .csv")
        if p.is_symlink() or not p.is_file():
            raise ValueError(f"berkas gold tidak ditemukan: {p}")
        if p.stat().st_size > MAKS_GOLD_BYTE:
            raise ValueError("berkas gold terlalu besar")
        return str(p)


class ArgRubricCheck(_Dasar):
    modul: int | None = None


class ArgLog(_Dasar):
    batch: int | None = None
    job: int | None = None
    tail: int = Field(default=50, ge=1, le=500)
    errors: bool = False


PERINTAH: dict[str, type[BaseModel]] = {
    "grade": ArgGrade, "doctor": ArgDoctor, "export": ArgExport,
    "calibrate": ArgCalibrate, "rubric-check": ArgRubricCheck, "log": ArgLog,
}


def _keluar(jejak: Jejak, pesan: str, level: str = "info") -> None:
    jejak.catat("konsol_keluaran", level, pesan=pesan)


def _bungkus(nama: str, isi: Callable[[Jejak, threading.Event], str | None]):
    def fungsi(jejak: Jejak, batal: threading.Event) -> str | None:
        jejak.catat("konsol_mulai", perintah=nama)
        try:
            hasil = isi(jejak, batal)
        except Exception as e:
            jejak.catat("konsol_selesai", "error", pesan=f"gagal: {str(e) or type(e).__name__}")
            raise
        jejak.catat("konsol_selesai", "info", pesan="selesai")
        return hasil
    return fungsi


def _periksa_modul(s, modul: int) -> None:
    if s is not None and modul not in s.rubrics:
        raise ValueError(f"rubrik modul {modul} tidak ditemukan")


def _log_dalam(s, teks: str | None) -> Path | None:
    if not teks:
        return None
    try:
        p = Path(teks).resolve()
        if p.is_relative_to(Path(s.log_dir).resolve()) and p.is_file():
            return p
    except (OSError, ValueError):
        pass
    return None


def siapkan(nama: str, argumen: dict, s=None) -> tuple[str, Callable[[Jejak, threading.Event], str | None] | ArgGrade]:
    """Validasi ``nama``/``argumen`` -> ``(jenis_job, fungsi(jejak, batal))``. Melempar ``ValueError``
    (``ValidationError`` pydantic juga turunan ValueError). ``s`` = ``app.state`` (untuk pemeriksaan
    rubrik dan eksekusi). Khusus ``grade``: elemen kedua = ``ArgGrade`` tervalidasi (``folder`` sudah
    hasil ``periksa_folder_lokal``/resolve); rute memakainya lewat ``buat_dan_mulai_batch``, pintu yang sama
    dengan halaman Batch."""
    model = PERINTAH.get(nama)
    if model is None:
        raise ValueError(f"perintah tidak dikenal: {nama!r}")
    a = model.model_validate(argumen if argumen is not None else {})
    if nama == "grade":
        _periksa_modul(s, a.modul)
        a.folder = str(periksa_folder_lokal(a.folder, getattr(s, "data_dir", None)))  # FolderTidakValid = ValueError
        return "grade", a  # a.folder = path hasil validasi (resolve): inilah yang dinilai
    if s is None:
        raise ValueError("konteks aplikasi diperlukan")
    if nama == "doctor":
        def isi(jejak, batal):
            r = operasi.cek_sistem()
            _keluar(jejak, f"pymupdf: {r['pymupdf']}")
            _keluar(jejak, f"agy terpasang: {'ya' if r['agy_terpasang'] else 'tidak'}"
                           f" (versi {r['agy_versi'] or '-'})")
            _keluar(jejak, f"login agy: {r['login_ok']}")
            _keluar(jejak, f"model: {', '.join(r['model']) or '-'}")
            _keluar(jejak, f"soffice: {'ada' if r['soffice'] else 'tidak ada'}")
            if not r["agy_terpasang"]:
                _keluar(jejak, "agy belum terpasang", "warn")
        return "doctor", _bungkus(nama, isi)
    if nama == "rubric-check":
        if a.modul is not None:
            _periksa_modul(s, a.modul)

        def isi(jejak, batal):
            for m, r in sorted(s.rubrics.items()):
                if a.modul is not None and m != a.modul:
                    continue
                _keluar(jejak, f"Modul {m}: {r.judul} (sumber bobot: {r.sumber_bobot})")
                if r.sumber_bobot == "default":
                    _keluar(jejak, "Bobot default, belum disahkan rapat asisten", "warn")
                for bag in r.bagian:
                    _keluar(jejak, f"  {bag.judul}: {bag.bobot:g}")
                _keluar(jejak, f"  Total: {sum(b.bobot for b in r.bagian):g}")
        return "rubric-check", _bungkus(nama, isi)
    if nama == "export":
        _periksa_modul(s, a.modul)
        out = _jalur_out(a)

        def isi(jejak, batal):
            try:
                path, n = operasi.ekspor_modul(s.store, a.modul, s.rubrics[a.modul], a.format, out, s.data_dir)
            except OperasiGalat as e:
                raise RuntimeError(str(e))
            _keluar(jejak, f"Ditulis: {path} ({n} baris)")
            return f"{n} baris"
        return "export", _bungkus(nama, isi)
    if nama == "calibrate":
        _periksa_modul(s, a.modul)

        def isi(jejak, batal):
            try:
                bid, lap = operasi.kalibrasi(a.gold and Path(a.gold), s.store, s.rubrics[a.modul], a.modul, a.batch)
            except OperasiGalat as e:
                raise RuntimeError(str(e))
            _keluar(jejak, f"Batch {bid}, modul {a.modul}")
            for b, m in lap.mae_per_butir.items():
                masalah = b in lap.butir_bermasalah
                _keluar(jejak, f"{b}: MAE {m:.2f}" + (" (bermasalah)" if masalah else ""),
                        "warn" if masalah else "info")
            _keluar(jejak, "MAE total: n/a" if lap.mae_total is None else f"MAE total: {lap.mae_total:.2f}")
            if lap.saran_ambang_confidence is not None:
                _keluar(jejak, f"Saran ambang confidence: {lap.saran_ambang_confidence:g}")
        return "calibrate", _bungkus(nama, isi)

    def isi_log(jejak, batal):  # "log"
        path = None
        if a.job is not None:
            path = _log_dalam(s, (s.store.get_job(a.job) or {}).get("log_path"))
        elif a.batch is not None:
            path = _log_dalam(s, (s.store.get_batch(a.batch) or {}).get("log_path"))
        else:
            semua = [p for p in Path(s.log_dir).glob("*.jsonl") if p != jejak.path]
            semua.sort(key=lambda p: p.stat().st_mtime)
            path = semua[-1] if semua else None
        if path is None:
            raise RuntimeError("log tidak ditemukan")
        for e in baca_log(path, hanya_error=a.errors, batas=a.tail):
            lv = e.get("level")
            _keluar(jejak, format_baris(e), lv if lv in ("warn", "error") else "info")
    return "log", _bungkus(nama, isi_log)
