"""Task 7: konsol web (daftar putih perintah, stream SSE)."""
import json
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from menilai import konsol, operasi
from menilai.jejak import Jejak
from menilai.jobs import JobDibatalkan
from menilai.penilai import FakePenilai, HasilAgy
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app
from menilai.web.routes.konsol import ke_ansi
from sintetis import pdf_modul2

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Menilai": "1"}
INFO_AGY = {"terpasang": True, "versi": "agy 1.0", "login_ok": True, "model": ["m1"]}


@pytest.fixture(scope="module")
def rubrics():
    return muat_semua(ROOT / "rubrics")


@pytest.fixture
def env(tmp_path, rubrics, monkeypatch):
    monkeypatch.setattr(operasi, "cek_agy", lambda: dict(INFO_AGY))
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    hasil = {b.id: HasilAgy([], ["b"], 0.9, "f", 1) for b in rubrics[2].semua_butir()}
    app = create_app(st, rubrics, kerja, lambda model, jejak=None: FakePenilai(hasil))
    return dict(c=TestClient(app, base_url="http://localhost"), st=st, tmp=tmp_path, app=app)


def _jalankan(env, perintah, argumen=None, headers=H):
    return env["c"].post("/api/konsol/jalankan", json={"perintah": perintah, "argumen": argumen or {}},
                         headers=headers)


def _stream(env, job_id):
    """Baca stream sampai event selesai; kembalikan (daftar data, data selesai)."""
    data, selesai, event = [], None, None
    with env["c"].stream("GET", f"/api/konsol/job/{job_id}/stream") as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        for baris in r.iter_lines():
            if baris.startswith("event: "):
                event = baris[7:]
            elif baris.startswith("data: "):
                if event == "selesai":
                    selesai = json.loads(baris[6:])
                    return data, selesai
                data.append(json.loads(baris[6:]))
    return data, selesai


def test_perintah_di_luar_daftar_putih_400(env):
    r = _jalankan(env, "rm", {"argumen": "-rf /"})
    assert r.status_code == 400
    assert env["st"].daftar_job() == []


def test_argumen_ekstra_ditolak(env):
    r = _jalankan(env, "doctor", {"x": 1})
    assert r.status_code in (400, 422)
    assert env["st"].daftar_job() == []


def test_tanpa_header_403(env):
    assert _jalankan(env, "doctor", headers={}).status_code == 403
    assert env["c"].post("/api/konsol/job/1/batal").status_code == 403


def test_doctor_job_selesai_dan_stream_berakhir_selesai(env):
    r = _jalankan(env, "doctor")
    assert r.status_code == 200
    jid = r.json()["job_id"]
    data, selesai = _stream(env, jid)
    assert selesai["status"] == "selesai"
    teks = "\n".join(data)
    assert "konsol_mulai" in teks and "agy 1.0" in teks and "konsol_selesai" in teks
    assert env["st"].get_job(jid)["status"] == "selesai"
    daftar = env["c"].get("/api/konsol/job").json()
    assert [j["id"] for j in daftar] == [jid]


def test_stream_job_selesai_lalu_dibuka_lagi_tetap_lengkap(env):
    jid = _jalankan(env, "rubric-check", {"modul": 2}).json()["job_id"]
    _stream(env, jid)
    data, selesai = _stream(env, jid)
    assert selesai["status"] == "selesai"
    assert any("Modul 2" in d for d in data)


def test_stream_job_tidak_ada_404(env):
    assert env["c"].get("/api/konsol/job/999/stream").status_code == 404
    assert env["c"].post("/api/konsol/job/999/batal", headers=H).status_code == 404


def test_ke_ansi_error_berwarna_merah():
    s = ke_ansi({"t": "2026-01-01T00:00:00+00:00", "level": "error", "jenis": "agy_gagal",
                 "kelas": "x", "pesan": "rusak"})
    assert "\x1b[31m" in s and s.endswith("\x1b[0m")
    assert "\x1b[33m" in ke_ansi({"level": "warn", "jenis": "agy_retry"})
    assert "\x1b[90m" in ke_ansi({"level": "info", "jenis": "agy_mulai"})


def test_ke_ansi_tidak_memuat_teks_laporan():
    s = ke_ansi({"level": "info", "jenis": "sesuatu_baru", "teks": "ISI-RAHASIA-LAPORAN",
                 "prompt": "PROMPT-RAHASIA", "stderr_tail": "STDERR-X", "pesan": "ok"})
    assert "RAHASIA" not in s and "STDERR-X" not in s


