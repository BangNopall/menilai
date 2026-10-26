"""Task 15 (web terpusat): antrean tinjau satu butir per layar, padanan `menilai review`."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from menilai import operasi
from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app
from tests.sintetis import pdf_modul2

ROOT = Path(__file__).resolve().parent.parent


def _butir(st, lap, bid, skor, status="otomatis", flag=(), **kw):
    args = dict(rasio=0.5, skor_otomatis=skor, confidence=0.9, feedback=f"fb-{bid}",
                bukti=["bukti-satu"], flag=list(flag), status=status,
                kriteria=[{"id": "k1", "terpenuhi": True, "catatan": "ok-catatan"}], tokens=1)
    args.update(kw)
    st.simpan_butir(lap, bid, **args)


@pytest.fixture
def env(tmp_path):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    folder = tmp_path / "laporan"
    folder.mkdir()
    pdf_modul2(folder / "a.pdf")
    ids = [b.id for b in rubrics[2].semua_butir()]
    b1, b2 = ids[0], ids[1]
    bid = st.buat_batch(2, "model-x", folder=str(folder))
    la = st.simpan_laporan(bid, "111", "Ani Pertama", "a.pdf", "dinilai")
    lb = st.simpan_laporan(bid, "222", "Budi Kedua", "b.pdf", "dinilai")
    lc = st.simpan_laporan(bid, "333", "Cici Ketiga", "c.pdf", "dinilai")
    _butir(st, la, b1, 4.0, status="perlu_dicek", flag=["confidence-rendah"])      # antrean 1
    _butir(st, la, b2, 3.0)                                                         # bukan antrean
    _butir(st, lb, b1, None, status="menunggu", rasio=None, confidence=None)        # antrean 2 (tanpa skor)
    _butir(st, lc, b2, 2.0, flag=["mirip-tinggi"])                                  # antrean 3
    st.simpan_jawaban(la, b1, "jawaban <b>Ani</b>", [], True, halaman=2)
    app = create_app(st, rubrics, kerja, lambda m: FakePenilai({}))
    return dict(st=st, c=TestClient(app, base_url="http://localhost"), bid=bid, la=la, lb=lb, lc=lc,
                b1=b1, b2=b2, rubrics=rubrics, app=app)


def _ambil(env, lid, bid):
    return next(b for b in env["st"].butir_laporan(lid) if b["butir_id"] == bid)


def test_antrean_tinjau_operasi_satu_baris_per_butir(env):
    antre = operasi.antrean_tinjau(env["st"], env["rubrics"][2], env["bid"])
    assert [(r["nim"], r["butir_id"]) for r in antre] == [("111", env["b1"]), ("222", env["b1"]), ("333", env["b2"])]
    assert antre[0]["bobot"] == 5 and antre[0]["flag"] == ["confidence-rendah"]


def test_antrean_menampilkan_butir_pertama_dan_hitungan(env):
    r = env["c"].get(f"/tinjau/{env['bid']}")
    assert r.status_code == 200
    t = r.text
    assert "1/3" in t and "1 dari 3" in t
    assert "111" in t and "Ani Pertama" in t and "Quoting" in t and "maks 5" in t
    assert "Cici Ketiga" not in t
    assert "kurang yakin" in t  # penjelasan flag dipakai ulang
    assert "&lt;b&gt;Ani&lt;/b&gt;" in t                      # teks jawaban di-escape
    m = re.search(r'<div [^>]*id="penampil-pdf"[^>]*>', t)
    assert m and f'data-src="/dokumen/{env["la"]}.pdf"' in m.group(0) and 'data-halaman-awal="2"' in m.group(0)
    assert t.count('id="penampil-pdf"') == 1
    assert 'value="terima"' in t and 'value="override"' in t and 'value="lewati"' in t
    # i=2 menampilkan butir kedua
    assert "2/3" in env["c"].get(f"/tinjau/{env['bid']}?i=2").text


def test_indeks_di_luar_rentang_dialihkan(env):
    base = f"/tinjau/{env['bid']}"
    r = env["c"].get(base + "?i=9", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == base + "?i=3"
    r = env["c"].get(base + "?i=0", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == base + "?i=1"
    r = env["c"].get(base + "?i=abc", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == base + "?i=1"
    assert env["c"].get("/tinjau/9999").status_code == 404


def test_terima_menyetujui_skor_otomatis_dan_maju(env):
    r = env["c"].post(f"/tinjau/{env['bid']}/{env['la']}/{env['b1']}", data={"aksi": "terima", "i": "1"},
                      follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/tinjau/{env['bid']}?i=1"
    b = _ambil(env, env["la"], env["b1"])
    assert b["disetujui"] and b["skor_override"] is None and b["skor_akhir"] == 4.0
    t = env["c"].get(r.headers["location"]).text
    assert "1/2" in t and "222" in t


def test_terima_butir_tanpa_skor_ditolak_400(env):
    r = env["c"].post(f"/tinjau/{env['bid']}/{env['lb']}/{env['b1']}", data={"aksi": "terima", "i": "2"})
    assert r.status_code == 400 and "Butir belum bernilai" in r.text
    assert not _ambil(env, env["lb"], env["b1"])["disetujui"]
    assert "2/3" in r.text  # halaman tinjau tetap tampil dengan pesan


def test_override_menyimpan_skor_koma_dan_maju(env):
    r = env["c"].post(f"/tinjau/{env['bid']}/{env['lb']}/{env['b1']}", data={"aksi": "override", "skor": "3,5", "i": "2"},
                      follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/tinjau/{env['bid']}?i=2"
    b = _ambil(env, env["lb"], env["b1"])
    assert b["skor_override"] == 3.5 and b["disetujui"] and b["skor_akhir"] == 3.5


@pytest.mark.parametrize("skor", ["6", "-1", "abc", "", "nan"])
def test_override_di_luar_rentang_400(env, skor):
    r = env["c"].post(f"/tinjau/{env['bid']}/{env['la']}/{env['b1']}", data={"aksi": "override", "skor": skor, "i": "1"})
    assert r.status_code == 400
    b = _ambil(env, env["la"], env["b1"])
    assert b["skor_override"] is None and not b["disetujui"]


def test_lewati_tidak_mengubah_data(env):
    sebelum = env["st"].antrean_review(env["bid"])
    r = env["c"].post(f"/tinjau/{env['bid']}/{env['la']}/{env['b1']}", data={"aksi": "lewati", "i": "1"},
                      follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/tinjau/{env['bid']}?i=2"
    assert env["st"].antrean_review(env["bid"]) == sebelum
    # lewati di butir terakhir kembali ke awal (butir yang dilewati masih menunggu)
    r = env["c"].post(f"/tinjau/{env['bid']}/{env['lc']}/{env['b2']}", data={"aksi": "lewati", "i": "3"},
                      follow_redirects=False)
    assert r.headers["location"] == f"/tinjau/{env['bid']}?i=1"


def test_terima_butir_terakhir_kembali_ke_awal_bila_masih_ada_antrean(env):
    r = env["c"].post(f"/tinjau/{env['bid']}/{env['lc']}/{env['b2']}", data={"aksi": "terima", "i": "3"},
                      follow_redirects=False)
    assert r.headers["location"] == f"/tinjau/{env['bid']}?i=1"


def test_aksi_tidak_dikenal_dan_butir_tidak_ada(env):
    u = f"/tinjau/{env['bid']}/{env['la']}/{env['b1']}"
    assert env["c"].post(u, data={"aksi": "hapus"}).status_code == 400
    assert env["c"].post(f"/tinjau/{env['bid']}/{env['la']}/zzz", data={"aksi": "terima"}).status_code == 404
    assert env["c"].post(f"/tinjau/999/{env['la']}/{env['b1']}", data={"aksi": "terima"}).status_code == 404
    # laporan dari batch lain
    lain = env["st"].buat_batch(2, "m")
    assert env["c"].post(f"/tinjau/{lain}/{env['la']}/{env['b1']}", data={"aksi": "terima"}).status_code == 404


def test_post_lintas_origin_ditolak(env):
    r = env["c"].post(f"/tinjau/{env['bid']}/{env['la']}/{env['b1']}", data={"aksi": "terima"},
                      headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_antrean_kosong_menampilkan_selesai(env):
    for r in env["st"].antrean_review(env["bid"]):
        env["st"].set_override(r["laporan_id"], r["butir_id"], 1.0, None, True)
    t = env["c"].get(f"/tinjau/{env['bid']}").text
    assert "Semua butir sudah dicek" in t and 'id="penampil-pdf"' not in t
    assert f'href="/batch/{env["bid"]}"' in t
    # setelah butir terakhir diproses halaman selesai tampil lewat redirect
    assert env["c"].get(f"/tinjau/{env['bid']}?i=5", follow_redirects=False).status_code == 200


def test_tinjau_tanpa_id_ke_batch_terakhir_yang_punya_antrean(env):
    r = env["c"].get("/tinjau", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/tinjau/{env['bid']}"
    kosong = env["st"].buat_batch(2, "m")           # batch lebih baru tanpa antrean tidak dipilih
    assert env["c"].get("/tinjau", follow_redirects=False).headers["location"] == f"/tinjau/{env['bid']}"
    lap = env["st"].simpan_laporan(kosong, "9", "Z", "z.pdf", "dinilai")
    _butir(env["st"], lap, env["b1"], 1.0, flag=["mirip-tinggi"])
    assert env["c"].get("/tinjau", follow_redirects=False).headers["location"] == f"/tinjau/{kosong}"


def test_tinjau_tanpa_antrean_sama_sekali(tmp_path):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    c = TestClient(create_app(st, rubrics, kerja, lambda m: FakePenilai({})), base_url="http://localhost")
    r = c.get("/tinjau")
    assert r.status_code == 200 and "Semua butir sudah dicek" in r.text and 'href="/"' in r.text


def test_menu_tinjau_aktif_dan_pintasan_ada_di_halaman(env):
    t = env["c"].get(f"/tinjau/{env['bid']}").text
    assert re.search(r'<a [^>]*href="/tinjau"[^>]*aria-current="page"', t)
    assert "data-antrean" in t and "<kbd>s</kbd>" in t and "<kbd>q</kbd>" in t
    assert 'name="skor"' in t
    js = (ROOT / "src/menilai/web/static/app.js").read_text()
    assert "data-antrean" in js


# ---- ronde perbaikan 1 ----
def test_terima_dengan_skor_terisi_400_dan_tidak_mengubah(env):
    r = env["c"].post(f"/tinjau/{env['bid']}/{env['la']}/{env['b1']}", data={"aksi": "terima", "skor": "3", "i": "1"})
    assert r.status_code == 400 and "Skor terisi: kosongkan skor untuk Terima, atau pilih Override" in r.text
    b = _ambil(env, env["la"], env["b1"])
    assert b["skor_override"] is None and not b["disetujui"]
    ok = env["c"].post(f"/tinjau/{env['bid']}/{env['la']}/{env['b1']}", data={"aksi": "terima", "skor": "  ", "i": "1"},
                       follow_redirects=False)
    assert ok.status_code == 303 and _ambil(env, env["la"], env["b1"])["disetujui"]


def test_galat_menampilkan_butir_yang_dikirim_bukan_indeks(env):
    # indeks basi (1) menunjuk Ani, tetapi yang dikirim Cici
    r = env["c"].post(f"/tinjau/{env['bid']}/{env['lc']}/{env['b2']}", data={"aksi": "override", "skor": "99", "i": "1"})
    assert r.status_code == 400 and "333" in r.text and "3/3" in r.text


def test_butir_tidak_terpetakan_tanpa_saran_tautan_halaman(env):
    env["st"].simpan_jawaban(env["la"], env["b1"], "", [], False)  # tidak terpetakan, PDF ada
    t = env["c"].get(f"/tinjau/{env['bid']}?i=1").text
    assert 'id="penampil-pdf"' in t and "tautan halaman" not in t
    env["st"].simpan_jawaban(env["la"], env["b1"], "x", [], True)  # terpetakan tanpa halaman: saran tampil
    assert "tautan halaman" in env["c"].get(f"/tinjau/{env['bid']}?i=1").text


def test_pintasan_js_mengabaikan_widget_fokus():
    js = (ROOT / "src/menilai/web/static/app.js").read_text()
    assert "penampil-pdf" in js and "separator" in js and 'tabindex]:not([tabindex="-1"])' in js
