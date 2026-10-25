import threading
import time

import pytest

from menilai.jobs import JobBentrok, JobDibatalkan, JobManager
from menilai.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


@pytest.fixture
def mgr(store, tmp_path):
    return JobManager(store, tmp_path / "log")


def _tunggu(store, job_id, status, detik=5.0):
    akhir = time.time() + detik
    while time.time() < akhir:
        j = store.get_job(job_id)
        if j and j["status"] in status:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {job_id} tidak mencapai {status}: {store.get_job(job_id)}")


def test_mulai_job_mencatat_selesai(mgr, store):
    jid = mgr.mulai("grade", {"modul": 2}, lambda jejak, batal: "ok")
    j = _tunggu(store, jid, {"selesai", "gagal"})
    assert j["status"] == "selesai" and j["pesan"] == "ok"
    assert j["jenis"] == "grade" and j["argumen"] == {"modul": 2}


def test_fungsi_melempar_menjadi_gagal(mgr, store):
    def boom(jejak, batal):
        raise RuntimeError("meledak")

    jid = mgr.mulai("grade", {}, boom)
    j = _tunggu(store, jid, {"gagal", "selesai"})
    assert j["status"] == "gagal" and j["pesan"] == "meledak"
    # manager tetap hidup
    jid2 = mgr.mulai("grade", {}, lambda jejak, batal: "lagi")
    assert _tunggu(store, jid2, {"selesai", "gagal"})["status"] == "selesai"


def test_job_ganda_pada_batch_sama_ditolak(mgr, store):
    lepas = threading.Event()
    jid = mgr.mulai("grade", {}, lambda jejak, batal: lepas.wait(5) and None, batch_id=7)
    try:
        with pytest.raises(JobBentrok):
            mgr.mulai("grade", {}, lambda jejak, batal: None, batch_id=7)
        # batch lain boleh
        j2 = mgr.mulai("grade", {}, lambda jejak, batal: None, batch_id=8)
        _tunggu(store, j2, {"selesai"})
    finally:
        lepas.set()
    _tunggu(store, jid, {"selesai"})
    # setelah selesai, batch yang sama boleh lagi
    j3 = mgr.mulai("grade", {}, lambda jejak, batal: None, batch_id=7)
    _tunggu(store, j3, {"selesai"})


def test_batalkan_menset_event_dan_status_dibatalkan(mgr, store):
    mulai = threading.Event()

    def fungsi(jejak, batal):
        mulai.set()
        batal.wait(5)
        raise JobDibatalkan("berhenti")

    jid = mgr.mulai("grade", {}, fungsi)
    assert mulai.wait(5)
    assert mgr.batalkan(jid) is True
    j = _tunggu(store, jid, {"dibatalkan", "selesai", "gagal"})
    assert j["status"] == "dibatalkan"
    assert mgr.batalkan(jid) is False
    assert mgr.batalkan(9999) is False


def test_log_path_dan_daftar(mgr, store, tmp_path):
    def fungsi(jejak, batal):
        jejak.catat("tes")
        return None

    jid = mgr.mulai("kalibrasi", {}, fungsi)
    _tunggu(store, jid, {"selesai"})
    p = mgr.log_path(jid)
    assert p is not None and p.exists() and p.name == f"job-{jid}.jsonl"
    assert mgr.log_path(9999) is None
    assert [j["id"] for j in mgr.daftar()] == [jid]


def test_tandai_job_terputus_saat_start(store, tmp_path):
    jid = store.buat_job("grade", {"a": 1}, batch_id=3)
    assert store.get_job(jid)["status"] == "berjalan"
    assert store.tandai_job_terputus() == 1
    assert store.get_job(jid)["status"] == "terputus"
    assert store.tandai_job_terputus() == 0


def test_cancel_yang_tidak_menghentikan_apa_apa_tetap_selesai(mgr, store):
    mulai, lepas = threading.Event(), threading.Event()

    def fungsi(jejak, batal):
        mulai.set()
        lepas.wait(5)  # mengabaikan batal; semua pekerjaan tuntas
        return "tuntas"

    jid = mgr.mulai("grade", {}, fungsi)
    assert mulai.wait(5)
    assert mgr.batalkan(jid) is True
    lepas.set()
    j = _tunggu(store, jid, {"selesai", "dibatalkan", "gagal"})
    assert j["status"] == "selesai" and j["pesan"] == "tuntas"


@pytest.mark.parametrize("jenis", ["grade", "kalibrasi"])
def test_log_path_diketahui_selagi_job_berjalan(mgr, store, jenis):
    di_dalam, lepas = threading.Event(), threading.Event()

    def fungsi(jejak, batal):
        di_dalam.set()
        lepas.wait(5)
        return None

    jid = mgr.mulai(jenis, {}, fungsi)
    try:
        assert di_dalam.wait(5)
        p = mgr.log_path(jid)
        assert p is not None and p.exists()
    finally:
        lepas.set()
    _tunggu(store, jid, {"selesai"})
    assert mgr.log_path(jid) == p


def test_mulai_serentak_pada_batch_sama_hanya_satu_berhasil(mgr, store):
    lepas = threading.Event()
    gerbang = threading.Barrier(2)
    hasil = []

    def coba():
        gerbang.wait(5)
        try:
            hasil.append(mgr.mulai("grade", {}, lambda j, b: lepas.wait(5) and None, batch_id=1))
        except JobBentrok:
            hasil.append("bentrok")

    ts = [threading.Thread(target=coba) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(5)
    lepas.set()
    assert hasil.count("bentrok") == 1
    assert len([h for h in hasil if h != "bentrok"]) == 1


def test_gagal_menyimpan_status_akhir_diulang_sekali(mgr, store, monkeypatch):
    asli = store.set_job
    n = {"gagal": 0}

    def goyah(job_id, status, pesan=None, log_path=None):
        if status == "selesai" and n["gagal"] < 1:
            n["gagal"] += 1
            raise RuntimeError("db terkunci")
        return asli(job_id, status, pesan, log_path)

    monkeypatch.setattr(store, "set_job", goyah)
    jid = mgr.mulai("kalibrasi", {}, lambda j, b: "ok")
    assert _tunggu(store, jid, {"selesai"})["pesan"] == "ok"
