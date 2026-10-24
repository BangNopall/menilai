from menilai.heuristik import Sinyal
from menilai.merger import gabung
from menilai.penilai import HasilAgy, HasilKriteria
from menilai.rubrik import Bagian, Butir, Kriteria, Rubrik
from menilai.sectioner import JawabanButir


def _butir(tipe="praktik", bobot=10.0):
    return Butir(
        id="L1", judul="x", bobot=bobot, tipe=tipe, soal="s",
        kriteria=[Kriteria(id="a", deskripsi="a", bobot=0.5),
                  Kriteria(id="b", deskripsi="b", bobot=0.3),
                  Kriteria(id="c", deskripsi="c", bobot=0.2)],
    )


def _rub(butir=None, **kw):
    b = butir or _butir()
    b2 = b.model_copy(update={"bobot": 100.0})
    return Rubrik(modul=1, judul="m", sumber_bobot="default",
                  bagian=[Bagian(id="B", judul="b", bobot=100.0, butir=[b2])], **kw)


def _sin(n_gambar=1, placeholder=False):
    return Sinyal(n_gambar=n_gambar, placeholder=placeholder, panjang_kata=50)


def _hasil(ids=("a", "b"), conf=0.9):
    return HasilAgy(
        kriteria=[HasilKriteria(i, i in ids, "") for i in ("a", "b", "c")],
        bukti=[], confidence=conf, feedback="")


def _jaw(terpetakan=True, teks="isi"):
    return JawabanButir("L1", teks, [], terpetakan)


def _g(butir=None, jaw=None, sin=None, hasil="d", rub=None, **kw):
    b = butir or _butir()
    return gabung(b, jaw or _jaw(), sin or _sin(),
                  _hasil() if hasil == "d" else hasil, rub or _rub(b), **kw)


def test_rasio_dari_bobot_kriteria():
    r = _g()
    assert abs(r.rasio - 0.8) < 1e-9
    assert abs(r.skor - 8.0) < 1e-9
    assert r.flags == [] and not r.perlu_dicek and r.status == "otomatis"


def test_gerbang_tanpa_screenshot_maks_30_persen():
    r = _g(sin=_sin(0), hasil=_hasil(("a", "b", "c")))
    assert abs(r.skor - 3.0) < 1e-9
    assert r.flags == ["tanpa-screenshot"]
    assert r.perlu_dicek and r.status == "perlu_dicek"


def test_gerbang_pakai_nilai_rubrik():
    b = _butir()
    r = _g(b, sin=_sin(0), hasil=_hasil(("a", "b", "c")), rub=_rub(b, gerbang_screenshot_maks=0.5))
    assert abs(r.skor - 5.0) < 1e-9


def test_gerbang_min_tidak_menaikkan():
    r = _g(sin=_sin(0), hasil=_hasil(("c",)))
    assert abs(r.rasio - 0.2) < 1e-9
    assert abs(r.skor - 2.0) < 1e-9


def test_butir_teori_tanpa_gambar_tidak_dibatasi():
    b = _butir("teori")
    r = _g(b, sin=_sin(0), hasil=_hasil(("a", "b", "c")))
    assert abs(r.skor - 10.0) < 1e-9
    assert "tanpa-screenshot" not in r.flags


def test_butir_tidak_terpetakan_skor_nol_dan_perlu_dicek():
    r = _g(jaw=_jaw(False, ""), hasil=None, sin=_sin(0, True))
    assert r.rasio == 0.0 and r.skor == 0.0
    assert "tidak-terpetakan" in r.flags and "agy-gagal" not in r.flags
    assert "placeholder" not in r.flags
    assert r.perlu_dicek and r.status == "perlu_dicek"


def test_tidak_terpetakan_abaikan_hasil():
    r = _g(jaw=_jaw(False, ""))
    assert r.skor == 0.0 and r.status == "perlu_dicek"


def test_confidence_di_bawah_ambang_perlu_dicek():
    r = _g(hasil=_hasil(conf=0.5))
    assert r.flags == ["confidence-rendah"]
    assert r.perlu_dicek and abs(r.skor - 8.0) < 1e-9


def test_confidence_tepat_ambang_tidak_diflag():
    assert _g(hasil=_hasil(conf=0.6)).flags == []


def test_konflik_agy_tinggi_tapi_placeholder():
    r = _g(sin=_sin(1, True), hasil=_hasil(("a",)))
    assert r.flags == ["placeholder", "konflik-heuristik"]
    assert r.perlu_dicek


def test_placeholder_rasio_rendah_tanpa_konflik():
    r = _g(sin=_sin(1, True), hasil=_hasil(("c",)))
    assert r.flags == ["placeholder"]


