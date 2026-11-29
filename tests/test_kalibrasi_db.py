"""Kalibrasi tanpa gold: nilai buta di DB dibandingkan dengan skor_otomatis batch."""
import pytest
from typer.testing import CliRunner

import menilai.cli as cli
from menilai import operasi
from menilai.rubrik import Bagian, Butir, Kriteria, Rubrik
from menilai.store import Store


def _butir(id, bobot):
    return Butir(id=id, judul=id, bobot=bobot, tipe="teori", soal="s",
                 kriteria=[Kriteria(id="k", deskripsi="d", bobot=1.0)])


@pytest.fixture
def rubrik():
    return Rubrik(modul=1, judul="U", sumber_bobot="default",
                  bagian=[Bagian(id="g", judul="G", bobot=100, butir=[_butir("a", 40), _butir("b", 60)])])


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "db.sqlite")


def _isi(store, data, modul=1):
    """data: {nim: {butir_id: skor_otomatis}}; skor None -> menunggu. Mengembalikan (batch, {nim: laporan})."""
    bid = store.buat_batch(modul, "m")
    lids = {}
    for nim, butirs in data.items():
        lids[nim] = store.simpan_laporan(bid, nim, "N", f"{nim}.pdf", "dinilai")
        for bi, skor in butirs.items():
            store.simpan_butir(lids[nim], bi, None, skor, 0.9, "f", [], [],
                               "menunggu" if skor is None else "dinilai", [], 0)
    return bid, lids


def _buta(store, nim, butir_id, skor, modul=1):
    store.simpan_nilai_buta(modul, nim, butir_id, skor, [], None, "buta")


def test_mae_memakai_skor_otomatis_walau_ada_override(store, rubrik):
    bid, lids = _isi(store, {"1": {"a": 30, "b": 50}})
    _buta(store, "1", "a", 34)
    store.set_override(lids["1"], "a", 34, None, True, "nilai-buta")
    _, lap = operasi.kalibrasi(None, store, rubrik, 1, bid)
    assert lap.mae_per_butir == {"a": 4.0}


@pytest.mark.parametrize("n, ditandai", [(4, False), (5, True)])
def test_bermasalah_butuh_mae_di_atas_20_persen_dan_n_minimal_5(store, rubrik, n, ditandai):
    nims = [str(i) for i in range(n)]
    bid, _ = _isi(store, {nim: {"a": 30, "b": 50} for nim in nims})
    for nim in nims:
        _buta(store, nim, "a", 20)  # selisih 10 > 20% x 40
        _buta(store, nim, "b", 60)  # selisih 10 <= 20% x 60
    _, lap = operasi.kalibrasi(None, store, rubrik, 1, bid)
    assert lap.mae_per_butir == {"a": 10.0, "b": 10.0}
    assert lap.butir_bermasalah == (["a"] if ditandai else [])


def test_butir_menunggu_dilewati(store, rubrik):
    bid, _ = _isi(store, {"1": {"a": None, "b": 50}})
    _buta(store, "1", "a", 20)
    _buta(store, "1", "b", 56)
    _, lap = operasi.kalibrasi(None, store, rubrik, 1, bid)
    assert lap.mae_per_butir == {"b": 6.0}
    assert lap.butir_menunggu == ["1:a"]


def test_cli_calibrate_tanpa_gold_mencetak_tabel_dari_db(tmp_path):
    rd = tmp_path / "r"
    rd.mkdir()
    (rd / "modul01.yaml").write_text("""modul: 1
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
""")
    dd = tmp_path / "d"
    dd.mkdir()
    st = Store(dd / "menilai.db")
    _isi(st, {"1": {"t1": 50}})
    _buta(st, "1", "t1", 87)
    r = CliRunner().invoke(cli.app, ["calibrate", "--modul", "1", "--data-dir", str(dd), "--rubrics", str(rd)])
    assert r.exit_code == 0, r.output
    assert "t1" in r.output and "37.00" in r.output


def test_impor_gold_csv_mae_sama_dengan_bandingkan_gold(store, rubrik, tmp_path):
    from menilai.kalibrasi import bandingkan
    bid, _ = _isi(store, {"1": {"a": 30, "b": 50}, "2": {"a": 10, "b": None}, "3": {"a": 40, "b": 60}})
    gold = tmp_path / "gold.csv"
    gold.write_text("nim;a;b\n1;34;50\n2;12,5;60\n3;40;\n9;1;1\n", encoding="utf-8")
    operasi.impor_gold_csv(gold, store, rubrik)
    _, lap = operasi.kalibrasi(None, store, rubrik, 1, bid)
    assert lap.mae_per_butir == bandingkan(gold, store, bid, rubrik).mae_per_butir == {"a": 6.5 / 3, "b": 0.0}
    assert store.nilai_buta(1, "9")["a"] | {"waktu": None} == {
        "modul": 1, "nim": "9", "butir_id": "a", "skor": 1.0, "kriteria": [], "rubrik_versi": None,
        "sumber": "impor-csv", "waktu": None, "laporan_id": None}


