# 03: Label status pakai kata biasa dan pemiliknya, plus tes cakupan penjelasan

Sumber: `docs/superpowers/specs/2026-11-19-panduan-web-design.md`. Istilah mengikuti `CONTEXT.md`.

**What to build:** Di semua halaman, lencana status menampilkan label kata biasa dan selalu menyebut pemiliknya ("Status laporan: sebagian", "Status butir: perlu dicek"), tidak lagi menampilkan kode seperti `perlu_dicek`. Kode asli tetap tercantum di panel bantuan supaya bisa dicocokkan dengan ekspor dan CLI. Setiap nilai Status laporan, butir, batch, dan job punya penjelasan di kamus. Tes memastikan flag atau status baru tidak bisa dirilis tanpa teks.

**Blocked by:** 02 (Kerangka bantuan)

**Status:** ready-for-agent

- [ ] Kamus memuat label kata biasa dan penjelasan untuk setiap nilai status per pemilik (laporan: dinilai, sebagian, gagal-ingest, gagal-nilai, modul-berbeda; butir: otomatis, perlu_dicek, menunggu; batch; job).
- [ ] Makro lencana yang sudah ada menerima label kata biasa; glif dan warna tetap ditentukan oleh kode status.
- [ ] Label status di halaman selalu menyebut pemiliknya.
- [ ] Nama status di kode, DB, ekspor, dan CLI tidak berubah.
- [ ] Tes: setiap flag yang bisa dikeluarkan pipeline punya entri `PENJELASAN_FLAG`; daftar flag diambil dari sumbernya (merger, store), bukan disalin ke tes. Flag tanpa penjelasan yang ditemukan tes diberi teks.
- [ ] Tes: setiap nilai status punya label dan penjelasan; daftar status diambil dari sumbernya.
- [ ] Tes: HTML lencana memuat label kata biasa, bukan kode bergaris bawah.
