"""Task 17: editor rubrik di web (validasi langsung, simpan aman, modul baru, terapkan saran ambang).

Semua tes menulis ke salinan rubrics/ di tmp_path; folder rubrics/ repo tidak pernah disentuh."""
import copy
import shutil
import time
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from menilai import rubrik_io
from menilai.penilai import FakePenilai, HasilAgy
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app
from sintetis import pdf_modul2

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Menilai": "1"}


class Penahan(FakePenilai):
    """Menahan panggilan pertama sampai `lepas` diset."""

    def __init__(self, hasil):
        import threading
        super().__init__(hasil)
        self.masuk, self.lepas = threading.Event(), threading.Event()

    def nilai(self, req):
        self.masuk.set()
        self.lepas.wait(10)
        return super().nilai(req)


@pytest.fixture
def env(tmp_path):
    rdir = tmp_path / "rubrics"
    rdir.mkdir()
    for p in (ROOT / "rubrics").glob("modul*.yaml"):
        shutil.copy(p, rdir / p.name)
    rubrics = muat_semua(rdir)
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    hasil = {b.id: HasilAgy([], ["b"], 0.9, "f", 1) for b in rubrics[2].semua_butir()}
    pen = {"obj": FakePenilai(hasil), "versi": []}

    def factory(model, jejak=None):
        # seperti cli.serve: foto versi diambil saat job mulai dari rubrik yang berlaku
        pen["versi"].append({m: r.versi() for m, r in app.state.rubrics.items()})
        return pen["obj"]

    app = create_app(st, rubrics, kerja, factory, rubrics_dir=rdir)
    c = TestClient(app, base_url="http://localhost")
    return dict(c=c, app=app, st=st, rdir=rdir, rubrics=rubrics, pen=pen, hasil=hasil, tmp=tmp_path)


def _data(env, modul=2) -> dict:
    return env["rubrics"][modul].model_dump(mode="json")


def _tunggu_job(st, bid, batas=10.0):
    akhir = time.monotonic() + batas
    while time.monotonic() < akhir:
        jobs = [j for j in st.daftar_job() if j["batch_id"] == bid]
        if jobs and all(j["status"] != "berjalan" for j in jobs):
            return jobs
        time.sleep(0.02)
    raise AssertionError("job tidak selesai")


# ---- validasi langsung ----
def test_validasi_langsung_melaporkan_total_dan_galat(env):
    data = _data(env)
    data["bagian"][1]["bobot"] = 20  # latihan 30 -> 20: total 90, bagian latihan tidak cocok
    r = env["c"].post("/api/rubrik/2/validasi", json=data)
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is False
    assert j["total"] == 90
    assert any("total bobot 90" in g for g in j["galat"])
    lat = next(b for b in j["per_bagian"] if b["id"] == "latihan")
    assert lat == {"id": "latihan", "total": 30, "bobot": 20}
    # yang valid: ok, tanpa galat
    j2 = env["c"].post("/api/rubrik/2/validasi", json=_data(env)).json()
    assert j2["ok"] is True and j2["galat"] == [] and j2["total"] == 100


def test_validasi_menerima_yaml_dan_melaporkan_galat_struktur(env):
    teks = rubrik_io.yaml_dari_rubrik(env["rubrics"][2])
    j = env["c"].post("/api/rubrik/2/validasi", json={"yaml": teks}).json()
    assert j["ok"] is True and j["data"]["judul"] == "Shell Scripting"
    j = env["c"].post("/api/rubrik/2/validasi", json={"yaml": "modul: [tidak tertutup"}).json()
    assert j["ok"] is False and any("YAML" in g for g in j["galat"])
    data = _data(env)
    data["bagian"][0]["butir"][0]["bobot"] = "lima"
    data["bagian"][0]["butir"][1]["kriteria"][0]["bobot"] = 0.9
    j = env["c"].post("/api/rubrik/2/validasi", json=data).json()
    assert j["ok"] is False
    assert any("t1" in g and "angka" in g for g in j["galat"])
    assert any("t2" in g and "kriteria" in g for g in j["galat"])


