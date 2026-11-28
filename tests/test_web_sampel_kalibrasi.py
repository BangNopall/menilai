"""Sampel kalibrasi di halaman Kalibrasi (rencana kalibrasi-buta 02)."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Menilai": "1"}


def _buat(tmp_path, status):
    """Satu batch modul 2 dengan satu laporan per status di ``status`` (nim = urutan + 100)."""
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    bid = st.buat_batch(2, "model-x")
    for i, s in enumerate(status):
        st.simpan_laporan(bid, str(100 + i), f"N{i}", f"{i}.pdf", s)
    app = create_app(st, muat_semua(ROOT / "rubrics"), kerja, lambda m: FakePenilai({}))
    return TestClient(app, base_url="http://localhost"), st, bid


def _sampel(html):
    return re.findall(r'data-sampel="(\d+)"', html)


def test_pilih_sampel_delapan_dan_stabil(tmp_path):
    c, st, bid = _buat(tmp_path, ["dinilai"] * 12)
    r = c.post(f"/kalibrasi/batch/{bid}/sampel", headers=H)
    assert r.status_code == 200
    pertama = _sampel(r.text)
    assert len(pertama) == 8 and len(set(pertama)) == 8
    assert _sampel(c.get(f"/kalibrasi?batch={bid}").text) == pertama
    assert _sampel(c.post(f"/kalibrasi/batch/{bid}/sampel", headers=H).text) == pertama


def test_hanya_laporan_dinilai_atau_sebagian_dan_kurang_dari_delapan(tmp_path):
    c, st, bid = _buat(tmp_path, ["dinilai", "gagal-ingest", "sebagian", "modul-berbeda", "dinilai"])
    layak = {str(l["id"]) for l in st.laporan_batch(bid) if l["status"] in ("dinilai", "sebagian")}
    r = c.post(f"/kalibrasi/batch/{bid}/sampel", headers=H)
    assert set(_sampel(r.text)) == layak
    assert "Ganti laporan ini" not in r.text


def test_ganti_sampel_dengan_laporan_layak_lain(tmp_path):
    c, st, bid = _buat(tmp_path, ["dinilai"] * 9 + ["gagal-ingest"] * 3)
    lama = _sampel(c.post(f"/kalibrasi/batch/{bid}/sampel", headers=H).text)
    assert "Ganti laporan ini" in c.get(f"/kalibrasi?batch={bid}").text
    r = c.post(f"/kalibrasi/batch/{bid}/sampel/{lama[3]}/ganti", headers=H)
    assert r.status_code == 200
    baru = _sampel(r.text)
    layak = {str(l["id"]) for l in st.laporan_batch(bid) if l["status"] == "dinilai"}
    assert lama[3] not in baru and len(baru) == 8 and set(baru) <= layak
    assert baru[:3] + baru[4:] == lama[:3] + lama[4:]
    # semua 9 laporan layak kini pernah/masih terpakai: tinggal 1 di luar sampel, yaitu yang lama
    assert _sampel(c.post(f"/kalibrasi/batch/{bid}/sampel/{baru[3]}/ganti", headers=H).text)[3] == lama[3]


def test_post_sampel_tanpa_header_atau_origin_asing_ditolak(tmp_path):
    c, st, bid = _buat(tmp_path, ["dinilai"] * 3)
    assert c.post(f"/kalibrasi/batch/{bid}/sampel").status_code == 403
    asing = {**H, "Origin": "http://jahat.example"}
    assert c.post(f"/kalibrasi/batch/{bid}/sampel", headers=asing).status_code == 403
    assert st.sampel_batch(bid) == []
    c.post(f"/kalibrasi/batch/{bid}/sampel", headers=H)
    lid = st.sampel_batch(bid)[0]["id"]
    assert c.post(f"/kalibrasi/batch/{bid}/sampel/{lid}/ganti").status_code == 403


def test_id_tidak_ada_atau_di_luar_rentang_bukan_500(tmp_path):
    c, st, bid = _buat(tmp_path, ["dinilai"] * 9)
    besar = 2**70
    assert c.post("/kalibrasi/batch/999/sampel", headers=H).status_code == 404
    assert c.post(f"/kalibrasi/batch/{besar}/sampel", headers=H).status_code == 404
    assert c.get(f"/kalibrasi?batch={besar}").status_code == 404
    assert c.get("/kalibrasi?batch=abc").status_code == 400
    c.post(f"/kalibrasi/batch/{bid}/sampel", headers=H)
    bukan_sampel = next(l["id"] for l in st.laporan_batch(bid) if l["id"] not in {s["id"] for s in st.sampel_batch(bid)})
    assert c.post(f"/kalibrasi/batch/{bid}/sampel/{bukan_sampel}/ganti", headers=H).status_code == 400
    assert c.post(f"/kalibrasi/batch/{bid}/sampel/{besar}/ganti", headers=H).status_code == 400
    assert c.post(f"/kalibrasi/batch/{besar}/sampel/1/ganti", headers=H).status_code == 404


def test_batch_tanpa_laporan_layak_pesan_400(tmp_path):
    c, st, bid = _buat(tmp_path, ["gagal-ingest"])
    r = c.post(f"/kalibrasi/batch/{bid}/sampel", headers=H)
    assert r.status_code == 400 and "dinilai atau sebagian" in r.json()["detail"]


def test_hapus_batch_bersampel(tmp_path):
    c, st, bid = _buat(tmp_path, ["dinilai"] * 3)
    c.post(f"/kalibrasi/batch/{bid}/sampel", headers=H)
    st.hapus_batch(bid)
    assert st.get_batch(bid) is None and st.sampel_batch(bid) == []


def test_ganti_bersamaan_tidak_500_dan_tidak_sukses_palsu(tmp_path):
    c, st, bid = _buat(tmp_path, ["dinilai"] * 3)
    st.simpan_sampel(bid, [l["id"] for l in st.laporan_batch(bid)[:2]])
    a, b, luar = (l["id"] for l in st.laporan_batch(bid))
    assert st.ganti_sampel(bid, a, luar)
    assert not st.ganti_sampel(bid, b, luar)  # pengganti sudah dipakai permintaan pertama
    assert not st.ganti_sampel(bid, a, b)  # laporan lama sudah tidak menjadi sampel
    assert [l["id"] for l in st.sampel_batch(bid)] == [luar, b]


def test_mae_per_butir_dari_nilai_buta_untuk_batch_terpilih(tmp_path):
    c, st, bid = _buat(tmp_path, ["dinilai"] * 5)
    satu, dua = muat_semua(ROOT / "rubrics")[2].semua_butir()[:2]
    for l in st.laporan_batch(bid):
        for b in (satu, dua):
            st.simpan_butir(l["id"], b.id, None, 0.0, 0.9, "f", [], [], "dinilai", [], 0)
        st.simpan_nilai_buta(2, l["nim"], satu.id, satu.bobot, [], None, "buta")  # selisih penuh
        st.simpan_nilai_buta(2, l["nim"], dua.id, 0.0, [], None, "buta")
    html = c.get(f"/kalibrasi?batch={bid}").text
    baris = dict(re.findall(r'<tr data-mae="([^"]+)"(.*?)</tr>', html, re.S))
    assert set(baris) == {satu.id, dua.id}
    assert f"{satu.bobot:.2f}" in baris[satu.id] and "bermasalah" in baris[satu.id]
    assert "0.00" in baris[dua.id] and "bermasalah" not in baris[dua.id]
