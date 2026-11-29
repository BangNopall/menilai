# 01: Halaman /panduan dan pemindahan panduan dari docs/web-ui.md

Sumber: `docs/superpowers/specs/2026-11-19-panduan-web-design.md`. Istilah mengikuti `CONTEXT.md`.

**What to build:** Asisten bisa membuka halaman Panduan dari menu utama dan membaca alur kerja dari unggah folder sampai ekspor, dengan satu bagian per halaman web yang bisa dituju lewat anchor. Bagian "Panduan per halaman" di `docs/web-ui.md` dipindah ke halaman ini dan ditulis ulang untuk asisten. `docs/web-ui.md` tinggal bagian teknis (paritas, model keamanan, vendor, batas, pintasan) dan satu paragraf yang menaut ke `/panduan`.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [x] `GET /panduan` merespons 200, tanpa efek samping, template statis.
- [x] Menu utama memuat tautan ke `/panduan` (aktif saat di halaman itu).
- [x] Ada anchor stabil per halaman (Beranda/Batch, Tinjau, Detail laporan, Tabel/Ekspor, Rubrik, Sistem, Pengaturan, Konsol, Bandingkan) yang bisa ditaut dari panel bantuan.
- [x] Bagian Kalibrasi belum ditulis (lihat tiket 09).
- [x] `docs/web-ui.md` tidak lagi memuat "Panduan per halaman"; menaut ke `/panduan`.
- [x] Tidak ada entri paritas baru; tes paritas dan "tidak ada aset eksternal" tetap lolos.
- [x] Teks mengikuti antislop-copywriting (kalimat pendek, tanpa em dash, tanpa kata promosi).