def test_validasi_menolak_id_butir_ganda_dan_modul_lain(env):
    data = _data(env)
    data["bagian"][0]["butir"][1]["id"] = "t1"
    j = env["c"].post("/api/rubrik/2/validasi", json=data).json()
    assert j["ok"] is False and any("t1" in g and "ganda" in g for g in j["galat"])
    j = env["c"].post("/api/rubrik/2/validasi", json=_data(env, 3)).json()
    assert j["ok"] is False and any("modul" in g for g in j["galat"])


# ---- halaman editor ----
def test_halaman_ubah_formulir_yaml_dan_peringatan_batch(env):
    r = env["c"].get("/rubrik/2/ubah")
    assert r.status_code == 200
    t = r.text
    assert "Formulir" in t and "YAML" in t
    assert "batch yang sedang berjalan memakai rubrik lama" in t
    assert 'name="sumber_bobot"' in t and 'name="ambang_confidence"' in t
    assert "/static/rubrik.js" in t
    # isi mentah YAML (escape HTML) dan data awal untuk formulir
    assert "gerbang_screenshot_maks: 0.3" in t
    assert 'id="data-rubrik"' in t
    assert env["c"].get("/rubrik").text.count('href="/rubrik/2/ubah"') == 1
    assert env["c"].get("/rubrik/99/ubah").status_code == 404


def test_editor_tanpa_folder_rubrik_409_jelas(tmp_path):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "m.db")
    (tmp_path / "kerja").mkdir()
    c = TestClient(create_app(st, rubrics, tmp_path / "kerja", lambda m: FakePenilai({})),
                   base_url="http://localhost")
    r = c.post("/rubrik/2", json=rubrics[2].model_dump(mode="json"), headers=H)
    assert r.status_code == 409 and "folder rubrik tidak diketahui" in r.json()["detail"]
    r = c.get("/rubrik/2/ubah")
    assert r.status_code == 409 and "folder rubrik tidak diketahui" in r.text


