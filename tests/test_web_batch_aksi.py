"""Task 6: siklus batch di web (folder lokal, lanjutkan, batalkan, nilai ulang menunggu, hapus)."""
import os
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai, HasilAgy
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app
from sintetis import pdf_modul2

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Menilai": "1"}


@pytest.fixture(scope="module")
def rubrics():
    return muat_semua(ROOT / "rubrics")


def _hasil(rubrics):
    return {b.id: HasilAgy([], ["b"], 0.9, "f", 1) for b in rubrics[2].semua_butir()}


class Penahan(FakePenilai):
    """Penilai yang menahan panggilan pertama sampai `lepas` diset."""

    def __init__(self, hasil):
        super().__init__(hasil)
        self.masuk, self.lepas = threading.Event(), threading.Event()

    def nilai(self, req):
        self.masuk.set()
        self.lepas.wait(10)
        return super().nilai(req)


@pytest.fixture
def env(tmp_path, rubrics):
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    model_dipanggil = []
    pen = {"obj": FakePenilai(_hasil(rubrics))}

    def factory(model, jejak=None):
        model_dipanggil.append(model)
        return pen["obj"]
    app = create_app(st, rubrics, kerja, factory)
    c = TestClient(app, base_url="http://localhost")
    folder = tmp_path / "laporan"
    folder.mkdir()
    pdf_modul2(folder / "lap1.pdf")
    return dict(c=c, st=st, app=app, tmp=tmp_path, folder=folder, data=tmp_path / "data",
                model=model_dipanggil, pen=pen, rubrics=rubrics)


def _tunggu_job(st, bid, batas=10.0):
    akhir = time.monotonic() + batas
    while time.monotonic() < akhir:
        jobs = [j for j in st.daftar_job() if j["batch_id"] == bid]
        if jobs and all(j["status"] != "berjalan" for j in jobs):
            return jobs
        time.sleep(0.02)
    raise AssertionError("job tidak selesai")


def _buat_dari_folder(env, folder, **extra):
    data = {"modul": "2", "model": "model-x", "jobs": "1", "folder_lokal": str(folder), **extra}
    return env["c"].post("/batch", data=data, headers=H, follow_redirects=False)


# ---- folder lokal (Review Focus 1) ----
def test_folder_lokal_valid_membuat_batch(env):
    r = _buat_dari_folder(env, env["folder"])
    assert r.status_code == 303
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    assert r.headers["location"] == f"/batch/{bid}"
    _tunggu_job(env["st"], bid)
    b = env["st"].get_batch(bid)
    assert b["folder"] == str(env["folder"].resolve())
    assert b["status"] == "selesai"
    assert [l["file"] for l in env["st"].laporan_batch(bid)] == ["lap1.pdf"]
    assert not (env["data"] / "uploads").exists()  # folder lokal tidak disalin


def test_folder_lokal_tidak_ada_400_pesan_di_form(env):
    r = _buat_dari_folder(env, env["tmp"] / "tidak-ada")
    assert r.status_code == 400
    assert 'role="alert"' in r.text and "Folder tidak ditemukan" in r.text
    assert 'enctype="multipart/form-data"' in r.text
    assert str(env["tmp"] / "tidak-ada") in r.text  # isian dipertahankan
    assert not env["st"].daftar_batch()
    # berkas biasa dan path relatif juga ditolak
    assert _buat_dari_folder(env, env["folder"] / "lap1.pdf").status_code == 400
    assert _buat_dari_folder(env, "laporan").status_code == 400
    assert not env["st"].daftar_batch()


def test_folder_lokal_symlink_ke_luar_ditolak(env):
    luar = env["tmp"] / "luar"
    luar.mkdir()
    pdf_modul2(luar / "rahasia.pdf")
    dalam = env["tmp"] / "dalam"
    dalam.mkdir()
    os.symlink(luar, dalam / "tautan")
    r = _buat_dari_folder(env, dalam / "tautan")
    assert r.status_code == 400 and "symlink" in r.text
    # berkas laporan di dalam folder yang menunjuk ke luar folder juga ditolak
    os.symlink(luar / "rahasia.pdf", env["folder"] / "curian.pdf")
    r = _buat_dari_folder(env, env["folder"])
    assert r.status_code == 400 and "curian.pdf" in r.text
    assert not env["st"].daftar_batch()


