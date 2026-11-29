import csv
import io
import os
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai, HasilAgy, HasilKriteria
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app, uvicorn_args

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Menilai": "1"}  # POST /batch memulai job: wajib header (Task 6)


@pytest.fixture
def rubrics():
    return muat_semua(ROOT / "rubrics")


def _butir(st, lap, bid, skor, status="otomatis", flag=(), **kw):
    args = dict(rasio=0.5, skor_otomatis=skor, confidence=0.9, feedback=f"fb-{bid}",
                bukti=["bukti-satu"], flag=list(flag), status=status,
                kriteria=[{"id": "k1", "terpenuhi": True, "catatan": "ok-catatan"},
                          {"id": "k2", "terpenuhi": False, "catatan": "kurang-catatan"}], tokens=1)
    args.update(kw)
    st.simpan_butir(lap, bid, **args)


@pytest.fixture
def ctx(tmp_path, rubrics):
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    ids = [b.id for b in rubrics[2].semua_butir()]
    b1, b2 = ids[0], ids[1]
    bid = st.buat_batch(2, "model-x")
    la = st.simpan_laporan(bid, "111", "Ani Pertama", "ani.pdf", "dinilai")
    lb = st.simpan_laporan(bid, "222", "Budi Kedua", "budi.pdf", "dinilai")
    lc = st.simpan_laporan(bid, None, None, "rusak.pdf", "gagal-ingest", "PDF terenkripsi")
    ld = st.simpan_laporan(bid, "444", "Dedi", "salah.pdf", "modul-berbeda", "terdeteksi 5, diminta 2")
    le = st.simpan_laporan(bid, "555", "Eka", "eka.pdf", "sebagian", "agy kuota habis")
    _butir(st, la, b1, 4.0)
    _butir(st, la, b2, 6.0, status="perlu_dicek", flag=["mirip-tinggi"])
    _butir(st, lb, b1, 5.0)
    _butir(st, lb, b2, 10.0)
    _butir(st, le, b1, None, status="menunggu", rasio=None, confidence=None)
    (kerja / "x").mkdir()
    (kerja / "x" / "h1.png").write_bytes(b"\x89PNG fake")
    st.simpan_jawaban(la, b1, "jawaban <script>alert(1)</script>", ["x/h1.png"], True)
    st.simpan_jawaban(la, b2, "isi dua", [], True)
    app = create_app(st, rubrics, kerja, lambda m: FakePenilai({}))
    return dict(st=st, kerja=kerja, client=TestClient(app, base_url="http://localhost"), bid=bid, la=la, lb=lb, lc=lc, ld=ld,
                le=le, b1=b1, b2=b2, rubrics=rubrics, tmp=tmp_path)


def test_tabel_menampilkan_baris_per_mahasiswa(ctx):
    r = ctx["client"].get(f"/batch/{ctx['bid']}")
    assert r.status_code == 200
    for n in ("111", "222", "rusak.pdf", "555"):
        assert n in r.text
    assert "Budi Kedua" in r.text
    assert r.text.count("data-baris") == 5
    assert "st-perlu_dicek" in r.text and "st-otomatis" in r.text and "st-menunggu" in r.text


def test_tabel_menampilkan_status_laporan_dan_alasan(ctx):
    t = ctx["client"].get(f"/batch/{ctx['bid']}").text
    for s in ("Status laporan: gagal dibaca", "Status laporan: modul berbeda", "Status laporan: sebagian",
              "PDF terenkripsi", "agy kuota habis"):
        assert s in t


def test_filter_perlu_dicek_saja(ctx):
    t = ctx["client"].get(f"/batch/{ctx['bid']}?perlu_dicek=1").text
    assert "Ani Pertama" in t and "Eka" in t   # Eka: butir menunggu
    assert "Budi Kedua" not in t and "rusak.pdf" not in t


def test_filter_masalah_menampilkan_status_laporan(ctx):
    t = ctx["client"].get(f"/batch/{ctx['bid']}?masalah=1").text
    assert "rusak.pdf" in t and "Dedi" in t and "Eka" in t
    assert "Budi Kedua" not in t and "Ani Pertama" not in t


def test_nim_ganda_masuk_filter_masalah(ctx):
    st = ctx["st"]
    st.simpan_laporan(ctx["bid"], "222", "Budi Dua", "budi2.pdf", "dinilai")
    t = ctx["client"].get(f"/batch/{ctx['bid']}?masalah=1").text
    assert "nim-ganda" in t and "Budi Kedua" in t and "Budi Dua" in t


def test_urut_kemiripan_menaruh_mirip_tinggi_dulu(ctx):
    t = ctx["client"].get(f"/batch/{ctx['bid']}?urut=kemiripan").text
    assert t.index("Ani Pertama") < t.index("Budi Kedua")
    st = ctx["st"]
    _butir(st, ctx["lb"], ctx["b1"], 5.0, flag=["mirip-tinggi"])
    # tanpa urut, Ani tetap dulu; dengan urut dua-duanya mirip, urutan stabil
    t2 = ctx["client"].get(f"/batch/{ctx['bid']}?urut=kemiripan").text
    assert t2.index("Ani Pertama") < t2.index("Budi Kedua") < t2.index("rusak.pdf")


def test_urut_kemiripan_memajukan_laporan_bermirip(ctx):
    st = ctx["st"]
    _butir(st, ctx["lb"], ctx["b1"], 5.0, flag=["mirip-tinggi"])
    # Ani tidak mirip lagi
    _butir(st, ctx["la"], ctx["b2"], 6.0, status="perlu_dicek", flag=[])
    t = ctx["client"].get(f"/batch/{ctx['bid']}?urut=kemiripan").text
    assert t.index("Budi Kedua") < t.index("Ani Pertama")


def test_batch_tidak_ada_404(ctx):
    assert ctx["client"].get("/batch/999").status_code == 404
    assert ctx["client"].get("/laporan/999").status_code == 404


def test_detail_menampilkan_kriteria_bukti_dan_flag(ctx):
    t = ctx["client"].get(f"/laporan/{ctx['la']}").text
    for s in ("ok-catatan", "kurang-catatan", "bukti-satu", "mirip-tinggi", "fb-" + ctx["b2"],
              "terpenuhi", "0.5", "/gambar/x/h1.png", "isi dua"):
        assert s in t


def test_detail_laporan_bermasalah_menampilkan_alasan(ctx):
    t = ctx["client"].get(f"/laporan/{ctx['lc']}").text
    assert "Status laporan: gagal dibaca" in t and "PDF terenkripsi" in t


