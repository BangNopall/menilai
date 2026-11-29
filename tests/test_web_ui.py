"""Tes UI web: token warna (kontras WCAG), kerangka halaman, aksesibilitas dasar."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Menilai": "1"}  # POST /batch memulai job: wajib header (Task 6)
WEB = ROOT / "src" / "menilai" / "web"
CSS = WEB / "static" / "style.css"
STYLE_UI = CSS

STATUS_WAJIB = {"otomatis", "perlu_dicek", "override", "menunggu", "gagal"}


def _luminans(hex_warna: str) -> float:
    h = hex_warna.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    kanal = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        kanal.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = kanal
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def kontras(hex_a: str, hex_b: str) -> float:
    """Rasio kontras WCAG 2.x antara dua warna hex (#rrggbb atau #rgb)."""
    la, lb = _luminans(hex_a), _luminans(hex_b)
    terang, gelap = max(la, lb), min(la, lb)
    return (terang + 0.05) / (gelap + 0.05)


def test_kontras_rumus_wcag():
    assert kontras("#000000", "#ffffff") == pytest.approx(21.0)
    assert kontras("#fff", "#fff") == pytest.approx(1.0)
    assert kontras("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)


def _token_mode() -> dict[str, dict[str, str]]:
    css = (WEB / "static" / "tokens.css").read_text(encoding="utf-8")  # token warna pindah ke tokens.css
    gelap = re.search(r"@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)\s*\{\s*:root\s*\{([^}]*)\}", css)
    terang = re.search(r":root\s*\{([^}]*)\}", css)
    assert terang and gelap, "tokens.css harus punya :root dan :root di dalam prefers-color-scheme: dark"
    assert terang.start() < gelap.start(), ":root terang harus berdiri sendiri sebelum blok gelap"

    def ambil(isi: str) -> dict[str, str]:
        return dict(re.findall(r"--([a-z0-9_-]+)\s*:\s*(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\b", isi))

    return {"terang": ambil(terang.group(1)), "gelap": ambil(gelap.group(1))}


def test_token_status_memenuhi_kontras_4_5_mode_terang_dan_gelap():
    for mode, tok in _token_mode().items():
        status = {m.group(1) for k in tok if (m := re.fullmatch(r"status-([a-z_]+)-teks", k))}
        assert STATUS_WAJIB <= status, f"{mode}: token status kurang {STATUS_WAJIB - status}"
        for s in status:
            teks, latar = tok[f"status-{s}-teks"], tok.get(f"status-{s}-latar")
            assert latar, f"{mode}: --status-{s}-latar tidak ada"
            assert kontras(teks, latar) >= 4.5, f"{mode} {s}: {teks} di {latar} = {kontras(teks, latar):.2f}"


def test_token_teks_dasar_memenuhi_kontras_4_5():
    for mode, tok in _token_mode().items():
        for depan in ("tinta", "tinta-redup", "koreksi", "galat", "lulus", "pensil"):
            for latar in ("kertas", "lembar"):
                r = kontras(tok[depan], tok[latar])
                assert r >= 4.5, f"{mode}: --{depan} di --{latar} = {r:.2f}"


def test_tidak_ada_aset_eksternal():
    # vendor pihak ketiga (xterm) diperiksa terpisah: test_vendor_xterm_tidak_memuat_aset_luar
    berkas = [p for p in WEB.rglob("*") if p.suffix in {".css", ".html", ".js"}
              and "vendor" not in p.relative_to(WEB).parts]
    assert berkas
    for p in berkas:
        teks = p.read_text(encoding="utf-8")
        for pola in ("http://", "https://", "@import url("):
            assert pola not in teks, f"{p.relative_to(WEB)} memuat {pola!r}"


@pytest.fixture
def client(tmp_path):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    app = create_app(st, rubrics, kerja, lambda m: FakePenilai({}))
    return TestClient(app, base_url="http://localhost")


@pytest.mark.parametrize("path,aktif", [("/", "Batch"), ("/rubrik", "Rubrik")])
def test_halaman_memuat_lompat_ke_konten_dan_lang_id(client, path, aktif):
    t = client.get(path).text
    assert '<html lang="id">' in t
    lompat = re.search(r'<a [^>]*href="#([\w-]+)"[^>]*>\s*Lompat ke konten\s*</a>', t)
    assert lompat, "tautan 'Lompat ke konten' tidak ada"
    assert t.index(lompat.group(0)) < t.index("<nav"), "tautan lompat harus sebelum navigasi"
    assert re.search(rf'<main [^>]*id="{lompat.group(1)}"', t), "target lompat harus <main>"
    terkini = re.findall(r'<a [^>]*aria-current="page"[^>]*>([^<]+)</a>', t)
    assert terkini == [aktif]


def test_fokus_terlihat_didefinisikan():
    css = CSS.read_text(encoding="utf-8")
    aturan = re.search(r":focus-visible\s*\{([^}]*)\}", css)
    assert aturan and "outline" in aturan.group(1)


def test_reduced_motion_dihormati():
    css = CSS.read_text(encoding="utf-8")
    assert re.search(r"@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)", css)


def test_kelas_komponen_dasar_tersedia():
    css = CSS.read_text(encoding="utf-8")
    for sel in (".bilah-kiri", ".halaman", ".kartu", ".lencana[data-status", ".strip-ringkasan",
                ".tombol", ".tombol-utama", ".visually-hidden"):
        assert sel in css, f"{sel} tidak ada di style.css"


# ---- Task 8: halaman Batch ----
def _app(tmp_path, **kw):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True, exist_ok=True)
    fp = kw.pop("penilai", lambda m: FakePenilai({}))
    return create_app(st, rubrics, kerja, fp, **kw), st


def _c(tmp_path, **kw):
    app, st = _app(tmp_path, **kw)
    return TestClient(app, base_url="http://localhost"), st


def _pdf_kecil():
    import pymupdf
    d = pymupdf.open()
    d.new_page().insert_text((72, 100), "Laporan Praktikum Modul 2")
    return d.tobytes()


def test_form_memakai_select_model_dari_daftar_model(tmp_path):
    from menilai.web import MODEL_DEFAULT
    c, _ = _c(tmp_path, daftar_model=lambda: ["alfa-1", MODEL_DEFAULT, "beta-2"])
    t = c.get("/").text
    sel = re.search(r'<select[^>]*name="model"[^>]*>(.*?)</select>', t, re.S)
    assert sel, "select name=model tidak ada"
    opsi = sel.group(1)
    assert 'value="alfa-1"' in opsi and 'value="beta-2"' in opsi
    assert re.search(rf'<option value="{re.escape(MODEL_DEFAULT)}"[^>]*selected', opsi)
    assert "Model lain" in opsi
    assert 'name="model_lain"' in t
    assert not re.search(r'<input[^>]*name="model"[^>]*>', t)  # tepat satu kendali bernama model


@pytest.mark.parametrize("daftar", [None, lambda: [], lambda: (_ for _ in ()).throw(RuntimeError("agy mati"))])
def test_form_jatuh_ke_input_teks_bila_daftar_kosong_dengan_catatan(tmp_path, daftar):
    from menilai.web import MODEL_DEFAULT
    c, _ = _c(tmp_path, daftar_model=daftar)
    r = c.get("/")
    assert r.status_code == 200
    t = r.text
    assert re.search(rf'<input[^>]*name="model"[^>]*value="{re.escape(MODEL_DEFAULT)}"', t)
    assert not re.search(r'<select[^>]*name="model"', t)
    live = re.search(r'<[^>]*aria-live="polite"[^>]*>(.*?)</', t, re.S)
    assert live and "agy belum terpasang atau belum login" in t[live.start():live.start() + 400]


def test_model_lain_dipakai_dan_tetap_divalidasi_regex_di_server(tmp_path):
    c, st = _c(tmp_path, daftar_model=lambda: ["alfa-1"])
    berkas = [("files", ("a.pdf", _pdf_kecil(), "application/pdf"))]
    buruk = c.post("/batch", headers=H, data={"modul": "2", "model": "__lain__", "model_lain": "x; rm -rf /",
                                   "jobs": "1"}, files=berkas)
    assert buruk.status_code == 400 and not st.daftar_batch()
    buruk2 = c.post("/batch", headers=H, data={"modul": "2", "model": "$(x)", "jobs": "1"}, files=berkas)
    assert buruk2.status_code == 400
    ok = c.post("/batch", headers=H, data={"modul": "2", "model": "__lain__", "model_lain": "model-baru-9",
                                "jobs": "1"}, files=berkas, follow_redirects=False)
    assert ok.status_code == 303
    assert st.daftar_batch()[-1]["model"] == "model-baru-9"


def test_daftar_model_di_cache_60_detik_dan_diperbarui_sesudahnya(tmp_path):
    waktu = [1000.0]
    n = []

    def daftar():
        n.append(1)
        return [f"m{len(n)}"]
    c, _ = _c(tmp_path, daftar_model=daftar, jam=lambda: waktu[0])
    assert 'value="m1"' in c.get("/").text
    waktu[0] += 59
    assert 'value="m1"' in c.get("/").text and len(n) == 1
    waktu[0] += 2
    assert 'value="m2"' in c.get("/").text and len(n) == 2


def test_dropzone_punya_label_dan_input_file_terhubung(client):
    t = client.get("/").text
    inp = re.search(r'<input[^>]*type="file"[^>]*>', t)
    assert inp and 'name="files"' in inp.group(0) and "multiple" in inp.group(0)
    idm = re.search(r'id="([\w-]+)"', inp.group(0))
    assert idm
    lab = re.search(rf'<label[^>]*for="{idm.group(1)}"[^>]*>(.*?)</label>', t, re.S)
    assert lab and "<input" in lab.group(1), "input file harus dibungkus label for=id"
    assert "display:none" not in t.replace(" ", "")
    assert 'data-daftar-berkas' in t and 'aria-live' in t


def test_riwayat_batch_kosong_menampilkan_ajakan_unggah(client):
    t = client.get("/").text
    assert "Belum ada batch" in t
    assert re.search(r'<a[^>]*href="#unggah"[^>]*>', t) and 'id="unggah"' in t


def test_riwayat_batch_memakai_lencana_data_status(tmp_path):
    c, st = _c(tmp_path)
    bid = st.buat_batch(2, "m")
    st.set_batch_status(bid, "selesai")
    t = c.get("/").text
    assert re.search(r'<span class="lencana ber-glif" data-status="selesai"[^>]*>.*?Status batch: selesai', t)
    assert re.search(r'<td class="nowrap"><a href="/batch/\d+">Batch', t)


def test_galat_pemeriksaan_agy_ditampilkan_di_form(tmp_path):
    from menilai.penilai import AgyKonfigurasiError

    class Tolak(FakePenilai):
        def cek_konfigurasi(self):
            raise AgyKonfigurasiError("agy belum login")
    c, st = _c(tmp_path, penilai=lambda m: Tolak({}))
    r = c.post("/batch", headers=H, data={"modul": "2", "model": "m", "jobs": "1"},
               files=[("files", ("a.pdf", _pdf_kecil(), "application/pdf"))])
    assert r.status_code == 400
    m = re.search(r'role="alert"[^>]*>(.*?)</', r.text, re.S)
    assert m and "agy belum login" in m.group(1)
    assert 'enctype="multipart/form-data"' in r.text  # halaman form utuh, bukan halaman kosong


def test_galat_tipe_berkas_ditampilkan_di_form(client):
    r = client.post("/batch", headers=H, data={"modul": "2", "model": "m", "jobs": "1"},
                    files=[("files", ("a.exe", b"x", "application/octet-stream"))])
    assert r.status_code == 400 and 'role="alert"' in r.text and ".pdf" in r.text


def test_daftar_model_lambat_tidak_memblokir_permintaan_lain(tmp_path):
    import threading
    mulai, lepas = threading.Event(), threading.Event()

    def lambat():
        mulai.set()
        lepas.wait(5)
        return ["m-lambat"]
    c, _ = _c(tmp_path, daftar_model=lambat, jam=lambda: 1000.0)
    hasil = {}
    t = threading.Thread(target=lambda: hasil.update(r=c.get("/")))
    t.start()
    assert mulai.wait(5)
    # permintaan kedua saat agy masih lambat: segera dilayani dengan fallback
    sel = threading.Thread(target=lambda: hasil.update(r2=c.get("/")))
    sel.start()
    sel.join(2)
    assert not sel.is_alive(), "permintaan kedua terblokir menunggu daftar_model"
    assert hasil["r2"].status_code == 200 and 'name="model"' in hasil["r2"].text
    assert "agy belum terpasang" in hasil["r2"].text
    lepas.set()
    t.join(5)
    assert 'value="m-lambat"' in hasil["r"].text


def test_kegagalan_daftar_model_dicache_pendek_lalu_dicoba_lagi(tmp_path):
    waktu = [1000.0]
    n = []

    def daftar():
        n.append(1)
        if len(n) == 1:
            raise RuntimeError("agy belum login")
        return ["pulih-1"]
    c, _ = _c(tmp_path, daftar_model=daftar, jam=lambda: waktu[0])
    assert 'value="pulih-1"' not in c.get("/").text and len(n) == 1
    waktu[0] += 9
    assert 'value="pulih-1"' not in c.get("/").text and len(n) == 1  # masih dalam 10 s
    waktu[0] += 2
    t = c.get("/").text
    assert len(n) == 2 and 'value="pulih-1"' in t and re.search(r'<select[^>]*name="model"', t)


# ---- Task 9: hover baris tidak menghapus isian sel status ----
def test_hover_baris_tidak_menghapus_isian_status_sel():
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)
    hover = []
    for sel, isi in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for s in sel.split(","):
            s = s.strip()
            if ".nilai" in s and ":hover" in s and "background" in isi:
                hover.append(s)
    assert hover, "harus ada tint hover baris tabel nilai"
    for s in hover:
        # sel sasaran (bagian terakhir) wajib mengecualikan sel berkelas status st-*
        target = s.split()[-1]
        assert target.startswith("td") and ':not([class*="st-"])' in target, s


