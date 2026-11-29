import json
import re
import shutil
import threading
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

import menilai.cli as cli
from menilai.jejak import JEJAK_KOSONG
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
    r = runner.invoke(cli.app, ["grade", str(inp), "--modul", "2", "--model", "gemini-4-hydrogen-high",
                                "--rubrics", str(r2dir), "--data-dir", str(tmp_path / "d")])
    assert r.exit_code == 0, r.output
    assert dipanggil == ["gemini-4-hydrogen-high"]


# --- Task 5: live log, ringkasan, menilai log ---------------------------------

class _AgyJejak(_AgyPalsu):
    """Palsu yang memancarkan event seperti AgyPenilai (mulai, detak, selesai)."""

    def __init__(self, model="m-uji", jejak=JEJAK_KOSONG, **kw):
        super().__init__(model)
        self.jejak = jejak

    def nilai(self, req):
        self.jejak.catat("agy_mulai", model=self.model, effort=None, percobaan=1, konteks=req.konteks,
                         argv_tanpa_prompt=["agy", "--model", self.model])
        self.jejak.catat("agy_menunggu", konteks=req.konteks, model=self.model, detik_berjalan=45.2)
        h = super().nilai(req)
        self.jejak.catat("agy_selesai", model=self.model, durasi_ms=1234, tokens=10, percobaan=1,
                         konteks=req.konteks)
        return h


def _grade(tmp_path, r2dir, monkeypatch, *ekstra):
    monkeypatch.setattr(cli, "AgyPenilai", _AgyJejak)
    inp = tmp_path / "in"
    inp.mkdir(exist_ok=True)
    from sintetis import pdf_modul2
    pdf_modul2(inp / "255150301111001_a.pdf")
    data = tmp_path / "data"
    r = runner.invoke(cli.app, ["grade", str(inp), "--modul", "2", "--model", "m-uji",
                                "--rubrics", str(r2dir), "--data-dir", str(data), *ekstra])
    return r, data


def _log_files(d: Path) -> list[Path]:
    return sorted(d.glob("grade-*.jsonl"))


def _jenis(path: Path) -> list[str]:
    return [json.loads(b)["jenis"] for b in path.read_text(encoding="utf-8").splitlines()]


def test_grade_menulis_jsonl_dan_mencetak_ringkasan_log(tmp_path, r2dir, monkeypatch):
    r, data = _grade(tmp_path, r2dir, monkeypatch)
    assert r.exit_code == 0, r.output
    berkas = _log_files(data / "log")
    assert len(berkas) == 1
    jenis = _jenis(berkas[0])
    assert "batch_mulai" in jenis and "butir_selesai" in jenis and "agy_selesai" in jenis
    assert f"Log: {berkas[0]}" in r.output
    m = re.search(r"(\d+) panggilan agy, (\d+) cache hit, (\d+) retry, (\d+) error, (\d+) token, \S", r.output)
    assert m, r.output
    n = jenis.count("agy_selesai")
    assert int(m.group(1)) == n and int(m.group(5)) == 10 * n
    # run kedua: semua dari cache
    r = runner.invoke(cli.app, ["grade", str(tmp_path / "in"), "--modul", "2", "--model", "m-uji",
                                "--rubrics", str(r2dir), "--data-dir", str(data)])
    m = re.search(r"(\d+) panggilan agy, (\d+) cache hit", r.output)
    assert m and m.group(1) == "0" and int(m.group(2)) == n


def test_grade_live_default_mencetak_event_saat_terjadi_berurutan(tmp_path, r2dir, monkeypatch):
    r, _ = _grade(tmp_path, r2dir, monkeypatch)
    assert r.exit_code == 0, r.output
    err = r.stderr
    assert "batch_mulai" in err and "butir_selesai" in err and "ingest_ok" in err
    assert err.index("batch_mulai") < err.index("butir_selesai") < err.index("batch_selesai")
    assert re.search(r"^\d\d:\d\d:\d\d \[INFO\] agy_selesai", err, re.M)
    assert "cache_miss" not in err  # hanya dengan -v


def test_grade_live_menampilkan_detak_agy_menunggu(tmp_path, r2dir, monkeypatch):
    r, _ = _grade(tmp_path, r2dir, monkeypatch)
    assert r.exit_code == 0, r.output
    assert "masih menunggu agy 45 d" in r.stderr


