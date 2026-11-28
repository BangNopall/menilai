from pathlib import Path

import pytest

import menilai.operasi as op
from menilai.operasi import OperasiGalat, ringkas_status, siapkan_grade
from menilai.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "menilai.db")


def test_siapkan_grade_batch_modul_berbeda_ditolak(store, tmp_path):
    bid = store.buat_batch(2, "m", folder=str(tmp_path))
    with pytest.raises(OperasiGalat) as e:
        siapkan_grade(store, {1: None}, folder=None, modul=1, model=None, resume=False,
                      batch=bid, paksa_modul=False)
    assert e.value.kode == 1
    assert "milik modul 2" in str(e.value)


def test_siapkan_grade_tanpa_folder_dan_tanpa_batch_kode_2(store):
    with pytest.raises(OperasiGalat) as e:
        siapkan_grade(store, {1: None}, folder=None, modul=1, model=None, resume=False,
                      batch=None, paksa_modul=False)
    assert e.value.kode == 2


def test_siapkan_grade_resume_memakai_model_dan_folder_batch(store, tmp_path):
    bid = store.buat_batch(1, "m-x", folder=str(tmp_path))
    r = siapkan_grade(store, {1: None}, folder=None, modul=1, model=None, resume=False,
                      batch=bid, paksa_modul=False)
    assert r.model == "m-x"
    assert r.folder == tmp_path
    assert r.batch_id == bid


def test_ringkas_status_menghitung_perlu_dicek(store):
    bid = store.buat_batch(1, "m")
    for f in ("a.pdf", "b.pdf"):
        lid = store.simpan_laporan(bid, f[0], "N", f, "dinilai")
        store.simpan_butir(lid, "t1", 1.0, 10, 0.9, "", [], [],
                           "perlu_dicek" if f == "a.pdf" else "otomatis", [], 0)
    hasil = ringkas_status(store, {})
    assert len(hasil) == 1
    assert hasil[0]["n_laporan"] == 2
    assert hasil[0]["n_perlu"] == 1
    assert hasil[0]["bermasalah"] == []


def test_cek_sistem_tanpa_agy_tidak_melempar(monkeypatch):
    monkeypatch.setattr(op, "cek_agy", lambda: {"terpasang": False, "versi": None, "model": [], "login_ok": None})
    d = op.cek_sistem()
    assert d["agy_terpasang"] is False
    assert d["model"] == []
    assert "pymupdf" in d and "soffice" in d


def test_jalankan_grade_meneruskan_batal(monkeypatch, tmp_path):
    import threading
    from menilai import operasi

    ditangkap = {}

    def palsu(*a, **kw):
        ditangkap.update(kw)
        return 1

    monkeypatch.setattr(operasi, "grade_folder", palsu)
    ev = threading.Event()
    rencana = operasi.RencanaGrade(folder=tmp_path, batch_id=None, model="m", paksa_modul=False, catatan=None)
    operasi.jalankan_grade(rencana, modul=2, store=None, rubrics={}, penilai=None, kerja=tmp_path,
                           jobs=1, progress=None, batal=ev)
    assert ditangkap["batal"] is ev
