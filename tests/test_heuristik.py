from pathlib import Path

from menilai.heuristik import Sinyal, cover_lengkap, hitung_sinyal, kemiripan
from menilai.ingest import Dokumen
from menilai.rubrik import Butir, Kriteria
from menilai.sectioner import JawabanButir


def _butir(keyword=None):
    return Butir(id="t1", judul="x", bobot=1, tipe="teori", soal="s",
                 kriteria=[Kriteria(id="k", deskripsi="d", bobot=1)],
                 keyword=keyword or [])


def _jb(teks, gambar=None):
    return JawabanButir("t1", teks, gambar or [])


def test_placeholder_terdeteksi():
    s = hitung_sinyal(_jb("Lampirkan screenshot beserta penjelasan anda di sini"), _butir())
    assert s.placeholder is True


def test_placeholder_multi_dan_spasi_case():
    t = "  tuliskan  JAWABAN/penjelasan anda di sini\nTulis tugas praktikum Soal latihan 3"
    assert hitung_sinyal(_jb(t), _butir()).placeholder is True


def test_teks_kosong_placeholder():
    assert hitung_sinyal(_jb(""), _butir()).placeholder is True


def test_kutipan_frasa_dengan_isi_nyata_bukan_placeholder():
    t = "Template meminta Tuliskan jawaban/penjelasan anda di sini, jawaban saya: FCFS menyebabkan convoy effect."
    assert hitung_sinyal(_jb(t), _butir()).placeholder is False


def test_keyword_hit_case_insensitive():
    s = hitung_sinyal(_jb("Convoy Effect terjadi pada FCFS"), _butir(["convoy effect", "sjf"]))
    assert s.keyword_hit == ["convoy effect"]


def test_n_gambar_dihitung():
    s = hitung_sinyal(_jb("a b c", [Path("a.png"), Path("b.png")]), _butir())
    assert s.n_gambar == 2 and s.panjang_kata == 3
    assert isinstance(s, Sinyal)


def test_kemiripan_teks_sama_mendekati_satu():
    t = "proses yang menunggu lama karena proses panjang di depan antrian membuat rata rata waktu tunggu naik"
    h = kemiripan({"2": t, "1": t.upper(), "3": "kernel mengelola memori dan perangkat keras dengan driver khusus yang berbeda sama sekali"})
    assert h[("1", "2")] >= 0.99
    assert h[("1", "3")] < 0.2
    assert set(h) == {("1", "2"), ("1", "3"), ("2", "3")}


def test_kemiripan_satu_mahasiswa_tidak_dibandingkan_dengan_diri_sendiri():
    assert kemiripan({"1": "a b c d e f"}) == {}


def test_kemiripan_kosong_dan_pendek():
    assert kemiripan({"1": "", "2": "  "})[("1", "2")] == 0.0
    assert kemiripan({"1": "Halo dunia", "2": "halo  DUNIA"})[("1", "2")] == 1.0
    assert kemiripan({"1": "", "2": "halo"})[("1", "2")] == 0.0


def test_cover_lengkap():
    d = Dokumen(Path("x.pdf"), "123", "Budi", 1)
    assert cover_lengkap(d) is True
    assert cover_lengkap(Dokumen(Path("x.pdf"), "123", None, 1)) is False
    assert cover_lengkap(Dokumen(Path("x.pdf"), None, "Budi", 1)) is False


def test_screenshot_tanpa_teks_bukan_placeholder():
    # jawaban praktik berupa gambar saja adalah jawaban, bukan isian templat kosong
    assert hitung_sinyal(_jb("", [Path("a.png")]), _butir()).placeholder is False
    assert hitung_sinyal(_jb("Lampirkan screenshot beserta penjelasan anda di sini", [Path("a.png")]),
                         _butir()).placeholder is False
