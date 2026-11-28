"""Layar penilaian buta dan penyimpanan nilai buta (rencana kalibrasi-buta 03)."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app
from sintetis import pdf_modul2

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Menilai": "1"}


def _buat(tmp_path, n=3):
    """Batch modul 2 dengan ``n`` laporan dinilai, semuanya sampel. Laporan pertama punya hasil engine bernilai unik."""
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    folder = tmp_path / "laporan"
    folder.mkdir()
    bid = st.buat_batch(2, "model-x", folder=str(folder))
    lids = [st.simpan_laporan(bid, str(100 + i), f"N{i}", f"{i}.pdf", "dinilai") for i in range(n)]
    pdf_modul2(folder / "0.pdf")
    st.simpan_butir(lids[0], "t1", 0.61, 3.0517, 0.8813, "FEEDBACK-UNIK-ENGINE", ["BUKTI-UNIK-ENGINE"],
                    ["mirip-tinggi"], "otomatis", [{"id": "k1", "terpenuhi": True, "alasan": "ALASAN-UNIK-ENGINE"}],
                    10, mirip_dengan="NIM-MIRIP-UNIK", mirip_skor=0.9377)
    st.simpan_butir(lids[0], "t2", None, None, None, "", [], ["agy-gagal"], "menunggu", [], 0)
    st.simpan_jawaban(lids[0], "t1", "jawaban", [], True, halaman=3)
    st.simpan_sampel(bid, lids)
    app = create_app(st, muat_semua(ROOT / "rubrics"), kerja, lambda m: FakePenilai({}))
    return TestClient(app, base_url="http://localhost"), st, bid, lids


def test_layar_buta_menampilkan_soal_tanpa_data_engine(tmp_path):
    c, st, bid, lids = _buat(tmp_path)
    r = c.get(f"/kalibrasi/batch/{bid}/sampel/{lids[0]}")
    assert r.status_code == 200
    assert "Buat file quoting_NIM.sh" in r.text  # soal t1
    for bocor in ("FEEDBACK-UNIK-ENGINE", "BUKTI-UNIK-ENGINE", "ALASAN-UNIK-ENGINE", "NIM-MIRIP-UNIK",
                  "3.05", "0.88", "0.94", "0.61", "mirip-tinggi", "agy-gagal"):
        assert bocor not in r.text, bocor
    # "menunggu" juga dipakai tata letak dasar (konsol): status engine tidak boleh menambah kemunculannya
    tanpa_engine = c.get(f"/kalibrasi/batch/{bid}/sampel/{lids[1]}").text
    assert r.text.count("menunggu") == tanpa_engine.count("menunggu")
    assert 'data-src="/dokumen/%d.pdf"' % lids[0] in r.text
    assert 'data-ke-halaman="3"' in r.text


def _simpan(c, bid, lid, butir, kriteria=(), skor="", headers=H):
    return c.post(f"/kalibrasi/batch/{bid}/sampel/{lid}/butir/{butir}",
                  data={"kriteria": list(kriteria), "skor": skor}, headers=headers)


def test_simpan_skor_hitungan_lalu_simpan_ulang_menimpa(tmp_path):
    c, st, bid, lids = _buat(tmp_path)
    r = _simpan(c, bid, lids[0], "t1", ["k2", "k3"])  # bobot 5 x (0,3 + 0,5)
    assert r.status_code == 200 and "Tersimpan: 4 dari 5" in r.text
    nb = st.nilai_buta(2, "100")["t1"]
    assert nb["skor"] == 4.0 and nb["sumber"] == "buta"
    assert nb["kriteria"] == [{"id": "k1", "terpenuhi": False}, {"id": "k2", "terpenuhi": True},
                              {"id": "k3", "terpenuhi": True}]
    _simpan(c, bid, lids[0], "t1", ["k1"])
    assert st.nilai_buta(2, "100")["t1"]["skor"] == 1.0
    assert list(st.nilai_buta(2, "100")) == ["t1"]


def test_butir_engine_menunggu_tetap_bisa_dinilai(tmp_path):
    c, st, bid, lids = _buat(tmp_path)
    assert _simpan(c, bid, lids[0], "t2", ["k1", "k2", "k3", "k4"]).status_code == 200
    assert st.nilai_buta(2, "100")["t2"]["skor"] == 10.0


def test_angka_manual_menimpa_skor_hitungan_dan_divalidasi(tmp_path):
    c, st, bid, lids = _buat(tmp_path)
    r = _simpan(c, bid, lids[0], "t1", ["k1"], skor="3,5")
    assert r.status_code == 200 and st.nilai_buta(2, "100")["t1"]["skor"] == 3.5
    assert 'value="3.5"' in r.text  # angka manual tampil lagi supaya simpan ulang tidak menghapusnya
    for salah, pesan in (("5.01", "0 sampai 5"), ("-1", "0 sampai 5"), ("abc", "angka"), ("nan", "angka")):
        r = _simpan(c, bid, lids[0], "t1", ["k1"], skor=salah)
        assert r.status_code == 400 and pesan in r.json()["detail"], salah
    assert st.nilai_buta(2, "100")["t1"]["skor"] == 3.5
    assert _simpan(c, bid, lids[0], "t1", ["k9"]).status_code == 400
    assert _simpan(c, bid, lids[0], "zz", []).status_code == 400


def test_laporan_bukan_sampel_batch_404(tmp_path):
    c, st, bid, lids = _buat(tmp_path)
    luar = st.simpan_laporan(bid, "999", "Luar", "luar.pdf", "dinilai")
    bid2 = st.buat_batch(2, "model-x")
    for b, l in ((bid, luar), (bid2, lids[0]), (999, lids[0]), (bid, 2**70), (2**70, lids[0])):
        assert c.get(f"/kalibrasi/batch/{b}/sampel/{l}").status_code == 404, (b, l)
        assert _simpan(c, b, l, "t1", ["k1"]).status_code == 404, (b, l)
    assert st.nilai_buta(2, "999") == {}


def test_simpan_tanpa_header_atau_origin_asing_ditolak(tmp_path):
    c, st, bid, lids = _buat(tmp_path)
    assert _simpan(c, bid, lids[0], "t1", ["k1"], headers={}).status_code == 403
    assert _simpan(c, bid, lids[0], "t1", ["k1"], headers={**H, "Origin": "http://jahat.example"}).status_code == 403
    assert st.nilai_buta(2, "100") == {}


def test_progres_di_daftar_sampel(tmp_path):
    c, st, bid, lids = _buat(tmp_path)
    _simpan(c, bid, lids[0], "t1", ["k1"])
    _simpan(c, bid, lids[0], "t2", [])
    _simpan(c, bid, lids[0], "t1", ["k2"])  # simpan ulang tidak menambah progres
    html = c.get(f"/kalibrasi?batch={bid}").text
    baris = dict(re.findall(r'<tr data-sampel="(\d+)">(.*?)</tr>', html, re.S))
    assert "2 dari 11 butir" in baris[str(lids[0])]
    assert "0 dari 11 butir" in baris[str(lids[1])]
    assert f'href="/kalibrasi/batch/{bid}/sampel/{lids[0]}"' in baris[str(lids[0])]