def test_gulir_riwayat_batch_tidak_memakai_tinggi_maksimum(tmp_path):
    """max-height/overflow:auto untuk header sticky hanya untuk tabel nilai (.gulir-tabel),
    bukan .gulir polos yang juga dipakai daftar riwayat batch."""
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)
    tinggi = [sel for sel, isi in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if "max-height" in isi]
    for sel in tinggi:
        for s in sel.split(","):
            assert not re.search(r"\.gulir(?![\w-])", s.strip()), f"max-height mengenai .gulir polos: {s.strip()}"
    assert any(".gulir-tabel" in sel for sel in tinggi), ".gulir-tabel harus punya max-height"
    c, st = _c(tmp_path)
    st.set_batch_status(st.buat_batch(2, "m"), "selesai")
    t = c.get("/").text
    wadah = re.search(r'<div class="(gulir[^"]*)"', t)
    assert wadah and wadah.group(1) == "gulir", wadah and wadah.group(1)


# ---- Task 10: halaman detail ----
JS = WEB / "static" / "app.js"


def test_pintasan_js_dilewati_saat_mengetik_atau_dengan_modifier():
    js = JS.read_text(encoding="utf-8")
    m = re.search(r"function abaikanPintasan\(e\)\s*\{(.*?)\n  \}", js, re.S)
    assert m, "penjaga pintasan tidak ada"
    jaga = m.group(1)
    for kata in ("INPUT", "TEXTAREA", "SELECT", "isContentEditable", "ctrlKey", "metaKey", "altKey"):
        assert kata in jaga, kata
    for kunci in ('"j"', '"k"', '"n"'):
        assert kunci in js
    assert "abaikanPintasan(e)" in js
    assert "prefers-reduced-motion" in js and "scrollIntoView" in js


