"""Task 19 (web terpusat): bandingkan berdampingan (flag mirip-tinggi) dan pencarian global / palet perintah."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app
from sintetis import pdf_modul2

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "src" / "menilai" / "web"
PALET = WEB / "static" / "palet.js"
JAWAB_A = "rahasia-ani <b>tebal</b> jawaban ssh ke server"
JAWAB_B = "rahasia-budi jawaban ssh ke server juga"


def _butir(st, lap, bid, skor=4.0, flag=(), **kw):
    args = dict(rasio=0.5, skor_otomatis=skor, confidence=0.9, feedback=f"umpan-balik-{bid}",
                bukti=[], flag=list(flag), status="perlu_dicek", kriteria=[], tokens=1)
    args.update(kw)
    st.simpan_butir(lap, bid, **args)


@pytest.fixture
def env(tmp_path):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    folder = tmp_path / "laporan"
    folder.mkdir()
    pdf_modul2(folder / "a.pdf", nim="111", nama="Ani Pertama")
    pdf_modul2(folder / "b.pdf", nim="222", nama="Budi Kedua")
    b1, b2 = [b.id for b in rubrics[2].semua_butir()][:2]
    bid = st.buat_batch(2, "model-x", folder=str(folder))
    la = st.simpan_laporan(bid, "111", "Ani Pertama", "a.pdf", "dinilai")
    lb = st.simpan_laporan(bid, "222", "Budi Kedua", "b.pdf", "dinilai")
    _butir(st, la, b1, flag=["mirip-tinggi"], mirip_dengan="222", mirip_skor=0.912)
    _butir(st, lb, b1, skor=3.5, flag=["mirip-tinggi"], mirip_dengan="111", mirip_skor=0.912)
    _butir(st, la, b2)
    st.simpan_jawaban(la, b1, JAWAB_A, [], True, halaman=2)
    st.simpan_jawaban(lb, b1, JAWAB_B, [], True, halaman=3)
    app = create_app(st, rubrics, kerja, lambda m: FakePenilai({}))
    return dict(st=st, c=TestClient(app, base_url="http://localhost"), bid=bid, la=la, lb=lb, b1=b1, b2=b2,
                app=app, folder=folder)


# ---- bandingkan ----
def test_bandingkan_menampilkan_dua_jawaban(env):
    r = env["c"].get(f"/bandingkan/{env['la']}/{env['b1']}")
    assert r.status_code == 200
    t = r.text
    assert "rahasia-ani &lt;b&gt;tebal&lt;/b&gt;" in t and "rahasia-budi" in t   # teks keduanya, di-escape
    assert "Ani Pertama" in t and "Budi Kedua" in t and "111" in t and "222" in t
    assert "91%" in t
    # penampil interaktif satu (penampil.js satu instans) untuk sisi pertama, di halaman jawabannya
    assert t.count('id="penampil-pdf"') == 1
    m = re.search(r'<div [^>]*id="penampil-pdf"[^>]*>', t)
    assert f'data-src="/dokumen/{env["la"]}.pdf"' in m.group(0) and 'data-halaman-awal="2"' in m.group(0)
    # sisi kedua: PDF dibuka di penampil bawaan peramban pada halaman jawabannya
    assert f'href="/dokumen/{env["lb"]}.pdf#page=3"' in t
    assert f'href="/laporan/{env["lb"]}#b-{env["b1"]}"' in t
    assert f'href="/bandingkan/{env["lb"]}/{env["b1"]}?dengan={env["la"]}"' in t   # tukar sisi
    assert '<script type="module" src="/static/penampil.js">' in t


def test_bandingkan_tanpa_pasangan_pesan_jelas(env):
    c, st = env["c"], env["st"]
    t = c.get(f"/bandingkan/{env['la']}/{env['b2']}").text      # tanpa flag, tanpa pasangan
    assert "Tidak ada jawaban mirip yang tercatat untuk butir ini" in t and 'id="penampil-pdf"' not in t
    # batch lama: flag ada, pasangan belum tersimpan -> arahkan ke melanjutkan batch
    _butir(st, env["la"], env["b2"], flag=["mirip-tinggi"])
    t = c.get(f"/bandingkan/{env['la']}/{env['b2']}").text
    assert "Pasangan tidak tersimpan" in t and f"--batch {env['bid']}" in t
    # pasangan tercatat tetapi laporannya sudah tidak ada di batch
    _butir(st, env["la"], env["b2"], flag=["mirip-tinggi"], mirip_dengan="999", mirip_skor=0.9)
    t = c.get(f"/bandingkan/{env['la']}/{env['b2']}").text
    assert "NIM 999 tidak ditemukan di batch" in t
    assert c.get(f"/bandingkan/{env['la']}/zzz").status_code == 404
    assert c.get(f"/bandingkan/99999/{env['b1']}").status_code == 404
    assert c.get(f"/bandingkan/{env['la']}/{env['b1']}?dengan=99999").status_code == 404


def _rasio(ta, tb):
    from menilai.heuristik import kemiripan
    return round(kemiripan({"a": ta, "b": tb})[("a", "b")] * 100)


def _persen(t):
    m = re.search(r"kemiripan teks (\d+)%", t)
    return int(m.group(1)) if m else None


def test_bandingkan_nim_ganda_menampilkan_yang_paling_mirip_dengan_persen_langsung(env):
    """NIM pasangan ada di dua laporan: rasio tersimpan tidak jelas milik yang mana, jadi tiap kandidat dihitung
    langsung, yang paling mirip ditampilkan, dan persen yang tampil milik laporan yang tampil."""
    st = env["st"]
    pdf_modul2(env["folder"] / "c.pdf", nim="222", nama="Budi Salinan")
    lc = st.simpan_laporan(env["bid"], "222", "Budi Salinan", "c.pdf", "dinilai")
    st.simpan_jawaban(lc, env["b1"], JAWAB_A, [], True, halaman=4)       # salinan persis jawaban A
    t = env["c"].get(f"/bandingkan/{env['la']}/{env['b1']}").text
    assert "Budi Salinan" in t and f'href="/dokumen/{lc}.pdf#page=4"' in t
    assert _persen(t) == _rasio(JAWAB_A, JAWAB_A) == 100                 # bukan 91% tersimpan
    assert "NIM yang sama muncul di beberapa laporan; ditampilkan yang paling mirip" in t
    assert f'href="/bandingkan/{env["la"]}/{env["b1"]}?dengan={env["lb"]}"' in t


def test_bandingkan_dengan_duplikat_lain_menampilkan_persen_langsungnya(env):
    st = env["st"]
    pdf_modul2(env["folder"] / "c.pdf", nim="222", nama="Budi Salinan")
    lc = st.simpan_laporan(env["bid"], "222", "Budi Salinan", "c.pdf", "dinilai")
    st.simpan_jawaban(lc, env["b1"], JAWAB_A, [], True, halaman=4)
    t = env["c"].get(f"/bandingkan/{env['la']}/{env['b1']}?dengan={env['lb']}").text
    assert "Budi Kedua" in t and "rahasia-budi" in t
    assert _persen(t) == _rasio(JAWAB_A, JAWAB_B) != 91
    assert f'href="/bandingkan/{env["la"]}/{env["b1"]}?dengan={lc}"' in t


def test_bandingkan_nim_ganda_seri_memilih_id_tertinggi(env):
    st = env["st"]
    pdf_modul2(env["folder"] / "c.pdf", nim="222", nama="Budi Salinan")
    lc = st.simpan_laporan(env["bid"], "222", "Budi Salinan", "c.pdf", "dinilai")
    st.simpan_jawaban(lc, env["b1"], JAWAB_B, [], True, halaman=4)       # sama persis dengan lb
    t = env["c"].get(f"/bandingkan/{env['la']}/{env['b1']}").text
    assert f'href="/dokumen/{lc}.pdf#page=4"' in t and _persen(t) == _rasio(JAWAB_A, JAWAB_B)


def test_bandingkan_pasangan_tunggal_memakai_persen_tersimpan(env):
    assert _persen(env["c"].get(f"/bandingkan/{env['la']}/{env['b1']}").text) == 91


def test_detail_dan_tinjau_menautkan_bandingkan(env):
    t = env["c"].get(f"/laporan/{env['la']}").text
    assert f'href="/bandingkan/{env["la"]}/{env["b1"]}"' in t
    assert "Bandingkan dengan NIM 222 (91%)" in t
    t = env["c"].get(f"/tinjau/{env['bid']}?i=1").text
    assert "/bandingkan/" in t and "Bandingkan dengan NIM" in t


# ---- pencarian global ----
def _cari(env, q):
    r = env["c"].get("/api/cari", params={"q": q})
    assert r.status_code == 200
    return r.json()


def test_cari_nim_parsial(env):
    hasil = _cari(env, "22")
    lap = [h for h in hasil if h["jenis"] == "laporan"]
    assert lap and lap[0]["href"] == f"/laporan/{env['lb']}" and "222" in lap[0]["label"]
    assert all(set(h) == {"jenis", "label", "href"} for h in hasil)
    assert [h["href"] for h in _cari(env, "ANI") if h["jenis"] == "laporan"] == [f"/laporan/{env['la']}"]
    assert [h["href"] for h in _cari(env, "b.pdf") if h["jenis"] == "laporan"] == [f"/laporan/{env['lb']}"]


def test_cari_butir_dan_modul(env):
    hasil = _cari(env, env["b1"])
    assert any(h["jenis"] == "butir" and h["href"] == "/rubrik#modul-2" for h in hasil)
    assert any(h["jenis"] == "modul" and h["href"] == "/rubrik#modul-2" for h in _cari(env, "modul 2"))
    assert any(h["jenis"] == "aksi" and h["href"] == "/konsol" for h in _cari(env, "kons"))


def test_cari_membatasi_20_hasil(env):
    for i in range(30):
        env["st"].simpan_laporan(env["bid"], f"7770{i:02d}", f"Mhs {i}", f"x{i}.pdf", "dinilai")
    hasil = _cari(env, "7770")
    assert len(hasil) == 20 and all(h["jenis"] == "laporan" for h in hasil)
    assert env["c"].get("/api/cari", params={"q": "x" * 81}).status_code == 422


def test_cari_query_kosong_mengembalikan_aksi_umum(env):
    hasil = _cari(env, "")
    assert hasil and all(h["jenis"] == "aksi" for h in hasil)
    href = {h["href"] for h in hasil}
    assert {"/", "/tinjau", "/rubrik", "/kalibrasi", "/sistem", "/konsol"} <= href
    assert any(h["href"].startswith("/#ekspor") for h in hasil)
    assert "/pengaturan" in href
    env["app"].state.templates.env.globals["fitur_aktif"]["pengaturan"] = False
    assert "/pengaturan" not in {h["href"] for h in _cari(env, "")}   # menu nonaktif tidak ditawarkan
    env["app"].state.templates.env.globals["fitur_aktif"]["pengaturan"] = True
    env["app"].state.templates.env.globals["fitur_aktif"]["tinjau"] = False
    assert "/tinjau" not in {h["href"] for h in _cari(env, "")}


def test_cari_tidak_menyertakan_isi_jawaban(env):
    assert [h for h in _cari(env, "rahasia") if h["jenis"] != "aksi"] == []    # teks jawaban tidak dicari
    assert [h for h in _cari(env, "umpan-balik") if h["jenis"] != "aksi"] == []
    mentah = json.dumps(_cari(env, "111") + _cari(env, "222") + _cari(env, ""))
    assert "rahasia" not in mentah and "umpan-balik" not in mentah


def test_cari_wildcard_di_escape(env):
    env["st"].simpan_laporan(env["bid"], "333", "Cici", "c_d.pdf", "dinilai")
    assert [h["href"] for h in _cari(env, "_") if h["jenis"] == "laporan"] == [
        f"/laporan/{env['st'].laporan_batch(env['bid'])[-1]['id']}"]
    assert [h for h in _cari(env, "%") if h["jenis"] == "laporan"] == []


# ---- palet: markup dan kontrak JS ----
def test_base_memuat_palet_dan_tombol_di_bilah(env):
    t = env["c"].get("/").text
    assert '<script src="/static/palet.js" defer></script>' in t
    m = re.search(r'<button [^>]*data-palet-buka[^>]*>', t)
    assert m and 'aria-keyshortcuts="Control+K Meta+K"' in m.group(0) and 'aria-haspopup="dialog"' in m.group(0)
    assert env["c"].get("/static/palet.js").status_code == 200


def test_palet_js_aksesibel_dan_aman():
    js = PALET.read_text(encoding="utf-8")
    for kata in ('role", "dialog"', 'aria-modal', 'role", "listbox"', 'role", "option"', "aria-activedescendant",
                 '"ArrowDown"', '"ArrowUp"', '"Enter"', '"Escape"', '"Tab"', "textContent", "150",
                 "/api/cari", "isComposing", "Tidak ada hasil untuk", "inert"):
        assert kata in js, kata
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "outerHTML" not in js
    assert len(js.splitlines()) <= 400
    # Enter saat debounce/fetch masih tertunda menunggu hasil baru, bukan membuka pilihan basi
    assert "enterTunda" in js and "menunggu" in js
    # Ctrl/Cmd+K di dalam terminal xterm tidak dibajak palet
    m = re.search(r"if \(!terbuka\) \{(.*?)\n    \}", js, re.S)
    assert m and ".xterm" in m.group(1)
    css = (WEB / "static" / "style.css").read_text(encoding="utf-8")
    assert re.search(r"prefers-reduced-motion: no-preference\)\s*\{[^}]*\.palet", css), "animasi palet hanya tanpa reduced-motion"


def test_bandingkan_berpasangan_memuat_bantuan_dan_i_valid(env):
    t = env["c"].get(f"/bandingkan/{env['la']}/{env['b1']}").text
    assert 'id="bantuan-bandingkan"' in t
    assert re.search(r'<a class="info" href="#istilah-kemiripan"', t) and 'id="istilah-kemiripan"' in t