def test_grade_tenang_tidak_mencetak_event_individual_tapi_tetap_menulis_jsonl(tmp_path, r2dir, monkeypatch):
    r, data = _grade(tmp_path, r2dir, monkeypatch, "--tenang")
    assert r.exit_code == 0, r.output
    assert "butir_selesai" not in r.output and "batch_mulai" not in r.output
    assert "butir_selesai" in _jenis(_log_files(data / "log")[0])
    assert "panggilan agy" in r.output and "Log: " in r.output


def test_grade_verbose_menambah_detail_model_dan_durasi(tmp_path, r2dir, monkeypatch):
    r, _ = _grade(tmp_path, r2dir, monkeypatch)
    baris = [b for b in r.stderr.splitlines() if "] agy_selesai" in b]
    assert baris and all("m-uji" not in b and "1.2 d" not in b for b in baris)
    sub = tmp_path / "v"
    sub.mkdir()
    r, _ = _grade(sub, r2dir, monkeypatch, "-v")
    assert r.exit_code == 0, r.output
    baris = [b for b in r.stderr.splitlines() if "] agy_selesai" in b]
    assert baris and all("m-uji" in b and "1.2 d" in b for b in baris)
    assert "cache_miss" in r.stderr
    assert any("argv" in b and "--model" in b for b in r.stderr.splitlines() if "] agy_mulai" in b)


def test_grade_non_tty_tidak_mencetak_karakter_carriage_return_progres(tmp_path, r2dir, monkeypatch):
    r, _ = _grade(tmp_path, r2dir, monkeypatch)
    assert r.exit_code == 0, r.output
    assert "\r" not in r.output and "\x1b" not in r.output
    assert "Batch 1 selesai" in r.output


def test_grade_tty_menghapus_dan_menggambar_ulang_progres(tmp_path, r2dir, monkeypatch):
    monkeypatch.setattr(cli, "_stderr_tty", lambda: True)
    r, _ = _grade(tmp_path, r2dir, monkeypatch)
    assert r.exit_code == 0, r.output
    err = r.stderr
    assert "\r\x1b[K" in err and re.search(r"\d+/\d+ butir", err)
    # baris live diawali penghapus baris progres
    assert re.search(r"\r\x1b\[K\d\d:\d\d:\d\d \[INFO\] butir_selesai", err)
    assert "\r" not in r.stdout


def test_grade_tetap_selesai_bila_log_dir_tidak_bisa_ditulis(tmp_path, r2dir, monkeypatch):
    bukan_folder = tmp_path / "berkas-biasa"
    bukan_folder.write_text("x")
    r, _ = _grade(tmp_path, r2dir, monkeypatch, "--log-dir", str(bukan_folder))
    assert r.exit_code == 0, r.output
    assert r.output.count("Peringatan") == 1 and "log tidak bisa ditulis" in r.output
    assert "Batch 1 selesai" in r.output and "panggilan agy" in r.output


def _tulis_log(path: Path, events: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps({"t": "2026-10-25T03:04:05.000+00:00", "level": "info", **e}) + "\n")


def test_log_errors_hanya_menampilkan_level_error(tmp_path):
    data = tmp_path / "data"
    _tulis_log(data / "log" / "grade-20261025-030405.jsonl", [
        {"jenis": "batch_mulai", "batch": 1},
        {"jenis": "agy_gagal", "level": "error", "kelas": "AgyError", "pesan": "kuota habis"},
        {"jenis": "agy_retry", "level": "warn", "alasan": "timeout"},
        {"jenis": "butir_gagal", "level": "error", "butir": "t1", "pesan": "rusak"},
    ])
    r = runner.invoke(cli.app, ["log", "--errors", "--data-dir", str(data)])
    assert r.exit_code == 0, r.output
    baris = r.stdout.splitlines()
    assert len(baris) == 2 and all("[ERROR]" in b for b in baris)
    assert "kuota habis" in r.stdout and "batch_mulai" not in r.stdout
    r = runner.invoke(cli.app, ["log", "--tail", "1", "--data-dir", str(data)])
    assert r.exit_code == 0 and r.stdout.splitlines()[-1].endswith("rusak") and "batch_mulai" not in r.stdout


def test_log_tanpa_berkas_exit_1_dengan_pesan(tmp_path):
    r = runner.invoke(cli.app, ["log", "--data-dir", str(tmp_path / "data")])
    assert r.exit_code == 1 and "Belum ada log" in r.output
    r = runner.invoke(cli.app, ["log", "--berkas", str(tmp_path / "tidak.jsonl")])
    assert r.exit_code == 1 and "tidak ditemukan" in r.output
    _tulis_log(tmp_path / "data" / "log" / "grade-20261025-030405.jsonl", [{"jenis": "batch_mulai", "batch": 1}])
    r = runner.invoke(cli.app, ["log", "--batch", "7", "--data-dir", str(tmp_path / "data")])
    assert r.exit_code == 1 and "batch 7" in r.output.lower()