def test_impor_tidak_menimpa_nilai_buta_dan_membuang_total(store, rubrik, tmp_path):
    _buta(store, "1", "a", 7)
    gold = tmp_path / "gold.csv"
    gold.write_text("nim,a,b,total\n1,30,50,80\n", encoding="utf-8")
    hasil = operasi.impor_gold_csv(gold, store, rubrik)
    assert hasil == {"disimpan": 1, "dilewati": ["1:a"], "total_dibuang": True}
    assert {b: (r["skor"], r["sumber"]) for b, r in store.nilai_buta(1, "1").items()} == {
        "a": (7.0, "buta"), "b": (50.0, "impor-csv")}
    gold.write_text("nim,a\n1,30\n", encoding="utf-8")
    assert operasi.impor_gold_csv(gold, store, rubrik)["total_dibuang"] is False


def test_impor_gold_tidak_valid_operasi_galat_tanpa_menyimpan(store, rubrik, tmp_path):
    gold = tmp_path / "gold.csv"
    gold.write_text("nim,a,zz\n1,30,1\n", encoding="utf-8")
    with pytest.raises(operasi.OperasiGalat, match="Gold tidak valid"):
        operasi.impor_gold_csv(gold, store, rubrik)
    assert store.nilai_buta(1, "1") == {}


@pytest.mark.parametrize("skor", ["-1", "40.5"])
def test_impor_menolak_skor_di_luar_bobot_tanpa_menyimpan_apa_pun(store, rubrik, tmp_path, skor):
    gold = tmp_path / "gold.csv"
    gold.write_text(f"nim,a,b\n1,10,20\n2,{skor},20\n", encoding="utf-8")
    with pytest.raises(operasi.OperasiGalat, match="0 sampai 40"):
        operasi.impor_gold_csv(gold, store, rubrik)
    assert store.nilai_buta(1, "1") == {}


def _engine(store, lid, butir_id, terpenuhi):
    store.simpan_butir(lid, butir_id, None, 10, 0.9, "f", [], [], "dinilai",
                       [{"id": "k", "terpenuhi": terpenuhi, "catatan": ""}], 0)


def test_selisih_kriteria_hanya_dari_nilai_buta_versi_rubrik_sekarang(store, rubrik):
    from menilai.kalibrasi import selisih_kriteria
    bid, lids = _isi(store, {"1": {}, "2": {}, "3": {}})
    for nim in lids:
        _engine(store, lids[nim], "a", True)
    store.simpan_nilai_buta(1, "1", "a", 0, [{"id": "k", "terpenuhi": False}], rubrik.versi(), "buta")
    store.simpan_nilai_buta(1, "2", "a", 40, [{"id": "k", "terpenuhi": True}], rubrik.versi(), "buta")
    store.simpan_nilai_buta(1, "3", "a", 0, [{"id": "k", "terpenuhi": False}], "versi-lama", "buta")
    assert selisih_kriteria(store, bid, rubrik) == [{"butir": "a", "kriteria": "k", "berbeda": 1, "n": 2}]
    _, lap = operasi.kalibrasi(None, store, rubrik, 1, bid)
    assert lap.n_per_butir == {"a": 3}  # versi lain tetap dipakai untuk MAE skor


def test_indikator_kasar_tanpa_entri_nilai_buta(store, rubrik):
    from menilai.kalibrasi import indikator_kasar
    bid, lids = _isi(store, {"1": {"a": 20, "b": 50}, "2": {"a": 30, "b": 50}})
    store.set_override(lids["1"], "a", 26, None, True)
    store.set_override(lids["2"], "a", 28, None, False)
    store.set_override(lids["1"], "b", 10, None, True, catatan="nilai-buta")
    store.set_override(lids["2"], "b", None, "fb saja", False)  # skor_baru kosong
    _, lain = _isi(store, {"1": {"a": 0}})
    store.set_override(lain["1"], "a", 40, None, True)  # batch lain
    assert indikator_kasar(store, bid) == {"a": {"rerata": 4.0, "n": 2}}


def test_indikator_kasar_persetujuan_tanpa_ubah_skor_tidak_dihitung_dua_kali(store, rubrik):
    from menilai.kalibrasi import indikator_kasar
    bid, lids = _isi(store, {"1": {"a": 20}})
    store.set_override(lids["1"], "a", 26, None, False)  # koreksi nyata: selisih 6
    store.set_override(lids["1"], "a", None, None, True)  # hanya menyetujui, skor tetap 26
    assert indikator_kasar(store, bid) == {"a": {"rerata": 6.0, "n": 1}}
