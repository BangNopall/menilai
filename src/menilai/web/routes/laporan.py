from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from menilai import operasi
from menilai.dokumen import cari_pdf
from menilai.export import ringkas_laporan
from menilai.store import FLAG_KALIBRASI_BURUK
from menilai.web.keamanan import wajib_header
from menilai.web.umum import EKSTENSI_GAMBAR, PENJELASAN_FLAG, _bisa_float, perintah_lanjut, perlu_dicek

router = APIRouter()


def _lap_rubrik(s, laporan_id: int):
    lap = s.store.get_laporan(laporan_id)
    if lap is None:
        raise HTTPException(404, "laporan tidak ada")
    batch = s.store.get_batch(lap["batch_id"])
    rubrik = s.rubrics.get(batch["modul"])
    if rubrik is None:
        raise HTTPException(404, "rubrik tidak dimuat")
    return lap, batch, rubrik


@router.get("/laporan/{laporan_id}")
def detail(request: Request, laporan_id: int):
    s = request.app.state
    store = s.store
    lap, batch, rubrik = _lap_rubrik(s, laporan_id)
    butir = {b["butir_id"]: b for b in store.butir_laporan(laporan_id)}
    for bid in operasi.kalibrasi_buruk(store, s.rubrics, batch) & butir.keys():
        butir[bid]["flag"].append(FLAG_KALIBRASI_BURUK)
    jawaban = store.jawaban_laporan(laporan_id)
    ada_riwayat = store.butir_beririwayat(laporan_id)
    item = []
    for bag in rubrik.bagian:
        for bt in bag.butir:
            r = butir.get(bt.id)
            desk = {k.id: k.deskripsi for k in bt.kriteria}
            krit = [{**k, "deskripsi": desk.get(k.get("id"), "")} for k in (r["kriteria"] if r else [])]
            jawab = jawaban.get(bt.id)
            item.append({"butir": bt, "bagian": bag.judul, "r": r, "krit": krit, "riwayat": bt.id in ada_riwayat,
                         "jawab": jawab, "perlu": perlu_dicek(r),
                         "halaman": (jawab or {}).get("halaman"), "skor_tampil": _skor_tampil(r)})
    perlu = [x["butir"].id for x in item if x["perlu"]]
    # Penampil PDF: dicek di server agar halaman menampilkan pesan jelas, bukan penampil kosong.
    pdf_path, pdf_alasan = cari_pdf(lap, batch, s.kerja)
    diketahui = [x["halaman"] for x in item if x["halaman"]]
    awal_perlu = [x["halaman"] for x in item if x["perlu"] and x["halaman"]]
    # Laporan lama (dinilai sebelum halaman disimpan): butir terpetakan tanpa halaman, atau tanpa baris
    # jawaban sama sekali padahal sudah dinilai. Melanjutkan batch (service.grade_folder) menyisipkan baris
    # yang hilang dan mengisi halaman NULL tanpa mengubah nilai.
    tanpa_halaman = any(x["jawab"]["terpetakan"] and not x["halaman"] if x["jawab"] else bool(x["r"])
                        for x in item)
    ids = [x["id"] for x in store.laporan_batch(lap["batch_id"])]
    i = ids.index(laporan_id)
    return s.render(request, "detail.html", lap=lap, batch=batch, rubrik=rubrik, item=item,
                    ringkas=ringkas_laporan(lap, butir, rubrik),
                    prev_id=ids[i - 1] if i > 0 else None,
                    next_id=ids[i + 1] if i + 1 < len(ids) else None,
                    next_perlu=perlu[0] if perlu else None, jumlah_perlu=len(perlu),
                    penjelasan_flag=PENJELASAN_FLAG,
                    galat=request.query_params.get("galat"),
                    pdf_ada=pdf_path is not None, pdf_alasan=pdf_alasan, pdf_url=f"/dokumen/{lap['id']}.pdf",
                    halaman_awal=(awal_perlu or diketahui or [1])[0], tanpa_halaman=tanpa_halaman,
                    ada_halaman=bool(diketahui),
                    perintah=perintah_lanjut(batch, s.data_dir))