# ---- simpan ----
def test_simpan_valid_memperbarui_rubrics_di_memori_dan_cadangan(env):
    rubrics_awal = env["app"].state.rubrics
    lama = rubrics_awal[2]
    data = _data(env)
    data["judul"] = "Shell Scripting (revisi)"
    data["bagian"][0]["butir"][0]["keyword"] = ["quoting", "kutip"]
    r = env["c"].post("/rubrik/2", json=data, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    st = env["app"].state
    assert st.rubrics is rubrics_awal  # dict yang sama, entri diganti di tempat
    assert st.rubrics[2] is not lama and st.rubrics[2].judul == "Shell Scripting (revisi)"
    assert lama.judul == "Shell Scripting"  # objek lama tidak dimutasi
    berkas = yaml.safe_load((env["rdir"] / "modul02.yaml").read_text(encoding="utf-8"))
    assert berkas["judul"] == "Shell Scripting (revisi)"
    assert berkas["bagian"][0]["butir"][0]["keyword"] == ["quoting", "kutip"]
    assert len(list((env["rdir"] / ".riwayat").glob("modul02-*.yaml"))) == 1
    assert "Shell Scripting (revisi)" in env["c"].get("/rubrik").text


def test_simpan_tanpa_header_403_berkas_tidak_berubah(env):
    sebelum = (env["rdir"] / "modul02.yaml").read_bytes()
    r = env["c"].post("/rubrik/2", json=_data(env))
    assert r.status_code == 403
    assert (env["rdir"] / "modul02.yaml").read_bytes() == sebelum


def test_simpan_tidak_valid_400_dan_form_mempertahankan_isian(env):
    sebelum = (env["rdir"] / "modul02.yaml").read_bytes()
    data = _data(env)
    data["judul"] = "Isian yang harus bertahan"
    data["bagian"][1]["bobot"] = 20
    r = env["c"].post("/rubrik/2", json=data, headers=H)
    assert r.status_code == 400
    assert any("total bobot 90" in g for g in r.json()["galat"])
    assert (env["rdir"] / "modul02.yaml").read_bytes() == sebelum
    assert not (env["rdir"] / ".riwayat").exists()
    assert env["app"].state.rubrics[2].judul == "Shell Scripting"
    # kiriman form (YAML) yang gagal: halaman editor 400 dengan isian yang dikirim dan galatnya
    teks = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    r = env["c"].post("/rubrik/2", data={"yaml": teks}, headers=H)
    assert r.status_code == 400 and "text/html" in r.headers["content-type"]
    assert "Isian yang harus bertahan" in r.text and "total bobot 90" in r.text
    assert (env["rdir"] / "modul02.yaml").read_bytes() == sebelum


def test_simpan_modul_berbeda_dari_url_ditolak(env):
    sebelum = (env["rdir"] / "modul03.yaml").read_bytes()
    r = env["c"].post("/rubrik/2", json=_data(env, 3), headers=H)
    assert r.status_code == 400
    assert (env["rdir"] / "modul03.yaml").read_bytes() == sebelum
    assert env["app"].state.rubrics[3] is env["rubrics"][3]


def test_edit_menandai_sumber_bobot_rapat_atau_default_sesuai_pilihan_dan_badge_tampil(env):
    c = env["c"]
    data = _data(env)
    data["sumber_bobot"] = "default"
    assert c.post("/rubrik/2", json=data, headers=H).status_code == 200
    assert yaml.safe_load((env["rdir"] / "modul02.yaml").read_text())["sumber_bobot"] == "default"
    halaman = c.get("/rubrik/2/ubah").text
    assert "belum disahkan rapat" in halaman
    assert '<option value="default" selected' in halaman
    assert "belum disahkan rapat" in c.get("/rubrik").text
    data["sumber_bobot"] = "rapat"
    assert c.post("/rubrik/2", json=data, headers=H).status_code == 200
    halaman = c.get("/rubrik/2/ubah").text
    assert '<option value="rapat" selected' in halaman
    assert "bobot rapat" in halaman
    data["sumber_bobot"] = "kira-kira"
    r = c.post("/rubrik/2", json=data, headers=H)
    assert r.status_code == 400 and any("sumber_bobot" in g for g in r.json()["galat"])


def test_batch_berjalan_tetap_memakai_rubrik_lama(env):
    """Review Focus 3: job yang sudah mulai memegang Rubrik dan versi() saat mulai."""
    pen = Penahan(env["hasil"])
    env["pen"]["obj"] = pen
    folder = env["tmp"] / "laporan"
    folder.mkdir()
    pdf_modul2(folder / "lap1.pdf")
    lama = env["app"].state.rubrics[2]
    versi_lama = lama.versi()
    r = env["c"].post("/batch", data={"modul": "2", "model": "m", "jobs": "1", "folder_lokal": str(folder)},
                      headers=H, follow_redirects=False)
    assert r.status_code == 303
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    assert pen.masuk.wait(10)
    data = _data(env)
    data["bagian"][0]["butir"][0]["judul"] = "Quoting (direvisi)"
    data["bagian"][0]["butir"][0]["kriteria"][0]["deskripsi"] = "Kriteria baru"
    assert env["c"].post("/rubrik/2", json=data, headers=H).status_code == 200
    assert env["app"].state.rubrics[2].versi() != versi_lama
    pen.lepas.set()
    _tunggu_job(env["st"], bid)
    assert env["pen"]["versi"][0][2] == versi_lama
    judul = {req.butir.id: req.butir.judul for req in pen.panggilan}
    assert judul["t1"] == "Quoting"
    assert all(req.butir.kriteria[0].deskripsi != "Kriteria baru" for req in pen.panggilan)
    # batch berikutnya memakai rubrik baru
    env["pen"]["obj"] = FakePenilai(env["hasil"])
    r = env["c"].post("/batch", data={"modul": "2", "model": "m", "jobs": "1", "folder_lokal": str(folder)},
                      headers=H, follow_redirects=False)
    _tunggu_job(env["st"], int(r.headers["location"].rsplit("/", 1)[1]))
    assert env["pen"]["versi"][-1][2] == env["app"].state.rubrics[2].versi()
    assert any(q.butir.judul == "Quoting (direvisi)" for q in env["pen"]["obj"].panggilan)


def test_butir_dihapus_tidak_merusak_halaman_batch_lama(env):
    st = env["st"]
    ids = [b.id for b in env["rubrics"][2].semua_butir()]
    bid = st.buat_batch(2, "m")
    lid = st.simpan_laporan(bid, "111", "N", "a.pdf", "dinilai")
    for b in ids:
        st.simpan_butir(lid, b, None, 4.0, 0.9, "f", [], [], "dinilai", [], 0)
    data = _data(env)
    hapus = data["bagian"][1]["butir"].pop()  # l3 (bobot 10) dihapus ...
    data["bagian"][1]["butir"][0]["bobot"] += hapus["bobot"]  # ... bobotnya pindah ke l1
    baru = copy.deepcopy(data["bagian"][0]["butir"][0])
    baru.update(id="t9", judul="Butir baru", bobot=5)
    data["bagian"][0]["butir"][0]["bobot"] -= 5
    data["bagian"][0]["butir"].append(baru)
    r = env["c"].post("/rubrik/2", json=data, headers=H)
    assert r.status_code == 200, r.text
    assert env["c"].get(f"/batch/{bid}").status_code == 200
    assert env["c"].get(f"/laporan/{lid}").status_code == 200
    assert env["c"].get(f"/tinjau/{bid}").status_code in (200, 303)
    assert env["c"].get(f"/batch/{bid}/export.csv").status_code in (200, 404)


# ---- modul baru ----
def test_modul_baru_dari_salinan_butuh_nomor_unik(env):
    c = env["c"]
    r = c.post("/rubrik/baru", json={"modul": 2, "dari": 3}, headers=H)
    assert r.status_code == 400 and "sudah ada" in r.json()["detail"]
    for salah in (0, -4, "x", 1000):
        assert c.post("/rubrik/baru", json={"modul": salah, "dari": 3}, headers=H).status_code == 400
    assert c.post("/rubrik/baru", json={"modul": 7, "dari": 42}, headers=H).status_code == 400
    assert c.post("/rubrik/baru", json={"modul": 7, "dari": 3}).status_code == 403
    r = c.post("/rubrik/baru", json={"modul": 7, "dari": 3}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["url"] == "/rubrik/7/ubah"
    berkas = yaml.safe_load((env["rdir"] / "modul07.yaml").read_text(encoding="utf-8"))
    assert berkas["modul"] == 7 and berkas["sumber_bobot"] == "default"
    termuat = muat_semua(env["rdir"])
    assert termuat[7].bagian == termuat[3].bagian
    assert env["app"].state.rubrics[7].modul == 7
    assert c.get("/rubrik/7/ubah").status_code == 200
    assert c.post("/rubrik/baru", json={"modul": 7, "dari": 3}, headers=H).status_code == 400
    assert set(muat_semua(env["rdir"])) == {1, 2, 3, 4, 5, 6, 7}


# ---- terapkan saran ambang dari kalibrasi ----
def test_terapkan_saran_ambang_mengubah_hanya_ambang(env):
    r = env["c"].post("/kalibrasi/terapkan", data={"modul": "2", "ambang_confidence": "0.75"},
                      headers=H, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/rubrik")
    baru = rubrik_io.muat_mentah(env["rdir"] / "modul02.yaml")
    assert baru["ambang_confidence"] == 0.75
    assert muat_semua(env["rdir"])[2].model_dump() == {**env["rubrics"][2].model_dump(), "ambang_confidence": 0.75}
    assert env["app"].state.rubrics[2].ambang_confidence == 0.75
    assert "0.75" in env["c"].get(r.headers["location"]).text
    for salah in ("1.5", "-0.1", "abc", "nan"):
        r = env["c"].post("/kalibrasi/terapkan", data={"modul": "2", "ambang_confidence": salah}, headers=H)
        assert r.status_code == 400
    assert env["c"].post("/kalibrasi/terapkan", data={"modul": "99", "ambang_confidence": "0.5"},
                         headers=H).status_code == 400
    assert env["c"].post("/kalibrasi/terapkan", data={"modul": "2", "ambang_confidence": "0.5"}).status_code == 403
    assert env["app"].state.rubrics[2].ambang_confidence == 0.75


def test_hasil_kalibrasi_menyalakan_tombol_terapkan_dengan_modul_dan_saran(tmp_path):
    from test_web_kalibrasi import _buat, _gold, _kirim
    c, st, rub, ids, bid = _buat(tmp_path)
    c.app.state.rubrics_dir = tmp_path  # hanya menyalakan tombol; tes ini tidak menyimpan apa pun
    r = _kirim(c, _gold(ids))
    assert r.status_code == 200
    assert 'action="/kalibrasi/terapkan"' in r.text and "data-kirim-js" in r.text
    assert '<input type="hidden" name="modul" value="2">' in r.text
    assert '<input type="hidden" name="ambang_confidence" value="0.9">' in r.text
    assert "Terapkan saran ambang" in r.text
