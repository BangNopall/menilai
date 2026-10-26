"""Bandingkan berdampingan: jawaban satu butir dari dua laporan di batch yang sama (flag mirip-tinggi).

Pasangan diambil dari ``butir_nilai.mirip_dengan`` (NIM laporan lain yang jawabannya paling mirip, disimpan
saat penilaian; batch lama diisi saat dilanjutkan). ``?dengan=<laporan_id>`` memilih pasangan secara eksplisit
(tukar sisi, atau memilih di antara laporan ber-NIM ganda).

Penampil PDF: static/penampil.js satu instans per halaman (window.Penampil, #penampil-pdf), jadi hanya sisi
pertama memakai penampil interaktif; sisi kedua ditautkan ke PDF-nya di penampil bawaan peramban pada halaman
jawabannya (/dokumen/{id}.pdf#page=N). Tautan "Tukar sisi" membuka sisi kedua di penampil interaktif.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from menilai.dokumen import cari_pdf
from menilai.heuristik import kemiripan
from menilai.web.routes.laporan import _lap_rubrik, _skor_tampil
from menilai.web.umum import PENJELASAN_FLAG, perintah_lanjut

router = APIRouter()


def _sisi(s, lap: dict, batch: dict, butir_id: str) -> dict:
    jawab = s.store.jawaban_laporan(lap["id"]).get(butir_id)
    r = next((b for b in s.store.butir_laporan(lap["id"]) if b["butir_id"] == butir_id), None)
    pdf_path, pdf_alasan = cari_pdf(lap, batch, s.kerja)
    return {"lap": lap, "jawab": jawab, "r": r, "halaman": (jawab or {}).get("halaman"),
            "skor_tampil": _skor_tampil(r), "pdf_ada": pdf_path is not None, "pdf_alasan": pdf_alasan}


@router.get("/bandingkan/{laporan_id}/{butir_id}")
def bandingkan(request: Request, laporan_id: int, butir_id: str, dengan: int | None = None):
    s = request.app.state
    lap, batch, rubrik = _lap_rubrik(s, laporan_id)
    bt = next((b for b in rubrik.semua_butir() if b.id == butir_id), None)
    if bt is None:
        raise HTTPException(404, "butir tidak ada")
    a = _sisi(s, lap, batch, butir_id)
    r = a["r"]
    nim_pasangan = (r or {}).get("mirip_dengan")
    sekelompok = [x for x in s.store.laporan_batch(batch["id"]) if x["id"] != lap["id"]]
    kandidat, pesan, catatan_ganda = [], None, None
    if dengan is not None:
        pilih = next((x for x in sekelompok if x["id"] == dengan), None)
        if pilih is None:
            raise HTTPException(404, "laporan pembanding tidak ada di batch ini")
        kandidat = [x for x in sekelompok if pilih["nim"] and x["nim"] == pilih["nim"]] or [pilih]
    elif nim_pasangan:
        kandidat = [x for x in sekelompok if x["nim"] == nim_pasangan]
        if not kandidat:
            pesan = "hilang"
    else:
        pesan = "belum-tersimpan" if r and "mirip-tinggi" in r["flag"] else "tidak-ada"
    b = None
    if kandidat:
        pilih = next((x for x in kandidat if x["id"] == dengan), kandidat[0])
        b = _sisi(s, pilih, batch, butir_id)
        if len(kandidat) > 1:
            catatan_ganda = [x for x in kandidat if x["id"] != pilih["id"]]
    persen = None
    if b is not None:
        # rasio tersimpan (sama dengan yang tampil di detail/tinjau); pasangan pilihan lain dihitung langsung
        ta, tb = (a["jawab"] or {}).get("teks", ""), (b["jawab"] or {}).get("teks", "")
        if r and r.get("mirip_skor") is not None and b["lap"]["nim"] == nim_pasangan:
            persen = round(r["mirip_skor"] * 100)
        elif ta.strip() and tb.strip():
            persen = round(kemiripan({"a": ta, "b": tb})[("a", "b")] * 100)
    return s.render(request, "bandingkan.html", lap=lap, batch=batch, bt=bt, a=a, b=b, persen=persen,
                    pesan=pesan, nim_pasangan=nim_pasangan, catatan_ganda=catatan_ganda,
                    penjelasan_flag=PENJELASAN_FLAG, perintah=perintah_lanjut(batch, s.data_dir),
                    # konteks _panel_pdf.html untuk sisi pertama
                    pdf_ada=a["pdf_ada"], pdf_alasan=a["pdf_alasan"], pdf_url=f"/dokumen/{lap['id']}.pdf",
                    halaman_awal=a["halaman"] or 1,
                    tanpa_halaman=bool(a["jawab"] and a["jawab"]["terpetakan"] and not a["halaman"]),
                    ada_halaman=False)
