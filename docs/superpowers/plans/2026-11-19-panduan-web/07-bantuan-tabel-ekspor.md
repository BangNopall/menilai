# 07: Bantuan dan langkah berikutnya di Tabel batch/Ekspor

Sumber: `docs/superpowers/specs/2026-11-19-panduan-web-design.md`. Istilah mengikuti `CONTEXT.md`.

**What to build:** Tabel batch memuat pengantar dan panel bantuan (total kosong, total sementara, Status laporan). Di bawah pengantar ada kalimat langkah berikutnya yang dihitung dari data: "2 laporan belum lengkap, jadi total kosong" dengan tautan ke butirnya, atau "Semua laporan lengkap; siap diekspor".

**Blocked by:** 03 (Label status)

**Status:** ready-for-agent

- [ ] Pengantar + panel tertutup bawaan, menaut ke anchor Tabel/Ekspor di `/panduan`.
- [ ] Kalimat langkah berikutnya dihitung di lapisan `operasi` dari ringkasan ekspor "lengkap" yang sudah ada; tidak ada kueri baru di rute.
- [ ] Tes: laporan belum lengkap menampilkan jumlah dan alasan total kosong; semua lengkap menampilkan "siap diekspor".
- [ ] Tes: "i" valid.
