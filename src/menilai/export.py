"""Ekspor nilai akhir (override diutamakan) ke CSV/XLSX."""
from __future__ import annotations

import csv
from pathlib import Path

from menilai.rubrik import Rubrik
from menilai.store import Store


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
        row["total"] = round(total, 2)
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
            w.writerow(["" if v is None else v for v in r.values()])


def tulis_xlsx(rows: list[dict], path: Path) -> None:
    from openpyxl import Workbook

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.append(_kolom(rows))
    for r in rows:
        ws.append(["" if v is None else v for v in r.values()])
    wb.save(path)
