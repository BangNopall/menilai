import hashlib
import os
import shutil
from pathlib import Path

import pytest
import yaml

from menilai import rubrik_io
from menilai.penilai import CachedPenilai, FakePenilai, HasilAgy, PermintaanNilai, kunci_cache
from menilai.rubrik import Rubrik, RubrikTidakValid, muat_semua

RUBRICS = Path(__file__).parent.parent / "rubrics"


@pytest.fixture
def d(tmp_path):
    dst = tmp_path / "rubrics"
    dst.mkdir()
    for p in RUBRICS.glob("modul*.yaml"):
        shutil.copy(p, dst / p.name)
    return dst


def _h(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_simpan_rubrik_valid_menulis_dan_membuat_cadangan(d):
    data = rubrik_io.muat_mentah(d / "modul02.yaml")
    data["judul"] = "Judul Baru: dengan titik dua\nbaris dua"
    asli = (d / "modul02.yaml").read_text(encoding="utf-8")
    r = rubrik_io.simpan_rubrik(d, data)
    assert isinstance(r, Rubrik) and r.judul == data["judul"]
    assert muat_semua(d)[2].judul == data["judul"]
    cad = list((d / ".riwayat").glob("modul02-*.yaml"))
    assert len(cad) == 1 and cad[0].read_text(encoding="utf-8") == asli
    assert list(d.glob("*.tmp")) == []
    # .riwayat tidak ikut termuat
    assert set(muat_semua(d)) == {1, 2, 3, 4, 5, 6}


def test_simpan_dua_kali_sedetik_tidak_bertabrakan(d):
    data = rubrik_io.muat_mentah(d / "modul02.yaml")
    rubrik_io.simpan_rubrik(d, data)
    rubrik_io.simpan_rubrik(d, data)
    assert len(list((d / ".riwayat").glob("modul02-*.yaml"))) == 2


def test_simpan_modul_baru_tanpa_cadangan(d):
    data = rubrik_io.muat_mentah(d / "modul02.yaml")
    (d / "modul02.yaml").unlink()
    rubrik_io.simpan_rubrik(d, data)
    assert (d / "modul02.yaml").exists()
    assert not (d / ".riwayat").exists() or list((d / ".riwayat").iterdir()) == []


def test_simpan_rubrik_total_bukan_100_ditolak_berkas_tidak_berubah(d):
    sebelum = _h(d / "modul02.yaml")
    data = rubrik_io.muat_mentah(d / "modul02.yaml")
    data["bagian"][0]["bobot"] += 5
    with pytest.raises(RubrikTidakValid):
        rubrik_io.simpan_rubrik(d, data)
    assert _h(d / "modul02.yaml") == sebelum
    assert not (d / ".riwayat").exists()


def test_simpan_rubrik_bobot_kriteria_tidak_1_ditolak(d):
    sebelum = _h(d / "modul02.yaml")
    data = rubrik_io.muat_mentah(d / "modul02.yaml")
    data["bagian"][0]["butir"][0]["kriteria"][0]["bobot"] = 0.9
    with pytest.raises(RubrikTidakValid):
        rubrik_io.simpan_rubrik(d, data)
    assert _h(d / "modul02.yaml") == sebelum


def test_simpan_struktur_rusak_ditolak(d):
    with pytest.raises(RubrikTidakValid):
        rubrik_io.simpan_rubrik(d, {"modul": "bukan angka"})
    with pytest.raises(RubrikTidakValid):
        rubrik_io.simpan_rubrik(d, {"modul": 99})


def test_simpan_atomik_gagal_di_tengah_tidak_merusak(d, monkeypatch):
    sebelum = _h(d / "modul02.yaml")
    data = rubrik_io.muat_mentah(d / "modul02.yaml")
    data["judul"] = "Baru"

    def rusak(*a, **k):
        raise OSError("disk penuh")

    monkeypatch.setattr(os, "replace", rusak)
    with pytest.raises(OSError):
        rubrik_io.simpan_rubrik(d, data)
    assert _h(d / "modul02.yaml") == sebelum
    assert list(d.glob("*.tmp")) == []


def test_komentar_yaml_tidak_hilang_diganti_catatan_riwayat(d):
    asli = (d / "modul01.yaml").read_text(encoding="utf-8")
    assert "#" in asli  # berkas tulisan tangan berkomentar
    data = rubrik_io.muat_mentah(d / "modul01.yaml")
    rubrik_io.simpan_rubrik(d, data)
    baru = (d / "modul01.yaml").read_text(encoding="utf-8")
    assert "# " not in baru.replace("#!/", "")  # komentar tidak dipertahankan
    (cad,) = (d / ".riwayat").glob("modul01-*.yaml")
    assert cad.read_text(encoding="utf-8") == asli  # tapi cadangan menyimpannya


def test_yaml_dari_rubrik_roundtrip_dan_urutan_kunci(d):
    r = muat_semua(d)[3]
    teks = rubrik_io.yaml_dari_rubrik(r)
    assert list(yaml.safe_load(teks))[:6] == [
        "modul", "judul", "sumber_bobot", "gerbang_screenshot_maks", "ambang_confidence", "bagian"]
    assert Rubrik.model_validate(yaml.safe_load(teks)).versi() == r.versi()


def test_ubah_satu_modul_tidak_mengubah_kunci_cache_modul_lain(d):
    sem = muat_semua(d)
    b2 = sem[2].semua_butir()[0]
    b1 = sem[1].semua_butir()[0]

    def req(b, m):
        return PermintaanNilai(butir=b, teks="x", gambar=[], model="m", modul=m)

    def kunci(sem_, b, m):
        return kunci_cache(req(b, m), sem_[m].versi())

    k1, k2 = kunci(sem, b1, 1), kunci(sem, b2, 2)
    data = rubrik_io.muat_mentah(d / "modul01.yaml")
    data["judul"] = data["judul"] + " (revisi)"
    rubrik_io.simpan_rubrik(d, data)
    sem2 = muat_semua(d)
    assert kunci(sem2, b2, 2) == k2
    assert kunci(sem2, b1, 1) != k1
    # versi stabil antar pemuatan ulang (restart proses)
    assert muat_semua(d)[2].versi() == sem[2].versi()


def test_cached_penilai_versi_callable_per_modul(tmp_path, d):
    sem = muat_semua(d)
    hitung = []

    class Dalam:
        def nilai(self, req):
            hitung.append(req.modul)
            return HasilAgy([], [], 1.0, "f")

    c = CachedPenilai(Dalam(), tmp_path / "c", lambda m: sem[m].versi())
    b = sem[2].semua_butir()[0]
    r2 = PermintaanNilai(butir=b, teks="x", gambar=[], model="m", modul=2)
    c.nilai(r2); c.nilai(r2)
    assert hitung == [2]
    # string tetap berjalan seperti sebelumnya
    c2 = CachedPenilai(Dalam(), tmp_path / "c2", sem[2].versi())
    c2.nilai(r2)
    assert kunci_cache(r2, sem[2].versi()) in {p.stem for p in (tmp_path / "c2").glob("*.json")}