def test_log_default_terbaru_dan_batch_tertentu(tmp_path):
    data = tmp_path / "data"
    _tulis_log(data / "log" / "grade-20261025-010000.jsonl", [{"jenis": "batch_mulai", "batch": 1},
                                                               {"jenis": "ingest_ok", "berkas": "lama.pdf"}])
    _tulis_log(data / "log" / "grade-20261025-020000.jsonl", [{"jenis": "batch_mulai", "batch": 2},
                                                               {"jenis": "ingest_ok", "berkas": "baru.pdf"}])
    r = runner.invoke(cli.app, ["log", "--data-dir", str(data)])
    assert r.exit_code == 0 and "baru.pdf" in r.stdout and "lama.pdf" not in r.stdout
    r = runner.invoke(cli.app, ["log", "--batch", "1", "--data-dir", str(data)])
    assert r.exit_code == 0 and "lama.pdf" in r.stdout and "baru.pdf" not in r.stdout


def test_log_follow_menampilkan_event_baru_yang_ditulis_setelah_mulai(tmp_path, monkeypatch):
    import menilai.jejak as jejak_mod

    p = tmp_path / "data" / "log" / "grade-20261025-030405.jsonl"
    _tulis_log(p, [{"jenis": "batch_mulai", "batch": 1}])
    asli = jejak_mod.ikuti_log
    mulai = threading.Event()

    def ikut(path, berhenti, tunggu_s=0.5, **kw):
        mulai.set()
        for e in asli(path, berhenti, 0.02, **kw):
            yield e
            if e["jenis"] == "butir_selesai":
                berhenti.set()

    def penulis():
        mulai.wait(3)
        time.sleep(0.1)
        _tulis_log(p, [{"jenis": "butir_selesai", "laporan": "x.pdf", "butir": "t9", "skor": 1, "status": "ok"}])

    monkeypatch.setattr(cli, "ikuti_log", ikut)
    t = threading.Thread(target=penulis, daemon=True)
    t.start()
    r = runner.invoke(cli.app, ["log", "--follow", "--data-dir", str(tmp_path / "data")])
    t.join(3)
    assert r.exit_code == 0, r.output
    assert r.stdout.index("batch_mulai") < r.stdout.index("butir_selesai") and "t9" in r.stdout


def test_log_follow_ctrl_c_keluar_kode_0(tmp_path, monkeypatch):
    _tulis_log(tmp_path / "data" / "log" / "grade-20261025-030405.jsonl", [{"jenis": "batch_mulai", "batch": 1}])

    def ikut(path, berhenti, tunggu_s=0.5, **kw):
        yield {"jenis": "batch_mulai", "level": "info", "batch": 1}
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "ikuti_log", ikut)
    r = runner.invoke(cli.app, ["log", "-f", "--data-dir", str(tmp_path / "data")])
    assert r.exit_code == 0, r.output
    assert "batch_mulai" in r.stdout


def test_serve_factory_menerima_jejak(tmp_path, r2dir, monkeypatch):
    import uvicorn

    import menilai.web as web
    from menilai.jejak import Jejak

    ditangkap = {}
    asli = web.create_app

    def tangkap(store, semua, kerja, factory, **kw):
        ditangkap["f"] = factory
        ditangkap["kw"] = kw
        return asli(store, semua, kerja, factory, **kw)

    monkeypatch.setattr(web, "create_app", tangkap)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    monkeypatch.setattr(cli, "AgyPenilai", _AgyJejak)
    r = runner.invoke(cli.app, ["serve", "--rubrics", str(r2dir), "--data-dir", str(tmp_path / "d")])
    assert r.exit_code == 0, r.output
    j = Jejak()
    p = ditangkap["f"]("m", jejak=j)
    assert p.jejak is j and p.inner.jejak is j
    assert ditangkap["f"]("m").inner.jejak is JEJAK_KOSONG
    monkeypatch.setattr(cli, "cek_agy", lambda: {"model": ["m1", "m2"]})
    assert ditangkap["kw"]["daftar_model"]() == ["m1", "m2"]
    # editor rubrik web butuh folder yang dimuat (Task 17)
    assert ditangkap["kw"]["rubrics_dir"] == r2dir


