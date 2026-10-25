import threading
import time

import pytest

from menilai.jobs import JobBentrok, JobManager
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
        return "berhenti"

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