def test_js_tidak_memakai_innerhtml_untuk_nama_berkas_atau_jawaban():
    js = JS.read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "outerHTML" not in js


def test_bilah_tinjau_tidak_menutupi_fokus():
    css = CSS.read_text(encoding="utf-8")
    assert re.search(r"\.bilah-tinjau\s*\{[^}]*position:\s*sticky[^}]*bottom:\s*0", css)
    assert re.search(r"scroll-padding-bottom", css), "fokus/lompatan tidak boleh tertutup bilah bawah"


def test_base_html_punya_ikon_data_uri_agar_tak_ada_404_favicon():
    base = (ROOT / "src" / "menilai" / "web" / "templates" / "base.html").read_text(encoding="utf-8")
    assert '<link rel="icon" href="data:,">' in base


# ---- Task 5 (web terpusat): shell dan token desain ----
TOKENS = WEB / "static" / "tokens.css"
BASE = WEB / "templates" / "base.html"
FONTS = WEB / "static" / "vendor" / "fonts"
MENU = [("Batch", "/"), ("Tinjau", "/tinjau"), ("Rubrik", "/rubrik"),
        ("Kalibrasi", "/kalibrasi"), ("Sistem", "/sistem"), ("Pengaturan", "/pengaturan")]


def _nav(t: str) -> str:
    m = re.search(r'<nav [^>]*aria-label="Menu utama"[^>]*>(.*?)</nav>', t, re.S)
    assert m, 'landmark <nav aria-label="Menu utama"> tidak ada'
    return m.group(1)


