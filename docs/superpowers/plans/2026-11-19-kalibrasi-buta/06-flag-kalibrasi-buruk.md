# 06: Flag kalibrasi-buruk

Sumber: `docs/superpowers/specs/2026-11-19-kalibrasi-buta-spec.md` (desain: `2026-11-19-kalibrasi-buta-design.md`). Istilah mengikuti `CONTEXT.md`.

**What to build:** Butir yang MAE-nya bermasalah untuk sebuah batch tampil dengan flag `kalibrasi-buruk` di tabel, detail, dan tinjau, masuk antrean tinjau, dan tidak ikut setujui massal. Skornya tidak berubah. Begitu MAE turun (nilai buta diperbaiki atau batch dinilai ulang), flag hilang tanpa langkah tambahan.

**Blocked by:** 05 (MAE dari DB)

**Status:** done

- [x] Flag dihitung saat dibaca dari hasil tiket 05 per batch; tidak ditulis ke kolom `flag` dan tidak ada tabel hasil kalibrasi.
- [x] `setujui_massal` (termasuk `hanya_hitung`) mengecualikan butir `kalibrasi-buruk` seperti flag di `FLAG_TAK_AMAN_MASSAL`.
- [x] `antrean_review` memuat butir `kalibrasi-buruk` yang belum disetujui, termasuk yang status butirnya `otomatis` tanpa flag lain.
- [x] Tampilan flag di tabel/detail/tinjau memuat `kalibrasi-buruk` dengan penjelasan di `PENJELASAN_FLAG`.
- [x] Batch tanpa NIM sampel yang cocok tidak punya flag ini.
- [x] Skor (`skor_otomatis`, `skor_akhir`) tidak berubah karena flag.
- [x] Tes `TestClient`: butir buruk dikecualikan dari setujui massal dan skornya tetap; setelah nilai buta diperbaiki sehingga MAE turun, butir ikut setujui massal lagi; menilai ulang batch yang mengubah MAE langsung mengubah flag.
