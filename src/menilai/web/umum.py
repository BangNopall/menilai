"""Konstanta dan helper murni Web UI (dipakai app, router, dan re-ekspor di menilai.web)."""
from __future__ import annotations

import inspect
import math
import re
import shlex
import sys
from pathlib import Path

from menilai.jejak import TAMPIL_LIVE, format_baris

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
# Menu yang halamannya belum dibuat: tampil nonaktif (tanpa href) sampai task-nya menyalakan flag ini.
# Menu yang tidak tercantum dianggap aktif.
FITUR_AKTIF: dict[str, bool] = {"tinjau": True, "kalibrasi": True, "sistem": True, "pengaturan": True}

# Penjelasan berbahasa biasa untuk flag yang dikeluarkan pipeline (merger.gabung dan
# Store.simpan_laporan untuk nim-ganda) serta kalibrasi-buruk yang dihitung saat dibaca.
# Flag lain tampil apa adanya tanpa penjelasan.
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
    "kalibrasi-buruk": "Di batch ini skor otomatis butir ini rata-rata meleset lebih dari 20% bobot dari nilai buta "
                       "asisten. Skor tidak diubah; periksa sendiri sebelum menyetujui.",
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


def uvicorn_args(port: int) -> dict:
    """Argumen uvicorn: selalu loopback."""
    return {"host": "127.0.0.1", "port": port}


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

