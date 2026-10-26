"""Editor rubrik di web: validasi langsung, simpan aman, modul baru dari salinan, terapkan saran ambang.

Penulisan memakai ``rubrik_io.simpan_rubrik`` (validasi dulu, cadangan ke ``.riwayat``, tulis atomik).
Setelah sukses, entri ``app.state.rubrics[modul]`` DIGANTI di tempat (dict yang sama, objek Rubrik baru):
job yang sudah berjalan memegang objek lama (``service.grade_folder`` membacanya sekali saat mulai, dan
foto versi cache diambil saat penilai dibuat), jadi perubahan berlaku untuk batch berikutnya.

Rute yang mengubah berkas wajib header ``X-Menilai: 1`` (dikirim dari JS lewat ``Menilai.kirim``).
Validasi tidak mengubah apa pun, jadi tidak butuh header (pemeriksaan origin global tetap berlaku).
"""
from __future__ import annotations

import json
import math
import threading
from pathlib import Path
from typing import Callable

import yaml
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from menilai import rubrik_io
from menilai.rubrik import EPS, Rubrik, RubrikTidakValid
from menilai.web.keamanan import wajib_header
from menilai.web.umum import _bisa_float

router = APIRouter()

BATAS_ISI = 512 * 1024
PESAN_BESAR = "Isi permintaan lebih dari 512 KB; rubrik normal jauh lebih kecil."
PESAN_BENTROK = ("Rubrik sudah diubah di tempat lain (tab lain atau Terapkan saran ambang) sejak halaman ini "
                 "dibuka; muat ulang halaman ini. Salin dulu perubahan Anda dari tab YAML bila perlu.")
PESAN_TANPA_FOLDER = ("Editor nonaktif: folder rubrik tidak diketahui. Jalankan Web UI lewat "
                      "`menilai serve` (opsi --rubrics) agar perubahan bisa disimpan ke berkas.")
# Simpan berkas + ganti entri di memori sebagai satu langkah: dua simpan serentak tidak bisa membuat
# memori memegang versi A sementara disk berisi versi B.
_KUNCI = threading.Lock()

_PESAN_TIPE = {
    "missing": "wajib diisi",
    "float_parsing": "harus angka", "float_type": "harus angka",
    "int_parsing": "harus bilangan bulat", "int_type": "harus bilangan bulat",
    "int_from_float": "harus bilangan bulat",
    "string_type": "harus teks", "list_type": "harus daftar",
    "model_type": "harus berupa pemetaan", "dict_type": "harus berupa pemetaan",
    "finite_number": "harus angka",
}
_LABEL = {"bagian": "bagian", "butir": "butir", "kriteria": "kriteria"}


def _folder(s) -> Path:
    if s.rubrics_dir is None:
        raise HTTPException(409, PESAN_TANPA_FOLDER)
    return s.rubrics_dir


def _g(x: float) -> str:
    return f"{round(x, 6):g}"


def _angka(x) -> float | None:
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x) if math.isfinite(x) else None
    if isinstance(x, str):
        try:
            return _bisa_float(x)
        except ValueError:
            return None
    return None


def _daftar(x) -> list:
    return [v for v in x if isinstance(v, dict)] if isinstance(x, list) else []


def _lokasi(loc: tuple, data) -> str:
    """('bagian', 0, 'butir', 1, 'bobot') -> 'bagian tugas, butir t2, bobot'."""
    bagian, simpul = [], data
    i = 0
    while i < len(loc):
        k = loc[i]
        if k in _LABEL and i + 1 < len(loc) and isinstance(loc[i + 1], int):
            n = loc[i + 1]
            try:
                simpul = simpul[k][n]
                nama = simpul.get("id") if isinstance(simpul, dict) else None
            except (KeyError, IndexError, TypeError):
                simpul, nama = None, None
            bagian.append(f"{_LABEL[k]} {nama}" if nama not in (None, "") else f"{_LABEL[k]} ke-{n + 1}")
            i += 2
            continue
        bagian.append(str(k))
        try:
            simpul = simpul[k]
        except (KeyError, IndexError, TypeError):
            simpul = None
        i += 1
    return ", ".join(bagian) or "rubrik"


