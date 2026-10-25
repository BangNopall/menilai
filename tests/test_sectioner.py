from pathlib import Path

import pytest

from menilai.ingest import Blok, Dokumen, ingest_pdf
from menilai.rubrik import muat_rubrik
from menilai.sectioner import JawabanButir, segment

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"


def T(teks, y=0.0, hal=1):
    return Blok("teks", hal, y, y + 10, teks=teks)


def G(nama, y=0.0, hal=1):
    return Blok("gambar", hal, y, y + 10, gambar=Path(nama))


def dok(*blok):
    return Dokumen(Path("x.pdf"), "1", "N", 2, list(blok))


@pytest.fixture
def r2():
    return muat_rubrik(ROOT / "rubrics" / "modul02.yaml")


@pytest.fixture
def r3():
    return muat_rubrik(ROOT / "rubrics" / "modul03.yaml")


@pytest.fixture
def r4():
    return muat_rubrik(ROOT / "rubrics" / "modul04.yaml")


@pytest.fixture
def r6():
    return muat_rubrik(ROOT / "rubrics" / "modul06.yaml")


@pytest.fixture
def r5():
    return muat_rubrik(ROOT / "rubrics" / "modul05.yaml")


def test_heading_soal_n_memetakan_gambar_dan_teks(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"), T("isi satu"),
            G("a.png"), G("b.png"), T("Soal 2"), T("Jawab:"), G("c.png"))
    h = segment(d, r2)
    assert h["t1"].terpetakan and len(h["t1"].gambar) == 2 and "isi satu" in h["t1"].teks
    assert h["t2"].terpetakan and len(h["t2"].gambar) == 1


def test_gambar_sebelum_heading_berikutnya_milik_butir_sebelumnya(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"), G("a.png", hal=1),
            G("b.png", y=5, hal=2), T("Soal 2", y=50, hal=2), G("c.png", y=90, hal=2))
    h = segment(d, r2)
    assert [p.name for p in h["t1"].gambar] == ["a.png", "b.png"]
    assert [p.name for p in h["t2"].gambar] == ["c.png"]


def test_jawaban_bernomor_tanpa_heading_soal_gambar_langkah_dibawa_maju(r5):
    d = dok(T("Latihan Praktikum"), T("1. Buat file program"), T("Jawab:"), G("x.png"),
            T("5."), G("langkah5.png"), T("6."), G("langkah6.png"), T("7. jawaban tujuh"), G("z.png"),
            T("8. jawaban delapan"), T("10. jawaban sepuluh"))
    h = segment(d, r5)
    assert h["l7"].terpetakan and "tujuh" in h["l7"].teks
    # gambar langkah 5 dan 6 (bukan butir) dibawa maju ke l7 (diputuskan), + z.png
    assert [p.name for p in h["l7"].gambar] == ["x.png", "langkah5.png", "langkah6.png", "z.png"]
    assert h["l8"].terpetakan and h["l10"].terpetakan
    assert h["l9"].terpetakan is False
    assert "Buat file" not in h["l7"].teks