def test_nav_memuat_enam_menu(client):
    nav = _nav(client.get("/").text)
    posisi = []
    for label, href in MENU:
        m = re.search(rf"<(a|span)\b([^>]*)>\s*{label}\b", nav)
        assert m, f"menu {label} tidak ada"
        posisi.append(m.start())
        atribut = m.group(2)
        assert m.group(1) == "a" and f'href="{href}"' in atribut, label  # semua halaman sudah ada: tautan biasa
    assert posisi == sorted(posisi), "urutan menu harus Batch, Tinjau, Rubrik, Kalibrasi, Sistem, Pengaturan"


def test_menu_menjadi_tautan_saat_fitur_aktif(tmp_path):
    app, _ = _app(tmp_path)
    nav = _nav(TestClient(app, base_url="http://localhost").get("/").text)
    assert re.search(r'<a [^>]*href="/tinjau"[^>]*>\s*Tinjau', nav)
    assert re.search(r'<a [^>]*href="/pengaturan"[^>]*>\s*Pengaturan', nav)
    # menu yang flag-nya dimatikan tampil nonaktif (tanpa href) tetapi rutenya tercatat
    app.state.templates.env.globals["fitur_aktif"]["pengaturan"] = False
    nav = _nav(TestClient(app, base_url="http://localhost").get("/").text)
    assert re.search(r'<span [^>]*aria-disabled="true"[^>]*data-rute="/pengaturan"', nav)
    assert not re.search(r'<a [^>]*href="/pengaturan"', nav)


