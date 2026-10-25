import sqlite3
import threading

import pytest

from menilai.store import Store


@pytest.fixture
def st(tmp_path):
    return Store(tmp_path / "m.db")


def _butir(st, lap, bid, **kw):
    args = dict(rasio=0.5, skor_otomatis=5.0, confidence=0.9, feedback="f",
                bukti=["a"], flag=[], status="otomatis", kriteria=[{"k": 1}], tokens=10)
    args.update(kw)
    st.simpan_butir(lap, bid, **args)


def test_simpan_dan_baca_butir(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "123", "Ani", "a.pdf", "ok")
    _butir(st, lap, "1.1", bukti=["x", "y"], flag=["f1"])
    _butir(st, lap, "1.1", skor_otomatis=7.0, bukti=["z"])  # upsert
    rows = st.butir_laporan(lap)
    assert len(rows) == 1
    r = rows[0]
    assert r["butir_id"] == "1.1" and r["skor_otomatis"] == 7.0
    assert r["bukti"] == ["z"] and r["flag"] == [] and r["kriteria"] == [{"k": 1}]
    assert r["skor_akhir"] == 7.0
    assert st.batch_terakhir(2) == b and st.batch_terakhir(3) is None


def test_override_tidak_menimpa_skor_otomatis(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    st.set_override(lap, "1.1", 9.0, "baru", True)
    r = st.butir_laporan(lap)[0]
    assert r["skor_otomatis"] == 5.0 and r["skor_override"] == 9.0
    assert r["skor_akhir"] == 9.0 and r["feedback_override"] == "baru"
    with sqlite3.connect(st.path) as c:
        rows = c.execute("select skor_lama, skor_baru, waktu from override_log").fetchall()
    assert len(rows) == 1 and rows[0][1] == 9.0 and rows[0][2]


def test_nim_ganda_diberi_flag_bukan_menimpa(st):
    b = st.buat_batch(2, "m")
    l1 = st.simpan_laporan(b, "123", "A", "a.pdf", "ok")
    l2 = st.simpan_laporan(b, "123", "B", "b.pdf", "ok")
    l3 = st.simpan_laporan(b, "456", "C", "c.pdf", "ok")
    assert len({l1, l2, l3}) == 3
    rows = {r["file"]: r for r in st.laporan_batch(b)}
    assert "nim-ganda" in rows["a.pdf"]["flag"] and "nim-ganda" in rows["b.pdf"]["flag"]
    assert rows["c.pdf"]["flag"] == []
    # upsert by (batch, file) keeps id, no extra row
    assert st.simpan_laporan(b, "123", "A2", "a.pdf", "gagal-ingest", "rusak") == l1
    assert len(st.laporan_batch(b)) == 3
    r = {x["file"]: x for x in st.laporan_batch(b)}["a.pdf"]
    assert r["alasan"] == "rusak" and r["nama"] == "A2" and "nim-ganda" in r["flag"]


def test_antrean_review_hanya_butir_berflag_atau_menunggu(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    _butir(st, lap, "1.2", flag=["rendah"], status="perlu_dicek")
    _butir(st, lap, "1.3", status="menunggu", skor_otomatis=None, rasio=None)
    ids = sorted(r["butir_id"] for r in st.antrean_review(b))
    assert ids == ["1.2", "1.3"]
    assert st.antrean_review(b)[0]["laporan_id"] == lap


def test_thread_menulis_butir_berbeda(st):
    b = st.buat_batch(2, "m")
    laps = [st.simpan_laporan(b, str(i), "n", f"{i}.pdf", "ok") for i in range(8)]
    errs = []

    def kerja(lap):
        try:
            for j in range(20):
                _butir(st, lap, f"b{j}")
                st.set_override(lap, f"b{j}", 1.0, None, False)
        except Exception as e:  # pragma: no cover
            errs.append(e)

    ts = [threading.Thread(target=kerja, args=(l,)) for l in laps]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errs == []
    assert all(len(st.butir_laporan(l)) == 20 for l in laps)


def test_baca_tidak_menunggu_penulis(st):
    b = st.buat_batch(2, "m")
    st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    w = sqlite3.connect(st.path, isolation_level=None)
    try:
        w.execute("BEGIN IMMEDIATE")
        w.execute("INSERT INTO batch(modul, model, dibuat) VALUES (9,'x','t')")
        import time
        t0 = time.monotonic()
        assert len(st.laporan_batch(b)) == 1
        assert st.batch_terakhir(2) == b
        assert st.batch_terakhir(9) is None  # perubahan belum commit tidak terlihat
        assert time.monotonic() - t0 < 1.0
    finally:
        w.execute("ROLLBACK")
        w.close()


def test_simpan_butir_ulang_mempertahankan_override(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    st.set_override(lap, "1.1", 9.0, "fb", True)
    _butir(st, lap, "1.1", skor_otomatis=3.0)
    r = st.butir_laporan(lap)[0]
    assert r["skor_otomatis"] == 3.0 and r["skor_override"] == 9.0
    # skor otomatis berubah -> persetujuan dihapus (override tetap)
    assert r["feedback_override"] == "fb" and r["disetujui"] is False


def test_nim_none_tidak_diflag_ganda(st):
    b = st.buat_batch(2, "m")
    for f in ("a.pdf", "b.pdf", "c.pdf"):
        st.simpan_laporan(b, None, None, f, "gagal-ingest")
    assert all(r["flag"] == [] for r in st.laporan_batch(b))


def test_override_butir_hilang_keyerror(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    with pytest.raises(KeyError):
        st.set_override(lap, "nope", 1.0, None, False)


def test_override_none_tidak_mengubah(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    st.set_override(lap, "1.1", 8.0, "fb", False)
    st.set_override(lap, "1.1", None, None, False)
    r = st.butir_laporan(lap)[0]
    assert r["skor_override"] == 8.0 and r["feedback_override"] == "fb"


def test_antrean_exclude_disetujui_include_flag_status_otomatis(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1", flag=["x"], status="perlu_dicek")
    _butir(st, lap, "1.2", flag=["y"], status="otomatis")
    st.set_override(lap, "1.1", 2.0, None, True)
    assert [r["butir_id"] for r in st.antrean_review(b)] == ["1.2"]


def test_hapus_override_mengembalikan_ke_otomatis_dan_dicatat(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    st.set_override(lap, "1.1", 9.0, "baru", True)
    st.hapus_override(lap, "1.1")
    r = st.butir_laporan(lap)[0]
    assert r["skor_override"] is None and r["feedback_override"] is None
    assert r["disetujui"] is False and r["skor_akhir"] == 5.0 and r["skor_otomatis"] == 5.0
    with sqlite3.connect(st.path) as c:
        rows = c.execute("select skor_lama, skor_baru, disetujui from override_log order by id").fetchall()
    assert len(rows) == 2 and rows[1] == (9.0, None, 0)
    with pytest.raises(KeyError):
        st.hapus_override(lap, "tidak-ada")


def test_jawaban_disimpan_dan_dibaca(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    st.simpan_jawaban(lap, "1.1", "teks <b>", ["x/h001-g00.png"], True)
    st.simpan_jawaban(lap, "1.1", "teks2", [], True)  # upsert
    st.simpan_jawaban(lap, "1.2", "", [], False)
    j = st.jawaban_laporan(lap)
    assert j["1.1"] == {"teks": "teks2", "gambar": [], "terpetakan": True, "halaman": None}
    assert j["1.2"]["terpetakan"] is False
    assert st.get_laporan(lap)["nama"] == "A" and st.get_laporan(999) is None


def test_jawaban_menyimpan_halaman(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    st.simpan_jawaban(lap, "1.1", "t", [], True, halaman=3)
    st.simpan_jawaban(lap, "1.2", "t", [], True)
    j = st.jawaban_laporan(lap)
    assert j["1.1"]["halaman"] == 3 and j["1.2"]["halaman"] is None
    st.simpan_jawaban(lap, "1.1", "t", [], True, halaman=5)  # upsert
    assert st.jawaban_laporan(lap)["1.1"]["halaman"] == 5


def test_isi_halaman_jawaban_hanya_mengisi_null(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    st.simpan_jawaban(lap, "1.1", "t1", ["g.png"], True)
    st.simpan_jawaban(lap, "1.2", "t2", [], True, halaman=4)
    st.simpan_jawaban(lap, "1.3", "t3", [], False)
    st.isi_halaman_jawaban(lap, "1.1", 3)
    st.isi_halaman_jawaban(lap, "1.2", 9)      # tidak menimpa
    st.isi_halaman_jawaban(lap, "1.3", None)   # no-op
    st.isi_halaman_jawaban(lap, "zzz", 2)      # baris tak ada: tanpa error
    j = st.jawaban_laporan(lap)
    assert j["1.1"] == {"teks": "t1", "gambar": ["g.png"], "terpetakan": True, "halaman": 3}
    assert j["1.2"]["halaman"] == 4 and j["1.3"]["halaman"] is None and "zzz" not in j


def test_migrasi_menambah_kolom_halaman_pada_db_lama(tmp_path):
    p = tmp_path / "lama.db"
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE jawaban (laporan_id INTEGER NOT NULL, butir_id TEXT NOT NULL, "
                  "teks TEXT NOT NULL DEFAULT '', gambar TEXT NOT NULL DEFAULT '[]', "
                  "terpetakan INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (laporan_id, butir_id))")
        c.execute("INSERT INTO jawaban(laporan_id, butir_id, teks) VALUES (7, '1.1', 'lama')")
    st = Store(p)
    with sqlite3.connect(p) as c:
        assert "halaman" in {r[1] for r in c.execute("PRAGMA table_info(jawaban)")}
    j = st.jawaban_laporan(7)
    assert j["1.1"]["teks"] == "lama" and j["1.1"]["halaman"] is None
    Store(p)  # idempoten


def _log(st):
    with sqlite3.connect(st.path) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM override_log ORDER BY id")]


def test_skor_otomatis_berubah_menghapus_persetujuan_dan_dicatat(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1", skor_otomatis=5.0)
    st.set_override(lap, "1.1", 7.0, "manual", True)
    n = len(_log(st))
    _butir(st, lap, "1.1", skor_otomatis=5.0)  # sama: persetujuan tetap
    assert st.butir_laporan(lap)[0]["disetujui"] is True and len(_log(st)) == n
    _butir(st, lap, "1.1", skor_otomatis=3.0)
    r = st.butir_laporan(lap)[0]
    assert r["disetujui"] is False
    assert r["skor_override"] == 7.0 and r["feedback_override"] == "manual"
    log = _log(st)
    assert len(log) == n + 1 and log[-1]["disetujui"] == 0
    assert log[-1]["catatan"] == "auto score changed; approval cleared"


def test_skor_otomatis_berubah_tanpa_persetujuan_tidak_dicatat(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1", skor_otomatis=None, status="menunggu")
    _butir(st, lap, "1.1", skor_otomatis=4.0)
    assert _log(st) == []


def test_batch_menyimpan_folder_dan_migrasi_db_lama(tmp_path):
    p = tmp_path / "lama.db"
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE batch (id INTEGER PRIMARY KEY AUTOINCREMENT, modul INTEGER NOT NULL, "
                  "model TEXT NOT NULL, dibuat TEXT NOT NULL, status TEXT, pesan TEXT)")
        c.execute("CREATE TABLE override_log (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                  "laporan_id INTEGER NOT NULL, butir_id TEXT NOT NULL, skor_lama REAL, skor_baru REAL, "
                  "feedback_lama TEXT, feedback_baru TEXT, disetujui INTEGER NOT NULL, waktu TEXT NOT NULL)")
        c.execute("INSERT INTO batch(modul, model, dibuat) VALUES (2,'m','t')")
    st = Store(p)
    Store(p)
    assert st.get_batch(1)["folder"] is None
    b = st.buat_batch(3, "m", folder="/x/y")
    assert st.get_batch(b)["folder"] == "/x/y"
    assert st.get_batch(st.buat_batch(3, "m"))["folder"] is None


def test_batch_menyimpan_paksa_dan_migrasi_idempoten(tmp_path):
    p = tmp_path / "lama.db"
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE batch (id INTEGER PRIMARY KEY AUTOINCREMENT, modul INTEGER NOT NULL, "
                  "model TEXT NOT NULL, dibuat TEXT NOT NULL, status TEXT, pesan TEXT, folder TEXT)")
        c.execute("INSERT INTO batch(modul, model, dibuat) VALUES (2,'m','t')")
    st = Store(p)
    Store(p)
    assert not st.get_batch(1)["paksa"]
    b = st.buat_batch(3, "m", paksa=True)
    assert st.get_batch(b)["paksa"] == 1
    assert not st.get_batch(st.buat_batch(3, "m"))["paksa"]
    st.set_batch_paksa(1)
    assert st.get_batch(1)["paksa"] == 1


def test_store_menyimpan_log_path_batch(tmp_path):
    st = Store(tmp_path / "m.db")
    b = st.buat_batch(2, "m")
    assert st.get_batch(b)["log_path"] is None
    st.set_batch_log(b, "/x/log/grade-1.jsonl")
    assert st.get_batch(b)["log_path"] == "/x/log/grade-1.jsonl"


def test_log_path_migrasi_db_lama(tmp_path):
    p = tmp_path / "lama.db"
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE batch (id INTEGER PRIMARY KEY AUTOINCREMENT, modul INTEGER NOT NULL, "
                  "model TEXT NOT NULL, dibuat TEXT NOT NULL, status TEXT, pesan TEXT)")
        c.execute("INSERT INTO batch(modul, model, dibuat) VALUES (2,'m','t')")
    st = Store(p)
    Store(p)  # idempoten
    assert st.get_batch(1)["log_path"] is None
    st.set_batch_log(1, "/x/y.jsonl")
    assert st.get_batch(1)["log_path"] == "/x/y.jsonl"
