"""Operasi bersama CLI dan Web UI: mengembalikan data, melempar OperasiGalat; tidak mencetak."""
from __future__ import annotations

import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from menilai.agy_runner import cek_agy
from menilai.export import export_rows, tulis_csv, tulis_xlsx
from menilai.jejak import JEJAK_KOSONG, Jejak
from menilai.kalibrasi import LaporanKalibrasi, bandingkan
from menilai.penilai import Penilai
from menilai.rubrik import Rubrik
from menilai.service import grade_folder
from menilai.store import Store

MODEL_BAWAAN = "gemini-3.8-flash-medium"


class OperasiGalat(Exception):
    """Galat operasi dengan pesan siap tampil dan kode keluar (1 = galat, 2 = salah pakai)."""

    def __init__(self, pesan: str, kode: int = 1):
        super().__init__(pesan)
        self.kode = kode


@dataclass
class RencanaGrade:
    folder: Path
    batch_id: int | None
    model: str
    paksa_modul: bool
    catatan: str | None = None  # info non-galat untuk ditampilkan (mis. resume tanpa batch)


def siapkan_grade(store: Store, rubrics: dict[int, Rubrik], *, folder: Path | None, modul: int,
                  model: str | None, resume: bool, batch: int | None,
                  paksa_modul: bool) -> RencanaGrade:
    if modul not in rubrics:
        raise OperasiGalat(f"Rubrik modul {modul} tidak ditemukan", 1)
    catatan = None
    if batch is not None:
        info = store.get_batch(batch)
        if info is None:
            raise OperasiGalat(f"Batch {batch} tidak ditemukan", 1)
        if info["modul"] != modul:
            raise OperasiGalat(f"Batch {batch} milik modul {info['modul']}, bukan modul {modul}", 1)
        if folder is None:
            if not info.get("folder"):
                raise OperasiGalat(f"Batch {batch} tidak menyimpan folder sumber; berikan FOLDER", 1)
            folder = Path(info["folder"])
            if not folder.is_dir():
                raise OperasiGalat(f"Folder batch {batch} tidak ada lagi: {folder}", 1)
        batch_id = batch
    else:
        batch_id = store.batch_terakhir(modul) if resume else None
        if resume and batch_id is None:
            catatan = "Belum ada batch untuk dilanjutkan; membuat batch baru"
        info = store.get_batch(batch_id) if batch_id is not None else None
    if info is not None:
        model = model or info["model"]
        paksa_modul = paksa_modul or bool(info.get("paksa"))
    if folder is None:
        raise OperasiGalat("FOLDER wajib diisi (atau gunakan --batch ID dari batch yang menyimpan folder)", 2)
    return RencanaGrade(folder=folder, batch_id=batch_id, model=model or MODEL_BAWAAN,
                        paksa_modul=paksa_modul, catatan=catatan)


def jalankan_grade(rencana: RencanaGrade, *, modul: int, store: Store, rubrics: dict[int, Rubrik],
                   penilai: Penilai, kerja: Path, jobs: int,
                   progress: Callable[[int, int], None] | None, jejak: Jejak = JEJAK_KOSONG,
                   batal: threading.Event | None = None) -> int:
    """Nilai folder sesuai rencana; mengembalikan id batch."""
    bid = grade_folder(rencana.folder, modul, store, penilai, rubrics, kerja, rencana.model,
                       jobs=jobs, progress=progress, batch_id=rencana.batch_id,
                       paksa_modul=rencana.paksa_modul, jejak=jejak, batal=batal)
    return bid


def catat_log_batch(store: Store, bid: int, jejak: Jejak) -> None:
    """Simpan path log agar panel log Web UI juga melayani batch ini (galat diabaikan)."""
    if jejak.path is not None and jejak.path.exists():
        try:
            store.set_batch_log(bid, str(jejak.path))
        except Exception:
            pass


def ringkas_status(store: Store) -> list[dict]:
    hasil = []
    for b in store.daftar_batch():
        lap = store.laporan_batch(b["id"])
        antre = store.antrean_review(b["id"])
        bermasalah = [r for r in lap if r["status"] not in ("dinilai",) or r["alasan"] or r["flag"]]
        hasil.append({**b, "n_laporan": len(lap), "n_perlu": len(antre), "bermasalah": bermasalah})
    return hasil


def antrean_tinjau(store: Store, rubrik: Rubrik, batch_id: int) -> list[dict]:
    """Antrean tinjau batch (Store.antrean_review) diperkaya bobot, judul, dan bagian butir dari rubrik."""
    info = {b.id: (b.bobot, b.judul, bag.judul) for bag in rubrik.bagian for b in bag.butir}
    antre = []
    for r in store.antrean_review(batch_id):
        bobot, judul, bagian = info.get(r["butir_id"], (None, None, None))
        antre.append({**r, "bobot": bobot, "judul": judul, "bagian": bagian})
    return antre


def ekspor_modul(store: Store, modul: int, rubrik: Rubrik, fmt: Literal["csv", "xlsx"],
                 out: Path | None, data_dir: Path) -> tuple[Path, int]:
    if fmt not in ("csv", "xlsx"):
        raise OperasiGalat("Format harus csv atau xlsx", 2)
    rows = export_rows(store, modul, rubrik)
    if not rows:
        raise OperasiGalat("Belum ada data untuk modul ini", 1)
    out = out or data_dir / "export" / f"modul{modul}.{fmt}"
    (tulis_csv if fmt == "csv" else tulis_xlsx)(rows, out)
    return out, len(rows)


def kalibrasi(gold: Path, store: Store, rubrik: Rubrik, modul: int,
              batch: int | None) -> tuple[int, LaporanKalibrasi]:
    bid = batch if batch is not None else store.batch_terakhir(modul)
    if bid is None:
        raise OperasiGalat("Belum ada batch", 1)
    info = store.get_batch(bid)
    if info is None or info["modul"] != modul:
        raise OperasiGalat(f"Batch {bid} tidak ditemukan untuk modul {modul}", 1)
    try:
        return bid, bandingkan(gold, store, bid, rubrik)
    except ValueError as e:
        raise OperasiGalat(f"Gold tidak valid: {e}", 1)


def cek_sistem(cek: Callable[[], dict] | None = None) -> dict:
    import pymupdf

    info = (cek or cek_agy)()
    return {
        "pymupdf": pymupdf.VersionBind,
        "agy_terpasang": bool(info["terpasang"]),
        "agy_versi": info["versi"],
        "login_ok": info["login_ok"],
        "model": list(info["model"]),
        "soffice": shutil.which("soffice") is not None,
    }


def cek_rubrik(rubrics: dict[int, Rubrik]) -> list[dict]:
    """Ringkasan rubrik per modul (urut modul): bobot per bagian dan butir, beserta sumber bobotnya."""
    return [{
        "modul": m, "judul": r.judul, "sumber_bobot": r.sumber_bobot,
        "bagian": [{"judul": bag.judul, "bobot": bag.bobot,
                    "butir": [{"id": b.id, "judul": b.judul, "bobot": b.bobot} for b in bag.butir]}
                   for bag in r.bagian],
        "total": sum(bag.bobot for bag in r.bagian),
    } for m, r in sorted(rubrics.items())]
