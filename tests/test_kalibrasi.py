import pytest
from typer.testing import CliRunner

import menilai.cli as cli
from menilai.kalibrasi import bandingkan, bandingkan_gold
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
    with pytest.raises(ValueError, match="NIM ganda di gold: 1"):
        bandingkan(g, store, bid, rubrik)


def test_sel_bukan_angka(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [["1", "abc"]])
    with pytest.raises(ValueError, match="kolom a"):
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


def _mentah(path, teks):
    path.write_bytes(teks.encode() if isinstance(teks, str) else teks)
    return path


def test_koma_desimal_tanpa_kutip_ditolak(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}, "2": {"a": (30, 0.9), "b": (5, 0.9)}})
    g = _mentah(tmp_path / "g.csv", "nim,a,b\n1,30,\n2,7,5,8\n")
    with pytest.raises(ValueError, match="baris 3.*tanda kutip"):
        bandingkan(g, store, bid, rubrik)


def test_baris_pendek_ditolak(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _mentah(tmp_path / "g.csv", "nim,a,b\n1,30\n")
    with pytest.raises(ValueError, match="baris 2"):
        bandingkan(g, store, bid, rubrik)


def test_titik_koma_dengan_koma_desimal(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9), "b": (50, 0.9)}})
    g = _mentah(tmp_path / "g.csv", "nim;a;b\n1;31,5;48,5\n")
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.mae_per_butir == {"a": 1.5, "b": 1.5}


def test_koma_desimal_berkutip(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _mentah(tmp_path / "g.csv", 'nim,a\n1,"31,5"\n')
    assert bandingkan(g, store, bid, rubrik).mae_per_butir == {"a": 1.5}


def test_header_bukan_nim_menyebut_pemisah(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _mentah(tmp_path / "g.csv", "NIM|a\n1|3\n")
    with pytest.raises(ValueError, match="pemisah"):
        bandingkan(g, store, bid, rubrik)


def test_bukan_utf8_ditolak_jelas(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _mentah(tmp_path / "g.csv", b"nim,a\n1,\xff\xfe\n")
    with pytest.raises(ValueError, match="CSV UTF-8"):
        bandingkan(g, store, bid, rubrik)


def test_csv_error_dibungkus_valueerror(tmp_path, store, rubrik, monkeypatch):
    import csv as _csv

    def boom(*a, **k):
        raise _csv.Error("rusak")
    monkeypatch.setattr("menilai.kalibrasi.csv.reader", boom)
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _mentah(tmp_path / "g.csv", "nim,a\n1,3\n")
    with pytest.raises(ValueError, match="CSV UTF-8"):
        bandingkan(g, store, bid, rubrik)


@pytest.mark.parametrize("nilai", ["nan", "inf", "-inf"])
def test_skor_tak_berhingga_ditolak(tmp_path, store, rubrik, nilai):
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _mentah(tmp_path / "g.csv", f"nim,a\n1,{nilai}\n")
    with pytest.raises(ValueError, match="baris 2, kolom a"):
        bandingkan(g, store, bid, rubrik)


def test_butir_gold_tanpa_data_di_batch_dilaporkan(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a", "b"], [["1", "30", "50"]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.butir_tidak_ada == ["1:b"]


def test_nim_tanpa_pasangan_dilaporkan(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9)}, "2": {"a": (None, None)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [["1", "30"], ["2", "20"]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.nim_tanpa_pasangan == ["2"]


def test_nim_ganda_di_batch_dikecualikan_dan_dilaporkan(tmp_path, store, rubrik):
    bid = store.buat_batch(1, "m")
    for f in ("x.pdf", "y.pdf"):
        lid = store.simpan_laporan(bid, "1", "N", f, "dinilai")
        store.simpan_butir(lid, "a", None, 30, 0.9, "f", [], [], "dinilai", [], 0)
    lid = store.simpan_laporan(bid, "2", "N", "z.pdf", "dinilai")
    store.simpan_butir(lid, "a", None, 20, 0.9, "f", [], [], "dinilai", [], 0)
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [["1", "0"], ["2", "20"]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.nim_ganda_batch == ["1"]
    assert lap.mae_per_butir == {"a": 0}
    assert lap.nim_tidak_ada == []


def test_saran_hanya_hitung_confidence_non_none(tmp_path, store, rubrik):
    data = {str(i): {"a": (10, 0.9 if i == 0 else None)} for i in range(5)}
    bid = _isi(store, data)
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [[str(i), "10"] for i in range(5)])
    lap = bandingkan(g, store, bid, rubrik)
    assert len(lap.mae_per_butir) == 1 and lap.saran_ambang_confidence is None


def test_saran_butuh_minimal_3_pasangan_terpilih(tmp_path, store, rubrik):
    # galat 0 hanya pada conf 0.9 dan 0.8 (2 pasangan) -> tidak memenuhi min 3; t=0.3 gagal
    pasangan = [(0.9, 0), (0.8, 0), (0.5, 30), (0.4, 30), (0.3, 30)]
    bid = _isi(store, {str(i): {"a": (0, c)} for i, (c, _) in enumerate(pasangan)})
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [[str(i), str(e)] for i, (_, e) in enumerate(pasangan)])
    assert bandingkan(g, store, bid, rubrik).saran_ambang_confidence is None


def test_mae_total_none_jika_tak_ada_yang_dibandingkan(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (None, None)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a"], [["1", "20"]])
    assert bandingkan(g, store, bid, rubrik).mae_total is None


def _siap_cli(tmp_path):
    rd = tmp_path / "r"
    rd.mkdir()
    (rd / "modul01.yaml").write_text(_yaml())
    dd = tmp_path / "d"
    dd.mkdir()
    return rd, dd, Store(dd / "menilai.db")


def test_cli_mae_total_na(tmp_path):
    rd, dd, st = _siap_cli(tmp_path)
    _isi(st, {"1": {"t1": (None, None)}})
    g = _gold(tmp_path / "g.csv", ["nim", "t1"], [["1", "80"]])
    r = runner.invoke(cli.app, ["calibrate", "--gold", str(g), "--modul", "1",
                                "--data-dir", str(dd), "--rubrics", str(rd)])
    assert r.exit_code == 0, r.output
    assert "MAE total: n/a (tidak ada butir yang dibandingkan)" in r.output
    assert "NIM gold tanpa pasangan skor: 1" in r.output


def test_cli_batch_tak_ada_atau_modul_lain(tmp_path):
    rd, dd, st = _siap_cli(tmp_path)
    lain = _isi(st, {"1": {"t1": (50, 0.9)}}, modul=2)
    g = _gold(tmp_path / "g.csv", ["nim", "t1"], [["1", "80"]])
    for b in ("999", str(lain)):
        r = runner.invoke(cli.app, ["calibrate", "--gold", str(g), "--modul", "1", "--batch", b,
                                    "--data-dir", str(dd), "--rubrics", str(rd)])
        assert r.exit_code == 1 and "tidak ditemukan untuk modul 1" in r.output


def test_cli_gold_rusak_exit_1(tmp_path):
    rd, dd, st = _siap_cli(tmp_path)
    _isi(st, {"1": {"t1": (50, 0.9)}})
    g = _mentah(tmp_path / "g.csv", b"nim,t1\n1,\xff\n")
    r = runner.invoke(cli.app, ["calibrate", "--gold", str(g), "--modul", "1",
                                "--data-dir", str(dd), "--rubrics", str(rd)])
    assert r.exit_code == 1 and "CSV UTF-8" in r.output


# --- gold dengan kolom `total` saja (mis. nilai dari Google Classroom) ---------

def test_gold_total_saja_dibandingkan_dengan_total_sistem(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9), "b": (50, 0.9)},    # total sistem 80
                       "2": {"a": (40, 0.9), "b": (60, 0.9)}})   # total sistem 100
    g = _gold(tmp_path / "g.csv", ["nim", "total"], [["1", "90"], ["2", "100"]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.total_gold == [
        {"nim": "1", "gold": 90.0, "sistem": 80.0, "selisih": -10.0},
        {"nim": "2", "gold": 100.0, "sistem": 100.0, "selisih": 0.0},
    ]
    assert lap.mae_total_gold == 5.0
    assert lap.mae_per_butir == {} and lap.nim_tanpa_pasangan == []  # bukan 'tanpa pasangan'
    assert lap.total_tidak_lengkap == []


def test_total_sistem_belum_lengkap_dilaporkan_bukan_dibandingkan(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9), "b": (None, None)},   # butir b menunggu
                       "2": {"a": (40, 0.9)}})                      # butir b tidak ada
    g = _gold(tmp_path / "g.csv", ["nim", "total"], [["1", "80"], ["2", "100"]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.total_gold == [] and lap.mae_total_gold is None
    assert sorted(lap.total_tidak_lengkap) == ["1", "2"]


def test_total_dan_kolom_butir_bersama(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9), "b": (50, 0.9)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a", "total"], [["1", "32", "85"]])
    lap = bandingkan(g, store, bid, rubrik)
    assert lap.mae_per_butir == {"a": 2.0}
    assert lap.total_gold[0]["selisih"] == -5.0 and lap.mae_total_gold == 5.0


def test_total_bukan_angka_atau_tidak_berhingga_ditolak(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9), "b": (50, 0.9)}})
    for sel in ("sembilan", "nan"):
        g = _gold(tmp_path / "g.csv", ["nim", "total"], [["1", sel]])
        with pytest.raises(ValueError, match="kolom total"):
            bandingkan(g, store, bid, rubrik)