def _pesan_pydantic(err: dict, data) -> str:
    tipe = err.get("type", "")
    if tipe == "literal_error":
        pesan = f"harus salah satu dari {err.get('ctx', {}).get('expected', '')}"
    else:
        pesan = _PESAN_TIPE.get(tipe, err.get("msg", "tidak valid"))
    return f"{_lokasi(tuple(err.get('loc', ())), data)}: {pesan}"


def periksa(data, modul: int | None, lama: Rubrik | None = None) -> dict:
    """Validasi untuk editor: pesan per masalah (bukan berhenti di galat pertama) + jumlah bobot.

    Mencakup semua aturan model Rubrik, ditambah aturan editor: id butir/kriteria unik dan tidak
    kosong, bobot tidak negatif, ambang dalam 0..1, dan modul sama dengan modul yang diedit."""
    if not isinstance(data, dict):
        return {"ok": False, "galat": ["Isi rubrik harus berupa pemetaan (modul, judul, bagian, ...)."],
                "total": None, "per_bagian": [], "peringatan": []}
    galat: list[str] = []
    total, per_bagian = 0.0, []
    id_butir: dict[str, str] = {}
    id_bagian: set[str] = set()
    for i, bag in enumerate(_daftar(data.get("bagian")), 1):
        bid = str(bag.get("id") or "").strip()
        nama_bag = f"bagian {bid}" if bid else f"bagian ke-{i}"
        if not bid:
            galat.append(f"{nama_bag}: id wajib diisi")
        elif bid in id_bagian:
            galat.append(f"id bagian {bid} ganda")
        id_bagian.add(bid)
        bobot_bag = _angka(bag.get("bobot"))
        total += bobot_bag or 0.0
        sub = 0.0
        for j, bt in enumerate(_daftar(bag.get("butir")), 1):
            tid = str(bt.get("id") or "").strip()
            nama = f"butir {tid}" if tid else f"butir ke-{j} di {nama_bag}"
            if not tid:
                galat.append(f"{nama}: id wajib diisi")
            elif tid in id_butir:
                galat.append(f"id butir {tid} ganda (juga ada di bagian {id_butir[tid]})")
            else:
                id_butir[tid] = bid
            b = _angka(bt.get("bobot"))
            sub += b or 0.0
            if b is not None and b < 0:
                galat.append(f"{nama}: bobot tidak boleh negatif")
            krit = _daftar(bt.get("kriteria"))
            if not krit:
                galat.append(f"{nama}: belum punya kriteria")
                continue
            ks = sum(_angka(k.get("bobot")) or 0.0 for k in krit)
            if abs(ks - 1.0) > EPS:
                galat.append(f"{nama}: total bobot kriteria {_g(ks)}, harus 1")
            kid = [str(k.get("id") or "").strip() for k in krit]
            if "" in kid:
                galat.append(f"{nama}: ada kriteria tanpa id")
            ganda = sorted({k for k in kid if k and kid.count(k) > 1})
            if ganda:
                galat.append(f"{nama}: id kriteria ganda ({', '.join(ganda)})")
        if bobot_bag is not None and abs(sub - bobot_bag) > EPS:
            galat.append(f"{nama_bag}: total bobot butir {_g(sub)}, harus sama dengan bobot bagian {_g(bobot_bag)}")
        per_bagian.append({"id": bid or f"ke-{i}", "total": round(sub, 6),
                           "bobot": round(bobot_bag, 6) if bobot_bag is not None else None})
    if abs(total - 100) > EPS:
        galat.insert(0, f"total bobot {_g(total)}, harus 100")
    for kunci in ("ambang_confidence", "gerbang_screenshot_maks"):
        v = _angka(data.get(kunci, 0.5))
        if v is not None and not 0 <= v <= 1:
            galat.append(f"{kunci}: harus antara 0 dan 1")
    m = data.get("modul")
    if modul is not None and isinstance(m, int) and not isinstance(m, bool) and m != modul:
        galat.append(f"isi rubrik untuk modul {m}, bukan modul {modul} yang sedang diedit")
    try:
        Rubrik.model_validate(data)
    except ValidationError as e:
        struktur = [_pesan_pydantic(err, data) for err in e.errors() if err.get("type") != "value_error"]
        galat.extend(struktur)
        if not galat:  # jaring pengaman: aturan model yang tidak tertangkap di atas
            galat.extend(err.get("msg", "tidak valid") for err in e.errors())
    peringatan = []
    if lama is not None:  # bukan galat: menghapus/mengganti id boleh, tetapi skor lamanya tak tampil lagi
        hilang = [b.id for b in lama.semua_butir() if b.id not in id_butir]
        if hilang:
            peringatan.append(f"Butir {', '.join(hilang)} tidak ada lagi: skor yang sudah tersimpan untuk "
                              f"butir itu tidak tampil di tabel dan ekspor setelah disimpan.")
    return {"ok": not galat, "galat": galat, "total": round(total, 6), "per_bagian": per_bagian,
            "peringatan": peringatan}


