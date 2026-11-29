"""Operasi bersama CLI dan Web UI: mengembalikan data, melempar OperasiGalat; tidak mencetak."""
from __future__ import annotations

import random
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from menilai.agy_runner import cek_agy
from menilai.export import export_rows, tulis_csv, tulis_xlsx
from menilai.jejak import JEJAK_KOSONG, Jejak
from menilai.kalibrasi import (LaporanKalibrasi, bandingkan, bandingkan_buta, butir_kalibrasi_buruk, impor_gold,
                               indikator_kasar, selisih_kriteria)
from menilai.penilai import Penilai
from menilai.rubrik import Butir, Rubrik
from menilai.service import grade_folder
from menilai.store import Store

MODEL_BAWAAN = "gemini-4-hydrogen-medium"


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


def kalibrasi_buruk(store: Store, rubrics: dict[int, Rubrik], batch: dict) -> frozenset[str]:
    """Butir ``kalibrasi-buruk`` batch; kosong bila rubrik modulnya tidak dimuat."""
    rubrik = rubrics.get(batch["modul"])
    return butir_kalibrasi_buruk(store, batch["id"], rubrik) if rubrik else frozenset()


def ringkas_status(store: Store, rubrics: dict[int, Rubrik]) -> list[dict]:
    """``rubrics`` diperlukan agar butir ``kalibrasi-buruk`` ikut terhitung di ``n_perlu``."""
    hasil = []
    for b in store.daftar_batch():
        lap = store.laporan_batch(b["id"])
        antre = store.antrean_review(b["id"], kalibrasi_buruk(store, rubrics, b))
        bermasalah = [r for r in lap if r["status"] not in ("dinilai",) or r["alasan"] or r["flag"]]
        hasil.append({**b, "n_laporan": len(lap), "n_perlu": len(antre), "bermasalah": bermasalah})
    return hasil


def langkah_berikutnya(ringkasan: list[dict]) -> dict:
    """Satu kalimat + tautan untuk Beranda dari keluaran ``ringkas_status``: batch terbaru yang masih punya
    butir perlu dicek, atau arahan memulai bila belum ada batch. Kosong (``{}``) bila semua batch sudah beres."""
    if not ringkasan:
        return {"teks": "Mulai dengan memilih folder laporan.", "tautan": "#unggah", "label": "Pilih folder laporan"}
    perlu = [b for b in ringkasan if b["n_perlu"]]
    if not perlu:
        return {}
    b = max(perlu, key=lambda x: x["id"])
    return {"teks": f"Batch {b['id']} punya {b['n_perlu']} butir perlu dicek.",
            "tautan": f"/tinjau/{b['id']}", "label": "Buka Tinjau"}


def langkah_tabel(laporan: list[dict]) -> dict:
    """Kalimat langkah berikutnya Tabel batch dari ringkasan "lengkap" tiap laporan (``id``, ``lengkap``, ``belum`` =
    id butir pertama yang belum selesai atau None). Tautan menuju laporan belum lengkap pertama; ``{}`` bila batch kosong."""
    if not laporan:
        return {}
    belum = [x for x in laporan if not x["lengkap"]]
    if not belum:
        return {"teks": "Semua laporan lengkap; siap diekspor.", "tautan": "#ekspor", "label": "Ke tombol ekspor"}
    x = belum[0]
    return {"teks": f"{len(belum)} laporan belum lengkap, jadi total kosong.",
            "tautan": f"/laporan/{x['id']}" + (f"#b-{x['belum']}" if x["belum"] else ""),
            "label": "Buka butirnya" if x["belum"] else "Buka laporannya"}


def antrean_tinjau(store: Store, rubrik: Rubrik, batch_id: int) -> list[dict]:
    """Antrean tinjau batch (Store.antrean_review) diperkaya bobot, judul, dan bagian butir dari rubrik."""
    info = {b.id: (b.bobot, b.judul, bag.judul) for bag in rubrik.bagian for b in bag.butir}
    antre = []
    for r in store.antrean_review(batch_id, butir_kalibrasi_buruk(store, batch_id, rubrik)):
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


def batch_kalibrasi(store: Store, modul: int, batch: int | None) -> int:
    """``batch`` milik ``modul``; None berarti batch terakhir modul itu."""
    bid = batch if batch is not None else store.batch_terakhir(modul)
    if bid is None:
        raise OperasiGalat("Belum ada batch", 1)
    info = store.get_batch(bid)
    if info is None or info["modul"] != modul:
        raise OperasiGalat(f"Batch {bid} tidak ditemukan untuk modul {modul}", 1)
    return bid