@pytest.mark.parametrize("path,aktif", [("/", "Batch"), ("/rubrik", "Rubrik")])
def test_menu_aktif_ditandai(client, path, aktif):
    nav = _nav(client.get(path).text)
    terkini = re.findall(r'<a [^>]*aria-current="page"[^>]*>\s*([^<]+?)\s*<', nav)
    assert terkini == [aktif]


def test_shell_memuat_slot_laci_konsol_dan_blok_ruang_kerja(client):
    t = client.get("/").text
    assert re.search(r'<aside [^>]*id="laci-konsol"[^>]*\bhidden\b', t)
    assert "{% block ruang_kerja %}" in BASE.read_text(encoding="utf-8")
    assert t.index('id="isi"') < t.index('id="laci-konsol"')


def test_tokens_css_terlayani(client):
    r = client.get("/static/tokens.css")
    assert r.status_code == 200 and "--pensil" in r.text
    for tok in ("--kertas", "--tinta", "--garis", "--pensil", "--koreksi", "--galat", "--lulus"):
        assert re.search(rf"{tok}\s*:", r.text), tok
    assert re.search(r"@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)", r.text)
    t = client.get("/").text
    assert t.index("/static/tokens.css") < t.index("/static/style.css")


def test_font_vendor_terlayani(client):
    berkas = sorted(FONTS.glob("*.woff2"))
    assert berkas, "tidak ada woff2 di static/vendor/fonts"
    r = client.get(f"/static/vendor/fonts/{berkas[0].name}")
    assert r.status_code == 200 and r.content[:4] == b"wOF2"
    assert sum(p.stat().st_size for p in berkas) < 400_000
    lisensi = (FONTS / "LICENSE.txt").read_text(encoding="utf-8")
    assert "Open Font License" in lisensi
    assert re.search(r"@fontsource/atkinson-hyperlegible-next@\d+\.\d+\.\d+", lisensi)
    assert re.search(r"@fontsource/jetbrains-mono@\d+\.\d+\.\d+", lisensi)


def test_font_face_swap_dan_menunjuk_berkas_yang_ada():
    css = TOKENS.read_text(encoding="utf-8") + STYLE_UI.read_text(encoding="utf-8")
    wajah = re.findall(r"@font-face\s*\{([^}]*)\}", css)
    assert wajah, "tidak ada @font-face"
    keluarga = set()
    for isi in wajah:
        assert re.search(r"font-display\s*:\s*swap", isi), isi
        keluarga.add(re.search(r"font-family\s*:\s*['\"]([^'\"]+)", isi).group(1))
        for url in re.findall(r"url\(\s*['\"]?([^'\")]+)", isi):
            assert (WEB / "static" / url).is_file(), url
    assert {"Atkinson Hyperlegible Next", "JetBrains Mono"} <= keluarga


def test_tidak_ada_url_eksternal():
    for p in (BASE, STYLE_UI, TOKENS):
        teks = p.read_text(encoding="utf-8")
        # komentar lisensi boleh menyebut alamat; selebihnya tidak boleh ada URL luar
        teks = re.sub(r"/\*.*?\*/", lambda m: "" if re.search(r"(?i)lisensi|license|OFL", m.group(0))
                      else m.group(0), teks, flags=re.S)
        assert "http://" not in teks and "https://" not in teks, p.name


def test_package_data_memuat_static_bersarang():
    import tomllib
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pola = data["tool"]["setuptools"]["package-data"]["menilai"]
    assert "web/static/**/*" in pola


# ---- Task 8 (web terpusat): konsol xterm.js ----
XTERM = WEB / "static" / "vendor" / "xterm"
KONSOL_JS = WEB / "static" / "konsol.js"


def test_halaman_konsol_memuat_xterm_vendor(client):
    r = client.get("/konsol")
    assert r.status_code == 200
    t = r.text
    for aset in ("/static/vendor/xterm/xterm.js", "/static/vendor/xterm/addon-fit.js",
                 "/static/vendor/xterm/xterm.css", "/static/konsol.js"):
        assert aset in t, aset
    assert t.index("/static/vendor/xterm/xterm.js") < t.index("/static/konsol.js")
    assert re.search(r"<h1[^>]*>\s*Konsol", t)


