"""Pencarian global untuk palet perintah (static/palet.js, Ctrl/Cmd+K).

Hanya identitas yang dicari dan dikembalikan: NIM, nama, nama berkas laporan, id/judul butir, nomor/judul
modul, dan aksi tetap. Teks jawaban dan feedback TIDAK pernah dicari atau dikirim (privasi dan ukuran).
Label adalah teks biasa; palet memasukkannya lewat textContent.
"""
from __future__ import annotations

from fastapi import APIRouter, Query, Request

router = APIRouter()
BATAS = 20
# (kunci fitur_aktif atau None, label, href, kata kunci tambahan)
AKSI = [
    (None, "Batch baru", "/", "unggah nilai laporan"),
    ("tinjau", "Tinjau butir perlu dicek", "/tinjau", "antrean review"),
    (None, "Rubrik", "/rubrik", "ubah bobot"),
    ("kalibrasi", "Kalibrasi", "/kalibrasi", "ambang"),
    ("sistem", "Sistem", "/sistem", "agy model status"),
    ("pengaturan", "Pengaturan", "/pengaturan", "model jobs paralel timeout tenang"),
    (None, "Konsol", "/konsol", "job log terminal"),
    (None, "Ekspor nilai per modul", "/#ekspor", "csv xlsx unduh"),
]


def _aksi(request: Request, q: str) -> list[dict]:
    aktif = request.app.state.templates.env.globals.get("fitur_aktif", {})
    return [{"jenis": "aksi", "label": label, "href": href}
            for kunci, label, href, kata in AKSI
            if (kunci is None or aktif.get(kunci, True)) and (not q or q in f"{label} {kata}".lower())]


@router.get("/api/cari")
def cari(request: Request, q: str = Query("", max_length=80)) -> list[dict]:
    s = request.app.state
    q = " ".join(q.split()).lower()
    if not q:
        return _aksi(request, "")
    hasil: list[dict] = []
    for r in s.store.cari_laporan(q, BATAS):
        bagian = [r["nim"] or "NIM tidak terbaca", r["nama"] or "", r["file"], f"batch {r['batch_id']}"]
        hasil.append({"jenis": "laporan", "label": " · ".join(x for x in bagian if x),
                      "href": f"/laporan/{r['id']}"})
    for m, rb in sorted(s.rubrics.items()):
        for b in rb.semua_butir():
            if b.id.lower().startswith(q) or q in b.judul.lower():
                hasil.append({"jenis": "butir", "label": f"{b.id} · {b.judul} · Modul {m}",
                              "href": f"/rubrik#modul-{m}"})
    for m, rb in sorted(s.rubrics.items()):
        if q in (str(m), f"modul {m}", f"modul{m}", f"m{m}") or q in f"modul {m} {rb.judul}".lower():
            hasil.append({"jenis": "modul", "label": f"Modul {m} · {rb.judul}", "href": f"/rubrik#modul-{m}"})
    hasil += _aksi(request, q)
    return hasil[:BATAS]