def kalibrasi(gold: Path | None, store: Store, rubrik: Rubrik, modul: int,
              batch: int | None) -> tuple[int, LaporanKalibrasi]:
    """``gold`` None: bandingkan nilai buta di DB, bukan CSV."""
    bid = batch_kalibrasi(store, modul, batch)
    if gold is None:
        return bid, bandingkan_buta(store, bid, rubrik)
    try:
        return bid, bandingkan(gold, store, bid, rubrik)
    except ValueError as e:
        raise OperasiGalat(f"Gold tidak valid: {e}", 1)


def petunjuk_kalibrasi(store: Store, rubrik: Rubrik, batch_id: int) -> dict:
    """Pelengkap MAE di halaman Kalibrasi: selisih per kriteria dan indikator kasar dari override_log."""
    return {"kriteria": selisih_kriteria(store, batch_id, rubrik), "indikator": indikator_kasar(store, batch_id)}


def impor_gold_csv(path: Path, store: Store, rubrik: Rubrik) -> dict:
    """gold.csv lama menjadi nilai buta modul rubrik; lihat ``kalibrasi.impor_gold``."""
    try:
        return impor_gold(path, store, rubrik)
    except ValueError as e:
        raise OperasiGalat(f"Gold tidak valid: {e}", 1)


N_SAMPEL = 8
STATUS_SAMPEL = ("dinilai", "sebagian")


def _batch_ada(store: Store, batch_id: int) -> None:
    if store.get_batch(batch_id) is None:
        raise OperasiGalat(f"Batch {batch_id} tidak ditemukan", 1)


def _calon_pengganti(store: Store, batch_id: int, sampel: list[dict]) -> list[int]:
    dipakai = {s["id"] for s in sampel}
    return [l["id"] for l in store.laporan_batch(batch_id)
            if l["status"] in STATUS_SAMPEL and l["id"] not in dipakai]


def sampel_kalibrasi(store: Store, batch_id: int) -> tuple[list[dict], bool]:
    """Sampel tersimpan batch dan apakah masih ada laporan layak untuk mengganti salah satunya."""
    _batch_ada(store, batch_id)
    sampel = store.sampel_batch(batch_id)
    return sampel, bool(_calon_pengganti(store, batch_id, sampel))


def pilih_sampel(store: Store, batch_id: int) -> tuple[list[dict], bool]:
    """Pilih acak N_SAMPEL laporan layak (semua bila kurang); pilihan yang sudah tersimpan dipakai lagi."""
    sampel, _ = sampel_kalibrasi(store, batch_id)
    if not sampel:
        layak = _calon_pengganti(store, batch_id, [])
        if not layak:
            raise OperasiGalat(f"Batch {batch_id} tidak punya laporan berstatus dinilai atau sebagian", 1)
        store.simpan_sampel(batch_id, random.sample(layak, min(N_SAMPEL, len(layak))))
    return sampel_kalibrasi(store, batch_id)


def ganti_sampel(store: Store, batch_id: int, laporan_id: int) -> tuple[list[dict], bool]:
    """Ganti satu laporan sampel dengan laporan layak acak lain yang belum menjadi sampel."""
    sampel, _ = sampel_kalibrasi(store, batch_id)
    if laporan_id not in {s["id"] for s in sampel}:
        raise OperasiGalat(f"Laporan {laporan_id} bukan sampel kalibrasi batch {batch_id}", 1)
    calon = _calon_pengganti(store, batch_id, sampel)
    if not calon:
        raise OperasiGalat("Tidak ada laporan lain yang bisa menjadi pengganti", 1)
    if not store.ganti_sampel(batch_id, laporan_id, random.choice(calon)):
        raise OperasiGalat("Sampel baru saja diubah dari tab lain. Muat ulang halaman lalu coba lagi.", 1)
    return sampel_kalibrasi(store, batch_id)


def laporan_sampel(store: Store, batch_id: int, laporan_id: int) -> tuple[dict, dict]:
    """(batch, laporan) bila laporan itu sampel kalibrasi batch; selain itu OperasiGalat."""
    _batch_ada(store, batch_id)
    lap = next((l for l in store.sampel_batch(batch_id) if l["id"] == laporan_id), None)
    if lap is None:
        raise OperasiGalat(f"Laporan {laporan_id} bukan sampel kalibrasi batch {batch_id}", 1)
    return store.get_batch(batch_id), lap


def _skor_hitungan(butir: Butir, terpenuhi) -> float:
    return round(butir.bobot * sum(k.bobot for k in butir.kriteria if k.id in terpenuhi), 4)