def test_laci_ada_di_halaman_batch(client):
    t = client.get("/").text
    laci = re.search(r'<aside [^>]*id="laci-konsol"[^>]*>(.*?)</aside>', t, re.S)
    assert laci and " hidden" in laci.group(0)[:laci.group(0).index(">")]
    isi = laci.group(1)
    for kontrak in ("data-konsol-layar", "data-konsol-status", "data-konsol-batal", "data-konsol-tutup",
                    "data-konsol-job"):
        assert kontrak in isi, kontrak
    assert re.search(r"<button [^>]*data-konsol-batal[^>]*>\s*Batalkan", isi)
    assert re.search(r"<button [^>]*data-konsol-tutup[^>]*>\s*Tutup", isi)
    assert "/static/konsol.js" in t
    # xterm tidak dimuat di setiap halaman: konsol.js memuatnya saat laci pertama kali dibuka
    assert 'data-xterm-js="/static/vendor/xterm/xterm.js"' in t
    assert '<script src="/static/vendor/xterm/xterm.js"' not in t


def test_laci_tidak_digandakan_di_halaman_konsol(client):
    t = client.get("/konsol").text
    assert 'id="laci-konsol"' not in t  # halaman penuh sudah punya layar sendiri
    assert t.count("data-konsol-layar") == 1


def test_vendor_xterm_terlayani(client):
    for nama, awal in (("xterm.js", "!function(e,t){"), ("addon-fit.js", "!function(e,t){"), ("xterm.css", "/**")):
        r = client.get(f"/static/vendor/xterm/{nama}")
        assert r.status_code == 200, nama
        assert r.text.startswith(awal), nama  # build UMD: bisa dipakai lewat <script> biasa
    assert "e.Terminal=" in (XTERM / "xterm.js").read_text(encoding="utf-8")
    assert "FitAddon" in (XTERM / "addon-fit.js").read_text(encoding="utf-8")
    lisensi = (XTERM / "LICENSE.txt").read_text(encoding="utf-8")
    assert "Permission is hereby granted, free of charge" in lisensi
    assert re.search(r"@xterm/xterm@\d+\.\d+\.\d+", lisensi)
    assert re.search(r"@xterm/addon-fit@\d+\.\d+\.\d+", lisensi)


def test_vendor_xterm_tidak_memuat_aset_luar():
    css = (XTERM / "xterm.css").read_text(encoding="utf-8")
    assert "url(" not in css and "@import" not in css
    boleh = {"http://www.w3.org/1999/xhtml", "http://www.w3.org/2000/svg",  # namespace DOM, bukan unduhan
             "https://developer.mozilla.org/en-US/docs/Web/Security/Secure_Contexts"}  # teks pesan galat
    for nama in ("xterm.js", "addon-fit.js"):
        url = set(re.findall(r"https?://[^\s\"'`)]+", (XTERM / nama).read_text(encoding="utf-8")))
        assert url <= boleh, (nama, url - boleh)


def _opsi_select(t: str, nama: str) -> list[str]:
    m = re.search(rf'<select [^>]*name="{nama}"[^>]*>(.*?)</select>', t, re.S)
    assert m, f"select {nama} tidak ada"
    return re.findall(r'<option [^>]*value="([^"]*)"', m.group(1))


def test_form_jalankan_memuat_hanya_perintah_daftar_putih(client):
    from menilai import konsol
    t = client.get("/konsol").text
    assert _opsi_select(t, "perintah") == list(konsol.PERINTAH)
    assert re.search(r'<button [^>]*data-konsol-perintah[^>]*>\s*Jalankan', t)


def test_form_argumen_mengikuti_model_pydantic(client):
    from menilai import konsol
    t = client.get("/konsol").text
    for nama, model in konsol.PERINTAH.items():
        m = re.search(rf'<fieldset [^>]*data-argumen-untuk="{nama}"[^>]*>(.*?)</fieldset>', t, re.S)
        assert m, f"fieldset argumen {nama} tidak ada"
        bidang = set(re.findall(r'<(?:input|select)\b[^>]*\bdata-arg="([^"]+)"', m.group(1)))
        assert bidang == set(model.model_fields), (nama, bidang)
    # modul dipilih dari rubrik yang ada; batas angka dari pydantic (ge/le)
    assert set(_opsi_select(t, "grade.modul")) >= {"1", "2"}
    assert re.search(r'data-arg="jobs"[^>]*min="1"[^>]*max="16"|min="1"[^>]*max="16"[^>]*data-arg="jobs"', t)
    assert _opsi_select(t, "export.format") == ["csv", "xlsx"]


