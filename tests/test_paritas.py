"""Penjaga paritas CLI <-> web: setiap perintah CLI wajib punya padanan di web."""
from pathlib import Path

import typer

from menilai import paritas
from menilai.cli import app as cli_app
from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app

ROOT = Path(__file__).resolve().parent.parent


def _web(tmp_path):
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    return create_app(st, muat_semua(ROOT / "rubrics"), kerja, lambda m: FakePenilai({}))


def test_setiap_perintah_cli_punya_padanan_web():
    assert {"grade", "log", "status", "review", "export", "calibrate", "serve", "doctor",
            "rubric check"} <= paritas.nama_perintah(cli_app)
    assert paritas.perintah_tanpa_padanan(cli_app) == []


def test_rute_padanan_terdaftar(tmp_path):
    assert paritas.rute_hilang(_web(tmp_path)) == []


def test_perintah_baru_tanpa_entri_menggagalkan():
    baru = typer.Typer()
    baru.add_typer(cli_app, name="")  # salinan: seluruh perintah asli ...
    @baru.command("perintah-baru-dummy")
    def _dummy():
        ...
    sub = typer.Typer()
    @sub.command("dalam")
    def _dalam():
        ...
    baru.add_typer(sub, name="grup-baru")
    assert paritas.perintah_tanpa_padanan(baru) == ["grup-baru dalam", "perintah-baru-dummy"]
    assert paritas.perintah_tanpa_padanan(cli_app) == []  # app asli tidak tercemar


def test_tidak_ada_entri_peta_yatim():
    assert paritas.entri_yatim(cli_app) == []
    assert paritas.entri_yatim(cli_app, {**paritas.PETA, "hapus-lama": "/x"}) == ["hapus-lama"]


def test_entri_peta_tanpa_metode_gagal_dengan_pesan_jelas(tmp_path):
    import pytest
    peta = {**paritas.PETA, "perintah-x": "/x"}
    with pytest.raises(AssertionError, match="perintah-x"):
        paritas.rute_hilang(_web(tmp_path), peta)
