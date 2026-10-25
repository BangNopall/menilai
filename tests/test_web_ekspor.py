"""Tes ekspor per modul (Task 11)."""
import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app

ROOT = Path(__file__).resolve().parent.parent


def _buat(tmp_path, isi=True):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    ids = [b.id for b in rubrics[2].semua_butir()]
    bid = None
    if isi:
        bid = st.buat_batch(2, "model-x")
        for nim in ("111", "222", "333"):
            lid = st.simpan_laporan(bid, nim, f"N{nim}", f"{nim}.pdf", "dinilai")
            for b in ids:
                st.simpan_butir(lid, b, None, 4.0, 0.9, "f", [], [], "dinilai", [], 0)
    app = create_app(st, rubrics, kerja, lambda m: FakePenilai({}))
    return TestClient(app, base_url="http://localhost"), st, rubrics, ids, bid


def _gold(ids, selisih=0.0, total=None):
    kepala = ["nim"] + ids + (["total"] if total is not None else [])
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(kepala)
    for nim in ("111", "222", "333"):
        w.writerow([nim] + [4.0 + selisih] * len(ids) + ([total] if total is not None else []))
    return out.getvalue().encode()


def _kirim(c, isi, nama="gold.csv", modul=2, batch=""):
    return c.post("/kalibrasi", data={"modul": str(modul), "batch": batch},
                  files={"gold": (nama, isi, "text/csv")})


def test_ekspor_modul_csv_mengunduh_baris_batch_terakhir(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    r = c.get("/ekspor/modul/2.csv")
    assert r.status_code == 200
    assert "modul2.csv" in r.headers["content-disposition"]
    baris = list(csv.DictReader(io.StringIO(r.text.lstrip("﻿"))))
    assert {b["nim"] for b in baris} == {"111", "222", "333"}
    # batch yang lebih baru menggantikan
    b2 = st.buat_batch(2, "m")
    st.simpan_laporan(b2, "999", "Z", "z.pdf", "dinilai")
    r = c.get("/ekspor/modul/2.csv")
    assert "999" in r.text and "111" not in r.text


def test_ekspor_modul_xlsx(tmp_path):
    c, *_ = _buat(tmp_path)
    r = c.get("/ekspor/modul/2.xlsx")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert "modul2.xlsx" in r.headers["content-disposition"]
    assert not list((tmp_path / "data").rglob("*.xlsx"))  # tidak mengotori folder data


def test_ekspor_modul_tanpa_batch_404(tmp_path):
    c, *_ = _buat(tmp_path, isi=False)
    r = c.get("/ekspor/modul/2.csv")
    assert r.status_code == 404 and "Belum ada" in r.text
    assert c.get("/ekspor/modul/99.csv").status_code == 404


def test_ekspor_format_tidak_dikenal_404(tmp_path):
    c, *_ = _buat(tmp_path)
    assert c.get("/ekspor/modul/2.pdf").status_code == 404
    assert c.get("/ekspor/modul/2").status_code == 404


def test_beranda_menautkan_ekspor_per_modul(tmp_path):
    c, *_ = _buat(tmp_path)
    t = c.get("/").text
    assert 'href="/ekspor/modul/2.csv"' in t and 'href="/ekspor/modul/2.xlsx"' in t
