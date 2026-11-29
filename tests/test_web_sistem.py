"""Tes halaman Sistem dan beranda status (Task 9)."""
from pathlib import Path

from fastapi.testclient import TestClient

from menilai import operasi
from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Menilai": "1"}


def _info(**kw):
    dasar = {"pymupdf": "1.24.0", "agy_terpasang": True, "agy_versi": "agy 1.4.2",
             "login_ok": True, "model": ["gemini-4-hydrogen-medium"], "soffice": True}
    return {**dasar, **kw}


def _buat(tmp_path, daftar_model=None):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True, exist_ok=True)
    app = create_app(st, rubrics, kerja, lambda m: FakePenilai({}), daftar_model=daftar_model)
    return TestClient(app, base_url="http://localhost"), st, app


def _patch(monkeypatch, info=None, galat=None):
    def palsu(cek=None):
        if galat:
            raise galat
        return info
    monkeypatch.setattr(operasi, "cek_sistem", palsu)


def test_sistem_menampilkan_status_agy(tmp_path, monkeypatch):
    c, _, _ = _buat(tmp_path)
    _patch(monkeypatch, _info(login_ok=False, model=[]))
    r = c.get("/sistem")
    assert r.status_code == 200
    assert "belum login" in r.text
    assert "<code>agy</code>" in r.text  # petunjuk memperbaiki
    assert "1.24.0" in r.text and "0.1.0" in r.text
    assert str(tmp_path / "data") in r.text


def test_sistem_agy_login_ok_menampilkan_model_dan_libreoffice(tmp_path, monkeypatch):
    c, _, _ = _buat(tmp_path)
    _patch(monkeypatch, _info(soffice=False))
    t = c.get("/sistem").text
    assert "gemini-4-hydrogen-medium" in t
    assert "LibreOffice" in t and ".docx" in t
    assert "belum login" not in t


def test_sistem_agy_tidak_terpasang_tidak_500(tmp_path, monkeypatch):
    c, _, _ = _buat(tmp_path)
    _patch(monkeypatch, _info(agy_terpasang=False, agy_versi=None, login_ok=None, model=[]))
    r = c.get("/sistem")
    assert r.status_code == 200
    assert "agy belum terpasang" in r.text


def test_sistem_cek_melempar_tetap_200(tmp_path, monkeypatch):
    c, _, _ = _buat(tmp_path)
    _patch(monkeypatch, galat=RuntimeError("boom"))
    r = c.get("/sistem")
    assert r.status_code == 200
    assert "agy belum terpasang" in r.text


def test_sistem_memuat_cek_rubrik(tmp_path, monkeypatch):
    c, _, _ = _buat(tmp_path)
    _patch(monkeypatch, _info())
    t = c.get("/sistem").text
    for r in muat_semua(ROOT / "rubrics").values():
        assert r.judul in t


def test_menu_sistem_aktif(tmp_path, monkeypatch):
    c, _, _ = _buat(tmp_path)
    _patch(monkeypatch, _info())
    assert 'href="/sistem"' in c.get("/").text


def test_segarkan_wajib_header_dan_mengosongkan_cache(tmp_path, monkeypatch):
    panggilan = []

    def daftar():
        panggilan.append(1)
        return ["m-a"]

    c, _, app = _buat(tmp_path, daftar_model=daftar)
    app.state.model_tersedia()
    app.state.model_tersedia()
    assert len(panggilan) == 1
    assert c.post("/sistem/segarkan").status_code == 403
    assert len(panggilan) == 1
    r = c.post("/sistem/segarkan", headers=H)
    assert r.status_code in (200, 204, 303)
    app.state.model_tersedia()
    assert len(panggilan) == 2


def test_cek_rubrik_struktur():
    hasil = operasi.cek_rubrik(muat_semua(ROOT / "rubrics"))
    assert hasil
    m = hasil[0]
    assert {"modul", "judul", "sumber_bobot", "bagian", "total"} <= set(m)
    assert m["bagian"][0]["butir"][0].keys() >= {"id", "judul", "bobot"}
    assert m["total"] == sum(b["bobot"] for b in m["bagian"])
    assert [x["modul"] for x in hasil] == sorted(x["modul"] for x in hasil)


def test_beranda_menampilkan_jumlah_perlu_dicek_per_batch(tmp_path):
    c, st, _ = _buat(tmp_path)
    bid = st.buat_batch(2, "m")
    st.simpan_laporan(bid, "111", "Ani", "ani.pdf", "dinilai")
    st.simpan_laporan(bid, None, None, "rusak.pdf", "gagal-ingest", "PDF terenkripsi")
    st.set_batch_status(bid, "selesai")
    st.buat_job("grade", {}, bid)
    t = c.get("/").text
    assert 'data-batch="%d"' % bid in t
    assert "2 laporan" in t
    assert "1 bermasalah" in t
    assert "perlu dicek" in t
    assert "berjalan" in t  # status job


def test_beranda_tanpa_batch_menampilkan_ajakan_membuat(tmp_path):
    c, _, _ = _buat(tmp_path)
    t = c.get("/").text
    assert "Belum ada batch" in t
    assert 'href="#unggah"' in t
