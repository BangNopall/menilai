# 05: Bantuan di halaman Tinjau

Sumber: `docs/superpowers/specs/2026-11-19-panduan-web-design.md`. Istilah mengikuti `CONTEXT.md`.

**What to build:** Halaman Tinjau memuat pengantar dan panel bantuan dengan istilah yang muncul di sana: Status butir, Skor otomatis, Skor akhir, Override, Confidence (dan hubungannya dengan ambang rubrik), Disetujui, dan alasan sebuah butir tidak ikut setujui massal. Penanda "i" ada di istilah-istilah itu. Antrean tinjau yang kosong menyebut sebabnya dan satu tindakan. Penjelasan flag tetap tampil di samping flag.

**Blocked by:** 03 (Label status)

**Status:** ready-for-agent

- [ ] Pengantar + panel tertutup bawaan, menaut ke anchor Tinjau di `/panduan`.
- [ ] Panel tidak mendorong ruang kerja Tinjau ke bawah saat tertutup.
- [ ] Istilah di atas punya entri kamus dan penanda "i" yang menunjuk ke id di panel.
- [ ] Antrean kosong: sebab + satu tindakan.
- [ ] Penjelasan flag tetap di samping flag.
- [ ] Tes `TestClient`: pengantar, panel tertutup, "i" valid, keadaan kosong.
