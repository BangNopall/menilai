# 06: Bantuan di halaman Detail laporan

Sumber: `docs/superpowers/specs/2026-11-19-panduan-web-design.md`. Istilah mengikuti `CONTEXT.md`.

**What to build:** Halaman Detail laporan memuat pengantar dan panel bantuan dengan istilah yang muncul di sana (Status laporan, Status butir, Skor otomatis, Skor akhir, Override, Disetujui, total kosong dan total sementara). Penanda "i" ada di samping status dan skor.

**Blocked by:** 03 (Label status)

**Status:** ready-for-agent

- [x] Pengantar + panel tertutup bawaan, menaut ke anchor Detail laporan di `/panduan`.
- [x] Penanda "i" di status dan skor menunjuk ke id istilah di panel.
- [x] Tes `TestClient`: pengantar, panel tertutup, "i" valid.
