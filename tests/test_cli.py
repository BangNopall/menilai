import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

import menilai.cli as cli
from menilai.penilai import FakePenilai, HasilAgy, HasilKriteria
from menilai.rubrik import muat_semua
from menilai.service import grade_folder
from menilai.store import Store

ROOT = Path(__file__).resolve().parent.parent
runner = CliRunner()


def _yaml(modul: int, sumber: str) -> str:
    return f"""modul: {modul}
judul: Uji
sumber_bobot: {sumber}
bagian:
  - id: tugas
    judul: Tugas
    bobot: 100
    butir:
      - id: t1
        judul: Satu
        bobot: 100
        tipe: teori
        soal: apa
        kriteria:
          - {{id: k1, deskripsi: d, bobot: 1.0}}
"""


@pytest.fixture
def rdir(tmp_path):
    d = tmp_path / "rubrics"
    d.mkdir()
    (d / "modul01.yaml").write_text(_yaml(1, "default"))
    return d


def test_cli_rubric_check_menampilkan_badge_default(rdir):
    r = runner.invoke(cli.app, ["rubric", "check", "1", "--rubrics", str(rdir)])
    assert r.exit_code == 0, r.output
    assert "belum disahkan rapat" in r.output and "t1" in r.output


def test_cli_rubric_check_rapat_tanpa_badge(tmp_path):
    d = tmp_path / "r"
    d.mkdir()
    (d / "modul02.yaml").write_text(_yaml(2, "rapat"))
    r = runner.invoke(cli.app, ["rubric", "check", "--rubrics", str(d)])
    assert r.exit_code == 0 and "belum disahkan rapat" not in r.output


def test_cli_rubric_check_gagal_untuk_rubrik_tidak_valid(tmp_path, monkeypatch):
    d = tmp_path / "r"
    d.mkdir()
    (d / "modul01.yaml").write_text(_yaml(1, "rapat").replace("bobot: 100", "bobot: 90"))

    def jangan(*a, **k):
        raise AssertionError("agy tidak boleh dipanggil")

    monkeypatch.setattr(cli, "AgyPenilai", jangan)
    monkeypatch.setattr(cli, "cek_agy", jangan)
    r = runner.invoke(cli.app, ["rubric", "check", "--rubrics", str(d)])
    assert r.exit_code != 0
    folder = tmp_path / "in"
    folder.mkdir()
    r = runner.invoke(cli.app, ["grade", str(folder), "--modul", "1", "--rubrics", str(d),
                                "--data-dir", str(tmp_path / "data")])
    assert r.exit_code == 1


def _isi(tmp_path, rdir):
    rubrics = muat_semua(rdir)
    fake = FakePenilai(HasilAgy([HasilKriteria("k1", True, "")], [], 0.9, "bagus"))
    import pymupdf
    inp = tmp_path / "in"
    inp.mkdir()
    doc = pymupdf.open()
    pg = doc.new_page()
    pg.insert_text((72, 100), "Laporan Praktikum Modul 1")
    pg.insert_text((72, 130), "255150301111001")
    pg.insert_text((72, 150), "Ani")
    doc.save(inp / "255150301111001.pdf")
    data = tmp_path / "data"
    store = Store(data / "menilai.db")
    # rubrik uji tidak memuat heading; butir tak terpetakan -> perlu_dicek, tetap tersimpan
    grade_folder(inp, 1, store, fake, rubrics, tmp_path / "k", "m", jobs=1)
    return data


def test_cli_export_csv(tmp_path, rdir):
    data = _isi(tmp_path, rdir)
    out = tmp_path / "o.csv"
    r = runner.invoke(cli.app, ["export", "--modul", "1", "--format", "csv", "--out", str(out),
                                "--data-dir", str(data), "--rubrics", str(rdir)])
    assert r.exit_code == 0, r.output
    txt = out.read_text(encoding="utf-8-sig")
    assert txt.startswith("nim,nama,t1") and "255150301111001" in txt


def test_cli_status_dan_env_data(tmp_path, rdir, monkeypatch):
    data = _isi(tmp_path, rdir)
    monkeypatch.setenv("MENILAI_DATA", str(data))
    r = runner.invoke(cli.app, ["status"])
    assert r.exit_code == 0 and "Batch 1 modul 1" in r.output and "perlu dicek" in r.output


def test_cli_review_override(tmp_path, rdir):
    data = _isi(tmp_path, rdir)
    r = runner.invoke(cli.app, ["review", "--modul", "1", "--data-dir", str(data),
                                "--rubrics", str(rdir)], input="155\n40\n")
    assert r.exit_code == 0, r.output
    assert "Skor harus 0..100" in r.output
    st = Store(data / "menilai.db")
    lid = st.laporan_batch(1)[0]["id"]
    b = st.butir_laporan(lid)[0]
    assert b["skor_override"] == 40 and b["disetujui"]


def test_cli_serve_bind_localhost(monkeypatch, tmp_path):
    import uvicorn

    panggilan = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: panggilan.update(app=app, **kw))
    rdir = tmp_path / "rb"
    rdir.mkdir()
    shutil.copy(ROOT / "rubrics" / "modul02.yaml", rdir)
    r = runner.invoke(cli.app, ["serve", "--port", "8123", "--data-dir", str(tmp_path / "d"),
                                "--rubrics", str(rdir)])
    assert r.exit_code == 0, r.output
    assert panggilan["host"] == "127.0.0.1" and panggilan["port"] == 8123 and panggilan["app"]


def test_cli_doctor(monkeypatch):
    monkeypatch.setattr(cli, "cek_agy", lambda: {"terpasang": True, "versi": "1", "model": ["m"], "login_ok": True})
    r = runner.invoke(cli.app, ["doctor"])
    assert r.exit_code == 0 and "m" in r.output


def test_cli_doctor_gagal_bila_agy_tidak_terpasang(monkeypatch):
    monkeypatch.setattr(cli, "cek_agy", lambda: {"terpasang": False, "versi": None, "model": [], "login_ok": None})
    r = runner.invoke(cli.app, ["doctor"])
    assert r.exit_code == 1