def test_override_menyimpan_tanpa_menghapus_skor_otomatis(ctx):
    c = ctx["client"]
    r = c.post(f"/laporan/{ctx['la']}/butir/{ctx['b2']}",
               data={"skor": "7,5", "feedback": "revisi", "disetujui": "on"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(f"/laporan/{ctx['la']}")
    row = {b["butir_id"]: b for b in ctx["st"].butir_laporan(ctx["la"])}[ctx["b2"]]
    assert row["skor_override"] == 7.5 and row["skor_otomatis"] == 6.0 and row["skor_akhir"] == 7.5
    assert row["feedback_override"] == "revisi" and row["disetujui"] is True


def test_override_tanpa_ubah_feedback_tidak_menyimpan_feedback_otomatis(ctx):
    c = ctx["client"]
    c.post(f"/laporan/{ctx['la']}/butir/{ctx['b2']}",
           data={"skor": "", "feedback": "fb-" + ctx["b2"], "disetujui": "on"})
    row = {b["butir_id"]: b for b in ctx["st"].butir_laporan(ctx["la"])}[ctx["b2"]]
    assert row["feedback_override"] is None and row["skor_override"] is None and row["disetujui"]


def test_reset_kembali_ke_otomatis(ctx):
    c = ctx["client"]
    c.post(f"/laporan/{ctx['la']}/butir/{ctx['b2']}", data={"skor": "9", "disetujui": "on"})
    r = c.post(f"/laporan/{ctx['la']}/butir/{ctx['b2']}/reset", follow_redirects=False)
    assert r.status_code == 303
    row = {b["butir_id"]: b for b in ctx["st"].butir_laporan(ctx["la"])}[ctx["b2"]]
    assert row["skor_override"] is None and row["skor_akhir"] == 6.0 and not row["disetujui"]


@pytest.mark.parametrize("skor", ["abc", "-1", "9999", "nan", "inf"])
def test_override_skor_tidak_valid_400(ctx, skor):
    r = ctx["client"].post(f"/laporan/{ctx['la']}/butir/{ctx['b2']}", data={"skor": skor})
    assert r.status_code == 400
    row = {b["butir_id"]: b for b in ctx["st"].butir_laporan(ctx["la"])}[ctx["b2"]]
    assert row["skor_override"] is None


def test_override_butir_tidak_ada_404(ctx):
    assert ctx["client"].post(f"/laporan/{ctx['la']}/butir/zzz", data={"skor": "1"}).status_code == 404


def test_rubrik_menandai_bobot_default(ctx, tmp_path, rubrics):
    teks = (ROOT / "rubrics" / "modul02.yaml").read_text().replace("sumber_bobot: rapat", "sumber_bobot: default")
    d = tmp_path / "rb"
    d.mkdir()
    (d / "modul02.yaml").write_text(teks)
    app = create_app(ctx["st"], muat_semua(d), ctx["kerja"], lambda m: None)
    t = TestClient(app, base_url="http://localhost").get("/rubrik").text
    assert "belum disahkan rapat" in t
    # rubrics/ asli kini memuat modul 1 dan 6 (default), jadi pembanding negatif
    # memakai direktori berisi rubrik rapat saja.
    d_rapat = tmp_path / "rb_rapat"
    d_rapat.mkdir()
    (d_rapat / "modul02.yaml").write_text((ROOT / "rubrics" / "modul02.yaml").read_text())
    app_rapat = create_app(ctx["st"], muat_semua(d_rapat), ctx["kerja"], lambda m: None)
    t_rapat = TestClient(app_rapat, base_url="http://localhost").get("/rubrik").text
    assert "belum disahkan rapat" not in t_rapat


def test_export_csv_memakai_override(ctx):
    c = ctx["client"]
    c.post(f"/laporan/{ctx['lb']}/butir/{ctx['b1']}", data={"skor": "1.5", "disetujui": "on"})
    r = c.get(f"/batch/{ctx['bid']}/export.csv")
    assert r.status_code == 200 and "csv" in r.headers["content-type"]
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    budi = next(x for x in rows if x["nim"] == "222")
    assert float(budi[ctx["b1"]]) == 1.5


def test_export_xlsx(ctx):
    r = ctx["client"].get(f"/batch/{ctx['bid']}/export.xlsx")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert ctx["client"].get("/batch/999/export.csv").status_code == 404


def test_upload_modul_tidak_dikenal_ditolak_400(ctx):
    r = ctx["client"].post("/batch", headers=H, data={"modul": "99", "model": "m", "jobs": "1"},
                           files=[("files", ("a.pdf", b"%PDF-1.4", "application/pdf"))])
    assert r.status_code == 400
    assert not (ctx["kerja"].parent / "uploads").exists()


def test_upload_tanpa_file_valid_400(ctx):
    r = ctx["client"].post("/batch", headers=H, data={"modul": "2", "model": "m", "jobs": "1"},
                           files=[("files", ("a.exe", b"x", "application/octet-stream"))])
    assert r.status_code == 400


def _pdf(modul=2):
    doc = pymupdf.open()
    pg = doc.new_page()
    pg.insert_text((72, 100), f"Laporan Praktikum Modul {modul}", fontsize=14)
    pg.insert_text((72, 140), "255150301111009", fontsize=12)
    pg.insert_text((72, 160), "Budi Test", fontsize=12)
    return doc.tobytes()


def test_upload_menjalankan_batch_dan_progress(ctx, rubrics):
    ids = [b.id for b in rubrics[2].semua_butir()]
    fake = FakePenilai({i: HasilAgy([], ["b"], 0.9, "f", 1) for i in ids})
    fake.model = "fake-m"
    app = create_app(ctx["st"], rubrics, ctx["kerja"], lambda m: fake)
    c = TestClient(app, base_url="http://localhost")
    r = c.post("/batch", headers=H, data={"modul": "2", "model": "fake-m", "jobs": "2"},
               files=[("files", ("../../evil/lap.pdf", _pdf(), "application/pdf"))],
               follow_redirects=False)
    assert r.status_code == 303
    loc = r.headers["location"]
    bid = int(loc.rsplit("/", 1)[1])
    with c.stream("GET", f"/batch/{bid}/progress") as s:
        assert s.headers["content-type"].startswith("text/event-stream")
        body = "".join(s.iter_text())
    assert "selesai" in body and '"done"' in body
    ups = list((ctx["kerja"].parent / "uploads").glob("*/*"))
    assert [p.name for p in ups] == ["lap.pdf"]
    assert any(l["file"] == "lap.pdf" for l in ctx["st"].laporan_batch(bid))


def test_upload_ditolak_400_bila_pemeriksaan_agy_gagal(ctx, rubrics):
    from menilai.penilai import AgyKonfigurasiError

    class Tolak(FakePenilai):
        def cek_konfigurasi(self):
            raise AgyKonfigurasiError("--model x conflicts with --effort=medium")

    app = create_app(ctx["st"], rubrics, ctx["kerja"], lambda m: Tolak({}))
    c = TestClient(app, base_url="http://localhost")
    n = len(ctx["st"].daftar_batch())
    r = c.post("/batch", headers=H, data={"modul": "2", "model": "m", "jobs": "1"},
               files=[("files", ("a.pdf", _pdf(), "application/pdf"))])
    assert r.status_code == 400 and "conflicts with --effort=medium" in r.text
    assert len(ctx["st"].daftar_batch()) == n  # tidak ada batch/folder unggahan yang dibuat
    assert not (ctx["kerja"].parent / "uploads").exists()


def test_progress_melaporkan_gagal_bila_thread_error(ctx, rubrics):
    def factory(m):
        raise RuntimeError("boom-penilai")
    app = create_app(ctx["st"], rubrics, ctx["kerja"], factory)
    c = TestClient(app, base_url="http://localhost")
    r = c.post("/batch", headers=H, data={"modul": "2", "model": "m", "jobs": "1"},
               files=[("files", ("a.pdf", _pdf(), "application/pdf"))], follow_redirects=False)
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    with c.stream("GET", f"/batch/{bid}/progress") as s:
        body = "".join(s.iter_text())
    assert "gagal" in body and "boom-penilai" in body


def test_serve_bind_localhost():
    assert uvicorn_args(8123) == {"host": "127.0.0.1", "port": 8123}


def test_isi_laporan_di_html_di_escape(ctx):
    c = ctx["client"]
    ctx["st"].simpan_laporan(ctx["bid"], "666", "<script>alert(9)</script>", "x.pdf", "dinilai",
                             "alasan <img src=x onerror=1>")
    for url in (f"/batch/{ctx['bid']}", f"/laporan/{ctx['la']}"):
        t = c.get(url).text
        assert "<script>alert" not in t and "<img src=x" not in t
    assert "&lt;script&gt;alert(1)" in c.get(f"/laporan/{ctx['la']}").text
    assert "&lt;script&gt;alert(9)" in c.get(f"/batch/{ctx['bid']}").text


def test_gambar_dari_kerja_dilayani(ctx):
    r = ctx["client"].get("/gambar/x/h1.png")
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")


def test_gambar_menolak_keluar_dari_kerja(ctx):
    secret = ctx["kerja"].parent / "rahasia.png"
    secret.write_bytes(b"secret")
    c = ctx["client"]
    for url in ("/gambar/%2e%2e/rahasia.png", "/gambar/x/%2e%2e/%2e%2e/rahasia.png",
                "/gambar/..%2Frahasia.png", "/gambar/nope.png", "/gambar/x", "/gambar/%00.png"):
        assert c.get(url).status_code == 404, url
    link = ctx["kerja"] / "x" / "link.png"
    os.symlink(secret, link)
    assert c.get("/gambar/x/link.png").status_code == 404
    assert c.get(f"/gambar/{secret}").status_code == 404


def test_gambar_hanya_ekstensi_gambar(ctx):
    (ctx["kerja"] / "x" / "a.txt").write_text("hi")
    assert ctx["client"].get("/gambar/x/a.txt").status_code == 404


def test_post_lintas_origin_ditolak_403(ctx):
    c = ctx["client"]
    url = f"/laporan/{ctx['la']}/butir/{ctx['b2']}"
    r = c.post(url, data={"skor": "9"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    r = c.post(url + "/reset", headers={"Origin": "null"})
    assert r.status_code == 403
    r = c.post("/batch", data={"modul": "2"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    row = {b["butir_id"]: b for b in ctx["st"].butir_laporan(ctx["la"])}[ctx["b2"]]
    assert row["skor_override"] is None
    ok = c.post(url, data={"skor": "9"}, headers={"Origin": "http://localhost"}, follow_redirects=False)
    assert ok.status_code == 303


def test_beranda_menampilkan_form_dan_batch(ctx):
    t = ctx["client"].get("/").text
    assert "Modul 2" in t and "Modul 5" in t and f"/batch/{ctx['bid']}" in t
    assert 'enctype="multipart/form-data"' in t


# ---- fix round 1 ----
def test_host_asing_ditolak_400(ctx):
    c, la = ctx["client"], ctx["la"]
    for url in ("/", f"/laporan/{la}", "/gambar/x/h1.png", f"/batch/{ctx['bid']}/export.csv",
                f"/batch/{ctx['bid']}", "/static/app.js", "/rubrik"):
        assert c.get(url, headers={"Host": "evil.com"}).status_code == 400, url
        assert c.get(url, headers={"Host": "evil.com:8000"}).status_code == 400, url
    assert c.get("/", headers={"Host": "localhost.evil.com"}).status_code == 400
    assert c.get("/", headers={"Host": "127.0.0.1.evil.com"}).status_code == 400


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:9999", "[::1]:8000", "[::1]", "localhost"])
def test_host_loopback_diterima(ctx, host):
    assert ctx["client"].get("/", headers={"Host": host}).status_code == 200


def test_post_host_dan_origin_sama_asing_ditolak(ctx):
    url = f"/laporan/{ctx['la']}/butir/{ctx['b2']}"
    r = ctx["client"].post(url, data={"skor": "9"},
                           headers={"Host": "evil.com", "Origin": "http://evil.com"})
    assert r.status_code == 400
    row = {b["butir_id"]: b for b in ctx["st"].butir_laporan(ctx["la"])}[ctx["b2"]]
    assert row["skor_override"] is None


def test_total_tidak_parsial(ctx):
    t = ctx["client"].get(f"/batch/{ctx['bid']}").text
    # Eka (sebagian, semua butir menunggu/absen) dan Ani/Budi (butir lain absen) -> belum lengkap
    assert t.count(">belum lengkap<") == 5
    assert ">0.0<" not in t
    st, bid = ctx["st"], ctx["bid"]
    lap = st.simpan_laporan(bid, "777", "Lengkap Penuh", "l.pdf", "dinilai")
    for b in ctx["rubrics"][2].semua_butir():
        _butir(st, lap, b.id, 1.0)
    t = ctx["client"].get(f"/batch/{bid}").text
    assert f'class="total">{len(ctx["rubrics"][2].semua_butir()):.1f}<' in t


def test_model_diawali_minus_ditolak(ctx):
    r = ctx["client"].post("/batch", headers=H, data={"modul": "2", "model": "-x", "jobs": "1"},
                           files=[("files", ("a.pdf", b"%PDF-1.4", "application/pdf"))])
    assert r.status_code == 400


def test_detail_jawaban_belum_tersimpan_vs_tidak_terpetakan(ctx):
    st = ctx["st"]
    ids = [b.id for b in ctx["rubrics"][2].semua_butir()]
    lap = st.simpan_laporan(ctx["bid"], "888", "Lama", "lama.pdf", "dinilai")
    _butir(st, lap, ids[0], 1.0)
    _butir(st, lap, ids[1], 1.0)
    st.simpan_jawaban(lap, ids[1], "", [], False)
    t = ctx["client"].get(f"/laporan/{lap}").text
    # melanjutkan batch menyisipkan baris jawaban yang hilang (service), jadi sarannya "lanjutkan"
    assert "Dinilai sebelum penyimpanan jawaban; lanjutkan batch ini untuk mengisinya." in t
    assert "nilai ulang batch ini" not in t
    assert "Butir tidak ditemukan di laporan." in t
    assert t.count("Butir tidak ditemukan di laporan.") == 1
    assert t.count("Dinilai sebelum penyimpanan jawaban") == len(ids) - 1


def test_gagal_tersimpan_dan_tampil_setelah_create_app_baru(ctx, rubrics):
    def factory(m):
        raise RuntimeError("boom-persist")
    c = TestClient(create_app(ctx["st"], rubrics, ctx["kerja"], factory), base_url="http://localhost")
    r = c.post("/batch", headers=H, data={"modul": "2", "model": "m", "jobs": "1"},
               files=[("files", ("a.pdf", _pdf(), "application/pdf"))], follow_redirects=False)
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    with c.stream("GET", f"/batch/{bid}/progress") as s:
        "".join(s.iter_text())
    b = ctx["st"].get_batch(bid)
    assert b["status"] == "gagal" and "boom-persist" in b["pesan"]
    baru = TestClient(create_app(ctx["st"], rubrics, ctx["kerja"], factory), base_url="http://localhost")
    assert "boom-persist" in baru.get(f"/batch/{bid}").text
    assert "gagal" in baru.get("/").text


def test_startup_menandai_berjalan_basi_terputus(ctx, rubrics):
    st = ctx["st"]
    b = st.buat_batch(2, "m")
    st.set_batch_status(b, "berjalan")
    c = TestClient(create_app(st, rubrics, ctx["kerja"], lambda m: None), base_url="http://localhost")
    assert st.get_batch(b)["status"] == "terputus"
    t = c.get(f"/batch/{b}").text
    assert "terputus" in t and f"--modul 2 --batch {b}" in t and "menilai grade" in t


def test_store_migrasi_kolom_batch_db_lama(tmp_path):
    import sqlite3
    p = tmp_path / "lama.db"
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE batch (id INTEGER PRIMARY KEY AUTOINCREMENT, modul INTEGER NOT NULL, "
                  "model TEXT NOT NULL, dibuat TEXT NOT NULL)")
        c.execute("INSERT INTO batch(modul, model, dibuat) VALUES (2,'m','t')")
    st = Store(p)
    Store(p)  # idempoten
    assert st.get_batch(1)["status"] is None
    st.set_batch_status(1, "gagal", "x")
    assert st.get_batch(1)["pesan"] == "x"


# --- final fix wave ---------------------------------------------------------------

def test_setujui_butir_tanpa_skor_ditolak_400(ctx):
    c, le, b1 = ctx["client"], ctx["le"], ctx["b1"]
    r = c.post(f"/laporan/{le}/butir/{b1}", data={"skor": "", "feedback": "", "disetujui": "on"},
               follow_redirects=False)
    assert r.status_code == 400
    row = next(x for x in ctx["st"].butir_laporan(le) if x["butir_id"] == b1)
    assert not row["disetujui"]
    r = c.post(f"/laporan/{le}/butir/{b1}", data={"skor": "2", "feedback": "", "disetujui": "on"},
               follow_redirects=False)
    assert r.status_code == 303
    row = next(x for x in ctx["st"].butir_laporan(le) if x["butir_id"] == b1)
    assert row["disetujui"] and row["skor_override"] == 2.0


def test_tabel_dan_detail_tidak_terpetakan_belum_lengkap_sampai_diselesaikan(ctx):
    st, bid = ctx["st"], ctx["bid"]
    ids = [b.id for b in ctx["rubrics"][2].semua_butir()]
    lap = st.simpan_laporan(bid, "999", "Tak Terpetakan", "tt.pdf", "dinilai")
    for i in ids:
        _butir(st, lap, i, 1.0)
    _butir(st, lap, ids[-1], 0.0, status="perlu_dicek", flag=["tidak-terpetakan"])
    t = ctx["client"].get(f"/batch/{bid}").text
    baris = t[t.index("Tak Terpetakan"):].split("</tr>")[0]
    assert "belum lengkap" in baris and f"sementara: {len(ids) - 1:.1f}" in baris
    d = ctx["client"].get(f"/laporan/{lap}").text
    assert "belum lengkap" in d and f"{len(ids) - 1:.1f}" in d
    st.set_override(lap, ids[-1], None, None, True)  # asisten menyetujui skor 0
    t = ctx["client"].get(f"/batch/{bid}").text
    baris = t[t.index("Tak Terpetakan"):].split("</tr>")[0]
    assert "belum lengkap" not in baris and f'class="total">{len(ids) - 1:.1f}<' in baris
    d = ctx["client"].get(f"/laporan/{lap}").text
    assert "belum lengkap" not in d and f"Total: {len(ids) - 1:.2f}" in d


def test_form_upload_punya_paksa_modul_dan_dipakai(ctx, rubrics):
    assert 'name="paksa_modul"' in ctx["client"].get("/").text
    fake = FakePenilai({b.id: HasilAgy([HasilKriteria(k.id, True, "") for k in b.kriteria], ["b"], 0.9, "f", 1)
                        for b in rubrics[2].semua_butir()})
    c = TestClient(create_app(ctx["st"], rubrics, ctx["kerja"], lambda m: fake), base_url="http://localhost")
    r = c.post("/batch", headers=H, data={"modul": "2", "model": "m", "jobs": "1", "paksa_modul": "on"},
               files=[("files", ("255150301111009_a.pdf", _pdf(5), "application/pdf"))],
               follow_redirects=False)
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    with c.stream("GET", f"/batch/{bid}/progress") as s:
        "".join(s.iter_text())
    lap = ctx["st"].laporan_batch(bid)[0]
    assert lap["status"] != "modul-berbeda" and "modul-dipaksa: terdeteksi 5, diminta 2" in lap["alasan"]


def test_batch_selesai_menampilkan_pesan_laporan_bermasalah(ctx, rubrics):
    c = TestClient(create_app(ctx["st"], rubrics, ctx["kerja"], lambda m: FakePenilai({})),
                   base_url="http://localhost")
    r = c.post("/batch", headers=H, data={"modul": "2", "model": "m", "jobs": "1"},
               files=[("files", ("255150301111009_a.pdf", _pdf(5), "application/pdf"))],
               follow_redirects=False)
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    with c.stream("GET", f"/batch/{bid}/progress") as s:
        "".join(s.iter_text())
    b = ctx["st"].get_batch(bid)
    assert b["status"] == "selesai" and b["pesan"] == "1 laporan perlu perhatian: 1 modul-berbeda"
    assert "1 laporan perlu perhatian: 1 modul-berbeda" in c.get(f"/batch/{bid}").text
    assert b["folder"] and Path(b["folder"]).parent.name == "uploads"


def test_terputus_menampilkan_perintah_lengkap_dengan_folder(ctx, rubrics):
    st = ctx["st"]
    b = st.buat_batch(2, "m", folder="/x/up")
    st.set_batch_status(b, "berjalan")
    c = TestClient(create_app(st, rubrics, ctx["kerja"], lambda m: None), base_url="http://localhost")
    pesan = st.get_batch(b)["pesan"]
    assert f"menilai grade /x/up --modul 2 --batch {b}" in pesan
    assert f"menilai grade /x/up --modul 2 --batch {b}" in c.get(f"/batch/{b}").text


def _lap_segmentasi_agy(ctx, nim="888", nama="Seg Agy"):
    st, bid = ctx["st"], ctx["bid"]
    ids = [b.id for b in ctx["rubrics"][2].semua_butir()]
    lap = st.simpan_laporan(bid, nim, nama, f"{nim}.pdf", "dinilai")
    for i in ids:
        _butir(st, lap, i, 1.0)
    _butir(st, lap, ids[-1], 1.0, status="perlu_dicek", flag=["segmentasi-agy"])
    return lap, ids


def test_segmentasi_agy_belum_ditinjau_belum_lengkap_di_ekspor_tabel_dan_detail(ctx):
    from menilai.export import export_rows
    lap, ids = _lap_segmentasi_agy(ctx)
    rows = export_rows(ctx["st"], 2, ctx["rubrics"][2], ctx["bid"])
    row = next(r for r in rows if r["nim"] == "888")
    assert row["lengkap"] is False and row["total"] in ("", None) and row["total_sementara"] == float(len(ids))
    t = ctx["client"].get(f"/batch/{ctx['bid']}").text
    assert "belum lengkap" in t[t.index("Seg Agy"):].split("</tr>")[0]
    assert "belum lengkap" in ctx["client"].get(f"/laporan/{lap}").text


@pytest.mark.parametrize("cara", ["override", "setuju"])
def test_segmentasi_agy_selesai_dengan_override_atau_persetujuan(ctx, cara):
    from menilai.export import export_rows
    lap, ids = _lap_segmentasi_agy(ctx)
    if cara == "override":
        ctx["st"].set_override(lap, ids[-1], 1.0, None, False)
    else:
        ctx["st"].set_override(lap, ids[-1], None, None, True)
    row = next(r for r in export_rows(ctx["st"], 2, ctx["rubrics"][2], ctx["bid"]) if r["nim"] == "888")
    assert row["lengkap"] is True and row["total"] == float(len(ids))
    t = ctx["client"].get(f"/batch/{ctx['bid']}").text
    assert "belum lengkap" not in t[t.index("Seg Agy"):].split("</tr>")[0]


def test_perintah_lanjut_memuat_model_dan_paksa_modul():
    from menilai.web import perintah_lanjut
    b = {"id": 3, "modul": 2, "folder": "/x/y", "model": "gemini-x", "paksa": 1}
    cmd = perintah_lanjut(b)
    assert "--model gemini-x" in cmd and "--paksa-modul" in cmd
    cmd = perintah_lanjut({**b, "paksa": 0, "model": "m 1"})
    assert "--model 'm 1'" in cmd and "--paksa-modul" not in cmd
    assert "--model" not in perintah_lanjut({k: v for k, v in b.items() if k != "model"})


# ---- log agy per batch ----
def _tulis_log(ctx, events, nama="grade-20260101-000000.jsonl"):
    import json
    logd = ctx["kerja"].parent / "log"
    logd.mkdir(exist_ok=True)
    p = logd / nama
    p.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    ctx["st"].set_batch_log(ctx["bid"], str(p))
    return p


EVENTS = [
    {"t": "2026-01-01T00:00:00+00:00", "level": "info", "jenis": "batch_mulai", "batch": 1},
    {"t": "2026-01-01T00:00:01+00:00", "level": "info", "jenis": "agy_selesai", "tokens": 10, "durasi_ms": 5},
    {"t": "2026-01-01T00:00:02+00:00", "level": "info", "jenis": "cache_hit"},
    {"t": "2026-01-01T00:00:03+00:00", "level": "warn", "jenis": "agy_retry", "percobaan": 1},
    {"t": "2026-01-01T00:00:04+00:00", "level": "error", "jenis": "agy_gagal", "pesan": "kuota"},
    {"t": "2026-01-01T00:00:05+00:00", "level": "error", "jenis": "butir_gagal", "pesan": "kuota"},
]


def test_rute_log_mengembalikan_event_batch(ctx):
    _tulis_log(ctx, EVENTS)
    r = ctx["client"].get(f"/batch/{ctx['bid']}/log")
    assert r.status_code == 200
    d = r.json()
    assert len(d["event"]) == 6
    assert d["ringkasan"]["panggilan"] == 1 and d["ringkasan"]["cache_hit"] == 1
    assert d["ringkasan"]["retry"] == 1 and d["ringkasan"]["error"] == 1 and d["ringkasan"]["token"] == 10
    e = ctx["client"].get(f"/batch/{ctx['bid']}/log?errors=1").json()
    assert [x["jenis"] for x in e["event"]] == ["agy_gagal", "butir_gagal"]
    t = ctx["client"].get(f"/batch/{ctx['bid']}/log?tail=2").json()
    assert [x["jenis"] for x in t["event"]] == ["agy_gagal", "butir_gagal"]


def test_rute_log_404_untuk_batch_tanpa_log(ctx):
    assert ctx["client"].get(f"/batch/{ctx['bid']}/log").status_code == 404
    assert ctx["client"].get("/batch/9999/log").status_code == 404
    ctx["st"].set_batch_log(ctx["bid"], str(ctx["kerja"].parent / "log" / "hilang.jsonl"))
    assert ctx["client"].get(f"/batch/{ctx['bid']}/log").status_code == 404


def test_rute_log_menolak_jalur_di_luar_log_dir(ctx):
    luar = ctx["tmp"] / "rahasia.jsonl"
    luar.write_text('{"level":"info","jenis":"x"}\n')
    ctx["st"].set_batch_log(ctx["bid"], str(luar))
    assert ctx["client"].get(f"/batch/{ctx['bid']}/log").status_code == 404


def test_rute_log_id_non_numerik_422_bukan_500(ctx):
    assert ctx["client"].get("/batch/abc/log").status_code == 422
    _tulis_log(ctx, EVENTS)
    for q in ("tail=0", "tail=1001", "tail=abc"):
        assert ctx["client"].get(f"/batch/{ctx['bid']}/log?{q}").status_code == 422


def test_panel_log_meng_escape_nama_berkas_berbahaya(ctx):
    _tulis_log(ctx, EVENTS + [{"t": "2026-01-01T00:00:05+00:00", "level": "error", "jenis": "ingest_gagal",
                               "berkas": "<script>alert(7)</script>.pdf", "alasan": "<b>x</b>"}])
    t = ctx["client"].get(f"/batch/{ctx['bid']}").text
    assert "panel-log" in t and "Buka log lengkap" in t and f"/batch/{ctx['bid']}/log" in t
    assert "<script>alert(7)" not in t and "&lt;script&gt;alert(7)" in t


def test_panel_log_tidak_ada_tanpa_log(ctx):
    assert "panel-log" not in ctx["client"].get(f"/batch/{ctx['bid']}").text


def test_unggahan_membuat_log_untuk_batch(ctx, rubrics):
    ids = [b.id for b in rubrics[2].semua_butir()]
    fake = FakePenilai({i: HasilAgy([], ["b"], 0.9, "f", 1) for i in ids})
    fake.model = "fake-m"
    got = {}

    def factory(m, jejak=None):
        got["jejak"] = jejak
        return fake
    app = create_app(ctx["st"], rubrics, ctx["kerja"], factory)
    c = TestClient(app, base_url="http://localhost")
    r = c.post("/batch", headers=H, data={"modul": "2", "model": "fake-m", "jobs": "1"},
               files=[("files", ("lap.pdf", _pdf(), "application/pdf"))], follow_redirects=False)
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    with c.stream("GET", f"/batch/{bid}/progress") as s:
        "".join(s.iter_text())
    assert got["jejak"] is not None
    lp = ctx["st"].get_batch(bid)["log_path"]
    assert lp and Path(lp).parent == ctx["kerja"].parent / "log" and Path(lp).exists()
    d = c.get(f"/batch/{bid}/log").json()
    assert any(e["jenis"] == "batch_mulai" for e in d["event"])


def test_log_path_dicoba_ulang_bila_tulis_db_pertama_gagal(ctx, rubrics):
    ids = [b.id for b in rubrics[2].semua_butir()]
    fake = FakePenilai({i: HasilAgy([], ["b"], 0.9, "f", 1) for i in ids})
    fake.model = "fake-m"
    st = ctx["st"]
    asli = st.set_batch_log
    panggilan = []

    def rewel(bid, path):
        panggilan.append(bid)
        if len(panggilan) == 1:
            raise RuntimeError("database is locked")
        return asli(bid, path)
    st.set_batch_log = rewel
    app = create_app(st, rubrics, ctx["kerja"], lambda m, jejak=None: fake)
    c = TestClient(app, base_url="http://localhost")
    r = c.post("/batch", headers=H, data={"modul": "2", "model": "fake-m", "jobs": "1"},
               files=[("files", ("lap.pdf", _pdf(), "application/pdf"))], follow_redirects=False)
    bid = int(r.headers["location"].rsplit("/", 1)[1])
    with c.stream("GET", f"/batch/{bid}/progress") as s:
        "".join(s.iter_text())
    assert len(panggilan) >= 2
    assert st.get_batch(bid)["log_path"]


# ---- Task 9: halaman tabel batch ----
import re  # noqa: E402

APP_JS = ROOT / "src" / "menilai" / "web" / "static" / "app.js"
STYLE = ROOT / "src" / "menilai" / "web" / "static" / "style.css"


def _strip(t):
    m = re.search(r'<section class="strip-ringkasan"[^>]*>(.*?)</section>', t, re.S)
    assert m, "strip-ringkasan tidak ada"
    return {k: v.strip() for k, v in re.findall(r'<dd data-angka="(\w+)"[^>]*>(.*?)</dd>', m.group(1), re.S)}


def test_strip_ringkasan_menampilkan_jumlah_perlu_dicek_dan_bermasalah(ctx):
    c, bid = ctx["client"], ctx["bid"]
    s = _strip(c.get(f"/batch/{bid}").text)
    assert s == {"laporan": "5", "perlu": "2", "masalah": "3", "error": "-"}
    # angka strip selalu untuk seluruh batch, tidak ikut menyempit oleh filter
    assert _strip(c.get(f"/batch/{bid}?masalah=1").text) == s
    t = c.get(f"/batch/{bid}").text
    for label in ("laporan", "perlu dicek", "bermasalah", "error agy"):
        assert re.search(rf"<dt[^>]*>\s*{label}\s*</dt>", t), label
    _tulis_log(ctx, EVENTS)
    assert _strip(c.get(f"/batch/{bid}").text)["error"] == "1"


def test_baris_tabel_membawa_data_cari_nim_dan_nama(ctx):
    t = ctx["client"].get(f"/batch/{ctx['bid']}").text
    assert re.search(r'<tr data-baris[^>]*data-cari="111 ani pertama ani\.pdf"', t)
    assert re.search(r'<tr data-baris[^>]*data-cari="  rusak\.pdf"', t)
    assert t.count("data-cari=") == 5
    inp = re.search(r'<input[^>]*type="search"[^>]*>', t)
    assert inp, "kotak cari tidak ada"
    idm = re.search(r'id="([\w-]+)"', inp.group(0))
    assert idm and re.search(rf'<label[^>]*for="{idm.group(1)}"', t)
    assert re.search(r'<[^>]*data-hasil-cari[^>]*aria-live="polite"|<[^>]*aria-live="polite"[^>]*data-hasil-cari', t)


def test_lencana_status_punya_teks_dan_ikon_aria_hidden(ctx):
    t = ctx["client"].get(f"/batch/{ctx['bid']}").text
    tbody = t[t.index("<tbody>"):t.index("</tbody>")]
    lencana = re.findall(r'<span class="lencana ber-glif" data-status="(\w+)"(?: title="[^"]*")?>'
                         r'<span class="glif" aria-hidden="true">([^<]+)</span>([^<]+)</span>', tbody)
    assert len(lencana) == tbody.count('class="lencana'), "semua lencana tabel memakai glif + teks"
    teks = {(s, x.strip()) for s, _, x in lencana}
    assert ("gagal", "Status laporan: gagal dibaca") in teks and ("gagal", "Status laporan: modul berbeda") in teks
    assert ("perlu_dicek", "Status laporan: sebagian") in teks and ("perlu_dicek", "1 perlu dicek") in teks
    assert ("flag", "mirip-tinggi") in teks
    leg = re.search(r'<ul class="legenda"[^>]*>(.*?)</ul>', t, re.S)
    assert leg, "legenda tidak ada"
    for kata in ("bergelombang", "putus", "arsir", "disetujui"):
        assert kata in leg.group(1)


def test_panel_log_ada_dan_terhubung_ke_rute_log(ctx):
    c, bid = ctx["client"], ctx["bid"]
    _tulis_log(ctx, EVENTS)
    t = c.get(f"/batch/{bid}").text
    panel = re.search(r'<details class="panel-log"[^>]*data-log-url="/batch/(\d+)/log"[^>]*>(.*?)</details>', t, re.S)
    assert panel and int(panel.group(1)) == bid
    isi = panel.group(2)
    summ = re.search(r"<summary>(.*?)</summary>", isi, re.S).group(1)
    assert "1 galat" in summ and "1 ulang" in summ and "1 panggilan" in summ
    assert re.search(r'<li data-level="error">', isi) and re.search(r'<li data-level="warn">', isi)
    assert re.search(r'<button type="button"[^>]*data-hanya-error[^>]*aria-pressed="false"[^>]*>\s*Hanya error', isi)
    assert f'href="/batch/{bid}/log"' in isi and "Buka log lengkap" in isi
    d = c.get(f"/batch/{bid}/log").json()
    assert len(d["baris"]) == len(d["event"]) and "butir_gagal" in d["baris"][-1]
    js = APP_JS.read_text(encoding="utf-8")
    assert "data-hanya-error" in js and "innerHTML" not in js


def test_tabel_dalam_wadah_gulir_dengan_kolom_sticky_kelas(ctx):
    t = ctx["client"].get(f"/batch/{ctx['bid']}").text
    assert re.search(r'<div class="gulir gulir-tabel"[^>]*>\s*<table class="nilai"', t)
    assert re.search(r'<th[^>]*class="[^"]*kol-nim', t) and re.search(r'<th[^>]*class="[^"]*kol-nama', t)
    assert len(re.findall(r'<td class="[^"]*kol-nim', t)) == 5
    assert len(re.findall(r'<td class="[^"]*kol-nama', t)) == 5
    css = STYLE.read_text(encoding="utf-8")
    for kol in ("kol-nim", "kol-nama"):
        aturan = re.search(rf"\.nilai \.{kol}\s*\{{([^}}]*)\}}", css)
        assert aturan, kol
        assert "position: sticky" in aturan.group(1) and "left:" in aturan.group(1)
    assert re.search(r"\.nilai thead\s*\{[^}]*position: sticky", css)
    assert re.search(r"\.gulir-tabel\s*\{[^}]*overflow: auto", css)


def test_batch_tanpa_laporan_menampilkan_keadaan_kosong_dengan_petunjuk(ctx):
    c, st = ctx["client"], ctx["st"]
    kosong = st.buat_batch(2, "m")
    t = c.get(f"/batch/{kosong}").text
    m = re.search(r'<td [^>]*class="kosong"[^>]*>(.*?)</td>', t, re.S)
    assert m and "Batch ini belum punya laporan" in m.group(1) and 'href="/#unggah"' in m.group(1)
    satu = st.buat_batch(2, "m")
    st.simpan_laporan(satu, "1", "Ok", "ok.pdf", "dinilai")
    t2 = c.get(f"/batch/{satu}?masalah=1").text
    m2 = re.search(r'<td [^>]*class="kosong"[^>]*>(.*?)</td>', t2, re.S)
    assert m2 and "Tidak ada laporan untuk filter ini" in m2.group(1)
    assert f'href="/batch/{satu}"' in m2.group(1) and "Hapus filter" in m2.group(1)


def test_nim_dan_nama_berbahaya_di_escape_di_tabel_dan_data_cari(ctx):
    ctx["st"].simpan_laporan(ctx["bid"], "<script>n</script>", "<script>Nama</script>", "<b>.pdf", "dinilai")
    t = ctx["client"].get(f"/batch/{ctx['bid']}").text
    assert "<script>n" not in t and "<script>nama" not in t.lower() and "<b>.pdf" not in t
    assert 'data-cari="&lt;script&gt;n&lt;/script&gt; &lt;script&gt;nama&lt;/script&gt; &lt;b&gt;.pdf"' in t


# ---- Task 10: halaman detail, alur tinjau cepat ----
def _bagian(t, sid):
    """Isi <section> butir sid (sampai section berikutnya)."""
    i = t.index(f'id="b-{sid}"')
    return t[t.rindex("<section", 0, i):t.index("</section>", i)]


def test_detail_menyediakan_tautan_butir_perlu_dicek_berikutnya(ctx):
    st, la, ids = ctx["st"], ctx["la"], [b.id for b in ctx["rubrics"][2].semua_butir()]
    # b1 otomatis, b2 perlu_dicek, ids[3] menunggu -> tautan menunjuk butir pertama yang perlu dicek
    _butir(st, la, ids[3], None, status="menunggu", rasio=None, confidence=None)
    t = ctx["client"].get(f"/laporan/{la}").text
    assert f'<a href="#b-{ctx["b2"]}" class="lompat-perlu">Butir perlu dicek berikutnya</a>' in t
    assert "2 butir perlu dicek" in t
    assert "Semua butir sudah dicek" not in t
    # butir yang sudah disetujui tidak lagi dihitung; tautan pindah ke butir menunggu
    st.set_override(la, ctx["b2"], None, None, True)
    t = ctx["client"].get(f"/laporan/{la}").text
    assert f'<a href="#b-{ids[3]}" class="lompat-perlu">Butir perlu dicek berikutnya</a>' in t
    assert "1 butir perlu dicek" in t


def test_detail_tanpa_butir_perlu_dicek_tidak_menampilkan_tautan(ctx):
    t = ctx["client"].get(f"/laporan/{ctx['lb']}").text
    assert "lompat-perlu" not in t and "Semua butir sudah dicek" in t
    ctx["st"].set_override(ctx["la"], ctx["b2"], None, None, True)
    t = ctx["client"].get(f"/laporan/{ctx['la']}").text
    assert "lompat-perlu" not in t and "Semua butir sudah dicek" in t


def test_detail_menandai_section_perlu_dicek_dengan_data_perlu(ctx):
    t = ctx["client"].get(f"/laporan/{ctx['la']}").text
    assert 'data-perlu="1"' in _bagian(t, ctx["b2"])
    assert "data-perlu" not in _bagian(t, ctx["b1"])
    assert t.count('data-perlu="1"') == 1
    # semua section butir bisa difokus oleh JS (j/k)
    assert t.count('<section class="butir"') == t.count('tabindex="-1" data-butir')
    t = ctx["client"].get(f"/laporan/{ctx['le']}").text  # menunggu juga perlu dicek
    assert 'data-perlu="1"' in _bagian(t, ctx["b1"])


def test_flag_dikenal_dijelaskan_dan_flag_asing_tampil_apa_adanya(ctx):
    from menilai.web import PENJELASAN_FLAG
    dikenal = {"tidak-terpetakan", "mirip-tinggi", "tanpa-screenshot", "placeholder", "confidence-rendah",
               "konflik-heuristik", "segmentasi-agy", "agy-gagal", "nim-ganda"}
    assert dikenal <= set(PENJELASAN_FLAG)
    assert all(isinstance(v, str) and len(v) > 15 for v in PENJELASAN_FLAG.values())
    st, la, ids = ctx["st"], ctx["la"], [b.id for b in ctx["rubrics"][2].semua_butir()]
    _butir(st, la, ids[2], 1.0, status="perlu_dicek", flag=["flag-asing-x", "placeholder"])
    t = ctx["client"].get(f"/laporan/{la}").text
    b2 = _bagian(t, ctx["b2"])
    jelas = PENJELASAN_FLAG["mirip-tinggi"]
    assert f'title="{jelas}"' in b2, "penjelasan sebagai title lencana"
    assert re.search(r'<span class="penjelasan-flag">\s*' + re.escape(jelas) + r"\s*</span>", b2), \
        "penjelasan juga tampil sebagai teks"
    b3 = _bagian(t, ids[2])
    assert "flag-asing-x" in b3 and PENJELASAN_FLAG["placeholder"] in b3
    li_asing = re.search(r"<li[^>]*>((?:(?!</li>).)*flag-asing-x(?:(?!</li>).)*)</li>", b3, re.S)
    assert li_asing and "penjelasan-flag" not in li_asing.group(1) and "title=" not in li_asing.group(1)


def test_pintasan_papan_ketik_didokumentasikan_di_halaman(ctx):
    t = ctx["client"].get(f"/laporan/{ctx['la']}").text
    m = re.search(r'<details class="pintasan"[^>]*>(.*?)</details>', t, re.S)
    assert m, "elemen bantuan pintasan tidak ada"
    isi = m.group(1)
    for kunci, arti in (("j", "butir berikutnya"), ("k", "butir sebelumnya"), ("n", "laporan berikutnya")):
        assert re.search(rf"<kbd>{kunci}</kbd>.*?{arti}", isi, re.S | re.I), kunci
    assert "kolom isian" in isi  # menjelaskan bahwa pintasan nonaktif saat mengetik


def test_detail_bilah_aksi_tetap_berisi_total_dan_navigasi_laporan(ctx):
    t = ctx["client"].get(f"/laporan/{ctx['lb']}").text  # lb: ada sebelumnya (la) dan berikutnya (lc)
    m = re.search(r'<nav class="bilah-tinjau"[^>]*>(.*?)</nav>', t, re.S)
    assert m, "bilah aksi tetap tidak ada"
    bar = m.group(1)
    assert "belum lengkap" in bar
    assert f'href="/laporan/{ctx["la"]}"' in bar and f'href="/laporan/{ctx["lc"]}"' in bar
    assert "data-laporan-berikut" in bar
    assert "Simpan semua" not in t  # tidak ada simpan massal; tiap butir punya formnya sendiri


def test_detail_lencana_memakai_data_status_dengan_glif_aria_hidden(ctx):
    t = ctx["client"].get(f"/laporan/{ctx['la']}").text
    assert "lc-" not in t
    b2 = _bagian(t, ctx["b2"])
    assert re.search(r'<span class="lencana ber-glif" data-status="perlu_dicek" title="[^"]+"><span class="glif" '
                     r'aria-hidden="true">!</span>Status butir: perlu dicek</span>', b2)
    assert re.search(r'data-status="flag"[^>]*><span class="glif" aria-hidden="true">', b2)
    assert re.search(r'<p class="skor-akhir">.*?Skor akhir.*?6\.00', b2, re.S)


@pytest.mark.parametrize("skor,kode", [("-0.01", 400), ("10.01", 400), ("1e9", 400), ("0", 303), ("10", 303)])
def test_form_override_meng_escape_input_dan_menolak_skor_di_luar_rentang(ctx, skor, kode):
    c, la, b2 = ctx["client"], ctx["la"], ctx["b2"]
    bobot = next(b.bobot for b in ctx["rubrics"][2].semua_butir() if b.id == b2)
    assert bobot == 10  # batas parametrisasi di atas mengikuti bobot butir ini
    jahat = '</textarea><script>alert("x")</script>'
    r = c.post(f"/laporan/{la}/butir/{b2}", data={"skor": skor, "feedback": jahat}, follow_redirects=False)
    assert r.status_code == kode
    row = next(x for x in ctx["st"].butir_laporan(la) if x["butir_id"] == b2)
    if kode == 400:
        assert "skor harus 0..10" in r.text
        assert row["skor_override"] is None and row["feedback_override"] is None
        return
    assert r.headers["location"] == f"/laporan/{la}#b-{b2}"
    assert row["skor_override"] == float(skor) and row["feedback_override"] == jahat
    t = c.get(f"/laporan/{la}").text
    assert '<script>alert("x")' not in t and "</textarea><script>" not in t
    assert "&lt;/textarea&gt;&lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;" in t


# ---- Task 14 (web terpusat): ruang kerja tinjau dengan penampil PDF ----
def _ctx_pdf(ctx, rubrics, halaman=(3, None), bukti=("bukti-satu",), buat_pdf=True):
    """Batch berfolder dengan satu laporan PDF nyata; butir b1/b2 memakai `halaman`."""
    from sintetis import pdf_modul2
    st, ids = ctx["st"], [b.id for b in rubrics[2].semua_butir()]
    folder = ctx["tmp"] / "laporan"
    folder.mkdir(exist_ok=True)
    if buat_pdf:
        pdf_modul2(folder / "p.pdf")
    bid = st.buat_batch(2, "model-x", folder=str(folder))
    lid = st.simpan_laporan(bid, "777", "Pdf", "p.pdf", "dinilai")
    for bt_id, hal in zip(ids[:2], halaman):
        _butir(st, lid, bt_id, 4.0, bukti=list(bukti))
        st.simpan_jawaban(lid, bt_id, "isi", [], True, halaman=hal)
    return lid, ids


def test_detail_memuat_penampil_dengan_src_dokumen(ctx, rubrics):
    lid, _ = _ctx_pdf(ctx, rubrics)
    t = ctx["client"].get(f"/laporan/{lid}").text
    m = re.search(r'<div [^>]*id="penampil-pdf"[^>]*>', t)
    assert m, "penampil tidak ada"
    assert f'data-src="/dokumen/{lid}.pdf"' in m.group(0)
    assert re.search(r'data-halaman-awal="\d+"', m.group(0))
    assert '<script type="module" src="/static/penampil.js"></script>' in t
    sep = re.search(r'<div [^>]*role="separator"[^>]*>', t)
    assert sep and 'aria-orientation="vertical"' in sep.group(0) and "aria-valuenow=" in sep.group(0)
    assert 'tabindex="0"' in sep.group(0)
    for kontrol in ("data-pdf-zoom-masuk", "data-pdf-zoom-keluar", "data-pdf-lebar", "data-pdf-halaman",
                    "data-pdf-sebelum", "data-pdf-berikut", "data-pdf-cari"):
        assert kontrol in t, kontrol


def test_butir_membawa_data_halaman(ctx, rubrics):
    lid, ids = _ctx_pdf(ctx, rubrics, halaman=(3, 5))
    t = ctx["client"].get(f"/laporan/{lid}").text
    assert re.search(r'<section class="butir" id="b-' + ids[0] + r'"[^>]*data-halaman="3"', t)
    assert re.search(r'<section class="butir" id="b-' + ids[1] + r'"[^>]*data-halaman="5"', t)
    # halaman awal penampil = halaman butir pertama yang diketahui
    assert 'data-halaman-awal="3"' in t
    # skor untuk coretan margin dibawa section
    assert re.search(r'id="b-' + ids[0] + r'"[^>]*data-skor="4"', t)
    assert "tautan halaman" not in t  # semua butir terpetakan punya halaman: tanpa catatan


def test_laporan_lama_tanpa_halaman_tidak_500_dan_ada_catatan(ctx, rubrics):
    lid, ids = _ctx_pdf(ctx, rubrics, halaman=(None, None))
    r = ctx["client"].get(f"/laporan/{lid}")
    assert r.status_code == 200
    t = r.text
    assert 'data-halaman-awal="1"' in t
    assert not re.search(r'id="b-' + ids[0] + r'"[^>]*data-halaman=', t)
    assert "tautan halaman" in t and "Lanjutkan" in t
    # laporan sangat lama tanpa baris jawaban sama sekali juga tidak 500
    assert ctx["client"].get(f"/laporan/{ctx['lb']}").status_code == 200


def test_pdf_hilang_menampilkan_pesan_bukan_penampil_kosong(ctx, rubrics):
    lid, _ = _ctx_pdf(ctx, rubrics, buat_pdf=False)
    t = ctx["client"].get(f"/laporan/{lid}").text
    assert 'id="penampil-pdf"' not in t and "/static/penampil.js" not in t
    assert "PDF tidak bisa ditampilkan" in t and "PDF sumber tidak ditemukan" in t
    assert 'role="separator"' not in t
    assert "Simpan" in t and 'name="skor"' in t  # panel nilai tetap utuh
    # batch tanpa folder (fixture lama) juga memberi pesan, bukan penampil kosong
    t = ctx["client"].get(f"/laporan/{ctx['la']}").text
    assert 'id="penampil-pdf"' not in t and "PDF tidak bisa ditampilkan" in t


def test_bukti_memuat_data_kutipan_ter_escape(ctx, rubrics):
    jahat = 'ssh user@host "<script>alert(5)</script>"'
    lid, ids = _ctx_pdf(ctx, rubrics, bukti=(jahat,))
    t = ctx["client"].get(f"/laporan/{lid}").text
    assert "<script>alert(5)" not in t
    esc = "ssh user@host &#34;&lt;script&gt;alert(5)&lt;/script&gt;&#34;"
    li = re.search(r'<li [^>]*data-kutipan="([^"]*)"[^>]*>', _bagian(t, ids[0]))
    assert li and li.group(1) == esc
    assert re.search(r'<li [^>]*data-kutipan="[^"]*"[^>]*>\s*<button type="button"', _bagian(t, ids[0]))


def test_catatan_halaman_sebagian_tidak_mengklaim_halaman_1(ctx, rubrics):
    lid, _ = _ctx_pdf(ctx, rubrics, halaman=(3, None))
    t = ctx["client"].get(f"/laporan/{lid}").text
    assert 'data-halaman-awal="3"' in t
    assert "tautan halaman" in t and "Sebagian butir" in t
    assert "dibuka di halaman 1" not in t
    lid, _ = _ctx_pdf(ctx, rubrics, halaman=(None, None))
    t = ctx["client"].get(f"/laporan/{lid}").text
    assert "dibuka di halaman 1" in t and "Sebagian butir" not in t
    assert "aria-keyshortcuts=\"Page" not in t


# ---- Task 18: setujui massal, riwayat, urungkan ----
def _siap_massal(ctx):
    """Dua butir layak di laporan la (conf 0.9 dan 0.7) dan satu di bawah ambang."""
    st, ids = ctx["st"], [b.id for b in ctx["rubrics"][2].semua_butir()]
    _butir(st, ctx["lb"], ids[2], 3.0, status="perlu_dicek", confidence=0.9)
    _butir(st, ctx["lb"], ids[3], 3.0, status="perlu_dicek", confidence=0.7)
    _butir(st, ctx["lb"], ids[4], 3.0, status="perlu_dicek", confidence=0.3)
    return ids


def test_massal_pratinjau_tidak_mengubah_dan_menghitung(ctx):
    _siap_massal(ctx)
    c, u = ctx["client"], f"/batch/{ctx['bid']}/setujui-massal"
    r = c.post(u, data={"ambang": "0.6", "pratinjau": "1"}, headers=H)
    assert r.status_code == 200 and r.json() == {"jumlah": 2}
    assert not any(b["disetujui"] for b in ctx["st"].butir_laporan(ctx["lb"]))
    r = c.post(u, json={"ambang": 0.8, "pratinjau": 1}, headers=H)
    assert r.json() == {"jumlah": 1}


def test_massal_menyetujui_dan_tercatat_di_riwayat(ctx):
    ids = _siap_massal(ctx)
    c, u = ctx["client"], f"/batch/{ctx['bid']}/setujui-massal"
    r = c.post(u, data={"ambang": "0.6"}, headers=H)
    assert r.status_code == 200 and r.json() == {"jumlah": 2}
    kini = {b["butir_id"]: b["disetujui"] for b in ctx["st"].butir_laporan(ctx["lb"])}
    assert kini[ids[2]] and kini[ids[3]] and not kini[ids[4]]
    h = c.get(f"/laporan/{ctx['lb']}/butir/{ids[2]}/riwayat").json()
    assert h[0]["catatan"] == "setujui-massal" and h[0]["disetujui"] == 1
    # tinjau tidak lagi menampilkan butir yang sudah disetujui
    assert c.post(u, data={"ambang": "0.6", "pratinjau": "1"}, headers=H).json() == {"jumlah": 0}


def test_massal_wajib_header_dan_validasi(ctx):
    _siap_massal(ctx)
    c, u = ctx["client"], f"/batch/{ctx['bid']}/setujui-massal"
    assert c.post(u, data={"ambang": "0.6"}).status_code == 403
    for ambang in ("", "abc", "-0.1", "1.5", "nan", "inf"):
        r = c.post(u, data={"ambang": ambang}, headers=H)
        assert r.status_code == 400, ambang
    assert c.post("/batch/999999/setujui-massal", data={"ambang": "0.5"}, headers=H).status_code == 404
    assert c.post(f"/batch/{10**30}/setujui-massal", data={"ambang": "0.5"}, headers=H).status_code == 404
    assert c.post(u, json={"ambang": "x"}, headers=H).status_code == 400
    assert c.post(u, content=b"{bukan json", headers={**H, "Content-Type": "application/json"}).status_code == 400
    assert not any(b["disetujui"] for b in ctx["st"].butir_laporan(ctx["lb"]))


def test_riwayat_dan_urungkan_lewat_web(ctx):
    c = ctx["client"]
    la, b2 = ctx["la"], ctx["b2"]
    u = f"/laporan/{la}/butir/{b2}"
    assert c.get(u + "/riwayat").json() == []
    c.post(u, data={"skor": "7", "disetujui": "on"})
    c.post(u, data={"skor": "8", "disetujui": "on"})
    h = c.get(u + "/riwayat").json()
    assert [e["skor_baru"] for e in h] == [8.0, 7.0]
    assert c.post(u + "/urungkan").status_code == 403
    r = c.post(u + "/urungkan", headers=H)
    assert r.status_code == 200 and r.json() == {"urungkan": True}
    row = {b["butir_id"]: b for b in ctx["st"].butir_laporan(la)}[b2]
    assert row["skor_override"] == 7.0
    c.post(u + "/urungkan", headers=H)
    assert c.post(u + "/urungkan", headers=H).json() == {"urungkan": False}
    assert c.get(u + "/riwayat").json()[0]["catatan"] == "urungkan"


def test_riwayat_urungkan_butir_atau_laporan_tidak_ada(ctx):
    c = ctx["client"]
    for u in (f"/laporan/{ctx['la']}/butir/9.9", f"/laporan/999999/butir/{ctx['b1']}",
              f"/laporan/{10**30}/butir/{ctx['b1']}"):
        assert c.get(u + "/riwayat").status_code == 404
        assert c.post(u + "/urungkan", headers=H).status_code == 404


def test_tabel_memuat_kontrol_setujui_massal_dengan_ambang_rubrik(ctx):
    t = ctx["client"].get(f"/batch/{ctx['bid']}").text
    assert "data-massal" in t and f"/batch/{ctx['bid']}/setujui-massal" in t
    assert f'value="{ctx["rubrics"][2].ambang_confidence:g}"' in t
    assert "Setujui massal" in t and "Hitung" in t


def test_detail_memuat_panel_riwayat_dan_urungkan(ctx):
    la, b2 = ctx["la"], ctx["b2"]
    t = ctx["client"].get(f"/laporan/{la}").text
    assert f'data-riwayat="/laporan/{la}/butir/{b2}/riwayat"' in t
    assert "Urungkan" not in t  # belum ada riwayat
    ctx["client"].post(f"/laporan/{la}/butir/{b2}", data={"skor": "7"})
    t = ctx["client"].get(f"/laporan/{la}").text
    assert f'data-urungkan="/laporan/{la}/butir/{b2}/urungkan"' in t and "Urungkan" in t


def test_massal_harap_beda_dari_jumlah_sekarang_409_tanpa_perubahan(ctx):
    _siap_massal(ctx)
    c, u = ctx["client"], f"/batch/{ctx['bid']}/setujui-massal"
    r = c.post(u, data={"ambang": "0.6", "harap": "5"}, headers=H)
    assert r.status_code == 409 and "hitung ulang" in r.json()["detail"]
    assert not any(b["disetujui"] for b in ctx["st"].butir_laporan(ctx["lb"]))
    assert c.post(u, data={"ambang": "0.6", "harap": "abc"}, headers=H).status_code == 400
    assert c.post(u, data={"ambang": "0.6", "harap": "2"}, headers=H).json() == {"jumlah": 2}
    # pratinjau mengabaikan harap
    assert c.post(u, data={"ambang": "0.6", "pratinjau": "1", "harap": "9"}, headers=H).status_code == 200


def test_massal_ditolak_409_saat_job_berjalan_pratinjau_tetap_boleh(ctx):
    _siap_massal(ctx)
    c, u = ctx["client"], f"/batch/{ctx['bid']}/setujui-massal"
    c.app.state.jobs.aktif_untuk_batch = lambda b: 99
    r = c.post(u, data={"ambang": "0.6"}, headers=H)
    assert r.status_code == 409 and "dinilai" in r.json()["detail"]
    assert not any(b["disetujui"] for b in ctx["st"].butir_laporan(ctx["lb"]))
    assert c.post(u, data={"ambang": "0.6", "pratinjau": "1"}, headers=H).json() == {"jumlah": 2}
