import shutil
from pathlib import Path

import pymupdf
import pytest

from menilai import ingest
from menilai.ingest import GagalIngest, deteksi_modul, ingest_docx, ingest_pdf, parse_nim

FIX = Path(__file__).parent / "fixtures"


def _fixture(nama: str) -> Path:
    p = FIX / nama
    if not p.exists():
        pytest.skip(f"fixture {nama} tidak ada (data mahasiswa, git-ignored)")
    return p


def _pdf_sintetis(path: Path, teks="Laporan Praktikum Modul II\n255150301111003\nBudi Santoso"):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), teks.split("\n")[0])
    for i, baris in enumerate(teks.split("\n")[1:], start=1):
        page.insert_text((72, 72 + 20 * i), baris)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    pix.set_rect(pix.irect, (200, 10, 10))
    page.insert_image(pymupdf.Rect(72, 200, 172, 300), pixmap=pix)
    doc.save(path)
    doc.close()
    return path


def test_parse_nim():
    assert parse_nim("255150301111003_ABI DWI SUTRISNO_BAB 5.docx.pdf") == "255150301111003"
    assert parse_nim("tanpa_nim.pdf") is None
    assert parse_nim("12345_pendek.pdf") is None


def test_deteksi_modul_romawi_dan_arab():
    assert deteksi_modul("Laporan Praktikum Modul II") == 2
    assert deteksi_modul("Laporan Praktikum\nModul 5\nCPU") == 5
    assert deteksi_modul("laporan praktikum modul IV") == 4
    assert deteksi_modul("tidak ada") is None


def test_ingest_sampel_modul5(tmp_path):
    d = ingest_pdf(_fixture("modul5.pdf"), tmp_path)
    assert d.nim == "255150301111003"
    assert d.nama == "Abi Dwi Sutrisno"
    assert d.modul == 5
    gambar = [b for b in d.blok if b.jenis == "gambar"]
    assert gambar
    assert all(b.gambar and b.gambar.exists() for b in gambar)
    kunci = [(b.halaman, b.y0) for b in d.blok]
    assert kunci == sorted(kunci)


def test_ingest_sampel_modul2(tmp_path):
    d = ingest_pdf(_fixture("modul2.pdf"), tmp_path)
    assert d.nim == "255150301111001"
    assert d.nama == "Adrian Alfaro"
    assert d.modul == 2


def test_ingest_sintetis(tmp_path):
    p = _pdf_sintetis(tmp_path / "255150301111003_Budi.pdf")
    d = ingest_pdf(p, tmp_path / "kerja")
    assert (d.nim, d.nama, d.modul) == ("255150301111003", "Budi Santoso", 2)
    assert any(b.jenis == "gambar" for b in d.blok)


def test_pdf_rusak_gagal_ingest(tmp_path):
    p = tmp_path / "rusak.pdf"
    p.write_text("bukan pdf sama sekali")
    with pytest.raises(GagalIngest) as e:
        ingest_pdf(p, tmp_path / "kerja")
    assert e.value.alasan


def test_pdf_terenkripsi_gagal_ingest(tmp_path):
    src = _pdf_sintetis(tmp_path / "asal.pdf")
    enc = tmp_path / "enc.pdf"
    doc = pymupdf.open(src)
    doc.save(enc, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")
    doc.close()
    with pytest.raises(GagalIngest) as e:
        ingest_pdf(enc, tmp_path / "kerja")
    assert "sandi" in e.value.alasan.lower() or "enkripsi" in e.value.alasan.lower()


def test_pdf_tanpa_teks_gagal_ingest(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 10, 10), False)
    page.insert_image(pymupdf.Rect(0, 0, 100, 100), pixmap=pix)
    p = tmp_path / "scan.pdf"
    doc.save(p)
    with pytest.raises(GagalIngest) as e:
        ingest_pdf(p, tmp_path / "kerja")
    assert "scan" in e.value.alasan


def test_nama_file_berspasi_dan_titik_ganda(tmp_path):
    p = _pdf_sintetis(tmp_path / "255150301111003_A B; rm -rf $(x)_BAB 5.docx.pdf")
    kerja = tmp_path / "kerja"
    d = ingest_pdf(p, kerja)
    g = [b.gambar for b in d.blok if b.jenis == "gambar"]
    assert g and all(x.exists() for x in g)
    rel = g[0].relative_to(kerja)
    for bagian in rel.parts[:-1]:
        assert all(c.isalnum() or c == "-" for c in bagian), bagian
    assert not any(c in str(rel) for c in " ;$()")


