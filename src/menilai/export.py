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


def export_rows(store: Store, modul: int, rubrik: Rubrik, batch_id: int | None = None) -> list[dict]:
    if batch_id is None:
        batch_id = store.batch_terakhir(modul)
    if batch_id is None:
        return []
    rows: list[dict] = []
    for lap in store.laporan_batch(batch_id):
        butir = {b["butir_id"]: b for b in store.butir_laporan(lap["id"])}
        row: dict = {"nim": lap["nim"] or "", "nama": lap["nama"] or ""}
        total = 0.0
        lengkap = True
        fb: list[str] = []
        perlu = 0
        for bag in rubrik.bagian:
            sub = 0.0
            for b in bag.butir:
                r = butir.get(b.id)
                skor = None if r is None else _bulat(r["skor_akhir"])
                row[b.id] = skor
                if skor is None:
                    lengkap = False
                else:
                    sub += skor
                if r is not None:
                    teks = r["feedback_override"] if r["feedback_override"] else r["feedback"]
                    if teks:
                        fb.append(f"{b.id}: {teks}")
                    if r["status"] in ("menunggu", "perlu_dicek") and not r["disetujui"]:
                        perlu += 1
            row[f"subtotal_{bag.id}"] = round(sub, 2)
            total += sub
        ada_nilai = any(butir.get(b.id) is not None and butir[b.id]["skor_akhir"] is not None
                        for b in rubrik.semua_butir())
        if not ada_nilai:
            for bag in rubrik.bagian:
                row[f"subtotal_{bag.id}"] = None
        row["total"] = round(total, 2) if ada_nilai else None
        row["lengkap"] = lengkap and lap["status"] not in ("gagal-ingest", "modul-berbeda")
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
