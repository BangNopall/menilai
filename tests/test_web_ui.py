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
WEB = ROOT / "src" / "menilai" / "web"
CSS = WEB / "static" / "style.css"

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
    css = CSS.read_text(encoding="utf-8")
    gelap = re.search(r"@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)\s*\{\s*:root\s*\{([^}]*)\}", css)
    terang = re.search(r":root\s*\{([^}]*)\}", css)
    assert terang and gelap, "style.css harus punya :root dan :root di dalam prefers-color-scheme: dark"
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
        for depan in ("tinta", "tinta-redup", "koreksi", "sah", "biru-pena"):
            for latar in ("kertas", "lembar"):
                r = kontras(tok[depan], tok[latar])
                assert r >= 4.5, f"{mode}: --{depan} di --{latar} = {r:.2f}"


def test_tidak_ada_aset_eksternal():
    berkas = [p for p in WEB.rglob("*") if p.suffix in {".css", ".html", ".js"}]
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
    for sel in (".bilah-atas", ".halaman", ".kartu", ".lencana[data-status", ".strip-ringkasan",
                ".tombol", ".tombol-utama", ".visually-hidden"):
        assert sel in css, f"{sel} tidak ada di style.css"
