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


# --- final fix wave: --paksa-modul, --batch, lokasi rubrik/data -------------------

def _pdf_cli(path: Path, modul: int):
    import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page()
    pg.insert_text((72, 100), f"Laporan Praktikum Modul {modul}")
    pg.insert_text((72, 130), "255150301111001")
    pg.insert_text((72, 150), "Ani")
    doc.save(path)


class _AgyPalsu(FakePenilai):
    gagal: set = set()

    def __init__(self, model="m", **kw):
        super().__init__({})
        self.model = model

    def nilai(self, req):
        self.panggilan.append(req)
        if req.butir.id in self.gagal:
            from menilai.penilai import AgyError
            raise AgyError("kuota")
        return HasilAgy([HasilKriteria(k.id, True, "") for k in req.butir.kriteria], [], 0.9, "f")


@pytest.fixture
def r2dir(tmp_path):
    d = tmp_path / "r2"
    d.mkdir()
    shutil.copy(ROOT / "rubrics" / "modul02.yaml", d)
    return d


def test_cli_grade_paksa_modul(tmp_path, r2dir, monkeypatch):
    monkeypatch.setattr(cli, "AgyPenilai", _AgyPalsu)
    inp = tmp_path / "in"
    inp.mkdir()
    _pdf_cli(inp / "255150301111001_a.pdf", 5)
    data = tmp_path / "data"
    r = runner.invoke(cli.app, ["grade", str(inp), "--modul", "2", "--paksa-modul",
                                "--rubrics", str(r2dir), "--data-dir", str(data)])
    assert r.exit_code == 0, r.output
    lap = Store(data / "menilai.db").laporan_batch(1)[0]
    assert lap["status"] != "modul-berbeda" and "modul-dipaksa: terdeteksi 5, diminta 2" in lap["alasan"]
    # tanpa flag: tetap modul-berbeda
    r = runner.invoke(cli.app, ["grade", str(inp), "--modul", "2",
                                "--rubrics", str(r2dir), "--data-dir", str(data)])
    assert Store(data / "menilai.db").laporan_batch(2)[0]["status"] == "modul-berbeda"


def test_cli_grade_batch_melanjutkan_batch_tertentu_dengan_folder_tersimpan(tmp_path, r2dir, monkeypatch):
    monkeypatch.setattr(cli, "AgyPenilai", _AgyPalsu)
    monkeypatch.setattr(_AgyPalsu, "gagal", {"t1"})
    inp = tmp_path / "in"
    inp.mkdir()
    from sintetis import pdf_modul2
    pdf_modul2(inp / "255150301111001_a.pdf")
    data = tmp_path / "data"
    args = ["--rubrics", str(r2dir), "--data-dir", str(data)]
    r = runner.invoke(cli.app, ["grade", str(inp), "--modul", "2"] + args)
    assert r.exit_code == 0, r.output
    st = Store(data / "menilai.db")
    lid = st.laporan_batch(1)[0]["id"]
    t1 = next(b for b in st.butir_laporan(lid) if b["butir_id"] == "t1")
    assert t1["status"] == "menunggu" and st.get_batch(1)["folder"] == str(inp.resolve())
    runner.invoke(cli.app, ["grade", str(inp), "--modul", "2"] + args)  # batch 2 (lebih baru)
    monkeypatch.setattr(_AgyPalsu, "gagal", set())
    r = runner.invoke(cli.app, ["grade", "--modul", "2", "--batch", "1"] + args)
    assert r.exit_code == 0, r.output
    assert "Batch 1 selesai" in r.output and len(st.daftar_batch()) == 2
    t1 = next(b for b in st.butir_laporan(lid) if b["butir_id"] == "t1")
    assert t1["status"] != "menunggu"


def test_cli_grade_batch_tidak_ada_atau_modul_lain_gagal(tmp_path, r2dir, monkeypatch):
    monkeypatch.setattr(cli, "AgyPenilai", _AgyPalsu)
    data = tmp_path / "data"
    st = Store(data / "menilai.db")
    st.buat_batch(5, "m", folder=str(tmp_path))
    args = ["--rubrics", str(r2dir), "--data-dir", str(data)]
    r = runner.invoke(cli.app, ["grade", "--modul", "2", "--batch", "9"] + args)
    assert r.exit_code == 1 and "Batch 9 tidak ditemukan" in r.output
    r = runner.invoke(cli.app, ["grade", "--modul", "2", "--batch", "1"] + args)
    assert r.exit_code == 1 and "modul 5" in r.output
    st.buat_batch(2, "m")  # batch lama tanpa folder
    r = runner.invoke(cli.app, ["grade", "--modul", "2", "--batch", "2"] + args)
    assert r.exit_code == 1 and "FOLDER" in r.output
    r = runner.invoke(cli.app, ["grade", "--modul", "2"] + args)
    assert r.exit_code != 0


