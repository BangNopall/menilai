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


# ---- Task 18: setujui massal, riwayat, urungkan ----
def _batch_massal(st):
    b = st.buat_batch(2, "m")
    l1 = st.simpan_laporan(b, "1", "A", "a.pdf", "dinilai")
    l2 = st.simpan_laporan(b, "2", "B", "b.pdf", "dinilai")
    _butir(st, l1, "1.1", status="perlu_dicek", confidence=0.8)             # layak
    _butir(st, l1, "1.2", status="perlu_dicek", confidence=0.5)             # di bawah ambang
    _butir(st, l1, "1.3", status="otomatis", confidence=0.95)               # bukan perlu_dicek
    _butir(st, l2, "1.1", status="perlu_dicek", confidence=0.9)             # layak (laporan lain)
    _butir(st, l2, "1.2", status="perlu_dicek", confidence=0.9, flag=["mirip-tinggi"])
    _butir(st, l2, "1.3", status="perlu_dicek", confidence=0.9, flag=["placeholder"])
    _butir(st, l2, "1.4", status="perlu_dicek", confidence=0.9, flag=["konflik-heuristik"])
    _butir(st, l2, "1.5", status="perlu_dicek", confidence=0.9, flag=["tanpa-screenshot"])
    _butir(st, l2, "1.6", status="menunggu", confidence=None, skor_otomatis=None, rasio=None)
    return b, l1, l2


def _disetujui(st, lap):
    return {r["butir_id"] for r in st.butir_laporan(lap) if r["disetujui"]}


def test_setujui_massal_hanya_di_atas_ambang(st):
    b, l1, l2 = _batch_massal(st)
    assert st.setujui_massal(b, 0.7) == 2
    assert _disetujui(st, l1) == {"1.1"} and _disetujui(st, l2) == {"1.1"}
    # ambang persis sama dihitung; yang sudah disetujui tidak dihitung lagi
    assert st.setujui_massal(b, 0.5) == 1
    assert _disetujui(st, l1) == {"1.1", "1.2"}
    assert st.setujui_massal(b, 0.5) == 0


def test_setujui_massal_melewati_butir_berflag_mirip(st):
    b, l1, l2 = _batch_massal(st)
    st.setujui_massal(b, 0.0)
    assert _disetujui(st, l2) == {"1.1"}  # mirip-tinggi, placeholder, konflik-heuristik, tanpa-screenshot, tanpa skor: lewat
    for f in ("tidak-terpetakan", "agy-gagal", "segmentasi-agy"):
        _butir(st, l1, "9." + f, status="perlu_dicek", confidence=0.99, flag=[f])
    assert st.setujui_massal(b, 0.0, hanya_hitung=True) == 0


def test_setujui_massal_membatasi_laporan_dan_menghormati_skor_override(st):
    b, l1, l2 = _batch_massal(st)
    assert st.setujui_massal(b, 0.7, laporan_id=l2) == 1
    assert _disetujui(st, l1) == set()
    # butir menunggu tanpa skor_akhir baru layak setelah punya skor override
    _butir(st, l1, "2.1", status="perlu_dicek", confidence=0.9, skor_otomatis=None, rasio=None)
    assert st.setujui_massal(b, 0.7, hanya_hitung=True) == 1  # hanya 1.1 l1
    st.set_override(l1, "2.1", 3.0, None, False)
    assert st.setujui_massal(b, 0.7, hanya_hitung=True) == 2


def test_pratinjau_tidak_mengubah_data(st):
    b, l1, l2 = _batch_massal(st)
    sebelum_log = len(_log(st))
    assert st.setujui_massal(b, 0.7, hanya_hitung=True) == 2
    assert _disetujui(st, l1) == set() and _disetujui(st, l2) == set()
    assert len(_log(st)) == sebelum_log


