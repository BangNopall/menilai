import json
import threading
from pathlib import Path

from menilai.jejak import JEJAK_KOSONG, Jejak, baca_log


def _baris(path: Path) -> list[dict]:
    return [json.loads(b) for b in path.read_text(encoding="utf-8").splitlines()]


def test_catat_menulis_satu_baris_json_per_event(tmp_path):
    j = Jejak(log_dir=tmp_path, jam=lambda: 1_700_000_000.0)
    j.catat("mulai", n=1)
    j.catat("galat", level="error", pesan="x")
    assert j.path is not None and j.path.parent == tmp_path
    assert j.path.name.startswith("grade-") and j.path.suffix == ".jsonl"
    baris = _baris(j.path)
    assert len(baris) == 2
    assert baris[0]["jenis"] == "mulai" and baris[0]["level"] == "info" and baris[0]["n"] == 1
    assert baris[0]["t"].startswith("2023-11-14T22:13:20")
    assert baris[1]["level"] == "error"


def test_catat_memotong_kolom_string_2000_karakter(tmp_path):
    j = Jejak(log_dir=tmp_path)
    j.catat("x", panjang="a" * 5000)
    assert len(_baris(j.path)[0]["panjang"]) == 2000


def test_catat_tidak_raise_bila_folder_tidak_bisa_ditulis(tmp_path):
    berkas = tmp_path / "biasa"
    berkas.write_text("x")
    diterima = []
    j = Jejak(log_dir=berkas, tampil=diterima.append)
    j.catat("x", a=1)
    assert len(diterima) == 1 and diterima[0]["jenis"] == "x"


def test_catat_thread_aman(tmp_path):
    j = Jejak(log_dir=tmp_path)

    def kerja(i):
        for k in range(50):
            j.catat("e", thread=i, k=k)

    ts = [threading.Thread(target=kerja, args=(i,)) for i in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(_baris(j.path)) == 400


def test_ringkasan_menghitung_jenis_panggilan_selesai_cache_hit_retry_error(tmp_path):
    j = Jejak()
    j.catat("agy_selesai", token=100, durasi_ms=500)
    j.catat("agy_selesai", token=50, durasi_ms=250)
    j.catat("cache_hit")
    j.catat("agy_retry")
    j.catat("agy_retry")
    j.catat("lain", level="error")
    assert j.ringkasan() == {
        "panggilan": 2, "cache_hit": 1, "retry": 2, "error": 1, "token": 150, "durasi_ms": 750,
    }
    assert j.path is None
    JEJAK_KOSONG.catat("x")
    assert JEJAK_KOSONG.path is None


def test_baca_log_melewati_baris_rusak_dan_menyaring_error(tmp_path):
    p = tmp_path / "a.jsonl"
    p.write_text(
        '{"jenis":"a","level":"info"}\nrusak{\n\n{"jenis":"b","level":"error"}\n'
        '{"jenis":"c","level":"info"}\n',
        encoding="utf-8",
    )
    assert [e["jenis"] for e in baca_log(p)] == ["a", "b", "c"]
    assert [e["jenis"] for e in baca_log(p, hanya_error=True)] == ["b"]
    assert [e["jenis"] for e in baca_log(p, batas=2)] == ["b", "c"]


def test_catat_menerima_bytes_non_utf8_pada_kolom(tmp_path):
    j = Jejak(log_dir=tmp_path)
    j.catat("x", mentah=b"\xff\xfe abc", obj=object())
    e = _baris(j.path)[0]
    assert isinstance(e["mentah"], str) and isinstance(e["obj"], str)


def test_jejak_kosong_tidak_mengumpulkan_hitungan():
    for _ in range(3):
        JEJAK_KOSONG.catat("agy_selesai", token=5, durasi_ms=10)
    JEJAK_KOSONG.catat("lain", level="error")
    assert JEJAK_KOSONG.ringkasan() == {
        "panggilan": 0, "cache_hit": 0, "retry": 0, "error": 0, "token": 0, "durasi_ms": 0,
    }
    assert JEJAK_KOSONG.path is None
