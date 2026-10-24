from pathlib import Path

import pytest
import yaml

from menilai.rubrik import RubrikTidakValid, muat_rubrik, muat_semua

RUBRICS = Path(__file__).parent.parent / "rubrics"


def _butir(id, bobot, kriteria_bobot=(1.0,)):
    return {
        "id": id, "judul": id, "bobot": bobot, "tipe": "teori", "soal": "s",
        "kriteria": [{"id": f"k{i}", "deskripsi": "d", "bobot": b}
                     for i, b in enumerate(kriteria_bobot)],
    }


def _tulis(tmp_path, data):
    p = tmp_path / "r.yaml"
    p.write_text(yaml.safe_dump(data))
    return p


def _dasar(bobot_butir=100, kriteria=(1.0,)):
    return {"modul": 9, "judul": "x", "sumber_bobot": "default",
            "bagian": [{"id": "a", "judul": "A", "bobot": bobot_butir,
                        "butir": [_butir("b1", bobot_butir, kriteria)]}]}


def test_modul2_bobot_rapat():
    r = muat_rubrik(RUBRICS / "modul02.yaml")
    assert r.sumber_bobot == "rapat"
    bag = {b.id: b for b in r.bagian}
    assert bag["tugas"].bobot == 70 and len(bag["tugas"].butir) == 8
    tb = {b.id: b.bobot for b in bag["tugas"].butir}
    assert tb["t1"] == 5 and tb["t3"] == 5
    assert all(v == 10 for k, v in tb.items() if k not in ("t1", "t3"))
    assert bag["latihan"].bobot == 30 and len(bag["latihan"].butir) == 3
    assert all(b.bobot == 10 for b in bag["latihan"].butir)


def test_modul5_bobot_rapat():
    r = muat_rubrik(RUBRICS / "modul05.yaml")
    assert r.sumber_bobot == "rapat"
    assert [b.bobot for b in r.bagian] == [50, 50]
    for b in r.bagian:
        assert sum(x.bobot for x in b.butir) == pytest.approx(50)
    assert len(r.semua_butir()) == sum(len(b.butir) for b in r.bagian)


def test_muat_semua():
    d = muat_semua(RUBRICS)
    assert {2, 5} <= set(d)


def test_total_bukan_100_ditolak(tmp_path):
    with pytest.raises(RubrikTidakValid):
        muat_rubrik(_tulis(tmp_path, _dasar(90)))


def test_bobot_kriteria_harus_satu(tmp_path):
    with pytest.raises(RubrikTidakValid):
        muat_rubrik(_tulis(tmp_path, _dasar(100, (0.5, 0.3))))


def test_rubrik_valid_minimal(tmp_path):
    r = muat_rubrik(_tulis(tmp_path, _dasar(100, (0.5, 0.5))))
    assert r.modul == 9


def test_versi_berubah_jika_isi_berubah(tmp_path):
    a = muat_rubrik(_tulis(tmp_path, _dasar()))
    d = _dasar()
    d["bagian"][0]["butir"][0]["soal"] = "lain"
    b = muat_rubrik(_tulis(tmp_path, d))
    assert a.versi() != b.versi()
    assert a.versi() == muat_rubrik(_tulis(tmp_path, _dasar())).versi()