def test_riwayat_job_kosong_dan_berisi(tmp_path):
    c, st = _c(tmp_path)
    assert "Belum ada proses. Jalankan perintah di atas." in c.get("/konsol").text
    a = st.buat_job("doctor", {})
    b = st.buat_job("rubric-check", {"modul": 1})
    st.set_job(a, "selesai", "ok")
    t = c.get("/konsol").text
    assert re.search(r'<p [^>]*data-kosong-job[^>]*\bhidden[^>]*>\s*Belum ada proses', t)  # JS memakainya lagi
    baris = re.findall(r'<li [^>]*data-job-id="(\d+)"', t)
    assert baris == [str(b), str(a)]  # terbaru dulu
    assert re.search(rf'data-job-id="{a}".*?data-status="selesai"', t, re.S)


def test_riwayat_job_meng_escape_argumen(tmp_path):
    c, st = _c(tmp_path)
    st.buat_job("export", {"out": "<script>alert(3)</script>"})
    r = c.get("/konsol")
    assert r.status_code == 200 and "<script>alert(3)" not in r.text


def test_konsol_js_kontrak():
    js = KONSOL_JS.read_text(encoding="utf-8")
    for kata in ("window.Konsol", "buka", "EventSource", '"selesai"', "scrollback: 5000", "convertEol: true",
                 "disableStdin: true", "JetBrains Mono", "FitAddon", "/api/konsol/jalankan", "/batal"):
        assert kata in js, kata
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "outerHTML" not in js
    m = re.search(r"function abaikanPintasan\(e\)\s*\{(.*?)\n  \}", js, re.S)
    assert m, "penjaga pintasan backtick tidak ada"
    for kata in ("INPUT", "TEXTAREA", "SELECT", "isContentEditable", "ctrlKey", "metaKey", "altKey"):
        assert kata in m.group(1), kata
    assert '"`"' in js
    # semua POST lewat helper bersama yang memasang X-Menilai: 1
    assert "Menilai.kirim(" in js and 'method: "POST"' not in js
    app = JS.read_text(encoding="utf-8")
    assert re.search(r"Menilai\.kirim\s*=\s*function", app) and '"X-Menilai": "1"' in app


def test_laci_tetap_dan_tidak_menutupi_rel():
    css = CSS.read_text(encoding="utf-8")
    m = re.search(r"\.laci-konsol\s*\{([^}]*)\}", css)
    assert m and "position: fixed" in m.group(1) and "left: var(--lebar-rel)" in m.group(1)
    assert re.search(r"prefers-reduced-motion:\s*no-preference\)\s*\{[^@]*\.laci-konsol", css, re.S)


def test_token_konsol_kontras():
    css = TOKENS.read_text(encoding="utf-8")
    tok = dict(re.findall(r"--(konsol-[a-z-]+)\s*:\s*(#[0-9a-fA-F]{6})\b", css))
    for depan in ("konsol-teks", "konsol-abu", "konsol-merah", "konsol-kuning", "konsol-hijau"):
        assert kontras(tok[depan], tok["konsol-latar"]) >= 4.5, depan


def test_waktu_job_ditampilkan_lokal():
    from datetime import datetime, timezone
    from menilai.web.routes.konsol import waktu_lokal
    utc = datetime(2026, 10, 25, 17, 44, tzinfo=timezone.utc)
    assert waktu_lokal(utc.isoformat()) == utc.astimezone().strftime("%d/%m/%Y %H.%M")
    assert waktu_lokal(None) == "" and waktu_lokal("bukan-waktu") == "bukan-waktu"


# ---- Task 14 (web terpusat): penampil PDF ----
PDFJS = WEB / "static" / "vendor" / "pdfjs"
PENAMPIL_JS = WEB / "static" / "penampil.js"


def test_vendor_pdfjs_terlayani_dengan_tipe_javascript(client):
    for nama in ("pdf.min.mjs", "pdf.worker.min.mjs"):
        r = client.get(f"/static/vendor/pdfjs/{nama}")
        assert r.status_code == 200, nama
        assert r.headers["content-type"].split(";")[0] == "text/javascript", nama
    lisensi = (PDFJS / "LICENSE.txt").read_text(encoding="utf-8")
    assert "Apache License" in lisensi and "Version 2.0" in lisensi
    assert re.search(r"pdfjs-dist@\d+\.\d+\.\d+", lisensi)
    for nama in ("pdf.min.mjs", "pdf.worker.min.mjs"):
        assert re.search(r"\b[0-9a-f]{64}\s+" + re.escape(nama), lisensi), f"sha256 {nama}"