def _teks_yaml(data) -> str:
    try:
        return rubrik_io.yaml_dari_rubrik(Rubrik.model_validate(data))
    except (ValidationError, TypeError, ValueError):
        return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=10**6)


def _cek_panjang(request: Request) -> None:
    """Content-Length yang jelas melebihi batas ditolak sebelum body dibaca (pola routes/kalibrasi.py)."""
    try:
        panjang = int(request.headers.get("content-length", ""))
    except ValueError:
        return
    if panjang > BATAS_ISI:
        raise HTTPException(413, PESAN_BESAR)


async def _isi_sederhana(request: Request) -> dict | None:
    """Body kecil berbentuk JSON atau form (modul baru, terapkan ambang)."""
    _cek_panjang(request)
    if len(await request.body()) > BATAS_ISI:
        raise HTTPException(413, PESAN_BESAR)
    try:
        if request.headers.get("content-type", "").startswith("application/json"):
            isi = await request.json()
        else:
            isi = dict(await request.form())
    except ValueError:
        return None
    return isi if isinstance(isi, dict) else None


async def _baca(request: Request) -> tuple[object, str | None, str | None, bool, str | None]:
    """(data, teks_yaml_kiriman, galat_baca, dari_form, versi_dasar). JSON: rubrik terstruktur atau
    {"yaml": "..."}, masing-masing boleh membawa ``versi_dasar``; form: field ``yaml`` + ``versi_dasar``."""
    _cek_panjang(request)
    isi = await request.body()
    if len(isi) > BATAS_ISI:
        raise HTTPException(413, PESAN_BESAR)
    jenis = request.headers.get("content-type", "")
    dari_form = jenis.startswith(("application/x-www-form-urlencoded", "multipart/form-data"))
    if dari_form:
        form = await request.form()
        teks = str(form.get("yaml") or "")
        versi = str(form.get("versi_dasar") or "") or None
    else:
        try:
            data = json.loads(isi or b"null")
        except ValueError:
            return None, None, "Permintaan bukan JSON yang sah.", False, None
        versi = None
        if isinstance(data, dict):
            v = data.pop("versi_dasar", None)
            versi = v if isinstance(v, str) and v else None
        if not (isinstance(data, dict) and set(data) == {"yaml"} and isinstance(data["yaml"], str)):
            return data, None, None, False, versi
        teks = data["yaml"]
    try:
        return yaml.safe_load(teks), teks, None, dari_form, versi
    except yaml.YAMLError as e:
        return None, teks, f"YAML tidak terbaca: {e}", dari_form, versi


def _bentuk_aman(data) -> bool:
    """Data kiriman boleh disematkan untuk membangun Formulir hanya bila bagian/butir/kriteria berupa daftar."""
    if not isinstance(data, dict) or not isinstance(data.get("bagian"), list):
        return False
    for bag in data["bagian"]:
        if not isinstance(bag, dict) or not isinstance(bag.get("butir", []), list):
            return False
        for bt in bag.get("butir", []):
            if not isinstance(bt, dict) or not isinstance(bt.get("kriteria", []), list):
                return False
    return True


