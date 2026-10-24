from pathlib import Path

import pytest

from menilai.rubrik import muat_semua

RUBRICS = Path(__file__).parent.parent / "rubrics"


@pytest.fixture(scope="module")
def semua():
    return muat_semua(RUBRICS)


def _bagian(r, kata):
    """Bagian pertama yang id-nya memuat ``kata``."""
    return next(b for b in r.bagian if kata in b.id)


def test_semua_rubrik_valid_total_100(semua):
    assert set(semua) == {1, 2, 3, 4, 5, 6}
    for r in semua.values():
        assert sum(b.bobot for b in r.bagian) == pytest.approx(100)


def test_modul3_bobot_rapat(semua):
    r = semua[3]
    assert r.sumber_bobot == "rapat"
    tugas = _bagian(r, "tugas")
    assert tugas.bobot == 70
    assert len(tugas.butir) == 14
    assert all(b.bobot == 5 for b in tugas.butir)
    latihan = _bagian(r, "latihan")
    assert latihan.bobot == 30
    assert len(latihan.butir) == 5
    assert all(b.bobot == 6 for b in latihan.butir)
    assert [b.bobot for b in r.bagian] == [70, 30]


def test_modul4_bobot_rapat(semua):
    r = semua[4]
    assert r.sumber_bobot == "rapat"
    latihan = _bagian(r, "latihan")
    assert latihan.bobot == 70
    assert {b.judul: b.bobot for b in latihan.butir} == {
        "Mutex": 25, "Join": 20, "Condition Variable": 25}
    tugas = _bagian(r, "tugas")
    assert tugas.bobot == 30
    assert len(tugas.butir) == 3
    assert all(b.bobot == 10 for b in tugas.butir)


def test_modul1_dan_modul6_bertanda_default(semua):
    assert semua[1].sumber_bobot == "default"
    assert semua[6].sumber_bobot == "default"
    # bobot default ditentukan asisten pengendali (belum disahkan rapat)
    assert [b.bobot for b in semua[1].bagian] == [70, 30]
    assert [b.bobot for b in semua[6].bagian] == [20, 60, 20]
    assert [b.id for b in semua[1].bagian] == ["tugas", "soal"]
    assert [b.id for b in semua[6].bagian] == ["latihan", "tugas", "soal"]


@pytest.mark.parametrize("modul", [1, 6])
def test_modul1_dan_modul6_dibagi_rata_per_butir(semua, modul):
    for bag in semua[modul].bagian:
        nilai = {b.bobot for b in bag.butir}
        assert len(nilai) == 1, f"modul {modul} bagian {bag.id} tidak rata: {nilai}"


def test_butir_id_unik_dan_kriteria_lengkap(semua):
    for m, r in semua.items():
        ids = [b.id for b in r.semua_butir()]
        assert len(ids) == len(set(ids)), f"modul {m}: id butir duplikat"
        for b in r.semua_butir():
            assert b.soal.strip(), f"modul {m} butir {b.id}: soal kosong"
            assert len(b.kriteria) >= 2, f"modul {m} butir {b.id}: kriteria < 2"
            kids = [k.id for k in b.kriteria]
            assert len(kids) == len(set(kids)), f"modul {m} butir {b.id}: id kriteria duplikat"