def test_cli_calibrate_menampilkan_perbandingan_total(tmp_path, rubrik):
    data = tmp_path / "data"
    st = Store(data / "menilai.db")
    _isi(st, {"1": {"a": (30, 0.9), "b": (50, 0.9)}})
    g = _gold(tmp_path / "g.csv", ["nim", "total"], [["1", "90"]])
    rd = tmp_path / "rb"
    rd.mkdir()
    (rd / "modul01.yaml").write_text(_yaml())
    r = runner.invoke(cli.app, ["calibrate", "--gold", str(g), "--modul", "1",
                                "--data-dir", str(data), "--rubrics", str(rd)])
    assert r.exit_code == 0, r.output
    assert "total" in r.output.lower() and "90" in r.output and "80" in r.output and "-10" in r.output
    assert "MAE total (gold total): 10.00" in r.output


def test_gold_dict_sama_dengan_gold_csv(tmp_path, store, rubrik):
    bid = _isi(store, {"1": {"a": (30, 0.9), "b": (50, 0.9)}, "2": {"a": (20, 0.8), "b": (None, None)}})
    g = _gold(tmp_path / "g.csv", ["nim", "a", "b"], [["1", "28", "55"], ["2", "25", "40"]])
    dari_csv = bandingkan(g, store, bid, rubrik)
    dari_dict = bandingkan_gold({"1": {"a": 28, "b": 55}, "2": {"a": 25, "b": 40}}, store, bid, rubrik)
    assert dari_dict.mae_per_butir == dari_csv.mae_per_butir == {"a": 3.5, "b": 5.0}
    assert dari_dict.mae_total == dari_csv.mae_total
    assert dari_dict.butir_menunggu == dari_csv.butir_menunggu == ["2:b"]
