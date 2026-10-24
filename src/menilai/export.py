"""Ekspor nilai akhir (override diutamakan) ke CSV/XLSX."""
from __future__ import annotations

import csv
import re
from pathlib import Path

from menilai.rubrik import Rubrik
from menilai.store import Store


_ILEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _aman(v):
    """Buang karakter kontrol XML dan netralkan awalan formula (= + - @ TAB CR)."""
    if not isinstance(v, str):
        return "" if v is None else v
    v = _ILEGAL.sub("", v)
    if v and v[0] in "=+-@\t\r":
        v = "'" + v
    return v


def _bulat(x):
    return None if x is None else round(x, 2)


STATUS_TANPA_NILAI = ("gagal-ingest", "modul-berbeda", "gagal-nilai")


def butir_belum_selesai(r: dict | None) -> bool:
    """Butir yang membuat laporan belum lengkap: absen, tanpa skor, menunggu, atau
    tidak-terpetakan atau terpetakan oleh segmentasi agy yang belum ditinjau asisten (skor_override diisi atau disetujui)."""
    if r is None or r["skor_akhir"] is None:
        return True
    if r["skor_override"] is not None or r["disetujui"]:
        return False
    flag = r["flag"] or []
    return r["status"] == "menunggu" or "tidak-terpetakan" in flag or "segmentasi-agy" in flag


def ringkas_laporan(lap: dict, butir: dict[str, dict], rubrik: Rubrik) -> dict:
    """Total/subtotal satu laporan. Bila belum lengkap: ``total`` None, subtotal bagian yang
    memuat butir belum selesai None, dan ``total_sementara`` = jumlah skor yang ada."""
    lengkap = lap["status"] not in STATUS_TANPA_NILAI
    subtotal: dict[str, float | None] = {}
    sementara = 0.0
    ada_nilai = False
    for bag in rubrik.bagian:
        sub, ok = 0.0, True
        for b in bag.butir:
            r = butir.get(b.id)
            if butir_belum_selesai(r):
                ok = False
            if r is not None and r["skor_akhir"] is not None:
                sub += _bulat(r["skor_akhir"])
                ada_nilai = True
        subtotal[bag.id] = round(sub, 2) if ok else None
        lengkap = lengkap and ok
        sementara += sub
    return {
        "lengkap": lengkap,
        "subtotal": subtotal,
        "total": round(sementara, 2) if lengkap else None,
        "total_sementara": round(sementara, 2) if (not lengkap and ada_nilai) else None,
    }


def export_rows(store: Store, modul: int, rubrik: Rubrik, batch_id: int | None = None) -> list[dict]:
    """Satu baris per laporan. ``total`` hanya diisi bila laporan lengkap; selain itu kosong
    dan jumlah parsial ada di ``total_sementara`` (tidak pernah total parsial diam-diam)."""
    if batch_id is None:
        batch_id = store.batch_terakhir(modul)
    if batch_id is None:
        return []
    rows: list[dict] = []
    for lap in store.laporan_batch(batch_id):
        butir = {b["butir_id"]: b for b in store.butir_laporan(lap["id"])}
        rk = ringkas_laporan(lap, butir, rubrik)
        row: dict = {"nim": lap["nim"] or "", "nama": lap["nama"] or ""}
        fb: list[str] = []
        perlu = 0
        for bag in rubrik.bagian:
            for b in bag.butir:
                r = butir.get(b.id)
                row[b.id] = None if r is None else _bulat(r["skor_akhir"])
                if r is not None:
                    teks = r["feedback_override"] if r["feedback_override"] else r["feedback"]
                    if teks:
                        fb.append(f"{b.id}: {teks}")
                    if r["status"] in ("menunggu", "perlu_dicek") and not r["disetujui"]:
                        perlu += 1
            row[f"subtotal_{bag.id}"] = rk["subtotal"][bag.id]
        row["total"] = rk["total"]
        row["total_sementara"] = rk["total_sementara"]
        row["lengkap"] = rk["lengkap"]
        row["perlu_dicek"] = perlu
        row["status"] = lap["status"]
        row["feedback"] = "\n".join(fb)
        rows.append(row)
    return rows


def _kolom(rows: list[dict]) -> list[str]:
    return list(rows[0].keys()) if rows else []


def tulis_csv(rows: list[dict], path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(_kolom(rows))
        for r in rows:
            w.writerow([_aman(v) for v in r.values()])


def tulis_xlsx(rows: list[dict], path: Path) -> None:
    from openpyxl import Workbook

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.append(_kolom(rows))
    for r in rows:
        ws.append([_aman(v) for v in r.values()])
        for c in ws[ws.max_row]:
            if isinstance(c.value, str):
                c.data_type = "s"
    wb.save(path)