def test_butir_hilang_tidak_terpetakan(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"), T("a"), T("Soal 2"), T("Jawab:"), T("b"))
    h = segment(d, r2)
    assert h["t3"].terpetakan is False
    assert h["t3"].teks == "" and h["t3"].gambar == []
    assert set(h) == {b.id for b in r2.semua_butir()}


def test_fallback_dipakai_jika_batas_tak_jelas(r2):
    d = dok(T("tidak ada heading sama sekali"))
    dipanggil = []

    def palsu(dk, rb):
        dipanggil.append(1)
        return {"t1": JawabanButir("t1", "dari fallback", [], True)}

    h = segment(d, r2, fallback=palsu)
    assert dipanggil and h["t1"].teks == "dari fallback" and h["t1"].terpetakan
    assert h["t2"].terpetakan is False  # sisanya tetap lengkap & tak terpetakan


def test_fallback_tidak_dipanggil_bila_semua_terpetakan(r2):
    blok = [T("Tugas Praktikum")]
    for i in range(1, 9):
        blok += [T(f"Soal {i}"), T("Jawab:"), T("x")]
    blok += [T("Soal Latihan"), T("1. a"), T("2. b"), T("3. c")]
    called = []
    h = segment(dok(*blok), r2, fallback=lambda *a: called.append(1) or {})
    assert not called and all(j.terpetakan for j in h.values())
    assert all(j.sumber == "heading" for j in h.values())


def test_fallback_dipanggil_bila_satu_butir_tak_terpetakan_dan_digabung_per_butir(r2):
    blok = [T("Tugas Praktikum")]
    for i in range(1, 7):
        blok += [T(f"Soal {i}"), T("Jawab:"), T(f"heading {i}")]
    blok += [T("Soal Latihan"), T("1. a"), T("2. b"), T("3. c")]
    called = []

    def fb(dk, rb):
        called.append(1)
        return {"t1": JawabanButir("t1", "versi fallback", [], True),
                "t7": JawabanButir("t7", "tujuh dari agy", [Path("g.png")], True),
                "t8": JawabanButir("t8", "", [], False)}

    h = segment(dok(*blok), r2, fallback=fb)
    assert called
    assert h["t1"].teks == "heading 1" and h["t1"].sumber == "heading"  # heading dipertahankan
    assert h["t7"].terpetakan and h["t7"].teks == "tujuh dari agy" and h["t7"].sumber == "agy"
    assert h["t8"].terpetakan is False
    assert h["l2"].teks == "2. b" and h["l2"].sumber == "heading"


def test_fallback_modul4_mengisi_latihan_tanpa_mengganti_soal(r4):
    d = dok(T("Latihan Praktikum"), T("4.4.1 Mutex"), T("Jawab:"), T("1. hasil mutex"), G("a.png"),
            T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"), T("t1 jawab"), G("t1.png"),
            T("Soal 2"), T("Jawab:"), T("t2 jawab"), T("Soal 3"), T("Jawab:"), T("t3 jawab"))

    def fb(dk, rb):
        return {"l_mutex": JawabanButir("l_mutex", "mutex", [], True),
                "t1": JawabanButir("t1", "salah", [], True)}

    h = segment(d, r4, fallback=fb)
    assert h["l_mutex"].terpetakan and h["l_mutex"].sumber == "agy"
    assert h["t1"].teks == "t1 jawab" and h["t1"].sumber == "heading"
    assert h["l_join"].terpetakan is False and h["l_condvar"].terpetakan is False


def test_latihan_praktikum_tidak_masuk_soal_latihan_modul3(r3):
    # Modul 3: bagian 'latihan' adalah Soal Latihan; tidak ada bagian Latihan Praktik.
    d = dok(T("Latihan Praktikum"), T("Jawab:"), T("1. langkah satu fork"), G("lp.png"),
            T("2. langkah dua"), T("Tugas Praktikum"), T("Process"), T("a.) soal a"), T("Jawab:"),
            T("jawab a"), G("a.png"), T("Jawab:Soal Latihan"), T("1. fork exec jawaban"),
            T("2. jawaban dua"))
    h = segment(d, r3)
    assert h["l1"].teks == "1. fork exec jawaban" and h["l1"].gambar == []
    assert h["l2"].teks == "2. jawaban dua"
    assert "langkah" not in h["l1"].teks + h["l2"].teks


def test_heading_tanpa_bagian_dibuang(r3):
    d = dok(T("Latihan Praktikum"), T("Jawab:"), T("1. langkah"), G("lp.png"), T("2. dua"))
    h = segment(d, r3)
    assert not any(j.terpetakan for j in h.values())


def test_soal_latihan_modul6_ke_bagian_soal(r6):
    d = dok(T("Latihan Praktik"), T("Jawab:"), T("4. kompilasi"), G("k.png"), T("5. jalankan"), G("j.png"),
            T("Soal Latihan"), T("1. jawaban s1"), T("2. jawaban s2"))
    h = segment(d, r6)
    assert h["l4"].terpetakan and h["l5"].terpetakan
    assert h["s1"].teks == "1. jawaban s1" and h["s2"].teks == "2. jawaban s2"


def test_heading_di_baris_kedua_blok_tetap_dikenali(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"), T("isi satu"),
            T("Soal Latihan\n1. jawaban latihan satu"), T("2. jawaban dua"))
    h = segment(d, r2)
    assert h["t1"].teks == "isi satu"
    assert h["l1"].terpetakan and "jawaban latihan satu" in h["l1"].teks
    assert h["l2"].teks == "2. jawaban dua"


def test_heading_setelah_baris_jawaban_dalam_satu_blok(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"), T("isi satu\nSoal Latihan"),
            T("1. jawaban latihan"))
    h = segment(d, r2)
    assert h["t1"].teks == "isi satu"
    assert h["l1"].teks == "1. jawaban latihan"


def test_kalimat_panjang_berawalan_tugas_praktikum_di_tengah_blok_bukan_heading(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"),
            T("baris awal\nTugas praktikum ini menunjukkan bahwa skrip berjalan dengan benar sekali"))
    h = segment(d, r2)
    assert "menunjukkan" in h["t1"].teks


def test_sampel_modul3_kevin_soal_latihan(r3, tmp_path):
    p = Path("/Users/noxval/Kuliah/ASPRAK_PSO/PROGRAM-MENILAI/data-contoh-jawaban/"
             "255150307111058_KEVIN IBRAHIM_BAB III.pdf")
    if not p.exists():
        pytest.skip("sampel Modul 3 tidak ada")
    h = segment(ingest_pdf(p, tmp_path), r3)
    for i in range(1, 6):
        assert h[f"l{i}"].terpetakan and h[f"l{i}"].teks, f"l{i}"
    assert "fork" in h["l1"].teks


def test_header_footer_diabaikan(r2):
    d = dok(T("Tugas Praktikum", y=72, hal=2), T("Soal 1", y=95, hal=2), T("Jawab:", y=120, hal=2),
            T("isi", y=150, hal=2),
            T("Laporan Praktikum Modul 2 - Sistem Operasi - C", y=36, hal=2),
            T("2", y=782, hal=2), T("lanjut", y=200, hal=2))
    assert segment(d, r2)["t1"].teks == "isi\nlanjut"


def test_jawaban_angka_tengah_halaman_dipertahankan(r2):
    d = dok(T("Tugas Praktikum", y=72, hal=12), T("Soal 1", y=95, hal=12), T("Jawab:", y=120, hal=12),
            T("12", y=300, hal=12), T("penutup", y=700, hal=12), T("12", y=782, hal=12))
    h = segment(d, r2)
    assert h["t1"].terpetakan and h["t1"].teks == "12\npenutup"


def test_jawaban_angka_saja_tidak_jadi_nol(r2):
    d = dok(T("Tugas Praktikum", y=72, hal=3), T("Soal 1", y=95, hal=3), T("Jawab:", y=120, hal=3),
            T("42", y=300, hal=3), T("x", y=782, hal=3))
    assert segment(d, r2)["t1"].teks == "42\nx"


def test_jawaban_diawali_kata_jawaban_bukan_penanda(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"), T("Jawaban saya adalah lima"))
    assert segment(d, r2)["t1"].teks == "Jawaban saya adalah lima"


def test_jawab_tanpa_titik_dua_tidak_masuk_teks(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab"), T("isi jawaban"))
    assert segment(d, r2)["t1"].teks == "isi jawaban"


def test_teks_sebelum_jawab_dibuang_jika_ada_penanda(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("1. Jalankan program lalu jelaskan"),
            T("Jawab:"), T("jawaban asli"))
    assert segment(d, r2)["t1"].teks == "jawaban asli"


def test_teks_soal_dipakai_jika_tanpa_penanda(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("isi tanpa penanda"))
    assert segment(d, r2)["t1"].teks == "isi tanpa penanda"


def test_gambar_tertunda_ditempel_ke_butir_terakhir_saat_seksi_ditutup(r5):
    d = dok(T("Latihan Praktikum"), T("Jawab:"), T("7. tujuh"), T("8. delapan"),
            G("langkah-tak-terpetakan.png"), T("11."), G("langkah11.png"),
            T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"), T("6. enam"))
    h = segment(d, r5)
    assert [p.name for p in h["l8"].gambar] == ["langkah-tak-terpetakan.png", "langkah11.png"]
    assert h["t6"].gambar == []


def test_numbered_dalam_jawaban_soal_tidak_memecah(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"), T("1. langkah satu"), T("2. langkah dua"))
    h = segment(d, r2)
    assert "langkah dua" in h["t1"].teks and h["t2"].terpetakan is False


def test_soal_latihan_bernomor_tanpa_jawab(r2):
    d = dok(T("Soal Latihan"), T("1. Apa itu shell?"), T("Jawaban satu"), G("g.png"), T("2. Pertanyaan dua"), T("Jawaban dua"))
    h = segment(d, r2)
    assert "Jawaban satu" in h["l1"].teks and len(h["l1"].gambar) == 1
    assert "Jawaban dua" in h["l2"].teks


def test_sampel_modul2_adrian_delapan_butir_tugas(r2, tmp_path):
    p = FIX / "modul2.pdf"
    if not p.exists():
        pytest.skip("sampel tidak ada")
    h = segment(ingest_pdf(p, tmp_path), r2)
    for i in range(1, 9):
        assert h[f"t{i}"].terpetakan, f"t{i}"
        assert len(h[f"t{i}"].gambar) >= 1, f"t{i}"
    for i in (1, 2, 3):
        assert h[f"l{i}"].terpetakan and h[f"l{i}"].teks


def test_sampel_modul5_abi(r5, tmp_path):
    p = FIX / "modul5.pdf"
    if not p.exists():
        pytest.skip("sampel tidak ada")
    h = segment(ingest_pdf(p, tmp_path), r5)
    for k in ("l7", "l8", "l9", "l10", "t6", "t8", "t9", "t10", "t11"):
        assert h[k].terpetakan, k
    assert h["l7"].gambar and h["t6"].gambar


def test_jawab_diikuti_soal_n_di_baris_sama_bukan_heading(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"),
            T("isi satu\nJawab: Soal 2 dipakai lagi di sini"))
    h = segment(d, r2)
    assert "Soal 2 dipakai lagi" in h["t1"].teks
    assert not h["t2"].terpetakan


def test_heading_soal_n_di_baris_sendiri_tetap_heading(r2):
    d = dok(T("Tugas Praktikum"), T("Soal 1"), T("Jawab:"), T("isi satu\nSoal 2"), T("Jawab:"), T("isi dua"))
    h = segment(d, r2)
    assert h["t1"].teks == "isi satu"
    assert h["t2"].teks == "isi dua"


def test_sectioner_mengisi_halaman_dari_blok_pertama(r2):
    d = dok(T("Tugas Praktikum", hal=1), T("Soal 1", hal=2), T("Jawab:", hal=2),
            T("isi satu", y=20, hal=3), G("a.png", y=40, hal=4),
            T("Soal 2", hal=4, y=80), T("Jawab:", hal=4, y=90), G("c.png", y=100, hal=5))
    h = segment(d, r2)
    assert h["t1"].halaman == 3
    assert h["t2"].halaman == 5
    assert h["t3"].halaman is None and not h["t3"].terpetakan


def test_halaman_dari_fallback_agy(r2):
    from menilai.sectioner import jawaban_dari_peta
    d = dok(T("a", hal=2), T("isi", hal=4), G("g.png", hal=5))
    h = jawaban_dari_peta(d, r2, {"t1": [1, 2], "t2": [2], "t3": []})
    assert h["t1"].halaman == 4 and h["t2"].halaman == 5 and h["t3"].halaman is None