def test_folder_dengan_dotdot_dinormalisasi_lalu_dicek(env):
    luar = env["tmp"] / "jauh" / "luar"
    luar.mkdir(parents=True)
    os.symlink(luar, env["tmp"] / "tautan")
    # `..` diselesaikan secara leksikal dulu: tmp/tautan/../laporan == tmp/laporan,
    # bukan jauh/luar/../laporan (yang tidak ada) seperti bila OS mengikuti symlink lebih dulu
    r = _buat_dari_folder(env, f"{env['tmp']}/tautan/../laporan")
    assert r.status_code == 303
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    _tunggu_job(env["st"], bid)
    assert env["st"].get_batch(bid)["folder"] == str(env["folder"].resolve())
    # hasil normalisasi yang berupa symlink tetap ditolak
    r = _buat_dari_folder(env, f"{env['folder']}/../tautan")
    assert r.status_code == 400 and "symlink" in r.text
    # komponen yang tidak ada lalu `..` tetap dinormalisasi lalu dicek
    r = _buat_dari_folder(env, f"{env['tmp']}/tidak-ada/../luar/../tidak-juga")
    assert r.status_code == 400 and "Folder tidak ditemukan" in r.text


def test_opsi_lanjutan_dari_pengaturan_dan_disimpan_di_job(env):
    from menilai import settings
    settings.simpan(env["data"], settings.Pengaturan(jobs=3, timeout=600, tenang=True))
    t = env["c"].get("/").text
    for teks in ('name="folder_lokal"', 'name="timeout"', 'value="600', 'name="tenang"',
                 "Folder di komputer ini", "Unggah"):
        assert teks in t, teks
    assert 'name="jobs" type="number" min="1" max="16" value="3"' in t
    r = _buat_dari_folder(env, env["folder"], timeout="120", tenang="on")
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    job = _tunggu_job(env["st"], bid)[0]
    assert job["jenis"] == "grade" and job["argumen"]["timeout"] == 120 and job["argumen"]["tenang"] is True
    assert _buat_dari_folder(env, env["folder"], timeout="5").status_code == 400


# ---- lanjut / batal ----
def _batch_dibatalkan(env, model="model-batch"):
    st = env["st"]
    bid = st.buat_batch(2, model, folder=str(env["folder"].resolve()))
    st.set_batch_status(bid, "dibatalkan", "dibatalkan; lanjutkan dengan --batch")
    return bid