def test_cli_rubrik_default_dari_repo_bila_cwd_lain(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MENILAI_RUBRICS", raising=False)
    r = runner.invoke(cli.app, ["rubric", "check", "2"])
    assert r.exit_code == 0, r.output
    assert "Modul 2: Shell Scripting" in r.output


def test_cli_rubrik_cwd_dan_env_diutamakan(tmp_path, monkeypatch, rdir):
    monkeypatch.delenv("MENILAI_RUBRICS", raising=False)
    kerja = tmp_path / "kerja"
    (kerja / "rubrics").mkdir(parents=True)
    (kerja / "rubrics" / "modul01.yaml").write_text(_yaml(1, "default").replace("Uji", "Lokal"))
    monkeypatch.chdir(kerja)
    r = runner.invoke(cli.app, ["rubric", "check"])
    assert r.exit_code == 0 and "Modul 1: Lokal" in r.output and "Modul 2" not in r.output
    monkeypatch.setenv("MENILAI_RUBRICS", str(rdir))
    r = runner.invoke(cli.app, ["rubric", "check"])
    assert r.exit_code == 0 and "Modul 1: Uji" in r.output


def test_cli_rubrik_tidak_ditemukan_exit_1(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MENILAI_RUBRICS", raising=False)
    monkeypatch.setattr(cli, "REPO_RUBRICS", tmp_path / "tidak-ada")
    r = runner.invoke(cli.app, ["rubric", "check"])
    assert r.exit_code == 1
    assert "rubrik tidak ditemukan" in r.output.lower()
    assert str(tmp_path / "rubrics") in r.output and str(tmp_path / "tidak-ada") in r.output
    kosong = tmp_path / "kosong"
    kosong.mkdir()
    r = runner.invoke(cli.app, ["rubric", "check", "--rubrics", str(kosong)])
    assert r.exit_code == 1 and "modul" in r.output.lower()


def test_cli_grade_dan_serve_mencetak_lokasi_data(tmp_path, r2dir, monkeypatch):
    import uvicorn
    monkeypatch.setattr(cli, "AgyPenilai", _AgyPalsu)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MENILAI_DATA", raising=False)
    inp = tmp_path / "in"
    inp.mkdir()
    r = runner.invoke(cli.app, ["grade", str(inp), "--modul", "2", "--rubrics", str(r2dir)])
    assert r.exit_code == 0, r.output
    assert f"Data: {(tmp_path / 'data').resolve()}" in r.output
    r = runner.invoke(cli.app, ["serve", "--rubrics", str(r2dir)])
    assert r.exit_code == 0, r.output
    assert f"Data: {(tmp_path / 'data').resolve()}" in r.output


def test_cli_status_menampilkan_status_dan_pesan_batch(tmp_path, rdir, monkeypatch):
    data = tmp_path / "data"
    st = Store(data / "menilai.db")
    b = st.buat_batch(1, "m")
    st.set_batch_status(b, "selesai", "2 laporan perlu perhatian: 2 gagal-ingest")
    r = runner.invoke(cli.app, ["status", "--data-dir", str(data)])
    assert r.exit_code == 0 and "[selesai] 2 laporan perlu perhatian: 2 gagal-ingest" in r.output


def test_cli_resume_batch_memakai_model_dan_paksa_tersimpan(tmp_path, r2dir, monkeypatch):
    dipakai = []

    class Rekam(_AgyPalsu):
        def __init__(self, model="m", **kw):
            super().__init__(model)
            dipakai.append(model)

    monkeypatch.setattr(cli, "AgyPenilai", Rekam)
    inp = tmp_path / "in"
    inp.mkdir()
    _pdf_cli(inp / "255150301111001_a.pdf", 5)
    data = tmp_path / "data"
    opsi = ["--rubrics", str(r2dir), "--data-dir", str(data)]
    r = runner.invoke(cli.app, ["grade", str(inp), "--modul", "2", "--model", "model-a", "--paksa-modul"] + opsi)
    assert r.exit_code == 0, r.output
    st = Store(data / "menilai.db")
    assert st.get_batch(1)["paksa"] == 1 and st.get_batch(1)["model"] == "model-a"
    dipakai.clear()
    r = runner.invoke(cli.app, ["grade", "--modul", "2", "--batch", "1"] + opsi)
    assert r.exit_code == 0, r.output
    assert dipakai == ["model-a"]
    assert st.laporan_batch(1)[0]["status"] != "modul-berbeda"
    dipakai.clear()
    runner.invoke(cli.app, ["grade", "--modul", "2", "--batch", "1", "--model", "model-b"] + opsi)
    assert dipakai == ["model-b"]


def test_cli_grade_berhenti_bila_pemeriksaan_agy_gagal(tmp_path, r2dir, monkeypatch):
    """Model/effort yang ditolak agy harus ketahuan SEBELUM batch dibuat (bukan 150 butir menunggu)."""
    from menilai.penilai import AgyKonfigurasiError

    class _Tolak(_AgyPalsu):
        def cek_konfigurasi(self):
            raise AgyKonfigurasiError("agy menolak konfigurasi: --model x conflicts with --effort=medium")

    monkeypatch.setattr(cli, "AgyPenilai", _Tolak)
    inp = tmp_path / "in"
    inp.mkdir()
    _pdf_cli(inp / "255150301111001_a.pdf", 2)
    data = tmp_path / "data"
    r = runner.invoke(cli.app, ["grade", str(inp), "--modul", "2", "--model", "x",
                                "--rubrics", str(r2dir), "--data-dir", str(data)])
    assert r.exit_code == 1
    assert "conflicts with --effort=medium" in r.output and "menilai doctor" in r.output
    assert not (data / "menilai.db").exists() or Store(data / "menilai.db").daftar_batch() == []


def test_cli_grade_pemeriksaan_agy_lolos_lanjut(tmp_path, r2dir, monkeypatch):
    dipanggil = []

    class _Ok(_AgyPalsu):
        def cek_konfigurasi(self):
            dipanggil.append(self.model)

    monkeypatch.setattr(cli, "AgyPenilai", _Ok)
    inp = tmp_path / "in"
    inp.mkdir()
    _pdf_cli(inp / "255150301111001_a.pdf", 2)
    r = runner.invoke(cli.app, ["grade", str(inp), "--modul", "2", "--model", "gemini-3.8-flash-high",
                                "--rubrics", str(r2dir), "--data-dir", str(tmp_path / "d")])
    assert r.exit_code == 0, r.output
    assert dipanggil == ["gemini-3.8-flash-high"]