def test_teks_kosong_terpetakan_placeholder_bukan_tidak_terpetakan():
    r = _g(jaw=_jaw(True, ""), sin=_sin(1, True), hasil=_hasil(()))
    assert "placeholder" in r.flags and "tidak-terpetakan" not in r.flags


def test_kemiripan_tinggi_hanya_flag_tidak_kurangi_skor():
    r = _g(kemiripan_maks=0.9)
    assert r.flags == ["mirip-tinggi"]
    assert abs(r.skor - 8.0) < 1e-9
    assert r.perlu_dicek and r.status == "perlu_dicek"


def test_kemiripan_di_bawah_ambang():
    assert _g(kemiripan_maks=0.84).flags == []
    assert "mirip-tinggi" in _g(kemiripan_maks=0.85).flags


def test_hasil_none_menjadi_agy_gagal_status_menunggu():
    r = _g(hasil=None)
    assert r.skor is None and r.rasio is None
    assert r.flags == ["agy-gagal"]
    assert r.perlu_dicek and r.status == "menunggu"


def test_rasio_clamp_dan_id_tak_dikenal_diabaikan():
    h = HasilAgy(
        kriteria=[HasilKriteria(i, True, "") for i in ("a", "b", "c", "zzz")],
        bukti=[], confidence=0.9, feedback="")
    r = _g(hasil=h)
    assert r.rasio <= 1.0 and abs(r.skor - 10.0) < 1e-9


def test_urutan_flag_deterministik():
    r = _g(sin=_sin(0, True), hasil=_hasil(("a", "b", "c"), conf=0.1), kemiripan_maks=0.99)
    assert r.flags == ["tanpa-screenshot", "placeholder", "confidence-rendah",
                       "konflik-heuristik", "mirip-tinggi"]


def test_rasio_mentah_sebelum_gerbang():
    r = _g(sin=_sin(0), hasil=_hasil(("a", "b", "c")))
    assert abs(r.rasio - 0.3) < 1e-9 and abs(r.rasio_mentah - 1.0) < 1e-9


def test_rasio_mentah_sama_tanpa_batas():
    r = _g()
    assert r.rasio == r.rasio_mentah


def test_rasio_mentah_none_bila_hasil_none():
    assert _g(hasil=None).rasio_mentah is None


def test_rasio_mentah_none_bila_tidak_terpetakan():
    assert _g(jaw=_jaw(False, "")).rasio_mentah is None


def test_konflik_memakai_rasio_mentah_walau_dibatasi_gerbang():
    r = _g(sin=_sin(0, True), hasil=_hasil(("a", "b", "c")))
    assert r.rasio < 0.5 and "konflik-heuristik" in r.flags


def test_rasio_clamp_bobot_kriteria_lebih_dari_satu():
    b = _butir().model_copy(update={"kriteria": [
        Kriteria(id="a", deskripsi="a", bobot=0.8),
        Kriteria(id="b", deskripsi="b", bobot=0.8),
        Kriteria(id="c", deskripsi="c", bobot=0.0)]})
    h = _hasil(("a", "b"))
    r = _g(b, hasil=h, rub=_rub())  # validator blocks this butir in a rubrik; rubrik only supplies thresholds
    assert r.rasio_mentah == 1.0


def test_ambang_kustom():
    b = _butir()
    rub = _rub(b, ambang_confidence=0.95)
    assert _g(b, rub=rub).flags == ["confidence-rendah"]
    assert _g(kemiripan_maks=0.6, ambang_kemiripan=0.5).flags == ["mirip-tinggi"]


def test_praktik_tanpa_gambar_hasil_none():
    assert _g(sin=_sin(0), hasil=None).flags == ["tanpa-screenshot", "agy-gagal"]


def test_tidak_terpetakan_dan_mirip():
    r = _g(jaw=_jaw(False, ""), hasil=None, kemiripan_maks=0.9)
    assert r.flags == ["tidak-terpetakan", "mirip-tinggi"]


def test_butir_dari_segmentasi_agy_selalu_perlu_dicek():
    from menilai.merger import FLAG_SEGMENTASI_AGY
    jaw = JawabanButir("L1", "isi", [], True, sumber="agy")
    r = _g(jaw=jaw)
    assert FLAG_SEGMENTASI_AGY == "segmentasi-agy"
    assert FLAG_SEGMENTASI_AGY in r.flags
    assert r.perlu_dicek and r.status == "perlu_dicek" and abs(r.skor - 8.0) < 1e-9


def test_butir_heading_tanpa_flag_segmentasi():
    r = _g(jaw=JawabanButir("L1", "isi", [], True))
    assert "segmentasi-agy" not in r.flags