def baris_mae(rubrik: Rubrik, lap) -> list[dict]:
    """Baris tabel MAE per butir (id, mae, bobot, n, bermasalah) dari hasil ``kalibrasi``."""
    bobot = {b.id: b.bobot for b in rubrik.semua_butir()}
    return [{"id": b, "mae": m, "bobot": bobot.get(b), "n": lap.n_per_butir[b],
             "bermasalah": b in lap.butir_bermasalah} for b, m in lap.mae_per_butir.items()]


def progres_sampel(store: Store, rubrik: Rubrik, sampel: list[dict]) -> list[dict]:
    """Sampel dengan ``dinilai`` (butir rubrik yang sudah punya nilai buta) dan ``total`` butir."""
    ids = {b.id for b in rubrik.semua_butir()}
    return [{**l, "total": len(ids),
             "dinilai": len(store.nilai_buta(rubrik.modul, l["nim"]).keys() & ids) if l["nim"] else 0}
            for l in sampel]


def layar_buta(store: Store, rubrik: Rubrik, batch_id: int, laporan_id: int) -> dict:
    """Data layar penilaian buta. Sengaja tidak membaca butir_nilai: skor, flag, feedback, confidence,
    dan kemiripan engine tidak boleh sampai ke layar ini."""
    batch, lap = laporan_sampel(store, batch_id, laporan_id)
    buta = store.nilai_buta(rubrik.modul, lap["nim"]) if lap["nim"] else {}
    jawab = store.jawaban_laporan(laporan_id)
    butir = []
    for bag in rubrik.bagian:
        for b in bag.butir:
            nb = buta.get(b.id)
            centang = {k["id"] for k in nb["kriteria"] if k["terpenuhi"]} if nb else set()
            butir.append({
                "id": b.id, "judul": b.judul, "bagian": bag.judul, "bobot": b.bobot, "soal": b.soal,
                "kriteria": [{"id": k.id, "deskripsi": k.deskripsi, "bobot": k.bobot, "terpenuhi": k.id in centang}
                             for k in b.kriteria],
                "skor": nb["skor"] if nb else None,
                # angka manual ditampilkan lagi supaya simpan ulang tanpa mengubahnya tidak menghapusnya
                "skor_manual": nb["skor"] if nb and nb["skor"] != _skor_hitungan(b, centang) else None,
                "halaman": (jawab.get(b.id) or {}).get("halaman"),
            })
    return {"batch": batch, "laporan": {k: lap[k] for k in ("id", "nim", "nama", "file")}, "butir": butir}


def simpan_nilai_buta(store: Store, rubrik: Rubrik, batch_id: int, laporan_id: int, butir_id: str,
                      terpenuhi: list[str], skor: float | None = None) -> float:
    """Simpan nilai buta satu butir laporan sampel. Tanpa ``skor``: bobot butir x jumlah bobot kriteria
    terpenuhi. Dengan ``skor``: angka itu, asalkan 0..bobot butir. Mengembalikan skor yang disimpan.

    Begitu semua butir rubrik punya nilai buta yang diberikan di laporan ini, nilai itu menjadi override yang
    disetujui (lihat ``Store.simpan_nilai_buta_sampel``)."""
    batch, lap = laporan_sampel(store, batch_id, laporan_id)
    if not lap["nim"]:
        raise OperasiGalat("Laporan tanpa NIM tidak bisa dinilai buta, karena nilai buta disimpan per NIM", 1)
    bt = next((b for b in rubrik.semua_butir() if b.id == butir_id), None)
    if bt is None:
        raise OperasiGalat(f"Butir {butir_id} tidak ada di rubrik modul {rubrik.modul}", 1)
    asing = set(terpenuhi) - {k.id for k in bt.kriteria}
    if asing:
        raise OperasiGalat(f"Kriteria tidak dikenal di butir {butir_id}: {', '.join(sorted(asing))}", 1)
    if skor is None:
        skor = _skor_hitungan(bt, terpenuhi)
    elif not 0 <= skor <= bt.bobot:
        raise OperasiGalat(f"Skor butir {butir_id} harus 0 sampai {bt.bobot:g}", 1)
    store.simpan_nilai_buta_sampel(laporan_id, batch["modul"], lap["nim"], butir_id, skor,
                                   [{"id": k.id, "terpenuhi": k.id in terpenuhi} for k in bt.kriteria],
                                   rubrik.versi(), {b.id for b in rubrik.semua_butir()})
    return skor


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