def test_serve_factory_menerima_timeout_per_batch(tmp_path, r2dir, monkeypatch):
    import uvicorn

    import menilai.web as web

    ditangkap, dibuat = {}, []
    asli = web.create_app

    def tangkap(store, semua, kerja, factory, **kw):
        ditangkap["f"] = factory
        return asli(store, semua, kerja, factory, **kw)

    class Rekam(_AgyJejak):
        def __init__(self, model="m-uji", jejak=JEJAK_KOSONG, timeout=None, **kw):
            super().__init__(model, jejak)
            dibuat.append(timeout)

    monkeypatch.setattr(web, "create_app", tangkap)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    monkeypatch.setattr(cli, "AgyPenilai", Rekam)
    r = runner.invoke(cli.app, ["serve", "--rubrics", str(r2dir), "--data-dir", str(tmp_path / "d"),
                                "--timeout", "400"])
    assert r.exit_code == 0, r.output
    ditangkap["f"]("m")
    ditangkap["f"]("m", None, timeout=120)
    assert dibuat == [400, 120]


def test_log_terbaru_memilih_berkas_bersufiks_yang_lebih_akhir(tmp_path):
    d = tmp_path / "log"
    for nama in ("grade-20261025-010000.jsonl", "grade-20261025-010000-02.jsonl"):
        _tulis_log(d / nama, [{"jenis": "ingest_ok", "berkas": nama}])
    assert cli._log_terbaru(d).name == "grade-20261025-010000-02.jsonl"
    assert cli._log_batch(d, 99) is None


def test_log_follow_tail_tidak_memecah_event_pada_pemisah_unicode(tmp_path, monkeypatch):
    p = tmp_path / "data" / "log" / "grade-20261025-030405.jsonl"
    p.parent.mkdir(parents=True)
    e = {"t": "2026-10-25T03:04:05.000+00:00", "level": "warn", "jenis": "agy_gagal",
         "stderr_tail": "baris dua\x0btiga\x85empat"}
    p.write_text(json.dumps(e, ensure_ascii=False) + "\n", encoding="utf-8")

    def ikut(path, berhenti, *a, **kw):
        return iter(())

    monkeypatch.setattr(cli, "ikuti_log", ikut)
    r = runner.invoke(cli.app, ["log", "--follow", "--tail", "5", "--data-dir", str(tmp_path / "data")])
    assert r.exit_code == 0, r.output
    assert r.stdout.count("agy_gagal") == 1


def test_grade_cli_mencatat_log_path_batch_dan_rute_web_menyajikannya(tmp_path, r2dir, monkeypatch):
    from fastapi.testclient import TestClient
    from menilai.web import create_app
    r, data = _grade(tmp_path, r2dir, monkeypatch)
    assert r.exit_code == 0, r.output
    berkas = _log_files(data / "log")
    assert len(berkas) == 1
    st = Store(data / "menilai.db")
    bid = st.batch_terakhir(2)
    assert st.get_batch(bid)["log_path"] == str(berkas[0])
    app = create_app(st, muat_semua(r2dir), data / "kerja", lambda m, jejak=None: FakePenilai({}))
    resp = TestClient(app, base_url="http://localhost").get(f"/batch/{bid}/log")
    assert resp.status_code == 200 and any(e["jenis"] == "batch_mulai" for e in resp.json()["event"])


def test_cli_grade_meneruskan_timeout_ke_agy(tmp_path, r2dir, monkeypatch):
    dibuat = {}

    class _Rekam(_AgyPalsu):
        def __init__(self, model="m", **kw):
            super().__init__(model)
            dibuat.update(kw)

    monkeypatch.setattr(cli, "AgyPenilai", _Rekam)
    inp = tmp_path / "in"
    inp.mkdir()
    _pdf_cli(inp / "255150301111001_a.pdf", 2)
    r = runner.invoke(cli.app, ["grade", str(inp), "--modul", "2", "--timeout", "420",
                                "--rubrics", str(r2dir), "--data-dir", str(tmp_path / "d")])
    assert r.exit_code == 0, r.output
    assert dibuat["timeout"] == 420


def test_cli_grade_timeout_bawaan_600(tmp_path, r2dir, monkeypatch):
    dibuat = {}

    class _Rekam(_AgyPalsu):
        def __init__(self, model="m", **kw):
            super().__init__(model)
            dibuat.update(kw)

    monkeypatch.setattr(cli, "AgyPenilai", _Rekam)
    inp = tmp_path / "in"
    inp.mkdir()
    _pdf_cli(inp / "255150301111001_a.pdf", 2)
    runner.invoke(cli.app, ["grade", str(inp), "--modul", "2",
                            "--rubrics", str(r2dir), "--data-dir", str(tmp_path / "d")])
    assert dibuat["timeout"] == 600
