import json
import re
import threading
import time
from pathlib import Path

from menilai.jejak import JEJAK_KOSONG, Jejak, baca_log, format_baris, ikuti_log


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


# --- Task 5: format_baris, ikuti_log, hitungan token ---------------------------

def _tampung(path, berhenti, **kw):
    hasil: list[dict] = []

    def kerja():
        for e in ikuti_log(path, berhenti, tunggu_s=0.02, **kw):
            hasil.append(e)

    t = threading.Thread(target=kerja, daemon=True)
    t.start()
    return hasil, t


def _tunggu(kondisi, batas_s=3.0):
    akhir = time.monotonic() + batas_s
    while time.monotonic() < akhir:
        if kondisi():
            return True
        time.sleep(0.01)
    return False


def test_ikuti_log_menunggu_berkas_belum_ada(tmp_path):
    p = tmp_path / "log" / "grade-x.jsonl"
    berhenti = threading.Event()
    hasil, t = _tampung(p, berhenti)
    time.sleep(0.1)
    assert hasil == []
    p.parent.mkdir()
    p.write_text('{"jenis":"a","level":"info"}\n', encoding="utf-8")
    assert _tunggu(lambda: len(hasil) == 1)
    with open(p, "a", encoding="utf-8") as f:
        f.write('{"jenis":"b","level":"info"}\n')
    assert _tunggu(lambda: len(hasil) == 2)
    berhenti.set()
    t.join(2)
    assert not t.is_alive()
    assert [e["jenis"] for e in hasil] == ["a", "b"]


def test_ikuti_log_menahan_baris_setengah_tertulis(tmp_path):
    p = tmp_path / "a.jsonl"
    p.write_text('{"jenis":"a","level":"info","teks":"é', encoding="utf-8")
    berhenti = threading.Event()
    hasil, t = _tampung(p, berhenti)
    time.sleep(0.15)
    assert hasil == []
    with open(p, "a", encoding="utf-8") as f:
        f.write('è"}\nrusak{\n')
    assert _tunggu(lambda: len(hasil) == 1)
    time.sleep(0.05)
    berhenti.set()
    t.join(2)
    assert hasil == [{"jenis": "a", "level": "info", "teks": "éè"}]


def test_ikuti_log_mulai_dari_offset(tmp_path):
    p = tmp_path / "a.jsonl"
    lama = '{"jenis":"lama","level":"info"}\n'
    p.write_text(lama + '{"jenis":"baru","level":"info"}\n', encoding="utf-8")
    berhenti = threading.Event()
    hasil, t = _tampung(p, berhenti, mulai=len(lama.encode()))
    assert _tunggu(lambda: len(hasil) == 1)
    berhenti.set()
    t.join(2)
    assert [e["jenis"] for e in hasil] == ["baru"]


def test_format_baris_satu_baris_tanpa_newline_dari_stderr_tail():
    e = {"t": "2026-10-25T03:04:05.000+00:00", "level": "error", "jenis": "agy_gagal",
         "kelas": "AgyError", "pesan": "gagal\ntotal", "stderr_tail": "baris1\r\nbaris2\nbaris3",
         "exit": 1}
    for rinci in (False, True):
        s = format_baris(e, rinci=rinci)
        assert "\n" not in s and "\r" not in s
        assert re.match(r"^\d\d:\d\d:\d\d \[ERROR\] agy_gagal  ", s), s
        assert "gagal total" in s
    assert "baris1 baris2 baris3" in format_baris(e, rinci=True)
    assert "baris1" not in format_baris(e)


def test_format_baris_rinci_menambah_model_durasi_token():
    e = {"t": "2026-10-25T03:04:05.000+00:00", "level": "info", "jenis": "agy_selesai",
         "model": "m-uji", "durasi_ms": 1234, "tokens": 77, "percobaan": 1, "konteks": "2551/t1 a.pdf"}
    biasa = format_baris(e)
    rinci = format_baris(e, rinci=True)
    assert "2551/t1 a.pdf" in biasa and "m-uji" not in biasa and "1.2 d" not in biasa
    assert "m-uji" in rinci and "1.2 d" in rinci and "77 token" in rinci


def test_format_baris_detak_agy_menunggu_dan_event_tak_dikenal():
    e = {"t": "2026-10-25T03:04:05.000+00:00", "level": "info", "jenis": "agy_menunggu",
         "konteks": "255150/1.2 a.pdf", "model": "m", "detik_berjalan": 45.3}
    assert "masih menunggu agy 45 d" in format_baris(e)
    assert "255150/1.2 a.pdf" in format_baris(e)
    aneh = format_baris({"jenis": "baru_sekali", "x": 1})
    assert "baru_sekali" in aneh and "x=1" in aneh


def test_ringkasan_menghitung_tokens_dari_agy_selesai():
    # agy_runner memancarkan agy_selesai dengan kolom `tokens`
    j = Jejak()
    j.catat("agy_selesai", tokens=40, durasi_ms=10)
    assert j.ringkasan()["token"] == 40


# ---- nama berkas unik per run ----
def test_dua_jejak_di_detik_sama_mendapat_berkas_berbeda(tmp_path):
    FIXED = 1_761_350_400.0
    a = Jejak(tmp_path, jam=lambda: FIXED)
    b = Jejak(tmp_path, jam=lambda: FIXED)
    a.catat("satu")
    b.catat("dua")
    a.catat("tiga")
    assert a.path != b.path and a.path.exists() and b.path.exists()
    assert b.path.stem.endswith("-02")
    assert [e["jenis"] for e in baca_log(a.path)] == ["satu", "tiga"]
    assert [e["jenis"] for e in baca_log(b.path)] == ["dua"]
    c = Jejak(tmp_path, jam=lambda: FIXED)
    c.catat("x")
    assert c.path.stem.endswith("-03")


def test_path_tetap_none_bila_dir_gagal_dibuat_lalu_pulih(tmp_path):
    rintangan = tmp_path / "rintangan"
    rintangan.write_text("berkas, bukan folder")
    j = Jejak(rintangan / "log", jam=lambda: 1_761_350_400.0)
    j.catat("satu")
    assert j.path is None
    rintangan.unlink()
    j.catat("dua")
    assert j.path is not None and j.path.exists()
    assert [e["jenis"] for e in baca_log(j.path)] == ["dua"]


def test_agy_gagal_dan_butir_gagal_dihitung_satu_error():
    from menilai.jejak import ringkas_event
    pasangan = [{"level": "error", "jenis": "agy_gagal"}, {"level": "error", "jenis": "butir_gagal"}]
    assert ringkas_event(pasangan)["error"] == 1
    assert ringkas_event([{"level": "error", "jenis": "ingest_gagal"}])["error"] == 1


def test_format_baris_konsol():
    from menilai.jejak import format_baris
    assert "perintah doctor" in format_baris({"level": "info", "jenis": "konsol_mulai", "perintah": "doctor"})
    s = format_baris({"level": "info", "jenis": "konsol_keluaran", "pesan": "halo dunia"})
    assert s.endswith("halo dunia") and "pesan=" not in s


def test_batch_selesai_tanpa_ringkasan_tidak_mencetak_none():
    teks = format_baris({"t": "2026-10-26T10:00:00+00:00", "level": "info", "jenis": "batch_selesai",
                         "batch": 2, "ringkasan": None})
    assert "None" not in teks
    assert "batch 2" in teks
