# 01: Prefactor: pisahkan sumber gold dari perbandingan

Sumber: `docs/superpowers/specs/2026-11-19-kalibrasi-buta-spec.md` (desain: `2026-11-19-kalibrasi-buta-design.md`). Istilah mengikuti `CONTEXT.md`.

**What to build:** Perbandingan kalibrasi menerima gold sebagai peta NIM → butir → skor (plus total opsional), terlepas dari cara gold dibaca. Pembacaan CSV menjadi satu sumber; tiket berikutnya menambah sumber DB. Tidak ada perubahan perilaku yang terlihat: `menilai calibrate --gold` dan unggah gold di halaman Kalibrasi memberi hasil dan pesan galat yang sama.

**Blocked by:** None (can start immediately)

**Status:** selesai

- [x] Perbandingan bisa dipanggil dengan gold berupa dict tanpa berkas CSV.
- [x] Validasi CSV (kolom, NIM ganda, angka, pemisah) tetap di pembaca CSV dengan pesan yang sama.
- [x] Perbandingan tetap memakai `skor_otomatis` dan tetap melewati butir `menunggu`.
- [x] Semua tes kalibrasi CLI dan web yang ada lolos tanpa diubah.
- [x] Satu tes baru: perbandingan dengan gold dict memberi MAE yang sama dengan gold CSV berisi data yang sama.