def _render_editor(request: Request, modul: int, status_code: int = 200, *, data=None,
                   yaml_teks: str | None = None, galat: list[str] | None = None, tab: str = "formulir",
                   versi_dasar: str | None = None):
    s = request.app.state
    r = s.rubrics[modul]
    if not _bentuk_aman(data):
        data = r.model_dump(mode="json")
    return s.render(request, "rubrik_edit.html", status_code, modul=modul, r=r, data=data,
                    versi_dasar=versi_dasar or r.versi(),
                    yaml_teks=yaml_teks if yaml_teks is not None else rubrik_io.yaml_dari_rubrik(r),
                    galat=galat or [], tab=tab, tanpa_folder=s.rubrics_dir is None,
                    sumber=data.get("sumber_bobot", r.sumber_bobot))


@router.get("/rubrik/{modul:int}/ubah")
def halaman_ubah(request: Request, modul: int):
    s = request.app.state
    if modul not in s.rubrics:
        raise HTTPException(404, f"rubrik modul {modul} tidak dimuat")
    if s.rubrics_dir is None:
        return _render_editor(request, modul, 409, galat=[PESAN_TANPA_FOLDER])
    return _render_editor(request, modul)


@router.post("/api/rubrik/{modul:int}/validasi")
async def validasi(request: Request, modul: int):
    data, teks, galat_baca, _, _ = await _baca(request)
    if galat_baca:
        return {"ok": False, "galat": [galat_baca], "total": None, "per_bagian": [], "data": None,
                "yaml": teks, "peringatan": []}
    hasil = periksa(data, modul, request.app.state.rubrics.get(modul))
    hasil["data"] = data if isinstance(data, dict) else None
    hasil["yaml"] = teks if teks is not None else _teks_yaml(data)
    return hasil


class Bentrok(Exception):
    """Rubrik berubah sejak editor dimuat (versi_dasar tidak cocok)."""


def _simpan_dan_pasang(s, folder: Path, modul: int, buat_data: Callable[[], dict],
                       versi_dasar: str | None = None, cek_versi: bool = False, **kw) -> Rubrik:
    """Baca-ubah-tulis sebagai satu langkah di bawah _KUNCI: ``buat_data`` dievaluasi di dalam kunci
    terhadap keadaan SAAT INI, dan (bila ``cek_versi``) rubrik yang berlaku harus masih ``versi_dasar``."""
    with _KUNCI:
        if cek_versi:
            lama = s.rubrics.get(modul)
            if lama is None or versi_dasar != lama.versi():
                raise Bentrok(PESAN_BENTROK)
        baru = rubrik_io.simpan_rubrik(folder, buat_data(), expected_modul=modul, **kw)
        s.rubrics[modul] = baru  # di tempat: dict yang sama, job berjalan tetap memegang objek lama
    return baru


@router.post("/rubrik/baru", dependencies=[Depends(wajib_header)])
async def modul_baru(request: Request):
    s = request.app.state
    folder = _folder(s)
    isi = await _isi_sederhana(request)
    if isi is None:
        raise HTTPException(400, "Kirim nomor modul baru dan modul sumber salinan.")

    def bulat(nilai) -> int | None:
        if isinstance(nilai, bool):
            return None
        try:
            return int(str(nilai).strip())
        except ValueError:
            return None

    nomor, dari = bulat(isi.get("modul")), bulat(isi.get("dari"))
    if nomor is None or not rubrik_io.MODUL_MIN <= nomor <= rubrik_io.MODUL_MAKS:
        raise HTTPException(400, f"Nomor modul baru harus bilangan bulat {rubrik_io.MODUL_MIN}..{rubrik_io.MODUL_MAKS}.")
    if nomor in s.rubrics:
        raise HTTPException(400, f"Modul {nomor} sudah ada. Pilih nomor lain atau ubah modul itu.")
    if dari not in s.rubrics:
        raise HTTPException(400, "Pilih modul sumber salinan dari daftar.")
    data = s.rubrics[dari].model_dump(mode="json")
    data.update(modul=nomor, sumber_bobot="default", judul=f"{data['judul']} (salinan modul {dari})")
    try:  # simpan_rubrik(harus_baru) juga menolak nomor yang sudah ada di berkas mana pun di folder
        await run_in_threadpool(_simpan_dan_pasang, s, folder, nomor, lambda: data, harus_baru=True)
    except RubrikTidakValid as e:
        raise HTTPException(400, f"Modul {nomor} tidak bisa dibuat: {e}. Pilih nomor lain.")
    return {"ok": True, "url": f"/rubrik/{nomor}/ubah"}