def test_ke_ansi_satu_baris_tanpa_escape_dari_data():
    s = ke_ansi({"level": "info", "jenis": "konsol_keluaran", "pesan": "a\n\x1b[2Jb"})
    assert "\n" not in s and "\x1b[2J" not in s


def test_tidak_memakai_shell(env, monkeypatch):
    def gagal(*a, **k):
        raise AssertionError("subprocess dipanggil")
    monkeypatch.setattr(subprocess, "run", gagal)
    monkeypatch.setattr(subprocess, "Popen", gagal)
    for perintah, arg in (("doctor", {}), ("rubric-check", {})):
        jid = _jalankan(env, perintah, arg).json()["job_id"]
        _, selesai = _stream(env, jid)
        assert selesai["status"] == "selesai", perintah


def test_siapkan_tolak_perintah_dan_argumen():
    with pytest.raises(ValueError):
        konsol.siapkan("bash", {})
    with pytest.raises(ValueError):
        konsol.siapkan("doctor", {"x": 1})
    assert set(konsol.PERINTAH) == {"grade", "doctor", "export", "calibrate", "rubric-check", "log"}
    assert all(m.model_config.get("extra") == "forbid" for m in konsol.PERINTAH.values())


@pytest.mark.parametrize("nama,arg", [
    ("calibrate", {"modul": 2, "gold": "relatif.csv"}),
    ("calibrate", {"modul": 2, "gold": "/tidak/ada.csv"}),
    ("calibrate", {"modul": 2, "gold": "/tmp/a\x00b.csv"}),
    ("export", {"modul": 2, "format": "csv", "out": "relatif.csv"}),
    ("export", {"modul": 2, "format": "csv", "out": "/tidak/ada/dir/x.csv"}),
    ("export", {"modul": 2, "format": "csv", "out": "/tmp/x.sh"}),
    ("export", {"modul": 2, "format": "exe"}),
    ("grade", {"modul": 2, "folder": "relatif"}),
    ("grade", {"modul": 2, "folder": "/tidak/ada"}),
])
def test_argumen_path_ditolak(env, nama, arg):
    r = _jalankan(env, nama, arg)
    assert r.status_code in (400, 422), r.text
    assert env["st"].daftar_job() == []


def test_export_tanpa_data_job_gagal_dengan_pesan(env):
    jid = _jalankan(env, "export", {"modul": 2, "format": "csv"}).json()["job_id"]
    data, selesai = _stream(env, jid)
    assert selesai["status"] == "gagal"
    assert any("Belum ada data" in d for d in data)


def test_grade_lewat_konsol_membuat_batch(env, tmp_path):
    folder = tmp_path / "laporan"
    folder.mkdir()
    pdf_modul2(folder / "lap1.pdf")
    r = _jalankan(env, "grade", {"modul": 2, "folder": str(folder), "model": "model-x"})
    assert r.status_code == 200, r.text
    jid = r.json()["job_id"]
    data, selesai = _stream(env, jid)
    assert selesai["status"] == "selesai"
    assert any("batch_mulai" in d for d in data)
    (b,) = env["st"].daftar_batch()
    assert b["modul"] == 2 and b["status"] == "selesai"


def test_log_perintah_membaca_log_sendiri(env):
    jid = _jalankan(env, "doctor").json()["job_id"]
    _stream(env, jid)
    j2 = _jalankan(env, "log", {"job": jid, "tail": 5}).json()["job_id"]
    data, selesai = _stream(env, j2)
    assert selesai["status"] == "selesai"
    assert any("konsol_selesai" in d for d in data)


def test_batal_job(env):
    import threading
    mulai, lepas = threading.Event(), threading.Event()

    def fungsi(jejak, batal):
        mulai.set()
        assert batal.wait(10)
        raise JobDibatalkan("dibatalkan")
    s = env["app"].state
    jid = s.jobs.mulai("doctor", {}, fungsi)
    assert mulai.wait(5)
    r = env["c"].post(f"/api/konsol/job/{jid}/batal", headers=H)
    assert r.status_code == 200
    _, selesai = _stream(env, jid)
    assert selesai["status"] == "dibatalkan"
    assert env["c"].post(f"/api/konsol/job/{jid}/batal", headers=H).status_code == 409


