"""Tes halaman Kalibrasi (Task 10). `_buat` juga dipakai tests/test_web_ekspor.py."""
import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app

ROOT = Path(__file__).resolve().parent.parent


def _buat(tmp_path, isi=True):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    ids = [b.id for b in rubrics[2].semua_butir()]
    bid = None
    if isi:
        bid = st.buat_batch(2, "model-x")
        for nim in ("111", "222", "333"):
            lid = st.simpan_laporan(bid, nim, f"N{nim}", f"{nim}.pdf", "dinilai")
            for b in ids:
                st.simpan_butir(lid, b, None, 4.0, 0.9, "f", [], [], "dinilai", [], 0)
    app = create_app(st, rubrics, kerja, lambda m: FakePenilai({}))
    return TestClient(app, base_url="http://localhost"), st, rubrics, ids, bid


def _gold(ids, selisih=0.0, total=None):
    kepala = ["nim"] + ids + (["total"] if total is not None else [])
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(kepala)
    for nim in ("111", "222", "333"):
        w.writerow([nim] + [4.0 + selisih] * len(ids) + ([total] if total is not None else []))
    return out.getvalue().encode()


def _kirim(c, isi, nama="gold.csv", modul=2, batch=""):
    return c.post("/kalibrasi", data={"modul": str(modul), "batch": batch},
                  files={"gold": (nama, isi, "text/csv")})


def test_halaman_kalibrasi_form_dan_menu_aktif(tmp_path):
    c, *_ = _buat(tmp_path)
    r = c.get("/kalibrasi")
    assert r.status_code == 200
    assert 'name="gold"' in r.text and 'name="modul"' in r.text and 'name="batch"' in r.text
    assert 'enctype="multipart/form-data"' in r.text
    assert 'href="/kalibrasi"' in r.text and 'aria-current="page"' in r.text


def test_kalibrasi_unggah_gold_menampilkan_mae(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    r = _kirim(c, _gold(ids, selisih=1.0))
    assert r.status_code == 200
    assert "MAE total" in r.text
    for b in ids:
        assert b in r.text
    assert "1.00" in r.text
    assert f"Batch {bid}" in r.text
    assert "saran ambang" in r.text.lower()


def test_kalibrasi_menampilkan_perbandingan_total_gold(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    r = _kirim(c, _gold(ids, total=50))
    assert r.status_code == 200
    assert "MAE total (gold total)" in r.text
    assert "111" in r.text


def test_kalibrasi_tanpa_batch_untuk_modul_pesan_jelas(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path, isi=False)
    r = _kirim(c, _gold(ids))
    assert r.status_code == 400
    assert "Belum ada batch" in r.text
    assert 'name="gold"' in r.text  # galat tampil di dalam form


def test_gold_tidak_valid_menampilkan_galat_di_form_bukan_500(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    r = _kirim(c, b"kolom,lain\n1,2\n")
    assert r.status_code == 400
    assert "Gold tidak valid" in r.text and 'name="gold"' in r.text
    r = _kirim(c, b"\xff\xfe\x00\x01 bukan csv \x80", nama="g.csv")
    assert r.status_code == 400 and 'name="gold"' in r.text


def test_kalibrasi_hanya_csv_dan_batas_ukuran(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    r = _kirim(c, _gold(ids), nama="gold.xlsx")
    assert r.status_code == 400 and ".csv" in r.text
    r = _kirim(c, b"a" * (2 * 1024 * 1024 + 1))
    assert r.status_code == 400 and "2 MB" in r.text
    r = c.post("/kalibrasi", data={"modul": "2"})
    assert r.status_code == 400


def test_kalibrasi_modul_atau_batch_tak_dikenal_400(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    assert _kirim(c, _gold(ids), modul=99).status_code == 400
    assert _kirim(c, _gold(ids), batch="999").status_code == 400
    assert _kirim(c, _gold(ids), batch="abc").status_code == 400


def test_kalibrasi_tidak_meninggalkan_berkas_sementara(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    _kirim(c, _gold(ids))
    _kirim(c, b"kolom,lain\n1,2\n")
    assert not list((tmp_path / "data").rglob("*.csv"))


def test_butir_bermasalah_ditandai_dengan_teks_bukan_hanya_warna(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    r = _kirim(c, _gold(ids, selisih=50.0))
    assert r.status_code == 200
    assert "bermasalah" in r.text and "✕" in r.text
    # tanpa folder rubrik (app tes ini) tombol tetap nonaktif dengan alasan tertulis (Task 17)
    assert "Terapkan saran ambang" in r.text and "disabled" in r.text
    assert "folder rubrik tidak diketahui" in r.text or "tidak ada saran" in r.text


def test_nomor_batch_sangat_besar_400_di_form_bukan_500(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    r = _kirim(c, _gold(ids), batch="999999999999999999999999999999")
    assert r.status_code == 400
    assert "Nomor batch tidak valid" in r.text and 'name="gold"' in r.text


def test_content_length_melebihi_batas_ditolak_413_sebelum_body_dibaca(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    r = c.post("/kalibrasi", content=b"x", headers={"content-length": str(5 * 1024 * 1024),
               "content-type": "multipart/form-data; boundary=abc"})
    assert r.status_code == 413
    assert "2 MB" in r.text and 'name="gold"' in r.text


def test_gold_tepat_di_batas_masih_diterima(tmp_path):
    c, st, rub, ids, bid = _buat(tmp_path)
    isi = _gold(ids)
    isi += b"\n" * (2 * 1024 * 1024 - len(isi))
    assert len(isi) == 2 * 1024 * 1024
    assert _kirim(c, isi).status_code == 200