def test_mjs_dilayani_sebagai_javascript_walau_mimetypes_sistem_tidak_mengenalnya(tmp_path, monkeypatch):
    import mimetypes
    db = mimetypes.MimeTypes()
    db.types_map[True].pop(".mjs", None)  # mis. Windows/Linux lama dengan registri tanpa .mjs
    monkeypatch.setattr(mimetypes, "_db", db)
    assert mimetypes.guess_type("a.mjs")[0] is None
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "m.db")
    (tmp_path / "kerja").mkdir()
    c = TestClient(create_app(st, rubrics, tmp_path / "kerja", lambda m: FakePenilai({})), base_url="http://localhost")
    r = c.get("/static/vendor/pdfjs/pdf.min.mjs")
    assert r.headers["content-type"].split(";")[0] == "text/javascript"


def test_vendor_pdfjs_tidak_memuat_aset_luar():
    # pdf.js hanya memakai URL sebagai basis parser URL, namespace XML/XFA, dan teks lisensi; tidak ada unduhan
    boleh = {"http://example.com", "https://foo.bar", "http://${t}", "http://${e}",
             "http://www.apache.org/licenses/LICENSE-2.0", "http://www.w3.org/2000/svg",
             "http://www.w3.org/1999/xhtml", "http://www.w3.org/1999/XSL/Transform",
             "http://www.w3.org/2000/09/xmldsig#", "http://ns.adobe.com/xdp/", "http://ns.adobe.com/xdp/pdf/",
             "http://ns.adobe.com/xfdf/", "http://ns.adobe.com/xmpmeta/"}
    boleh |= {f"http://www.xfa.org/schema/{s}/" for s in (
        "xci", "xdc", "xfa-connection-set", "xfa-data", "xfa-data/1.0", "xfa-form", "xfa-locale-set",
        "xfa-source-set", "xfa-template")}
    berkas = sorted(p.name for p in PDFJS.iterdir())
    assert berkas == ["LICENSE.txt", "pdf.min.mjs", "pdf.worker.min.mjs"], berkas
    for nama in ("pdf.min.mjs", "pdf.worker.min.mjs"):
        url = set(re.findall(r"https?://[^\s\"'`)]+", (PDFJS / nama).read_text(encoding="utf-8")))
        assert url <= boleh, (nama, url - boleh)


def test_penampil_js_kontrak():
    js = PENAMPIL_JS.read_text(encoding="utf-8")
    assert 'workerSrc = "/static/vendor/pdfjs/pdf.worker.min.mjs"' in js
    assert 'import("/static/vendor/pdfjs/pdf.min.mjs")' in js  # dinamis: gagal muat -> pesan, bukan modul mati
    assert "window.Penampil" in js and "lompat" in js and "sorot" in js
    assert "IntersectionObserver" in js and ".cancel()" in js  # render malas, tugas basi dibatalkan
    assert "TextLayer" in js
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "outerHTML" not in js
    assert re.search(r"try\s*\{[^}]*localStorage", js), "localStorage harus di dalam try"
    for kunci in ('"ArrowLeft"', '"ArrowRight"', "aria-valuenow"):
        assert kunci in js, kunci
    assert "prefers-reduced-motion" in js
    # fix round 1: skala tak berubah tidak membatalkan render; sorot terbaru menang; galat render ditandai
    assert "Math.abs(baru - zoom) > 1e-4" in js and "tokenSorot" in js and "h.gagal !== s" in js
    assert "details.teks-jawaban" in js and "perlu dicek" in js
    # fix round 2: halaman yang dilepas selagi render menunggu tidak ditandai selesai
    assert "versi !== h.versi" in js and "h.versi++" in js


def test_css_ruang_tinjau_dan_coretan_margin():
    css = CSS.read_text(encoding="utf-8")
    for sel in (".tinjau", ".panel-pdf", ".pembagi", ".coretan", ".textLayer", ".sorot"):
        assert sel in css, sel
    assert re.search(r"\.pembagi:focus-visible", css)


ANCHOR_PANDUAN = ("beranda", "tinjau", "detail-laporan", "tabel-ekspor", "rubrik", "sistem",
                  "pengaturan", "konsol", "bandingkan")


def test_panduan_ada_di_menu_dan_memuat_bagian_per_halaman(client):
    assert 'href="/panduan"' in client.get("/").text
    r = client.get("/panduan")
    assert r.status_code == 200
    terkini = re.findall(r'<a [^>]*aria-current="page"[^>]*>([^<]+)</a>', r.text)
    assert terkini == ["Panduan"]
    for kunci in ANCHOR_PANDUAN:
        assert re.search(rf'<h2 [^>]*id="{kunci}"', r.text), kunci
    assert 'id="kalibrasi"' in r.text
    assert "\u2014" not in r.text  # antislop-copywriting: tanpa em dash
    assert client.post("/panduan").status_code == 405  # statis, tanpa efek samping