@router.post("/rubrik/{modul:int}", dependencies=[Depends(wajib_header)])
async def simpan(request: Request, modul: int):
    s = request.app.state
    if modul not in s.rubrics:
        raise HTTPException(404, f"rubrik modul {modul} tidak dimuat")
    folder = _folder(s)
    data, teks, galat_baca, dari_form, versi_dasar = await _baca(request)

    def tolak(galat: list[str], kode: int = 400):
        if dari_form:
            return _render_editor(request, modul, kode, data=data, yaml_teks=teks, galat=galat, tab="yaml",
                                  versi_dasar=versi_dasar)
        return JSONResponse({"ok": False, "galat": galat, "bentrok": kode == 409}, status_code=kode)

    if galat_baca:
        return tolak([galat_baca])
    hasil = periksa(data, modul)
    if not hasil["ok"]:
        return tolak(hasil["galat"])
    if versi_dasar is None:
        return tolak(["versi_dasar tidak dikirim; muat ulang halaman editor lalu ulangi."])
    try:
        baru = await run_in_threadpool(_simpan_dan_pasang, s, folder, modul, lambda: data,
                                       versi_dasar=versi_dasar, cek_versi=True)
    except Bentrok as e:
        return tolak([str(e)], 409)
    except RubrikTidakValid as e:
        return tolak([str(e)])
    tujuan = f"/rubrik?disimpan={modul}#modul-{modul}"
    if dari_form:
        return RedirectResponse(tujuan, status_code=303)
    # editor tetap terbuka: versi baru menjadi versi_dasar simpan berikutnya dari tab yang sama
    return {"ok": True, "url": tujuan, "sumber_bobot": baru.sumber_bobot, "versi": baru.versi(),
            "data": baru.model_dump(mode="json"), "yaml": rubrik_io.yaml_dari_rubrik(baru)}


@router.post("/kalibrasi/terapkan", dependencies=[Depends(wajib_header)])
async def terapkan_ambang(request: Request):
    """Saran ambang dari halaman Kalibrasi: ubah HANYA ambang_confidence pada isi berkas saat ini."""
    s = request.app.state
    folder = _folder(s)
    isi = await _isi_sederhana(request)
    if isi is None:
        raise HTTPException(400, "Kirim modul dan ambang_confidence.")
    try:
        modul = int(str(isi.get("modul", "")).strip())
    except ValueError:
        modul = None
    if modul not in s.rubrics:
        raise HTTPException(400, "Modul tidak dikenal.")
    try:
        ambang = _bisa_float(str(isi.get("ambang_confidence", "")))
    except ValueError:
        raise HTTPException(400, "Ambang confidence harus angka.")
    if not 0 <= ambang <= 1:
        raise HTTPException(400, "Ambang confidence harus antara 0 dan 1.")

    def isi_terkini() -> dict:
        """Dipanggil DI DALAM _KUNCI: berkas sumber saat ini (atau rubrik di memori), hanya ambang diganti."""
        p = rubrik_io.cari_berkas(folder, modul)
        data = rubrik_io.muat_mentah(p) if p is not None else None
        if not isinstance(data, dict) or data.get("modul") != modul:
            data = s.rubrics[modul].model_dump(mode="json")
        data["ambang_confidence"] = ambang
        return data

    def kerjakan():
        return _simpan_dan_pasang(s, folder, modul, isi_terkini)

    try:
        await run_in_threadpool(kerjakan)
    except RubrikTidakValid as e:
        raise HTTPException(400, f"Rubrik modul {modul} tidak bisa disimpan: {e}")
    return RedirectResponse(f"/rubrik?ambang={modul}#modul-{modul}", status_code=303)