def test_stream_berhenti_saat_klien_putus_tanpa_thread_bocor(env):
    import threading
    s = env["app"].state
    mulai = threading.Event()

    def fungsi(jejak, batal):
        jejak.catat("konsol_mulai", perintah="x")
        mulai.set()
        batal.wait(10)
    jid = s.jobs.mulai("doctor", {}, fungsi)
    assert mulai.wait(5)
    with env["c"].stream("GET", f"/api/konsol/job/{jid}/stream") as r:
        for baris in r.iter_lines():
            if baris.startswith("data: "):
                break
    # job MASIH berjalan: thread stream harus sudah berhenti karena klien putus
    akhir = time.monotonic() + 5
    while time.monotonic() < akhir and any(t.name.startswith("konsol-stream") for t in threading.enumerate()):
        time.sleep(0.02)
    try:
        assert s.store.get_job(jid)["status"] == "berjalan"
        assert not [t for t in threading.enumerate() if t.name.startswith("konsol-stream")]
    finally:
        s.jobs.batalkan(jid)


def test_stream_log_hilang_tetap_selesai(env):
    s = env["app"].state
    jid = s.jobs.mulai("doctor", {}, lambda jejak, batal: None)
    import os
    p = s.jobs.log_path(jid)
    akhir = time.monotonic() + 5
    while s.store.get_job(jid)["status"] == "berjalan" and time.monotonic() < akhir:
        time.sleep(0.01)
    os.remove(p)
    _, selesai = _stream(env, jid)
    assert selesai["status"] == "selesai"


def test_grade_folder_tilde_memakai_path_tervalidasi(env, tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "laporan").mkdir(parents=True)
    pdf_modul2(home / "laporan" / "lap1.pdf")
    monkeypatch.setenv("HOME", str(home))
    _stream(env, _jalankan(env, "doctor").json()["job_id"])  # id job != id batch
    jid = _jalankan(env, "grade", {"modul": 2, "folder": "~/laporan"}).json()["job_id"]
    assert env["st"].get_job(jid)["jenis"] == "grade" and env["st"].get_job(jid)["batch_id"] == 1 and jid == 2
    _stream(env, jid)
    (b,) = env["st"].daftar_batch()
    assert b["folder"] == str((home / "laporan").resolve())


def test_grade_folder_dotdot_lewat_symlink_memakai_path_tervalidasi(env, tmp_path):
    dalam = tmp_path / "sub" / "dalam"
    dalam.mkdir(parents=True)
    (tmp_path / "x").symlink_to(dalam)
    (tmp_path / "y").mkdir()
    pdf_modul2(tmp_path / "y" / "lap1.pdf")  # target hasil normalisasi leksikal
    jid = _jalankan(env, "grade", {"modul": 2, "folder": f"{tmp_path}/x/../y"}).json()["job_id"]
    _stream(env, jid)
    (b,) = env["st"].daftar_batch()
    assert b["folder"] == str((tmp_path / "y").resolve())


def test_grade_model_gagal_preflight_4xx_tanpa_batch(tmp_path, rubrics):
    from menilai.penilai import AgyError

    class Buruk(FakePenilai):
        def cek_konfigurasi(self):
            raise AgyError("model tidak ada")
    st = Store(tmp_path / "d" / "m.db")
    kerja = tmp_path / "d" / "kerja"
    kerja.mkdir(parents=True)
    app = create_app(st, rubrics, kerja, lambda model, jejak=None: Buruk({}))
    c = TestClient(app, base_url="http://localhost")
    folder = tmp_path / "lap"
    folder.mkdir()
    pdf_modul2(folder / "lap1.pdf")
    r = c.post("/api/konsol/jalankan", json={"perintah": "grade", "argumen": {"modul": 2, "folder": str(folder)}},
               headers=H)
    assert r.status_code == 400 and "model tidak ada" in r.text
    assert st.daftar_batch() == [] and st.daftar_job() == []
    r = c.post("/api/konsol/jalankan", json={"perintah": "grade",
               "argumen": {"modul": 2, "folder": str(folder), "model": "a b;rm"}}, headers=H)
    assert r.status_code == 422
    assert st.daftar_batch() == []


def test_grade_konsol_menolak_folder_unggahan(env, tmp_path):
    f = tmp_path / "data" / "uploads" / "abc"
    f.mkdir(parents=True)
    (f / "a.pdf").write_bytes(b"x")
    r = _jalankan(env, "grade", {"modul": 2, "folder": str(f), "model": "model-x"})
    assert 400 <= r.status_code < 500 and "milik batch unggahan" in r.text
    assert env["st"].daftar_batch() == []


def test_job_id_raksasa_404_bukan_500(env):
    c = env["c"]
    assert c.get(f"/api/konsol/job/{2**64}/stream").status_code == 404
    assert c.post(f"/api/konsol/job/{2**64}/batal", headers=H).status_code == 404


