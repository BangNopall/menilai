"""Penyaji PDF aman (Task 13): Range, docx hasil konversi, traversal, symlink, non-PDF."""
from pathlib import Path

from fastapi.testclient import TestClient

from menilai.dokumen import berkas_pdf
from menilai.ingest import pdf_konversi
from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app
from tests.sintetis import pdf_modul2

ROOT = Path(__file__).resolve().parent.parent


def _app(tmp_path, nama_file, isi=None):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    folder = tmp_path / "laporan"
    folder.mkdir()
    bid = st.buat_batch(2, "model-x", folder=str(folder))
    lid = st.simpan_laporan(bid, "111", "N", nama_file, "dinilai")
    app = create_app(st, rubrics, kerja, lambda m: FakePenilai({}))
    return TestClient(app, base_url="http://localhost"), folder, kerja, lid, st


def test_pdf_asli_terlayani_dengan_range(tmp_path):
    c, folder, _, lid, _ = _app(tmp_path, "a.pdf")
    pdf_modul2(folder / "a.pdf")
    r = c.get(f"/dokumen/{lid}.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["accept-ranges"] == "bytes"
    assert r.headers["content-disposition"].startswith("inline")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.content == (folder / "a.pdf").read_bytes()
    r = c.get(f"/dokumen/{lid}.pdf", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206
    assert len(r.content) == 100


def test_laporan_docx_memakai_hasil_konversi(tmp_path):
    c, folder, kerja, lid, _ = _app(tmp_path, "b.docx")
    (folder / "b.docx").write_bytes(b"x")
    r = c.get(f"/dokumen/{lid}.pdf")
    assert r.status_code == 404 and "dikonversi" in r.json()["alasan"]
    pdf = pdf_konversi(folder / "b.docx", kerja)
    pdf.parent.mkdir(parents=True)
    pdf_modul2(pdf)
    r = c.get(f"/dokumen/{lid}.pdf")
    assert r.status_code == 200 and r.content == pdf.read_bytes()


def test_file_pdf_hilang_404_alasan_jelas(tmp_path):
    c, _, _, lid, _ = _app(tmp_path, "hilang.pdf")
    r = c.get(f"/dokumen/{lid}.pdf")
    assert r.status_code == 404
    assert "PDF sumber tidak ditemukan" in r.json()["alasan"]
    r = c.get("/dokumen/9999.pdf")
    assert r.status_code == 404 and "alasan" in r.json()


def test_nama_file_dengan_dotdot_tidak_keluar_folder(tmp_path):
    c, folder, _, lid, st = _app(tmp_path, "../luar.pdf")
    pdf_modul2(tmp_path / "luar.pdf")
    r = c.get(f"/dokumen/{lid}.pdf")
    assert r.status_code == 404
    assert berkas_pdf({"file": "../luar.pdf"}, {"folder": str(folder)}, tmp_path / "k") is None
    assert berkas_pdf({"file": str(tmp_path / "luar.pdf")}, {"folder": str(folder)}, tmp_path / "k") is None


def test_symlink_keluar_folder_ditolak(tmp_path):
    c, folder, _, lid, _ = _app(tmp_path, "s.pdf")
    pdf_modul2(tmp_path / "rahasia.pdf")
    (folder / "s.pdf").symlink_to(tmp_path / "rahasia.pdf")
    r = c.get(f"/dokumen/{lid}.pdf")
    assert r.status_code == 404 and "alasan" in r.json()


def test_bukan_pdf_ditolak(tmp_path):
    c, folder, _, lid, _ = _app(tmp_path, "g.png")
    (folder / "g.png").write_bytes(b"\x89PNG")
    r = c.get(f"/dokumen/{lid}.pdf")
    assert r.status_code == 404 and "alasan" in r.json()


def test_id_raksasa_404_bukan_500(tmp_path):
    c, *_ = _app(tmp_path, "a.pdf")
    r = c.get("/dokumen/99999999999999999999.pdf")
    assert r.status_code == 404 and "alasan" in r.json()
    assert c.get("/laporan/99999999999999999999").status_code == 404


def test_nama_dengan_dua_titik_di_tengah_dilayani(tmp_path):
    c, folder, _, lid, _ = _app(tmp_path, "laporan..final.pdf")
    pdf_modul2(folder / "laporan..final.pdf")
    assert c.get(f"/dokumen/{lid}.pdf").status_code == 200


def test_docx_konversi_mendukung_range(tmp_path):
    c, folder, kerja, lid, _ = _app(tmp_path, "b.docx")
    pdf = pdf_konversi(folder / "b.docx", kerja)
    pdf.parent.mkdir(parents=True)
    pdf_modul2(pdf)
    r = c.get(f"/dokumen/{lid}.pdf", headers={"Range": "bytes=0-49"})
    assert r.status_code == 206 and len(r.content) == 50


def test_folder_kosong_none(tmp_path):
    assert berkas_pdf({"file": "a.pdf"}, {"folder": None}, tmp_path) is None


def test_berkas_hilang_setelah_cek_tetap_404(tmp_path, monkeypatch):
    c, folder, _, lid, _ = _app(tmp_path, "a.pdf")
    pdf_modul2(folder / "a.pdf")
    import menilai.web.routes.dokumen as rd
    asli = rd.cari_pdf

    def hapus_dulu(*a):
        p, al = asli(*a)
        p.unlink()
        return p, al
    monkeypatch.setattr(rd, "cari_pdf", hapus_dulu)
    r = c.get(f"/dokumen/{lid}.pdf")
    assert r.status_code == 404 and "alasan" in r.json()
