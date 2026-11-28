"""Flag kalibrasi-buruk dihitung saat dibaca (rencana kalibrasi-buta 06)."""
from pathlib import Path

from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Menilai": "1"}


def _buat(tmp_path, n=5, buta=0.0, nim_buta=True):
    """Batch modul 2, ``n`` laporan; t1 (bobot 5) skor otomatis 5, t2 (bobot 10) skor otomatis 10, keduanya
    perlu_dicek dengan confidence tinggi. Nilai buta t1 = ``buta``, t2 = 10 (selalu cocok)."""
    st = Store(tmp_path / "data" / "menilai.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    bid = st.buat_batch(2, "model-x")
    lids = []
    for i in range(n):
        lid = st.simpan_laporan(bid, str(100 + i), f"N{i}", f"{i}.pdf", "dinilai")
        st.simpan_butir(lid, "t1", 1.0, 5.0, 0.95, "", [], [], "perlu_dicek", [], 0)
        st.simpan_butir(lid, "t2", 1.0, 10.0, 0.95, "", [], [], "perlu_dicek", [], 0)
        if nim_buta:
            st.simpan_nilai_buta(2, str(100 + i), "t1", buta, [], None, "buta")
            st.simpan_nilai_buta(2, str(100 + i), "t2", 10.0, [], None, "buta")
        lids.append(lid)
    app = create_app(st, muat_semua(ROOT / "rubrics"), kerja, lambda m: FakePenilai({}))
    return TestClient(app, base_url="http://localhost"), st, bid, lids


def _massal(c, bid, pratinjau=False):
    return c.post(f"/batch/{bid}/setujui-massal", data={"ambang": "0.5", "pratinjau": "1" if pratinjau else ""},
                  headers=H).json()["jumlah"]


def _skor(st, lids, butir):
    return [next(b for b in st.butir_laporan(l) if b["butir_id"] == butir)["skor_akhir"] for l in lids]


def test_butir_kalibrasi_buruk_tidak_ikut_setujui_massal_dan_skornya_tetap(tmp_path):
    c, st, bid, lids = _buat(tmp_path)  # t1: MAE 5 > 20% x 5, n = 5
    assert _massal(c, bid, pratinjau=True) == 5
    assert _massal(c, bid) == 5  # hanya t2
    assert all(not b["disetujui"] for l in lids for b in st.butir_laporan(l) if b["butir_id"] == "t1")
    assert _skor(st, lids, "t1") == [5.0] * 5


def test_nilai_buta_diperbaiki_butir_ikut_setujui_massal_lagi(tmp_path):
    c, st, bid, lids = _buat(tmp_path)
    for i in range(5):
        st.simpan_nilai_buta(2, str(100 + i), "t1", 5.0, [], None, "buta")
    assert _massal(c, bid) == 10


def test_menilai_ulang_yang_mengubah_mae_langsung_mengubah_flag(tmp_path):
    c, st, bid, lids = _buat(tmp_path, buta=5.0)  # cocok: tidak berflag
    for lid in lids:  # penilaian ulang: skor otomatis t1 jadi 0, MAE 5
        st.simpan_butir(lid, "t1", 0.0, 0.0, 0.95, "", [], [], "perlu_dicek", [], 0)
    assert _massal(c, bid, pratinjau=True) == 5


def test_batch_tanpa_nim_sampel_yang_cocok_tidak_berflag(tmp_path):
    c, st, bid, lids = _buat(tmp_path, nim_buta=False)
    st.simpan_nilai_buta(2, "999", "t1", 0.0, [], None, "buta")
    assert _massal(c, bid, pratinjau=True) == 10


def test_antrean_tinjau_memuat_butir_kalibrasi_buruk_berstatus_otomatis(tmp_path):
    c, st, bid, lids = _buat(tmp_path)
    for lid in lids:  # otomatis tanpa flag: biasanya tidak masuk antrean
        st.simpan_butir(lid, "t1", 1.0, 5.0, 0.95, "", [], [], "otomatis", [], 0)
        st.set_override(lid, "t2", None, None, True)
    r = c.get(f"/tinjau/{bid}?i=5")
    assert r.status_code == 200
    assert 'aria-label="Butir 5 dari 5"' in r.text
    assert "kalibrasi-buruk" in r.text
    assert c.get(f"/tinjau/{bid}?i=6", follow_redirects=False).headers["location"].endswith("?i=5")
    assert c.get("/tinjau", follow_redirects=False).headers["location"] == f"/tinjau/{bid}"


def test_flag_tampil_dengan_penjelasan_di_tabel_detail_dan_tinjau(tmp_path):
    from menilai.web import PENJELASAN_FLAG
    c, st, bid, lids = _buat(tmp_path)
    penjelasan = PENJELASAN_FLAG["kalibrasi-buruk"]
    assert 'title="kalibrasi-buruk"' in c.get(f"/batch/{bid}").text  # sel t1; t2 tanpa flag
    for url in (f"/laporan/{lids[0]}", f"/tinjau/{bid}?i=1"):
        r = c.get(url)
        assert "kalibrasi-buruk" in r.text and penjelasan in r.text, url
    assert all(b["flag"] == [] for l in lids for b in st.butir_laporan(l))  # tidak ditulis ke kolom flag


def test_cli_status_menghitung_butir_kalibrasi_buruk(tmp_path):
    from typer.testing import CliRunner
    from menilai import cli
    c, st, bid, lids = _buat(tmp_path)
    for lid in lids:
        st.simpan_butir(lid, "t1", 1.0, 5.0, 0.95, "", [], [], "otomatis", [], 0)
        st.set_override(lid, "t2", None, None, True)
    r = CliRunner().invoke(cli.app, ["status", "--data-dir", str(tmp_path / "data")])
    assert r.exit_code == 0 and "5 butir perlu dicek" in r.output


def test_setujui_massal_menolak_batch_tanpa_rubrik(tmp_path):
    c, st, bid, lids = _buat(tmp_path)
    bid99 = st.buat_batch(99, "model-x")
    r = c.post(f"/batch/{bid99}/setujui-massal", data={"ambang": "0.5"}, headers=H)
    assert r.status_code == 404
