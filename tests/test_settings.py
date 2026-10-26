from __future__ import annotations

import pytest
from pydantic import ValidationError

from menilai.settings import Pengaturan, muat, simpan


def test_muat_tanpa_berkas_memberi_bawaan(tmp_path):
    assert muat(tmp_path) == Pengaturan()


def test_simpan_lalu_muat_sama(tmp_path):
    p = Pengaturan(model="x-model", jobs=8, timeout=120, tenang=True)
    simpan(tmp_path, p)
    assert muat(tmp_path) == p


def test_berkas_rusak_memberi_bawaan(tmp_path):
    (tmp_path / "settings.json").write_text("{ngawur", encoding="utf-8")
    assert muat(tmp_path) == Pengaturan()


def test_jobs_di_luar_rentang_ditolak():
    with pytest.raises(ValidationError):
        Pengaturan(jobs=99)


def test_simpan_atomik_tidak_meninggalkan_tmp(tmp_path):
    simpan(tmp_path, Pengaturan())
    assert list(tmp_path.glob("*.tmp")) == []
    assert (tmp_path / "settings.json").exists()


def test_timeout_bawaan_none_artinya_ikuti_serve():
    assert Pengaturan().timeout is None


def test_roundtrip_timeout_none(tmp_path):
    simpan(tmp_path, Pengaturan(timeout=None))
    assert muat(tmp_path).timeout is None


def test_berkas_lama_dengan_timeout_300_tetap_300(tmp_path):
    (tmp_path / "settings.json").write_text(
        '{"model": "m", "jobs": 2, "timeout": 300, "tenang": false}', encoding="utf-8")
    p = muat(tmp_path)
    assert p.timeout == 300 and p.jobs == 2


def test_timeout_di_luar_rentang_tetap_ditolak():
    for v in (5, 99999):
        with pytest.raises(ValidationError):
            Pengaturan(timeout=v)
