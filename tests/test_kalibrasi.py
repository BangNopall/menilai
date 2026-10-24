import pytest
from typer.testing import CliRunner

import menilai.cli as cli
from menilai.kalibrasi import bandingkan
from menilai.rubrik import Bagian, Butir, Kriteria, Rubrik
from menilai.store import Store

runner = CliRunner()


def _butir(id, bobot):
    return Butir(id=id, judul=id, bobot=bobot, tipe="teori", soal="s",
                 kriteria=[Kriteria(id="k", deskripsi="d", bobot=1.0)])


@pytest.fixture
def rubrik():
    return Rubrik(modul=1, judul="U", sumber_bobot="default",
                  bagian=[Bagian(id="g", judul="G", bobot=100, butir=[_butir("a", 40), _butir("b", 60)])])


def _isi(store, data, modul=1):
    """data: {nim: {butir_id: (skor_otomatis, confidence)}}; skor None -> menunggu."""
    bid = store.buat_batch(modul, "m")
    for nim, butirs in data.items():
        lid = store.simpan_laporan(bid, nim, "N", f"{nim}.pdf", "dinilai")
        for bi, (skor, conf) in butirs.items():
            store.simpan_butir(lid, bi, None, skor, conf, "f", [], [],
                               "menunggu" if skor is None else "dinilai", [], 0)
    return bid


def _gold(path, header, rows):
    path.write_text("\n".join([",".join(header)] + [",".join(r) for r in rows]) + "\n")
    return path


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "db.sqlite")


def test_mae_nol_jika_sama(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9), "b": (50, 0.9)}, "2": {"a": (20, 0.8), "b": (40, 0.8)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a", "b"], [["1", "30", "50"], ["2", "20", "40"]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.mae_per_butir == {"a": 0, "b": 0}
    assert lap.mae_total == 0 and lap.butir_bermasalah == []
    assert lap.nim_tidak_ada == []


def test_mae_per_butir_dan_total(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9), "b": (50, 0.9)}, "2": {"a": (20, 0.8), "b": (40, 0.8)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a", "b"], [["1", "32", "50"], ["2", "24", "46"]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.mae_per_butir == {"a": 3.0, "b": 3.0}
    # total: |82-80|=2, |70-60|=10 -> 6
    assert lap.mae_total == 6.0


def test_butir_dengan_selisih_besar_ditandai(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9), "b": (50, 0.9)}})
    # a: selisih 10 > 20% x 40 = 8 ; b: selisih 10 <= 12
    g = _gold(tmp_path / "g.csv", ["nim", "a", "b"], [["1", "20", "60"]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.butir_bermasalah == ["a"]


def test_nim_gold_tidak_ada_di_batch_dilaporkan_bukan_diabaikan(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9), "b": (50, 0.9)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a", "b"], [["1", "30", "50"], ["99", "10", "10"]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.nim_tidak_ada == ["99"]


def test_kolom_butir_tak_dikenal(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a", "zzz"], [["1", "30", "1"]])
    with pytest.raises(ValueError, match="zzz"):
        bandingkan(g, store, bid, rubrik)


def test_nim_ganda_di_gold(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [["1", "30"], ["1", "31"]])
    with pytest.raises(ValueError, match="1"):
        bandingkan(g, store, bid, rubrik)


def test_sel_bukan_angka(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [["1", "abc"]])
    with pytest.raises(ValueError, match="a"):
        bandingkan(g, store, bid, rubrik)


def test_menunggu_dikecualikan_dan_sel_kosong_dilewati(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (None, None), "b": (50, 0.9)}, "2": {"a": (20, 0.8), "b": (40, 0.8)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a", "b"], [["1", "30", "54"], ["2", "26", ""]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.butir_menunggu == ["1:a"]
    assert lap.mae_per_butir == {"a": 6.0, "b": 4.0}
    # total: nim1 hanya b (|54-50|=4); nim2 hanya a (|26-20|=6) -> 5
    assert lap.mae_total == 5.0


def test_saran_none_kurang_dari_5_sampel(tmp_path, store, rubrik):
    bid = _isi(store, {str(i): {"a": (10, 0.9)} for i in range(4)})
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [[str(i), "10"] for i in range(4)])
    assert bandingkan(g, store, bid, rubrik).saran_ambang_confidence is None


def test_saran_ambang_pada_dataset_buatan(tmp_path, store, rubrik):
    # butir a bobot 40 -> batas 10% = 4. galat per confidence:
    # 0.9:0 0.8:1 0.7:2 0.5:10 0.4:20 0.3:20
    pasangan = [(0.9, 0), (0.8, 1), (0.7, 2), (0.5, 10), (0.4, 20), (0.3, 20)]
    bid = _isi(store, {str(i): {"a": (10, c)} for i, (c, _) in enumerate(pasangan)})
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [[str(i), str(10 + e)] for i, (_, e) in enumerate(pasangan)])
    # t=0.3: 53/6 > 4; t=0.4: 50/5 > 4; t=0.5: 13/4=3.25 <= 4 -> 0.5
    assert bandingkan(g, store, bid, rubrik).saran_ambang_confidence == 0.5


def test_saran_tidak_crash_confidence_none(tmp_path, store, rubrik):
    data = {str(i): {"a": (10, None)} for i in range(6)}
    bid = _isi(store, data)
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [[str(i), "10"] for i in range(6)])
    assert bandingkan(g, store, bid, rubrik).saran_ambang_confidence is None


def _yaml():
    return """modul: 1
judul: Uji
sumber_bobot: default
bagian:
  - id: tugas
    judul: Tugas
    bobot: 100
    butir:
      - id: t1
        judul: Satu
        bobot: 100
        tipe: teori
        soal: apa
        kriteria:
          - {id: k1, deskripsi: d, bobot: 1.0}
"""


def test_cli_calibrate_tanpa_batch(tmp_path):
    rd = tmp_path / "r"
    rd.mkdir()
    (rd / "modul01.yaml").write_text(_yaml())
    g = _gold(tmp_path / "g.csv", ["nim", "t1"], [["1", "50"]])
    r = runner.invoke(cli.app, ["calibrate", "--gold", str(g), "--modul", "1",
                                "--data-dir", str(tmp_path / "d"), "--rubrics", str(rd)])
    assert r.exit_code == 1 and "Belum ada batch" in r.output


def test_cli_calibrate_cetak_tabel(tmp_path):
    rd = tmp_path / "r"
    rd.mkdir()
    (rd / "modul01.yaml").write_text(_yaml())
    dd = tmp_path / "d"
    dd.mkdir()
    st = Store(dd / "menilai.db")
    _isi(st, {"1": {"t1": (50, 0.9)}})
    g = _gold(tmp_path / "g.csv", ["nim", "t1"], [["1", "80"]])
    r = runner.invoke(cli.app, ["calibrate", "--gold", str(g), "--modul", "1",
                                "--data-dir", str(dd), "--rubrics", str(rd)])
    assert r.exit_code == 0, r.output
    assert "t1" in r.output and "30" in r.output and "bermasalah" in r.output.lower()
