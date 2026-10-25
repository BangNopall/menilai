"""Kalibrasi: bandingkan skor otomatis engine dengan gold set manual (spec 5.7, 7)."""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path

from menilai.rubrik import Rubrik
from menilai.store import Store

RASIO_BERMASALAH = 0.20
RASIO_SARAN = 0.10
MIN_SAMPEL = 5


@dataclass
class LaporanKalibrasi:
    mae_per_butir: dict[str, float]
    mae_total: float | None
    butir_bermasalah: list[str]
    saran_ambang_confidence: float | None
    nim_tidak_ada: list[str] = field(default_factory=list)
    butir_menunggu: list[str] = field(default_factory=list)
    butir_tidak_ada: list[str] = field(default_factory=list)
    nim_tanpa_pasangan: list[str] = field(default_factory=list)
    nim_ganda_batch: list[str] = field(default_factory=list)
    total_gold: list[dict] = field(default_factory=list)
    mae_total_gold: float | None = None
    total_tidak_lengkap: list[str] = field(default_factory=list)


MIN_SAMPEL_SARAN = 3
_HINT_FORMAT = "file gold harus CSV UTF-8 dengan pemisah ',' atau ';'; simpan ulang sebagai CSV UTF-8"


def _baca_gold(gold_csv: Path, butir_ids: set[str]) -> tuple[dict[str, dict[str, float]], dict[str, float]]:
    try:
        return _baca_gold_(gold_csv, butir_ids)
    except (csv.Error, UnicodeDecodeError) as e:
        raise ValueError(f"{_HINT_FORMAT} ({e})") from None


def _baca_gold_(gold_csv: Path, butir_ids: set[str]) -> tuple[dict[str, dict[str, float]], dict[str, float]]:
    with open(gold_csv, newline="", encoding="utf-8-sig") as f:
        teks = f.read()
    baris_pertama = teks.splitlines()[0] if teks.strip() else ""
    delim = ";" if (";" in baris_pertama and "," not in baris_pertama) else ","
    rd = csv.reader(teks.splitlines(), delimiter=delim)
    header = next(rd, None)
    if not header or header[0].strip() != "nim":
        raise ValueError("Kolom pertama CSV gold harus 'nim' (pemisah ',' atau ';', encoding UTF-8)")
    kolom = [h.strip() for h in header[1:]]
    for k in kolom:
        if k != "total" and k not in butir_ids:
            raise ValueError(f"Kolom butir tidak dikenal di rubrik: {k}")
    gold: dict[str, dict[str, float]] = {}
    total: dict[str, float] = {}
    for no, row in enumerate(rd, start=2):
        if not any(c.strip() for c in row):
            continue
        if len(row) != len(header):
            raise ValueError(f"baris {no}: jumlah kolom {len(row)} != {len(header)} di header "
                             "(desimal koma harus diberi tanda kutip atau gunakan ';')")
        nim = row[0].strip()
        if nim in gold:
            raise ValueError(f"NIM ganda di gold: {nim} (baris {no})")
        skor: dict[str, float] = {}
        for k, sel in zip(kolom, row[1:]):
            sel = sel.strip()
            if not sel:
                continue
            try:
                v = float(sel.replace(",", "."))
            except ValueError:
                raise ValueError(f"Skor bukan angka di baris {no}, kolom {k}: {sel!r}") from None
            if not math.isfinite(v):
                raise ValueError(f"Skor tidak berhingga di baris {no}, kolom {k}: {sel!r}")
            if k == "total":
                total[nim] = v
            else:
                skor[k] = v
        gold[nim] = skor
    return gold, total