# ---- I1: job 'berjalan' yatim setelah restart ----
def _app_baru(tmp_path, rubrics, st, **kw):
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True, exist_ok=True)
    app = create_app(st, rubrics, kerja, lambda model, jejak=None: FakePenilai({}), **kw)
    return app, TestClient(app, base_url="http://localhost")


def _job_yatim(tmp_path, st):
    log = tmp_path / "data" / "log" / "yatim.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps({"t": "x", "level": "info", "jenis": "konsol_mulai", "perintah": "doctor"}) + "\n")
    jid = st.buat_job("doctor", {})
    st.set_job(jid, "berjalan", None, str(log))
    return jid


def _stream_terbatas(c, jid, batas=8.0):
    """Baca stream di thread; gagal (bukan menggantung) bila tak berakhir dalam ``batas`` detik."""
    hasil = {}

    def baca():
        event = None
        with c.stream("GET", f"/api/konsol/job/{jid}/stream") as r:
            for baris in r.iter_lines():
                if baris.startswith("event: "):
                    event = baris[7:]
                elif baris.startswith("data: ") and event == "selesai":
                    hasil["selesai"] = json.loads(baris[6:])
                    return
    t = __import__("threading").Thread(target=baca, daemon=True)
    t.start()
    t.join(batas)
    assert not t.is_alive(), "stream tidak berakhir"
    return hasil.get("selesai")


def test_create_app_menandai_job_berjalan_yatim_terputus(tmp_path, rubrics):
    st = Store(tmp_path / "data" / "m.db")
    jid = st.buat_job("grade", {})
    _app_baru(tmp_path, rubrics, st)
    j = st.get_job(jid)
    assert j["status"] == "terputus" and j["selesai"]


def test_create_app_dengan_jobs_dari_luar_tidak_menyentuh_job_hidup(tmp_path, rubrics):
    from menilai.jobs import JobManager
    st = Store(tmp_path / "data" / "m.db")
    jid = st.buat_job("grade", {})
    _app_baru(tmp_path, rubrics, st, jobs=JobManager(st, tmp_path / "data" / "log"))
    assert st.get_job(jid)["status"] == "berjalan"


def test_stream_job_berjalan_tanpa_pemilik_berakhir_selesai(tmp_path, rubrics):
    from menilai.jobs import JobManager
    st = Store(tmp_path / "data" / "m.db")
    jid = _job_yatim(tmp_path, st)
    _, c = _app_baru(tmp_path, rubrics, st, jobs=JobManager(st, tmp_path / "data" / "log"))
    selesai = _stream_terbatas(c, jid)
    assert selesai == {"status": "terputus", "job_id": jid}


def test_stream_job_hidup_tetap_mengalir(tmp_path, rubrics):
    import threading
    from menilai.jobs import JobManager
    st = Store(tmp_path / "data" / "m.db")
    jm = JobManager(st, tmp_path / "data" / "log")
    _, c = _app_baru(tmp_path, rubrics, st, jobs=jm)
    lepas = threading.Event()

    def fungsi(jejak, batal):
        lepas.wait(10)
        return "ok"
    jid = jm.mulai("doctor", {}, fungsi)
    hasil = {}
    t = threading.Thread(target=lambda: hasil.update(s=_stream_terbatas(c, jid)), daemon=True)
    t.start()
    time.sleep(0.6)  # job hidup: stream belum boleh berakhir
    assert t.is_alive() and st.get_job(jid)["status"] == "berjalan"
    lepas.set()
    t.join(8)
    assert hasil["s"] == {"status": "selesai", "job_id": jid}
    assert jm.aktif(jid) is False


def test_calibrate_tanpa_gold_membaca_nilai_buta_db(env, rubrics):
    st = env["st"]
    t = rubrics[2].semua_butir()[0]
    bid = st.buat_batch(2, "m")
    lid = st.simpan_laporan(bid, "100", "N", "a.pdf", "dinilai")
    st.simpan_butir(lid, t.id, None, 0.0, 0.9, "f", [], [], "dinilai", [], 0)
    st.simpan_nilai_buta(2, "100", t.id, t.bobot, [], None, "buta")
    jid = _jalankan(env, "calibrate", {"modul": 2}).json()["job_id"]
    data, selesai = _stream(env, jid)
    assert selesai["status"] == "selesai"
    assert any(f"{t.id}: MAE {t.bobot:.2f}" in str(d) for d in data)