def _skor_tampil(r) -> str:
    """Skor akhir ringkas untuk coretan margin: 28.0 -> "28", 27.5 -> "27.5", belum ada -> ""."""
    if not r or r["skor_akhir"] is None:
        return ""
    return f"{r['skor_akhir']:.2f}".rstrip("0").rstrip(".")


def validasi_skor(skor: str, bobot: float) -> float:
    """Skor override dari form: angka (koma desimal boleh) dalam 0..bobot, selain itu 400. Dipakai juga antrean tinjau."""
    try:
        nilai = _bisa_float(skor)
    except ValueError:
        raise HTTPException(400, "skor harus angka")
    if not 0 <= nilai <= bobot:
        raise HTTPException(400, f"skor harus 0..{bobot:g}")
    return nilai


def _butir_ada(s, laporan_id: int, butir_id: str):
    lap, batch, rubrik = _lap_rubrik(s, laporan_id)
    bt = next((b for b in rubrik.semua_butir() if b.id == butir_id), None)
    row = next((b for b in s.store.butir_laporan(laporan_id) if b["butir_id"] == butir_id), None)
    if bt is None or row is None:
        raise HTTPException(404, "butir tidak ada")
    return bt, row


@router.post("/laporan/{laporan_id}/butir/{butir_id}")
def override(request: Request, laporan_id: int, butir_id: str, skor: str = Form(""),
             feedback: str = Form(""), disetujui: str = Form("")):
    s = request.app.state
    bt, row = _butir_ada(s, laporan_id, butir_id)
    nilai = validasi_skor(skor, bt.bobot) if skor.strip() else None
    if disetujui and nilai is None and row["skor_akhir"] is None:
        raise HTTPException(400, "butir belum bernilai; isi skor override untuk menyetujui")
    efektif = row["feedback_override"] if row["feedback_override"] is not None else row["feedback"]
    fb = feedback.replace("\r\n", "\n")
    fb_baru = fb if fb != (efektif or "") else None
    s.store.set_override(laporan_id, butir_id, nilai, fb_baru, bool(disetujui))
    return RedirectResponse(f"/laporan/{laporan_id}#b-{butir_id}", status_code=303)


@router.post("/laporan/{laporan_id}/butir/{butir_id}/reset")
def reset(request: Request, laporan_id: int, butir_id: str):
    s = request.app.state
    _butir_ada(s, laporan_id, butir_id)
    s.store.hapus_override(laporan_id, butir_id)
    return RedirectResponse(f"/laporan/{laporan_id}#b-{butir_id}", status_code=303)


@router.get("/laporan/{laporan_id}/butir/{butir_id}/riwayat")
def riwayat(request: Request, laporan_id: int, butir_id: str):
    """Riwayat perubahan butir (JSON, terbaru dulu), dimuat sesuai kebutuhan oleh panel Riwayat."""
    s = request.app.state
    _butir_ada(s, laporan_id, butir_id)
    return s.store.riwayat_butir(laporan_id, butir_id)


@router.post("/laporan/{laporan_id}/butir/{butir_id}/urungkan", dependencies=[Depends(wajib_header)])
def urungkan(request: Request, laporan_id: int, butir_id: str):
    s = request.app.state
    _butir_ada(s, laporan_id, butir_id)
    return {"urungkan": s.store.urungkan(laporan_id, butir_id)}


# ---- gambar (hanya di dalam kerja) ----
@router.get("/gambar/{path:path}")
def gambar(request: Request, path: str):
    kerja = request.app.state.kerja
    try:
        dasar = kerja.resolve()
        target = (dasar / path).resolve()
        ok = target.is_relative_to(dasar) and target.is_file()
    except (OSError, ValueError):
        ok = False
    if not ok or target.suffix.lower() not in EKSTENSI_GAMBAR:
        raise HTTPException(404, "tidak ada")
    return FileResponse(target, media_type=EKSTENSI_GAMBAR[target.suffix.lower()])