def _saran(pasangan: list[tuple[float | None, float, float]]) -> float | None:
    """pasangan: (confidence, galat_abs, bobot). Ambang terendah dengan galat rata-rata <= 10% bobot rata-rata."""
    p = [x for x in pasangan if x[0] is not None]
    if len(p) < MIN_SAMPEL:
        return None
    for t in sorted({c for c, _, _ in p}):
        sel = [x for x in p if x[0] >= t]
        if len(sel) < MIN_SAMPEL_SARAN:
            return None
        galat = sum(e for _, e, _ in sel) / len(sel)
        bobot = sum(b for _, _, b in sel) / len(sel)
        if galat <= RASIO_SARAN * bobot + 1e-9:
            return t
    return None


def bandingkan(gold_csv: Path, store: Store, batch_id: int, rubrik: Rubrik) -> LaporanKalibrasi:
    bobot = {b.id: b.bobot for b in rubrik.semua_butir()}
    gold, gold_total = _baca_gold(Path(gold_csv), set(bobot))

    per_nim: dict[str, dict[str, dict]] = {}
    jumlah: dict[str, int] = {}
    nim_ganda: list[str] = []
    for lap in store.laporan_batch(batch_id):
        nim = (lap["nim"] or "").strip()
        if not nim:
            nim_ganda.append(f"(kosong):{lap['file']}")
            continue
        jumlah[nim] = jumlah.get(nim, 0) + 1
        per_nim[nim] = {b["butir_id"]: b for b in store.butir_laporan(lap["id"])}
    ganda = {n for n, c in jumlah.items() if c > 1}
    nim_ganda += sorted(ganda)
    for n in ganda:
        per_nim.pop(n)

    nim_tidak_ada = [n for n in gold if n not in per_nim and n not in ganda]
    galat_butir: dict[str, list[float]] = {}
    pasangan: list[tuple[float | None, float, float]] = []
    menunggu: list[str] = []
    butir_tidak_ada: list[str] = []
    tanpa_pasangan: list[str] = []
    galat_total: list[float] = []
    total_rows: list[dict] = []
    total_tidak_lengkap: list[str] = []

    for nim, skor in gold.items():
        if nim not in per_nim:
            continue
        if nim in gold_total:
            butir_nim = per_nim[nim]
            nilai = [b["skor_otomatis"] for b in butir_nim.values()]
            if len(nilai) < len(bobot) or any(v is None for v in nilai):
                total_tidak_lengkap.append(nim)
            else:
                sistem = float(sum(nilai))
                total_rows.append({"nim": nim, "gold": gold_total[nim], "sistem": sistem,
                                   "selisih": sistem - gold_total[nim]})
        if not skor:
            continue
        sum_gold = sum_auto = 0.0
        ada = False
        for bid, g in skor.items():
            b = per_nim[nim].get(bid)
            if b is None:
                butir_tidak_ada.append(f"{nim}:{bid}")
                continue
            if b["skor_otomatis"] is None:
                menunggu.append(f"{nim}:{bid}")
                continue
            e = abs(g - b["skor_otomatis"])
            galat_butir.setdefault(bid, []).append(e)
            pasangan.append((b["confidence"], e, bobot[bid]))
            sum_gold += g
            sum_auto += b["skor_otomatis"]
            ada = True
        if ada:
            galat_total.append(abs(sum_gold - sum_auto))
        else:
            tanpa_pasangan.append(nim)

    mae = {bid: sum(v) / len(v) for bid, v in galat_butir.items()}
    return LaporanKalibrasi(
        mae_per_butir=mae,
        mae_total=sum(galat_total) / len(galat_total) if galat_total else None,
        butir_bermasalah=[b for b, m in mae.items() if m > RASIO_BERMASALAH * bobot[b]],
        saran_ambang_confidence=_saran(pasangan),
        nim_tidak_ada=nim_tidak_ada,
        butir_menunggu=menunggu,
        butir_tidak_ada=butir_tidak_ada,
        nim_tanpa_pasangan=tanpa_pasangan,
        nim_ganda_batch=nim_ganda,
        total_gold=total_rows,
        mae_total_gold=(sum(abs(r["selisih"]) for r in total_rows) / len(total_rows)
                        if total_rows else None),
        total_tidak_lengkap=total_tidak_lengkap,
    )
