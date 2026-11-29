"""Penjaga cakupan bantuan: halaman baru tidak bisa dirilis tanpa pengantar, kamus, dan anchor panduan."""
import re
from pathlib import Path

from menilai.web.umum import BANTUAN

TEMPLATES = Path(__file__).resolve().parent.parent / "src/menilai/web/templates"
# Bukan halaman bantuan: panduan adalah isi bantuannya sendiri.
KECUALI = {"panduan.html"}


def _halaman():
    return [p for p in sorted(TEMPLATES.glob("*.html"))
            if not p.name.startswith("_") and p.name not in KECUALI and "{% extends" in p.read_text()]


def test_setiap_halaman_memanggil_pengantar():
    tanpa = [p.name for p in _halaman() if "pengantar(" not in p.read_text()]
    assert not tanpa, f"halaman tanpa pengantar bantuan: {tanpa}"


def test_pengantar_menunjuk_halaman_dan_istilah_yang_ada():
    pola = re.compile(r'pengantar\("([\w-]+)",\s*\[([^\]]*)\]')
    ditemukan = 0
    for p in TEMPLATES.glob("*.html"):
        for halaman, daftar in pola.findall(p.read_text()):
            ditemukan += 1
            assert halaman in BANTUAN["halaman"], f"{p.name}: halaman {halaman}"
            for k in re.findall(r'"([\w-]+)"', daftar):
                assert k in BANTUAN["istilah"], f"{p.name}: istilah {k}"
    assert ditemukan


def test_anchor_panduan_setiap_halaman_ada():
    panduan = (TEMPLATES / "panduan.html").read_text()
    for nama, h in BANTUAN["halaman"].items():
        assert f'id="{h["panduan"]}"' in panduan, f"{nama}: anchor {h['panduan']} tak ada di panduan.html"
