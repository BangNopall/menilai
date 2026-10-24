import sqlite3
import threading

import pytest

from menilai.store import Store


@pytest.fixture
def st(tmp_path):
    return Store(tmp_path / "m.db")


def _butir(st, lap, bid, **kw):
    args = dict(rasio=0.5, skor_otomatis=5.0, confidence=0.9, feedback="f",
                bukti=["a"], flag=[], status="otomatis", kriteria=[{"k": 1}], tokens=10)
    args.update(kw)
    st.simpan_butir(lap, bid, **args)


def test_simpan_dan_baca_butir(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "123", "Ani", "a.pdf", "ok")
    _butir(st, lap, "1.1", bukti=["x", "y"], flag=["f1"])
    _butir(st, lap, "1.1", skor_otomatis=7.0, bukti=["z"])  # upsert
    rows = st.butir_laporan(lap)
    assert len(rows) == 1
    r = rows[0]
    assert r["butir_id"] == "1.1" and r["skor_otomatis"] == 7.0
    assert r["bukti"] == ["z"] and r["flag"] == [] and r["kriteria"] == [{"k": 1}]
    assert r["skor_akhir"] == 7.0
    assert st.batch_terakhir(2) == b and st.batch_terakhir(3) is None


def test_override_tidak_menimpa_skor_otomatis(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    st.set_override(lap, "1.1", 9.0, "baru", True)
    r = st.butir_laporan(lap)[0]
    assert r["skor_otomatis"] == 5.0 and r["skor_override"] == 9.0
    assert r["skor_akhir"] == 9.0 and r["feedback_override"] == "baru"
    with sqlite3.connect(st.path) as c:
        rows = c.execute("select skor_lama, skor_baru, waktu from override_log").fetchall()
    assert len(rows) == 1 and rows[0][1] == 9.0 and rows[0][2]


def test_nim_ganda_diberi_flag_bukan_menimpa(st):
    b = st.buat_batch(2, "m")
    l1 = st.simpan_laporan(b, "123", "A", "a.pdf", "ok")
    l2 = st.simpan_laporan(b, "123", "B", "b.pdf", "ok")
    l3 = st.simpan_laporan(b, "456", "C", "c.pdf", "ok")
    assert len({l1, l2, l3}) == 3
    rows = {r["file"]: r for r in st.laporan_batch(b)}
    assert "nim-ganda" in rows["a.pdf"]["flag"] and "nim-ganda" in rows["b.pdf"]["flag"]
    assert rows["c.pdf"]["flag"] == []
    # upsert by (batch, file) keeps id, no extra row
    assert st.simpan_laporan(b, "123", "A2", "a.pdf", "gagal-ingest", "rusak") == l1
    assert len(st.laporan_batch(b)) == 3
    r = {x["file"]: x for x in st.laporan_batch(b)}["a.pdf"]
    assert r["alasan"] == "rusak" and r["nama"] == "A2" and "nim-ganda" in r["flag"]


def test_antrean_review_hanya_butir_berflag_atau_menunggu(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    _butir(st, lap, "1.2", flag=["rendah"], status="perlu_dicek")
    _butir(st, lap, "1.3", status="menunggu", skor_otomatis=None, rasio=None)
    ids = sorted(r["butir_id"] for r in st.antrean_review(b))
    assert ids == ["1.2", "1.3"]
    assert st.antrean_review(b)[0]["laporan_id"] == lap


def test_thread_menulis_butir_berbeda(st):
    b = st.buat_batch(2, "m")
    laps = [st.simpan_laporan(b, str(i), "n", f"{i}.pdf", "ok") for i in range(8)]
    errs = []

    def kerja(lap):
        try:
            for j in range(20):
                _butir(st, lap, f"b{j}")
                st.set_override(lap, f"b{j}", 1.0, None, False)
        except Exception as e:  # pragma: no cover
            errs.append(e)

    ts = [threading.Thread(target=kerja, args=(l,)) for l in laps]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errs == []
    assert all(len(st.butir_laporan(l)) == 20 for l in laps)
