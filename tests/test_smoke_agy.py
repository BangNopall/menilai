"""Smoke test dengan agy sungguhan. Jalankan: pytest -m agy tests/test_smoke_agy.py -v -s"""
import pymupdf
import pytest

from menilai.agy_runner import AgyPenilai, cek_agy
from menilai.penilai import PermintaanNilai
from menilai.rubrik import Butir, Kriteria

pytestmark = pytest.mark.agy


def test_nilai_satu_butir_dengan_screenshot(tmp_path):
    assert cek_agy()["terpasang"], "agy tidak terpasang"
    doc = pymupdf.open()
    pg = doc.new_page(width=420, height=120)
    pg.insert_text((10, 60), "$ ./fork   Parent PID 4242  Child PID 4243", fontsize=16)
    shot = tmp_path / "bukti fork (1).png"
    pg.get_pixmap().save(shot)
    butir = Butir(
        id="t1", judul="fork()", bobot=10, tipe="praktik",
        soal="Jalankan program fork dan sertakan screenshot keluarannya.",
        kriteria=[Kriteria(id="penjelasan", deskripsi="menjelaskan bahwa fork membuat proses anak", bobot=0.5),
                  Kriteria(id="screenshot", deskripsi="screenshot menampilkan PID parent dan child", bobot=0.5)])
    h = AgyPenilai(model="gemini-4-hydrogen-low", effort="low", timeout=180).nilai(
        PermintaanNilai(butir=butir, teks="fork() membuat proses anak yang menyalin proses induk.",
                        gambar=[shot], model="gemini-4-hydrogen-low"))
    print(h)
    assert {k.id for k in h.kriteria} == {"penjelasan", "screenshot"}
    assert 0 <= h.confidence <= 1 and h.tokens > 0
