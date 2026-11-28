"""Nilai buta lengkap menjadi override yang disetujui (rencana kalibrasi-buta 04)."""
import pytest

from menilai import operasi
from menilai.rubrik import Bagian, Butir, Kriteria, Rubrik
from menilai.store import Store


def _butir(id, bobot):
    return Butir(id=id, judul=id, bobot=bobot, tipe="teori", soal="s",
                 kriteria=[Kriteria(id="k", deskripsi="d", bobot=1.0)])


@pytest.fixture
def rubrik():
    return Rubrik(modul=1, judul="U", sumber_bobot="default",
                  bagian=[Bagian(id="g", judul="G", bobot=100, butir=[_butir("a", 40), _butir("b", 60)])])


@pytest.fixture
def siap(tmp_path):
    st = Store(tmp_path / "db.sqlite")
    bid = st.buat_batch(1, "m")
    lids = [st.simpan_laporan(bid, nim, "N", f"{nim}.pdf", "dinilai") for nim in ("100", "101")]
    for lid in lids:
        st.simpan_butir(lid, "a", None, 40.0, 0.9, "f", [], [], "perlu_dicek", [], 0)
        st.simpan_butir(lid, "b", None, 30.0, 0.9, "f", [], [], "perlu_dicek", [], 0)
    st.simpan_sampel(bid, lids)
    return st, bid, lids


def _butir_db(st, lid):
    return {b["butir_id"]: b for b in st.butir_laporan(lid)}


def test_set_override_catatan_masuk_log(siap):
    st, _, (lid, _) = siap
    st.set_override(lid, "a", 1.0, None, True, catatan="x")
    st.set_override(lid, "a", 2.0, None, True)
    assert [e["catatan"] for e in st.riwayat_butir(lid, "a")] == [None, "x"]


def test_belum_lengkap_tidak_mengubah_override(siap, rubrik):
    st, bid, (lid, _) = siap
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "a", ["k"])
    b = _butir_db(st, lid)
    assert all(x["skor_override"] is None and not x["disetujui"] for x in b.values())
    assert st.riwayat_butir(lid, "a") == []


def test_lengkap_jadi_override_disetujui(siap, rubrik):
    st, bid, (lid, lain) = siap
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "a", ["k"])  # 40, sama dengan skor_otomatis
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "b", [], skor=12.0)
    b = _butir_db(st, lid)
    assert (b["a"]["skor_override"], b["a"]["disetujui"]) == (40.0, 1)
    assert (b["b"]["skor_override"], b["b"]["disetujui"]) == (12.0, 1)
    for bi in ("a", "b"):
        assert [e["catatan"] for e in st.riwayat_butir(lid, bi)] == ["nilai-buta"]
    assert all(x["skor_override"] is None and not x["disetujui"] for x in _butir_db(st, lain).values())


def test_simpan_ulang_setelah_lengkap_memperbarui_butir_itu_saja(siap, rubrik):
    st, bid, (lid, _) = siap
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "a", ["k"])
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "b", [], skor=12.0)
    st.simpan_butir(lid, "a", None, 35.0, 0.9, "f", [], [], "perlu_dicek", [], 0)  # cabut persetujuan a
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "b", [], skor=20.0)
    b = _butir_db(st, lid)
    assert (b["b"]["skor_override"], b["b"]["disetujui"]) == (20.0, 1)
    assert (b["a"]["skor_override"], b["a"]["disetujui"]) == (40.0, 0)  # a tidak disetujui ulang diam-diam
    assert len(st.riwayat_butir(lid, "b")) == 2


def test_penilaian_ulang_ikut_aturan_override_biasa(siap, rubrik):
    st, bid, (lid, _) = siap
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "a", ["k"])
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "b", [], skor=12.0)
    st.simpan_butir(lid, "b", None, 50.0, 0.9, "f", [], [], "perlu_dicek", [], 0)
    b = _butir_db(st, lid)["b"]
    assert (b["skor_override"], b["disetujui"]) == (12.0, 0)
    assert st.nilai_buta(1, "100")["b"]["skor"] == 12.0


def test_nilai_buta_sampel_yang_diganti_tetap_ada(siap, rubrik, tmp_path):
    st, bid, (lid, _) = siap
    pengganti = st.simpan_laporan(bid, "102", "N", "102.pdf", "dinilai")
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "a", ["k"])
    assert st.ganti_sampel(bid, lid, pengganti)
    assert st.nilai_buta(1, "100")["a"]["skor"] == 40.0


def test_nilai_buta_batch_lain_tidak_menyetujui_batch_baru(siap, rubrik):
    st, bid, (lid, _) = siap
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "a", ["k"])
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "b", [], skor=12.0)
    bid2 = st.buat_batch(1, "m")
    lid2 = st.simpan_laporan(bid2, "100", "N", "100.pdf", "dinilai")
    for bi in ("a", "b"):
        st.simpan_butir(lid2, bi, None, 10.0, 0.9, "f", [], [], "perlu_dicek", [], 0)
    st.simpan_sampel(bid2, [lid2])
    operasi.simpan_nilai_buta(st, rubrik, bid2, lid2, "a", ["k"])
    b = _butir_db(st, lid2)
    assert all(x["skor_override"] is None and not x["disetujui"] for x in b.values())
    operasi.simpan_nilai_buta(st, rubrik, bid2, lid2, "b", [], skor=5.0)
    b = _butir_db(st, lid2)
    assert (b["a"]["skor_override"], b["a"]["disetujui"]) == (40.0, 1)
    assert (b["b"]["skor_override"], b["b"]["disetujui"]) == (5.0, 1)


def test_gagal_di_tengah_tidak_menyisakan_override_setengah(siap, rubrik):
    import sqlite3
    st, bid, (lid, _) = siap
    operasi.simpan_nilai_buta(st, rubrik, bid, lid, "a", ["k"])
    with sqlite3.connect(st.path) as c:
        c.execute("CREATE TRIGGER gagal BEFORE UPDATE ON butir_nilai WHEN NEW.butir_id='b' "
                  "BEGIN SELECT RAISE(ABORT, 'gagal'); END")
    with pytest.raises(sqlite3.DatabaseError):
        operasi.simpan_nilai_buta(st, rubrik, bid, lid, "b", [], skor=12.0)
    b = _butir_db(st, lid)
    assert all(x["skor_override"] is None and not x["disetujui"] for x in b.values())
    assert st.riwayat_butir(lid, "a") == []
    assert "b" not in st.nilai_buta(1, "100")