def test_lanjut_batch_menjalankan_job_dengan_model_batch(env):
    bid = _batch_dibatalkan(env)
    r = env["c"].post(f"/batch/{bid}/lanjut", headers=H, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/batch/{bid}"
    job = _tunggu_job(env["st"], bid)[0]
    assert job["jenis"] == "grade" and job["status"] == "selesai"
    assert job["argumen"]["model"] == "model-batch"
    assert env["model"][-1] == "model-batch"
    assert env["st"].get_batch(bid)["status"] == "selesai"
    assert len(env["st"].laporan_batch(bid)) == 1


def test_dua_lanjut_beruntun_409(env):
    pen = Penahan(_hasil(env["rubrics"]))
    env["pen"]["obj"] = pen
    bid = _batch_dibatalkan(env)
    try:
        assert env["c"].post(f"/batch/{bid}/lanjut", headers=H, follow_redirects=False).status_code == 303
        r = env["c"].post(f"/batch/{bid}/lanjut", headers=H, follow_redirects=False)
        assert r.status_code == 409
        assert env["c"].post(f"/batch/{bid}/nilai-ulang-menunggu", headers=H).status_code == 409
        assert env["c"].post(f"/batch/{bid}/hapus", data={"konfirmasi": "HAPUS"}, headers=H).status_code == 409
    finally:
        pen.lepas.set()
    _tunggu_job(env["st"], bid)
    assert len([j for j in env["st"].daftar_job() if j["batch_id"] == bid]) == 1


def test_batal_mengubah_status_dibatalkan(env):
    pen = Penahan(_hasil(env["rubrics"]))
    env["pen"]["obj"] = pen
    r = _buat_dari_folder(env, env["folder"])
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    assert pen.masuk.wait(10)
    t = env["c"].get(f"/batch/{bid}").text
    assert f'action="/batch/{bid}/batal"' in t and f'action="/batch/{bid}/lanjut"' not in t
    r = env["c"].post(f"/batch/{bid}/batal", headers=H, follow_redirects=False)
    assert r.status_code == 303
    pen.lepas.set()
    job = _tunggu_job(env["st"], bid)[0]
    assert job["status"] == "dibatalkan"
    assert env["st"].get_batch(bid)["status"] == "dibatalkan"
    t = env["c"].get(f"/batch/{bid}").text
    assert f'action="/batch/{bid}/lanjut"' in t and f'action="/batch/{bid}/batal"' not in t
    # tidak ada job berjalan: batal lagi -> 409
    assert env["c"].post(f"/batch/{bid}/batal", headers=H).status_code == 409


def test_nilai_ulang_menunggu_menilai_butir_menunggu_saja(env):
    st = env["st"]
    env["pen"]["obj"] = FakePenilai({})  # semua butir gagal -> menunggu
    r = _buat_dari_folder(env, env["folder"])
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    _tunggu_job(st, bid)
    lap = st.laporan_batch(bid)[0]
    assert all(b["status"] == "menunggu" for b in st.butir_laporan(lap["id"]))
    assert f'action="/batch/{bid}/nilai-ulang-menunggu"' in env["c"].get(f"/batch/{bid}").text
    env["pen"]["obj"] = FakePenilai(_hasil(env["rubrics"]))
    r = env["c"].post(f"/batch/{bid}/nilai-ulang-menunggu", headers=H, follow_redirects=False)
    assert r.status_code == 303
    jobs = _tunggu_job(st, bid)
    assert jobs[0]["argumen"].get("nilai_ulang_menunggu") is True
    assert all(b["status"] != "menunggu" for b in st.butir_laporan(lap["id"]))
    # tidak ada lagi yang menunggu -> 400
    assert env["c"].post(f"/batch/{bid}/nilai-ulang-menunggu", headers=H).status_code == 400


# ---- hapus ----
def test_hapus_tanpa_konfirmasi_400(env):
    bid = _batch_dibatalkan(env)
    c = env["c"]
    assert c.post(f"/batch/{bid}/hapus", headers=H).status_code == 400
    assert c.post(f"/batch/{bid}/hapus", data={"konfirmasi": "hapus"}, headers=H).status_code == 400
    assert env["st"].get_batch(bid) is not None
    assert c.post("/batch/999/hapus", data={"konfirmasi": "HAPUS"}, headers=H).status_code == 404


def test_hapus_membersihkan_laporan_dan_butir(env):
    st, c = env["st"], env["c"]
    # batch unggahan: berkasnya ikut dihapus
    r = c.post("/batch", data={"modul": "2", "model": "m", "jobs": "1"}, headers=H,
               files=[("files", ("a.pdf", (env["folder"] / "lap1.pdf").read_bytes(), "application/pdf"))],
               follow_redirects=False)
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    _tunggu_job(st, bid)
    lap = st.laporan_batch(bid)[0]
    butir = st.butir_laporan(lap["id"])[0]["butir_id"]
    st.set_override(lap["id"], butir, 1.0, "x", True)
    unggahan = Path(st.get_batch(bid)["folder"])
    assert unggahan.is_dir() and unggahan.parent == env["data"] / "uploads"
    # batch folder lokal: folder pengguna TIDAK dihapus
    r2 = _buat_dari_folder(env, env["folder"])
    bid2 = int(r2.headers["location"].rsplit("/", 1)[1])
    _tunggu_job(st, bid2)

    r = c.post(f"/batch/{bid}/hapus", data={"konfirmasi": "HAPUS"}, headers=H, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert st.get_batch(bid) is None and st.laporan_batch(bid) == []
    assert st.butir_laporan(lap["id"]) == [] and st.jawaban_laporan(lap["id"]) == {}
    with st._read() as k:
        assert k.execute("SELECT COUNT(*) FROM override_log WHERE laporan_id=?", (lap["id"],)).fetchone()[0] == 0
    assert not unggahan.exists() and (env["data"] / "uploads").is_dir()

    assert c.post(f"/batch/{bid2}/hapus", data={"konfirmasi": "HAPUS"}, headers=H,
                  follow_redirects=False).status_code == 303
    assert st.get_batch(bid2) is None
    assert (env["folder"] / "lap1.pdf").is_file()


def test_hapus_batch_tidak_menghapus_folder_di_luar_uploads(tmp_path):
    st = Store(tmp_path / "data" / "m.db")
    uploads = tmp_path / "data" / "uploads"
    milik = tmp_path / "milik-pengguna"
    milik.mkdir()
    (milik / "x.pdf").write_bytes(b"x")
    licik = uploads / "licik"
    uploads.mkdir(parents=True)
    os.symlink(milik, licik)
    for folder in (milik, licik, uploads, uploads / ".." / "milik-pengguna"):
        bid = st.buat_batch(2, "m", folder=str(folder))
        st.hapus_batch(bid, uploads=uploads)
        assert st.get_batch(bid) is None
    assert (milik / "x.pdf").is_file() and uploads.is_dir()


# ---- header (Review Focus 2) ----
def test_aksi_tanpa_header_x_menilai_403(env):
    bid = _batch_dibatalkan(env)
    c = env["c"]
    assert c.post("/batch", data={"modul": "2", "folder_lokal": str(env["folder"])}).status_code == 403
    for aksi in ("lanjut", "batal", "nilai-ulang-menunggu"):
        assert c.post(f"/batch/{bid}/{aksi}").status_code == 403, aksi
    assert c.post(f"/batch/{bid}/hapus", data={"konfirmasi": "HAPUS"}).status_code == 403
    assert c.post(f"/batch/{bid}/lanjut", headers={"X-Menilai": "0"}).status_code == 403
    assert env["st"].get_batch(bid) is not None and not env["st"].daftar_job()
    assert len(env["st"].daftar_batch()) == 1


def test_halaman_batch_punya_tombol_aksi_dengan_header_js(env):
    bid = _batch_dibatalkan(env)
    t = env["c"].get(f"/batch/{bid}").text
    for aksi in ("lanjut", "hapus"):
        assert f'action="/batch/{bid}/{aksi}"' in t
    assert 'name="konfirmasi"' in t and "HAPUS" in t
    assert t.count("data-kirim-js") >= 2
    assert "data-kirim-js" in env["c"].get("/").text
    js = (ROOT / "src" / "menilai" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert '"X-Menilai": "1"' in js


# ---- C1: folder unggahan batch lain tidak boleh dipakai/dihapus ----
PESAN_UPLOAD = "Folder ini milik batch unggahan; lanjutkan batch itu dari halaman Batch."


def _unggah(env):
    r = env["c"].post("/batch", data={"modul": "2", "model": "m", "jobs": "1"}, headers=H,
                      files=[("files", ("a.pdf", (env["folder"] / "lap1.pdf").read_bytes(), "application/pdf"))],
                      follow_redirects=False)
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    _tunggu_job(env["st"], bid)
    return bid, Path(env["st"].get_batch(bid)["folder"])


def test_folder_lokal_menolak_folder_unggahan_batch_lain(env):
    bid, unggahan = _unggah(env)
    n = len(env["st"].daftar_batch())
    r = _buat_dari_folder(env, unggahan)
    assert r.status_code == 400 and PESAN_UPLOAD in r.text
    assert len(env["st"].daftar_batch()) == n


def test_folder_py_menolak_folder_di_dalam_uploads(tmp_path):
    from menilai.folder import FolderTidakValid, periksa_folder_lokal
    data = tmp_path / "data"
    f = data / "uploads" / "abc"
    f.mkdir(parents=True)
    (f / "a.pdf").write_bytes(b"x")
    with pytest.raises(FolderTidakValid, match="milik batch unggahan"):
        periksa_folder_lokal(str(f), data)
    assert periksa_folder_lokal(str(f)) == f.resolve()  # tanpa data_dir: aturan lama saja
    assert issubclass(FolderTidakValid, ValueError)


def test_hapus_batch_tidak_menghapus_folder_yang_dirujuk_batch_lain(tmp_path):
    st = Store(tmp_path / "data" / "m.db")
    uploads = tmp_path / "data" / "uploads"
    a = uploads / "aaa"
    a.mkdir(parents=True)
    (a / "x.pdf").write_bytes(b"x")
    ba = st.buat_batch(2, "m", folder=str(a))
    bb = st.buat_batch(2, "m", folder=str(a))
    st.hapus_batch(bb, uploads=uploads)
    assert st.get_batch(bb) is None and (a / "x.pdf").is_file()  # A masih merujuk folder itu
    # folder di dalam / yang memuat folder batch lain juga dilindungi
    (a / "sub").mkdir()
    bc = st.buat_batch(2, "m", folder=str(a / "sub"))
    st.hapus_batch(ba, uploads=uploads)  # bc ada di dalam a
    assert (a / "x.pdf").is_file()
    st.hapus_batch(bc, uploads=uploads)  # tak ada lagi yang merujuk; sub dihapus saja
    assert not (a / "sub").exists() and (a / "x.pdf").is_file()
    # batch terakhir yang merujuk: folder dihapus
    bd = st.buat_batch(2, "m", folder=str(a))
    st.hapus_batch(bd, uploads=uploads)
    assert not a.exists()


# ---- I2: timeout kosong -> bawaan serve ----
@pytest.fixture
def env_kw(tmp_path, rubrics):
    """App dengan factory bergaya serve: mencatat kwargs ``timeout`` yang diterimanya."""
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    diterima = []

    def factory(model, jejak=None, **kw):
        diterima.append(kw)
        return FakePenilai(_hasil(rubrics))
    c = TestClient(create_app(st, rubrics, kerja, factory), base_url="http://localhost")
    folder = tmp_path / "laporan"
    folder.mkdir()
    pdf_modul2(folder / "lap1.pdf")
    return dict(c=c, st=st, data=tmp_path / "data", folder=folder, diterima=diterima)


def test_batch_timeout_kosong_memakai_bawaan_factory(env_kw):
    r = _buat_dari_folder(env_kw, env_kw["folder"], timeout="")
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    job = _tunggu_job(env_kw["st"], bid)[0]
    assert job["argumen"]["timeout"] is None
    assert env_kw["diterima"][-1] == {}  # tidak ada timeout eksplisit: factory memakai serve --timeout


def test_batch_timeout_eksplisit_menimpa(env_kw):
    r = _buat_dari_folder(env_kw, env_kw["folder"], timeout="120")
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    _tunggu_job(env_kw["st"], bid)
    assert env_kw["diterima"][-1] == {"timeout": 120}


def test_lanjut_dengan_pengaturan_bawaan_tidak_memaksa_timeout(env_kw):
    st = env_kw["st"]
    bid = st.buat_batch(2, "m", folder=str(env_kw["folder"].resolve()))
    st.set_batch_status(bid, "dibatalkan", "x")
    assert env_kw["c"].post(f"/batch/{bid}/lanjut", headers=H, follow_redirects=False).status_code == 303
    job = _tunggu_job(st, bid)[0]
    assert job["argumen"]["timeout"] is None and env_kw["diterima"][-1] == {}


def test_konsol_grade_dengan_pengaturan_bawaan_tidak_memaksa_timeout(env_kw):
    r = env_kw["c"].post("/api/konsol/jalankan", headers=H, json={
        "perintah": "grade", "argumen": {"modul": 2, "folder": str(env_kw["folder"]), "model": "m"}})
    assert r.status_code == 200, r.text
    bid = env_kw["st"].get_job(r.json()["job_id"])["batch_id"]
    _tunggu_job(env_kw["st"], bid)
    assert env_kw["diterima"][-1] == {}
