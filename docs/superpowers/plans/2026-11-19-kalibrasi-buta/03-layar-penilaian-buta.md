# 03: Layar penilaian buta dan penyimpanan nilai buta

Sumber: `docs/superpowers/specs/2026-11-19-kalibrasi-buta-spec.md` (desain: `2026-11-19-kalibrasi-buta-design.md`). Istilah mengikuti `CONTEXT.md`.

**What to build:** Dari daftar sampel, asisten membuka layar penilaian buta satu laporan. PDF ada di kiri (panel PDF yang sudah ada). Di kanan, tiap butir menampilkan soal, centang terpenuhi/tidak per kriteria, kolom angka opsional, dan tautan lompat ke halaman jawaban. Menyimpan satu butir menyimpan nilai buta. Daftar sampel menampilkan progres (butir dinilai / total).

**Blocked by:** 02 (Sampel kalibrasi)

**Status:** selesai

- [x] Tabel `nilai_buta(modul, nim, butir_id, skor, kriteria, rubrik_versi, sumber, waktu)`, kunci `(modul, nim, butir_id)`. `kriteria` JSON `[{"id", "terpenuhi"}]`; `sumber = buta`. Menyimpan ulang menimpa baris.
- [x] Operasi simpan nilai buta (laporan, butir, kriteria, skor opsional) di lapisan `operasi`.
- [x] Skor tanpa angka = bobot butir × jumlah bobot kriteria terpenuhi. Angka yang diisi menimpa skor hitungan dan harus dalam rentang 0..bobot butir; di luar itu ditolak dengan pesan, bukan 500.
- [x] Butir yang status engine-nya `menunggu` tetap bisa dinilai.
- [x] Template layar buta tidak menerima skor, flag, feedback, confidence, atau kemiripan engine.
- [x] Laporan yang bukan sampel batch itu: 404.
- [x] POST simpan mengikuti model keamanan (origin + `X-Menilai: 1`).
- [x] Tes `TestClient`: isi butir engine dengan skor/feedback/flag bernilai unik, lalu pastikan tidak ada yang muncul di HTML layar buta; simpan dan simpan ulang; skor hitungan dan angka manual; progres di daftar sampel.
