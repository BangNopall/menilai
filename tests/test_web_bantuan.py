"""Kerangka bantuan halaman (tiket 02): pengantar, panel tertutup, penanda "i", keadaan kosong."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app

ROOT = Path(__file__).resolve().parent.parent


def _client(tmp_path, dengan_batch: bool):
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    if dengan_batch:
        st.simpan_laporan(st.buat_batch(2, "m"), "123", "Ani", "a.pdf", "dinilai")
    app = create_app(st, muat_semua(ROOT / "rubrics"), kerja, lambda m: FakePenilai({}))
    return TestClient(app, base_url="http://localhost")


@pytest.fixture(params=[False, True], ids=["kosong", "berisi"])
def beranda(request, tmp_path):
    return _client(tmp_path, request.param).get("/").text


def test_beranda_memuat_pengantar_dan_panel_tertutup(beranda):
    assert re.search(r'<p class="pengantar"[^>]*>', beranda)
    assert 'href="#bantuan-beranda"' in beranda  # "Arti istilah di halaman ini"
    panel = re.search(r'<details[^>]*id="bantuan-beranda"[^>]*>', beranda)
    assert panel and " open" not in panel.group(0)
    assert "<summary>Cara memakai halaman ini</summary>" in beranda
    assert "<ol" in beranda and "<dl" in beranda


def test_penanda_i_menunjuk_ke_istilah_di_halaman_yang_sama(beranda):
    tujuan = re.findall(r'<a class="info" href="#(istilah-[\w-]+)"', beranda)
    assert tujuan
    for t in tujuan:
        assert re.search(rf'<dt[^>]*id="{t}"', beranda), t


def test_penanda_i_bernama_dan_bisa_dijangkau_papan_ketik(beranda):
    for m in re.findall(r'<a class="info"[^>]*>', beranda):
        assert "aria-label=" in m and "tabindex" not in m


def test_panel_menaut_ke_anchor_beranda_di_panduan(tmp_path):
    c = _client(tmp_path, False)
    assert 'href="/panduan#beranda"' in c.get("/").text
    assert 'id="beranda"' in c.get("/panduan").text


def test_daftar_batch_kosong_menyebut_sebab_dan_satu_tindakan(tmp_path):
    h = _client(tmp_path, False).get("/").text
    kosong = re.search(r'<div class="kosong-ajakan">(.*?)</div>', h, re.S).group(1)
    assert "Batch dibuat saat Anda mengunggah laporan" in kosong
    assert kosong.count("<a ") == 1


def test_skrip_membuka_panel_saat_hash_menunjuk_ke_dalamnya():
    js = (ROOT / "src/menilai/web/static/app.js").read_text()
    assert "details" in js and "hashchange" in js and "focus" in js


# --- tiket 03: label status kata biasa dan cakupan penjelasan ---

def _literal_flag_pipeline() -> set[str]:
    """Flag yang bisa dikeluarkan pipeline, dibaca dari sumbernya: `flags.append("x")` di merger dan
    konstanta FLAG_* bertipe str di merger dan store."""
    import ast
    hasil: set[str] = set()
    for nama in ("merger", "store"):
        pohon = ast.parse((ROOT / "src" / "menilai" / f"{nama}.py").read_text())
        for n in ast.walk(pohon):
            if (nama == "merger" and isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "append" and getattr(n.func.value, "id", "") == "flags"
                    and isinstance(n.args[0], ast.Constant)):
                hasil.add(n.args[0].value)
            if (isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                    and n.targets[0].id.startswith("FLAG_") and isinstance(n.value, ast.Constant)):
                hasil.add(n.value.value)
    return hasil


def test_setiap_flag_pipeline_punya_penjelasan():
    from menilai.web import PENJELASAN_FLAG
    flag = _literal_flag_pipeline()
    assert {"tidak-terpetakan", "nim-ganda", "kalibrasi-buruk"} <= flag, "pemindai tidak menemukan flag"
    tanpa = sorted(f for f in flag if len(PENJELASAN_FLAG.get(f, "")) < 15)
    assert not tanpa, f"flag tanpa penjelasan di PENJELASAN_FLAG: {tanpa}"


def _status_dari_kode(fungsi: str) -> set[str]:
    import re as _re
    teks = "".join(p.read_text() for p in (ROOT / "src" / "menilai").rglob("*.py"))
    return set(_re.findall(rf'\b{fungsi}\([^,()]+, "([\w-]+)"', teks))


def test_setiap_status_punya_label_dan_penjelasan():
    from menilai import store
    from menilai.web.umum import LABEL_STATUS
    sumber = {"laporan": store.STATUS_LAPORAN, "butir": store.STATUS_BUTIR,
              "batch": store.STATUS_BATCH, "job": store.STATUS_JOB}
    for pemilik, kode_semua in sumber.items():
        assert set(LABEL_STATUS[pemilik]) == set(kode_semua), pemilik
        for kode, (label, jelas) in LABEL_STATUS[pemilik].items():
            assert label and "_" not in label and len(jelas) > 15, (pemilik, kode)
    # status yang ditulis kode ke DB tidak boleh lolos dari daftar
    assert _status_dari_kode("set_batch_status") <= set(store.STATUS_BATCH)
    assert _status_dari_kode("set_job") <= set(store.STATUS_JOB)
    assert _status_dari_kode("simpan_laporan") <= set(store.STATUS_LAPORAN)


def test_lencana_status_memuat_label_kata_biasa_dan_pemilik(tmp_path):
    c = _client(tmp_path, False)
    st = c.app.state.store
    bid = st.buat_batch(2, "m")
    lid = st.simpan_laporan(bid, "1", "A", "a.pdf", "gagal-ingest", "rusak")
    st.simpan_laporan(bid, "2", "B", "b.pdf", "modul-berbeda", "x")
    st.set_batch_status(bid, "terputus", "mati")
    for url in (f"/batch/{bid}", f"/laporan/{lid}", "/"):
        t = c.get(url).text
        teks = re.findall(r'<span class="lencana[^"]*"[^>]*>(?:<span class="glif"[^>]*>[^<]*</span>)?([^<]+)</span>', t)
        assert not [x for x in teks if "_" in x or x.strip() in ("gagal-ingest", "modul-berbeda")], (url, teks)
    t = c.get(f"/batch/{bid}").text
    assert "Status laporan: gagal dibaca" in t and "Status laporan: modul berbeda" in t
    beranda = c.get("/").text
    assert "Status batch: terputus" in beranda
    assert "gagal dibaca (gagal-ingest)" in beranda, "kode asli tetap ada di panel bantuan"


def _beranda(tmp_path):
    from fastapi.testclient import TestClient
    from menilai.penilai import FakePenilai
    from menilai.rubrik import muat_semua
    from menilai.store import Store
    from menilai.web import create_app
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    app = create_app(st, muat_semua(root / "rubrics"), kerja, lambda m: FakePenilai({}))
    return TestClient(app, base_url="http://localhost"), st


def test_beranda_tanpa_batch_mengarahkan_memulai(tmp_path):
    c, _ = _beranda(tmp_path)
    t = c.get("/").text
    assert 'data-langkah-berikutnya' in t
    assert "Mulai dengan memilih folder laporan" in t
    assert 'href="#unggah"' in t


def test_beranda_menautkan_ke_tinjau_batch_dengan_butir_perlu_dicek(tmp_path):
    c, st = _beranda(tmp_path)
    st.buat_batch(2, "m")  # batch lama tanpa antrean
    bid = st.buat_batch(2, "m")
    for f in ("a.pdf", "b.pdf"):
        lid = st.simpan_laporan(bid, None, None, f, "dinilai")
        st.simpan_butir(lid, "1.1", 1.0, 5.0, 0.9, "f", [], [], "perlu_dicek", [], 0)
    t = c.get("/").text
    assert f"Batch {bid} punya 2 butir perlu dicek" in t
    assert f'href="/tinjau/{bid}"' in t


# --- tiket 05: bantuan di halaman Tinjau ---

ISTILAH_TINJAU = ["status-butir", "skor-otomatis", "skor-akhir", "override", "confidence", "disetujui", "setujui-massal"]


def _tinjau(tmp_path, dengan_antrean: bool, flag=()):
    rubrik = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    bid = st.buat_batch(2, "m")
    lap = st.simpan_laporan(bid, "123", "Ani", "a.pdf", "dinilai")
    butir = rubrik[2].semua_butir()[0].id
    st.simpan_butir(lap, butir, rasio=0.5, skor_otomatis=3.0, confidence=0.4, feedback="f", bukti=[], flag=list(flag),
                    status="perlu_dicek" if dengan_antrean else "otomatis", kriteria=[], tokens=1)
    c = TestClient(create_app(st, rubrik, kerja, lambda m: FakePenilai({})), base_url="http://localhost")
    return c.get(f"/tinjau/{bid}").text


@pytest.fixture(params=[False, True], ids=["kosong", "berisi"])
def tinjau(request, tmp_path):
    return _tinjau(tmp_path, request.param)


def test_tinjau_memuat_pengantar_dan_panel_tertutup(tinjau):
    assert re.search(r'<p class="pengantar"[^>]*>', tinjau)
    panel = re.search(r'<details[^>]*id="bantuan-tinjau"[^>]*>', tinjau)
    assert panel and " open" not in panel.group(0)
    assert 'href="/panduan#tinjau"' in tinjau


def test_tinjau_memuat_semua_istilah_di_panel(tinjau):
    for k in ISTILAH_TINJAU:
        assert re.search(rf'<dt[^>]*id="istilah-{k}"', tinjau), k


def test_tinjau_penanda_i_menunjuk_ke_istilah_yang_ada(tmp_path):
    h = _tinjau(tmp_path, True)
    tujuan = set(re.findall(r'<a class="info" href="#(istilah-[\w-]+)"', h))
    assert {f"istilah-{k}" for k in ISTILAH_TINJAU} <= tujuan
    for t in tujuan:
        assert re.search(rf'<dt[^>]*id="{t}"', h), t


def test_istilah_setujui_massal_menyebut_flag_dari_sumbernya():
    from menilai.store import FLAG_TAK_AMAN_MASSAL
    from menilai.web.umum import BANTUAN
    teks = BANTUAN["istilah"]["setujui-massal"][1]
    assert all(f in teks for f in FLAG_TAK_AMAN_MASSAL)


def test_panel_tinjau_tidak_menambah_tinggi_saat_tertutup():
    css = (ROOT / "src/menilai/web/static/style.css").read_text()
    assert re.search(r"\.bantuan-tinjau[^{]*\.bantuan\[open\][^{]*\{[^}]*position:\s*absolute", css)


def test_antrean_tinjau_kosong_menyebut_sebab_dan_satu_tindakan(tmp_path):
    h = _tinjau(tmp_path, False)
    kosong = re.search(r'<div class="kosong-ajakan">(.*?)</div>', h, re.S).group(1)
    assert "Semua butir sudah dicek" in kosong and "sudah Anda setujui" in kosong
    assert kosong.count("<a ") == 1


def test_tinjau_tanpa_batch_sama_sekali_satu_tindakan(tmp_path):
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    c = TestClient(create_app(st, muat_semua(ROOT / "rubrics"), kerja, lambda m: FakePenilai({})),
                   base_url="http://localhost")
    h = c.get("/tinjau").text
    kosong = re.search(r'<div class="kosong-ajakan">(.*?)</div>', h, re.S).group(1)
    assert "Belum ada batch" in kosong and kosong.count("<a ") == 1


def test_penjelasan_flag_tetap_di_samping_flag(tmp_path):
    from menilai.web.umum import PENJELASAN_FLAG
    h = _tinjau(tmp_path, True, flag=["confidence-rendah"])
    assert PENJELASAN_FLAG["confidence-rendah"] in h


# --- tiket 06: bantuan di halaman Detail laporan ---

ISTILAH_DETAIL = ["status-laporan", "status-butir", "skor-otomatis", "skor-akhir", "override", "disetujui", "total-kosong"]


def _detail(tmp_path, lengkap: bool = True):
    rubrik = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    bid = st.buat_batch(2, "m")
    lap = st.simpan_laporan(bid, "123", "Ani", "a.pdf", "dinilai")
    if lengkap:
        butir = rubrik[2].semua_butir()[0].id
        st.simpan_butir(lap, butir, rasio=0.5, skor_otomatis=3.0, confidence=0.4, feedback="f", bukti=[], flag=[],
                        status="perlu_dicek", kriteria=[], tokens=1)
    c = TestClient(create_app(st, rubrik, kerja, lambda m: FakePenilai({})), base_url="http://localhost")
    return c.get(f"/laporan/{lap}").text


@pytest.fixture(params=[False, True], ids=["tanpa-butir", "berisi"])
def detail(request, tmp_path):
    return _detail(tmp_path, request.param)


def test_detail_memuat_pengantar_dan_panel_tertutup(detail):
    assert re.search(r'<p class="pengantar"[^>]*>', detail)
    panel = re.search(r'<details[^>]*id="bantuan-detail"[^>]*>', detail)
    assert panel and " open" not in panel.group(0)
    assert 'href="/panduan#detail-laporan"' in detail


def test_detail_panel_memuat_semua_istilah(detail):
    for k in ISTILAH_DETAIL:
        assert re.search(rf'<dt[^>]*id="istilah-{k}"', detail), k


def test_detail_penanda_i_valid_dan_ada_di_status_dan_skor(tmp_path):
    h = _detail(tmp_path, True)
    tujuan = set(re.findall(r'<a class="info" href="#(istilah-[\w-]+)"', h))
    assert {"istilah-status-laporan", "istilah-status-butir", "istilah-skor-akhir", "istilah-skor-otomatis",
            "istilah-total-kosong"} <= tujuan
    for t in tujuan:
        assert re.search(rf'<dt[^>]*id="{t}"', h), t


def test_panduan_punya_anchor_detail_laporan(tmp_path):
    st = Store(tmp_path / "data" / "m.db")
    (tmp_path / "data" / "kerja").mkdir(parents=True)
    c = TestClient(create_app(st, muat_semua(ROOT / "rubrics"), tmp_path / "data" / "kerja", lambda m: FakePenilai({})),
                   base_url="http://localhost")
    assert 'id="detail-laporan"' in c.get("/panduan").text


# --- tiket 07: bantuan di Tabel batch/Ekspor ---

ISTILAH_TABEL = ["status-laporan", "total-kosong"]


def _tabel(tmp_path, lengkap: bool):
    rubrik = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    bid = st.buat_batch(2, "m")
    semua = rubrik[2].semua_butir()
    for nama in ("a.pdf", "b.pdf"):
        lap = st.simpan_laporan(bid, None, None, nama, "dinilai")
        for bt in semua if (lengkap or nama == "a.pdf") else semua[:1]:
            st.simpan_butir(lap, bt.id, rasio=0.5, skor_otomatis=3.0, confidence=0.9, feedback="f", bukti=[],
                            flag=[], status="otomatis", kriteria=[], tokens=1)
    c = TestClient(create_app(st, rubrik, kerja, lambda m: FakePenilai({})), base_url="http://localhost")
    return c.get(f"/batch/{bid}").text, bid


def test_tabel_memuat_pengantar_panel_tertutup_dan_istilah(tmp_path):
    h, _ = _tabel(tmp_path, True)
    assert re.search(r'<p class="pengantar"[^>]*>', h)
    panel = re.search(r'<details[^>]*id="bantuan-tabel"[^>]*>', h)
    assert panel and " open" not in panel.group(0)
    assert 'href="/panduan#tabel-ekspor"' in h
    for k in ISTILAH_TABEL:
        assert re.search(rf'<dt[^>]*id="istilah-{k}"', h), k


def test_tabel_penanda_i_valid(tmp_path):
    h, _ = _tabel(tmp_path, False)
    tujuan = set(re.findall(r'<a class="info" href="#(istilah-[\w-]+)"', h))
    assert {"istilah-total-kosong", "istilah-status-laporan"} <= tujuan
    for t in tujuan:
        assert re.search(rf'<dt[^>]*id="{t}"', h), t


def test_tabel_belum_lengkap_menyebut_jumlah_alasan_dan_tautan(tmp_path):
    h, bid = _tabel(tmp_path, False)
    kalimat = re.search(r'<p class="langkah-berikutnya"[^>]*>(.*?)</p>', h, re.S).group(1)
    assert "1 laporan belum lengkap, jadi total kosong" in kalimat
    assert re.search(r'href="/laporan/\d+#b-[\w.-]+"', kalimat)


def test_tabel_semua_lengkap_siap_diekspor(tmp_path):
    h, _ = _tabel(tmp_path, True)
    assert "Semua laporan lengkap; siap diekspor" in h


# --- tiket 08: bantuan di Rubrik, Sistem, Pengaturan, Konsol, Bandingkan ---

def _halaman_lain(tmp_path) -> dict[str, tuple[str, str]]:
    """nama halaman -> (HTML, anchor di /panduan)."""
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    rubrik = muat_semua(ROOT / "rubrics")
    lap = st.simpan_laporan(st.buat_batch(2, "m"), "123", "Ani", "a.pdf", "dinilai")
    butir = rubrik[2].semua_butir()[0].id
    c = TestClient(create_app(st, rubrik, kerja, lambda m: FakePenilai({})), base_url="http://localhost")
    return {
        "rubrik": (c.get("/rubrik").text, "rubrik"),
        "rubrik-edit": (c.get("/rubrik/2/ubah").text, "rubrik"),
        "sistem": (c.get("/sistem").text, "sistem"),
        "pengaturan": (c.get("/pengaturan").text, "pengaturan"),
        "konsol": (c.get("/konsol").text, "konsol"),
        "laci": (c.get("/").text, "konsol"),
        "bandingkan": (c.get(f"/bandingkan/{lap}/{butir}").text, "bandingkan"),
    }


@pytest.fixture
def lain(tmp_path):
    return _halaman_lain(tmp_path)


@pytest.mark.parametrize("nama", ["rubrik", "rubrik-edit", "sistem", "pengaturan", "konsol", "laci", "bandingkan"])
def test_halaman_lain_memuat_pengantar_panel_tertutup_dan_i_valid(lain, nama):
    h, anchor = lain[nama]
    kunci = nama.split("-")[0] if nama != "laci" else "laci"
    assert re.search(r'<p class="pengantar"[^>]*>', h)
    assert f'href="#bantuan-{kunci}"' in h
    panel = re.search(rf'<details[^>]*id="bantuan-{kunci}"[^>]*>', h)
    assert panel and " open" not in panel.group(0)
    assert f'href="/panduan#{anchor}"' in h
    for t in re.findall(r'<a class="info" href="#(istilah-[\w-]+)"', h):
        assert re.search(rf'<dt[^>]*id="{t}"', h), t
    ids = re.findall(r'id="((?:istilah|bantuan)-[\w-]+)"', h)
    assert len(ids) == len(set(ids)), "id bantuan ganda"


def test_panduan_punya_anchor_halaman_lain(tmp_path):
    h = _client(tmp_path, False).get("/panduan").text
    for a in ("rubrik", "sistem", "pengaturan", "konsol", "bandingkan"):
        assert f'id="{a}"' in h


def test_rubrik_kosong_menyebut_sebab_dan_satu_tindakan(tmp_path):
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    h = TestClient(create_app(st, {}, kerja, lambda m: FakePenilai({})), base_url="http://localhost").get("/rubrik").text
    kosong = re.search(r'<div class="kosong-ajakan">(.*?)</div>', h, re.S).group(1)
    assert "Belum ada rubrik" in kosong and "rubrics/" in kosong


def test_hasil_cari_kosong_menyarankan_satu_tindakan():
    js = (ROOT / "src/menilai/web/static/palet.js").read_text()
    assert "Tidak ada hasil untuk" in js and "Coba NIM, nama, atau butir" in js


def test_riwayat_proses_kosong_menyebut_tindakan(tmp_path):
    h = _halaman_lain(tmp_path)["konsol"][0]
    assert "Belum ada proses. Jalankan perintah di atas." in h


# --- tiket 09: bantuan di halaman Kalibrasi dan layar penilaian buta ---

ISTILAH_KALIBRASI = ["sampel", "nilai-buta", "mae", "kalibrasi-buruk", "n-sampel", "indikator-kasar"]


def _kalibrasi(tmp_path):
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    bid = st.buat_batch(2, "m")
    lap = st.simpan_laporan(bid, "123", "Ani", "a.pdf", "dinilai")
    c = TestClient(create_app(st, muat_semua(ROOT / "rubrics"), kerja, lambda m: FakePenilai({})),
                   base_url="http://localhost")
    c.post(f"/kalibrasi/batch/{bid}/sampel", headers={"X-Menilai": "1"})
    return c.get(f"/kalibrasi?batch={bid}").text, c.get(f"/kalibrasi/batch/{bid}/sampel/{lap}").text


@pytest.fixture
def kalibrasi(tmp_path):
    return _kalibrasi(tmp_path)


def test_kalibrasi_memuat_pengantar_panel_tertutup_dan_istilah(kalibrasi):
    h = kalibrasi[0]
    assert re.search(r'<p class="pengantar"[^>]*>', h)
    panel = re.search(r'<details[^>]*id="bantuan-kalibrasi"[^>]*>', h)
    assert panel and " open" not in panel.group(0)
    assert 'href="/panduan#kalibrasi"' in h
    for k in ISTILAH_KALIBRASI:
        assert re.search(rf'<dt[^>]*id="istilah-{k}"', h), k


def test_kalibrasi_penanda_i_valid_dan_id_tidak_ganda(kalibrasi):
    h = kalibrasi[0]
    tujuan = set(re.findall(r'<a class="info" href="#(istilah-[\w-]+)"', h))
    assert tujuan
    for t in tujuan:
        assert re.search(rf'<dt[^>]*id="{t}"', h), t
    ids = re.findall(r'id="((?:istilah|bantuan)-[\w-]+)"', h)
    assert len(ids) == len(set(ids))


def test_layar_buta_punya_panel_tertutup_tanpa_istilah_engine(kalibrasi):
    h = kalibrasi[1]
    panel = re.search(r'<details[^>]*id="bantuan-nilai-buta"[^>]*>', h)
    assert panel and " open" not in panel.group(0)
    assert 'href="/panduan#kalibrasi"' in h
    assert re.search(r'<dt[^>]*id="istilah-nilai-buta"', h)
    from menilai.web.umum import PENJELASAN_FLAG
    assert not any(t in h for t in PENJELASAN_FLAG.values())
    assert 'id="istilah-kalibrasi-buruk"' not in h and 'id="istilah-mae"' not in h
    for t in re.findall(r'<a class="info" href="#(istilah-[\w-]+)"', h):
        assert re.search(rf'<dt[^>]*id="{t}"', h), t


def test_panduan_punya_bagian_kalibrasi(tmp_path):
    h = _client(tmp_path, False).get("/panduan").text
    assert 'id="kalibrasi"' in h and "kalibrasi-buruk" in h


def test_web_ui_md_tidak_lagi_memuat_bagian_kalibrasi_sementara():
    assert "## Kalibrasi (`/kalibrasi`)" not in (ROOT / "docs/web-ui.md").read_text()