def test_setujui_massal_tercatat_di_riwayat(st):
    b, l1, l2 = _batch_massal(st)
    st.set_override(l1, "1.1", 4.0, None, False)
    st.setujui_massal(b, 0.7)
    h = st.riwayat_butir(l1, "1.1")
    assert [e["catatan"] for e in h] == ["setujui-massal", None]  # terbaru dulu
    assert h[0]["skor_lama"] == 4.0 and h[0]["skor_baru"] == 4.0 and h[0]["disetujui"] == 1
    assert h[0]["waktu"] and h[0]["butir_id"] == "1.1"
    assert st.riwayat_butir(l1, "1.2") == []


def test_setujui_massal_satu_transaksi_gagal_berarti_tidak_ada_yang_disetujui(st, monkeypatch):
    b, l1, l2 = _batch_massal(st)
    import menilai.store as modul
    asli = modul._now
    n = {"i": 0}

    def rusak():
        n["i"] += 1
        if n["i"] == 2:
            raise RuntimeError("gagal di tengah")
        return asli()
    monkeypatch.setattr(modul, "_now", rusak)
    with pytest.raises(RuntimeError):
        st.setujui_massal(b, 0.7)
    monkeypatch.setattr(modul, "_now", asli)
    assert _disetujui(st, l1) == set() and _disetujui(st, l2) == set() and _log(st) == []


def test_urungkan_setujui_massal_mengembalikan_belum_disetujui(st):
    b, l1, l2 = _batch_massal(st)
    st.setujui_massal(b, 0.7)
    assert st.urungkan(l1, "1.1") is True
    r = next(x for x in st.butir_laporan(l1) if x["butir_id"] == "1.1")
    assert r["disetujui"] is False and r["skor_override"] is None and r["status"] == "perlu_dicek"
    assert st.urungkan(l1, "1.1") is False  # tidak ada lagi yang bisa dibatalkan
    assert st.riwayat_butir(l1, "1.1")[0]["catatan"] == "urungkan"


