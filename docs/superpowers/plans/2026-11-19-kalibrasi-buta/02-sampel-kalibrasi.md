# 02: Sampel kalibrasi di halaman Kalibrasi

Sumber: `docs/superpowers/specs/2026-11-19-kalibrasi-buta-spec.md` (desain: `2026-11-19-kalibrasi-buta-design.md`). Istilah mengikuti `CONTEXT.md`.

**What to build:** Di halaman Kalibrasi, asisten memilih batch (bawaan: batch terakhir modul) dan melihat daftar 8 laporan sampel yang dipilih acak oleh sistem. Pilihan tersimpan, jadi tetap sama saat halaman dibuka lagi. Tiap sampel punya tombol "ganti laporan ini" yang menggantinya dengan laporan acak lain.

**Blocked by:** None (can start immediately)

**Status:** selesai

- [x] Tabel `sampel_kalibrasi(batch_id, laporan_id, urutan)`, kunci `(batch_id, laporan_id)`, dibuat dengan `CREATE TABLE IF NOT EXISTS`.
- [x] Operasi pilih sampel (n = 8) dan ganti sampel di lapisan `operasi`, melempar `OperasiGalat`; rute hanya membungkus.
- [x] Hanya laporan berstatus `dinilai`/`sebagian` yang bisa terpilih; `gagal-ingest`/`modul-berbeda` tidak.
- [x] Bila laporan layak kurang dari 8, semuanya terpilih. Tombol ganti disembunyikan bila tidak ada pengganti.
- [x] Pilihan stabil antar-permintaan (cara seed bebas).
- [x] POST pilih/ganti sampel mengikuti model keamanan web: cek origin dan header `X-Menilai: 1`. Id batch/laporan yang tidak ada atau di luar rentang memberi 400/404, bukan 500.
- [x] Tes `TestClient`: stabilitas pilihan, filter status, kasus kurang dari 8, ganti, POST tanpa `X-Menilai` ditolak.
