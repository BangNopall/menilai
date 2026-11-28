# 07: Selisih per kriteria dan indikator kasar

Sumber: `docs/superpowers/specs/2026-11-19-kalibrasi-buta-spec.md` (desain: `2026-11-19-kalibrasi-buta-design.md`). Istilah mengikuti `CONTEXT.md`.

**What to build:** Halaman Kalibrasi menampilkan kriteria rubrik yang paling sering diputus berbeda antara asisten dan engine, serta indikator kasar dari riwayat override berlabel "bias, hanya petunjuk".

**Blocked by:** 04 (Nilai buta jadi override), 05 (MAE dari DB)

**Status:** done

- [x] Selisih kriteria: per kriteria, berapa kali centang asisten berbeda dari `kriteria` engine di `butir_nilai`, hanya untuk nilai buta dengan `rubrik_versi` sama dengan rubrik saat ini. Nilai buta versi lain tetap dipakai untuk MAE skor.
- [x] Indikator kasar: per butir, rata-rata `|skor_baru - skor_otomatis_lama|` dari `override_log` dengan `skor_baru` tidak kosong dan `catatan` bukan `nilai-buta`.
- [x] Indikator kasar diberi label "bias, hanya petunjuk" dan terpisah dari MAE.
- [x] Tes (seam modul kalibrasi + `Store`): versi rubrik lain tidak ikut selisih kriteria; entri `nilai-buta` tidak ikut indikator kasar.
- [x] Tes `TestClient`: kedua bagian tampil di halaman Kalibrasi.