def test_urungkan_mengembalikan_skor_override_sebelumnya(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    st.set_override(lap, "1.1", 5.0, "fb5", True)
    st.set_override(lap, "1.1", 7.0, "fb7", True)

    def kini():
        r = st.butir_laporan(lap)[0]
        return r["skor_override"], r["feedback_override"], r["disetujui"]
    assert st.urungkan(lap, "1.1") is True and kini() == (5.0, "fb5", True)
    assert st.urungkan(lap, "1.1") is True and kini() == (None, None, False)
    assert st.urungkan(lap, "1.1") is False
    assert st.butir_laporan(lap)[0]["skor_akhir"] == 5.0  # skor otomatis
    # entri urungkan tidak dibatalkan lagi (tanpa putaran): riwayat tetap append-only
    assert [e["catatan"] for e in st.riwayat_butir(lap, "1.1")] == ["urungkan", "urungkan", None, None]


def test_urungkan_setelah_aksi_baru_membatalkan_aksi_baru(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    st.set_override(lap, "1.1", 5.0, None, False)
    st.set_override(lap, "1.1", 7.0, None, False)
    st.urungkan(lap, "1.1")          # -> 5
    st.set_override(lap, "1.1", 9.0, None, False)
    assert st.urungkan(lap, "1.1") is True
    assert st.butir_laporan(lap)[0]["skor_override"] == 5.0
    assert st.urungkan(lap, "1.1") is True
    assert st.butir_laporan(lap)[0]["skor_override"] is None


def test_urungkan_reset_mengembalikan_override(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    st.set_override(lap, "1.1", 7.0, "x", True)
    st.hapus_override(lap, "1.1")
    assert st.urungkan(lap, "1.1") is True
    r = st.butir_laporan(lap)[0]
    assert (r["skor_override"], r["feedback_override"], r["disetujui"]) == (7.0, "x", True)


def test_urungkan_tanpa_riwayat_false(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1")
    assert st.urungkan(lap, "1.1") is False
    assert st.urungkan(lap, "tidak-ada") is False
    assert st.urungkan(10**30, "1.1") is False
    assert st.riwayat_butir(10**30, "1.1") == []


def test_urungkan_tidak_membatalkan_pencabutan_persetujuan_otomatis(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1", skor_otomatis=5.0)
    st.set_override(lap, "1.1", 7.0, None, True)
    _butir(st, lap, "1.1", skor_otomatis=3.0)  # persetujuan dicabut sistem
    assert st.urungkan(lap, "1.1") is False     # jangan menghidupkan persetujuan atas skor otomatis lain
    assert st.butir_laporan(lap)[0]["disetujui"] is False


def test_migrasi_override_log_lama_tanpa_kolom_disetujui_lama(tmp_path):
    p = tmp_path / "lama.db"
    with sqlite3.connect(p) as c:
        c.executescript("""CREATE TABLE override_log (id INTEGER PRIMARY KEY AUTOINCREMENT,
            laporan_id INTEGER NOT NULL, butir_id TEXT NOT NULL, skor_lama REAL, skor_baru REAL,
            feedback_lama TEXT, feedback_baru TEXT, disetujui INTEGER NOT NULL, waktu TEXT NOT NULL);""")
    st = Store(p)
    st2 = Store(p)  # idempoten
    b = st2.buat_batch(2, "m")
    lap = st2.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st2, lap, "1.1")
    st2.set_override(lap, "1.1", 7.0, None, True)
    assert st.urungkan(lap, "1.1") is True


# ---- Fix ronde 1: urungkan tidak boleh menyetujui skor otomatis yang belum ditinjau ----
def _siap_otomatis(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "1", "A", "a.pdf", "ok")
    _butir(st, lap, "1.1", status="perlu_dicek", skor_otomatis=5.0, confidence=0.9)
    return b, lap


def test_urungkan_tidak_menyetujui_skor_otomatis_baru_setelah_massal_dicabut(st):
    b, lap = _siap_otomatis(st)
    st.setujui_massal(b, 0.5)
    st.set_override(lap, "1.1", None, None, False)       # cabut persetujuan
    _butir(st, lap, "1.1", status="perlu_dicek", skor_otomatis=1.0, confidence=0.9)  # nilai ulang
    assert st.urungkan(lap, "1.1") is False
    r = st.butir_laporan(lap)[0]
    assert r["skor_otomatis"] == 1.0 and r["disetujui"] is False


def test_urungkan_tidak_menyetujui_skor_otomatis_baru_setelah_reset(st):
    b, lap = _siap_otomatis(st)
    st.set_override(lap, "1.1", None, None, True)        # terima skor otomatis 5
    st.hapus_override(lap, "1.1")
    _butir(st, lap, "1.1", status="perlu_dicek", skor_otomatis=2.0, confidence=0.9)
    assert st.urungkan(lap, "1.1") is False
    assert st.butir_laporan(lap)[0]["disetujui"] is False


def test_urungkan_boleh_bila_skor_otomatis_tetap(st):
    b, lap = _siap_otomatis(st)
    st.set_override(lap, "1.1", None, None, True)
    st.hapus_override(lap, "1.1")
    _butir(st, lap, "1.1", status="perlu_dicek", skor_otomatis=5.0, confidence=0.9)  # skor sama
    assert st.urungkan(lap, "1.1") is True
    assert st.butir_laporan(lap)[0]["disetujui"] is True


def test_urungkan_baris_lama_tanpa_snapshot_konservatif(st):
    b, lap = _siap_otomatis(st)
    st.set_override(lap, "1.1", None, None, True)
    st.hapus_override(lap, "1.1")
    with sqlite3.connect(st.path) as c:  # jadikan baris-baris itu seperti data lama
        c.execute("UPDATE override_log SET skor_otomatis_lama=NULL, disetujui_lama=NULL")
    assert st.urungkan(lap, "1.1") is True            # urungkan reset: kembali ke override None
    r = st.butir_laporan(lap)[0]
    assert r["disetujui"] is False and r["skor_override"] is None  # tidak menyetujui skor otomatis


def test_urungkan_baris_lama_override_manual_tetap_dipulihkan(st):
    b, lap = _siap_otomatis(st)
    st.set_override(lap, "1.1", 7.0, None, True)
    st.hapus_override(lap, "1.1")
    with sqlite3.connect(st.path) as c:
        c.execute("UPDATE override_log SET skor_otomatis_lama=NULL")
    assert st.urungkan(lap, "1.1") is True
    r = st.butir_laporan(lap)[0]
    assert r["skor_override"] == 7.0 and r["disetujui"] is True


# ---- Task 19: pasangan paling mirip per butir ----
def test_simpan_butir_menyimpan_pasangan_mirip_dan_pemanggil_lama_tetap_jalan(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "111", "Ani", "a.pdf", "dinilai")
    st.simpan_butir(lap, "t1", 0.5, 4.0, 0.9, "f", [], [], "otomatis", [], 1)  # posisi lama
    r = st.butir_laporan(lap)[0]
    assert r["mirip_dengan"] is None and r["mirip_skor"] is None
    _butir(st, lap, "t2", flag=["mirip-tinggi"], mirip_dengan="222", mirip_skor=0.91)
    r2 = next(x for x in st.butir_laporan(lap) if x["butir_id"] == "t2")
    assert r2["mirip_dengan"] == "222" and r2["mirip_skor"] == pytest.approx(0.91)


def test_db_lama_mendapat_kolom_mirip(tmp_path):
    p = tmp_path / "lama.db"
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE butir_nilai (laporan_id INTEGER NOT NULL, butir_id TEXT NOT NULL, "
                  "rasio_agy REAL, skor_otomatis REAL, skor_override REAL, feedback TEXT, feedback_override TEXT, "
                  "confidence REAL, bukti TEXT NOT NULL DEFAULT '[]', flag TEXT NOT NULL DEFAULT '[]', "
                  "kriteria TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL, tokens INTEGER NOT NULL DEFAULT 0, "
                  "disetujui INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (laporan_id, butir_id))")
    Store(p)
    with sqlite3.connect(p) as c:
        kol = {r[1] for r in c.execute("PRAGMA table_info(butir_nilai)")}
    assert {"mirip_dengan", "mirip_skor"} <= kol


def test_isi_mirip_hanya_mengisi_null_tanpa_menyentuh_skor(st):
    b = st.buat_batch(2, "m")
    lap = st.simpan_laporan(b, "111", "Ani", "a.pdf", "dinilai")
    _butir(st, lap, "t1")
    _butir(st, lap, "t2", mirip_dengan="333", mirip_skor=0.5)
    st.set_override(lap, "t1", 2.0, None, True)
    st.isi_mirip(lap, "t1", "222", 0.9)
    st.isi_mirip(lap, "t2", "222", 0.9)       # tidak menimpa
    st.isi_mirip(lap, "zzz", "222", 0.9)      # baris tak ada: tanpa error
    r = {x["butir_id"]: x for x in st.butir_laporan(lap)}
    assert (r["t1"]["mirip_dengan"], r["t1"]["mirip_skor"]) == ("222", 0.9)
    assert r["t1"]["skor_override"] == 2.0 and r["t1"]["disetujui"] and r["t1"]["skor_otomatis"] == 5.0
    assert r["t2"]["mirip_dengan"] == "333"


def test_cari_laporan_parameter_dan_wildcard_di_escape(st):
    b = st.buat_batch(2, "m")
    st.simpan_laporan(b, "255150301111009", "Ani Pertama", "a_b.pdf", "dinilai")
    st.simpan_laporan(b, "255150301111010", "Budi 100%", "cd.pdf", "dinilai")
    assert [r["file"] for r in st.cari_laporan("_", 20)] == ["a_b.pdf"]
    assert [r["file"] for r in st.cari_laporan("%", 20)] == ["cd.pdf"]
    assert [r["nama"] for r in st.cari_laporan("ani", 20)] == ["Ani Pertama"]
    assert len(st.cari_laporan("2551", 1)) == 1
    assert st.cari_laporan("1111010", 20)[0]["modul"] == 2


def test_id_raksasa_tidak_melempar_overflow(st):
    besar = 2**64
    assert st.get_job(besar) is None
    assert st.butir_laporan(besar) == [] and st.jawaban_laporan(besar) == {}
    assert st.laporan_batch(besar) == [] and st.antrean_review(besar) == []