def test_ingest_docx_tanpa_soffice(tmp_path, monkeypatch):
    f = tmp_path / "x.docx"
    f.write_bytes(b"PK")
    monkeypatch.setattr(shutil, "which", lambda *_a, **_k: None)
    with pytest.raises(GagalIngest) as e:
        ingest_docx(f, tmp_path / "kerja")
    assert "PDF" in e.value.alasan


def test_ingest_docx_konversi(tmp_path, monkeypatch):
    f = tmp_path / "255150301111003_Budi.docx"
    f.write_bytes(b"PK")
    monkeypatch.setattr(shutil, "which", lambda *_a, **_k: "/usr/bin/soffice")

    def palsu(cmd, **kw):
        out = Path(cmd[cmd.index("--outdir") + 1])
        _pdf_sintetis(out / "255150301111003_Budi.pdf")

        class R:
            returncode = 0
            stderr = ""

        return R()

    monkeypatch.setattr(ingest.subprocess, "run", palsu)
    d = ingest_docx(f, tmp_path / "kerja")
    assert d.nim == "255150301111003" and d.modul == 2


def test_gambar_gagal_didekode_beri_peringatan(tmp_path, monkeypatch):
    p = _pdf_sintetis(tmp_path / "a.pdf")

    def rusak(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(ingest.pymupdf, "Pixmap", rusak)
    d = ingest_pdf(p, tmp_path / "kerja")
    assert not any(b.jenis == "gambar" for b in d.blok)
    assert any("h001" in w and "didekode" in w for w in d.peringatan)


def test_slug_sama_direktori_berbeda(tmp_path):
    a = _pdf_sintetis(tmp_path / "A B.pdf")
    sub = tmp_path / "x"
    sub.mkdir()
    b = _pdf_sintetis(sub / "A-B.pdf")
    kerja = tmp_path / "kerja"
    da, db = ingest_pdf(a, kerja), ingest_pdf(b, kerja)
    ga = [x.gambar for x in da.blok if x.jenis == "gambar"]
    gb = [x.gambar for x in db.blok if x.jenis == "gambar"]
    assert ga and gb
    assert ga[0].parent != gb[0].parent
    assert ga[0].exists() and gb[0].exists()


def test_nama_non_ascii(tmp_path):
    p = _pdf_sintetis(tmp_path / "日本語.pdf")
    d = ingest_pdf(p, tmp_path / "kerja")
    assert all(b.gambar.exists() for b in d.blok if b.jenis == "gambar")


def test_docx_dan_pdf_sama_stem_tidak_bentrok(tmp_path, monkeypatch):
    kerja = tmp_path / "kerja"
    pdf = _pdf_sintetis(tmp_path / "X.pdf")
    f = tmp_path / "X.docx"
    f.write_bytes(b"PK")
    monkeypatch.setattr(shutil, "which", lambda *_a, **_k: "/usr/bin/soffice")

    def palsu(cmd, **kw):
        _pdf_sintetis(Path(cmd[cmd.index("--outdir") + 1]) / "X.pdf")

        class R:
            returncode = 0
            stderr = ""

        return R()

    monkeypatch.setattr(ingest.subprocess, "run", palsu)
    dp = ingest_pdf(pdf, kerja)
    dd = ingest_docx(f, kerja)
    gp = next(b.gambar for b in dp.blok if b.jenis == "gambar")
    gd = next(b.gambar for b in dd.blok if b.jenis == "gambar")
    assert gp.parent != gd.parent and gp.exists() and gd.exists()


def test_blok_terurut_sintetis(tmp_path):
    doc = pymupdf.open()
    for _ in range(2):
        pg = doc.new_page()
        pg.insert_text((72, 300), "Laporan Praktikum Modul 1\nbawah")
        pg.insert_text((72, 100), "atas")
    doc.save(tmp_path / "o.pdf")
    d = ingest_pdf(tmp_path / "o.pdf", tmp_path / "kerja")
    kunci = [(b.halaman, b.y0) for b in d.blok]
    assert kunci == sorted(kunci) and len(d.blok) >= 4


def test_parse_nim_16_digit():
    assert parse_nim("2551503011110031_X.pdf") is None
