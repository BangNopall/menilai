"""Tes ekspor per modul (Task 11)."""
import csv
import io

from test_web_kalibrasi import _buat  # fixture app+data bersama (tests/ ada di sys.path)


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
