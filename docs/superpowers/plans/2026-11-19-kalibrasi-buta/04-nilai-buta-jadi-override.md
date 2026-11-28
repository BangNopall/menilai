# 04: Nilai buta lengkap menjadi override yang disetujui

Sumber: `docs/superpowers/specs/2026-11-19-kalibrasi-buta-spec.md` (desain: `2026-11-19-kalibrasi-buta-design.md`). Istilah mengikuti `CONTEXT.md`.

**What to build:** Begitu semua butir sebuah laporan sampel punya nilai buta, nilainya otomatis menjadi override yang disetujui untuk laporan itu. Asisten tidak perlu menilai 8 laporan sampel dua kali.

**Blocked by:** 03 (Layar penilaian buta)

**Status:** done

- [x] `Store.set_override` bisa menerima `catatan` yang ditulis ke `override_log`; pemanggil lama tidak berubah.
- [x] Saat nilai buta butir terakhir disimpan, tiap butir laporan mendapat override = skor nilai buta dan disetujui, dengan `catatan = "nilai-buta"`.
- [x] Override tetap ditulis walau sama dengan `skor_otomatis`.
- [x] Menyimpan ulang nilai buta pada laporan yang sudah lengkap memperbarui override butir itu.
- [x] Setelah itu berlaku aturan override biasa: penilaian ulang yang mengubah `skor_otomatis` menghapus centang disetujui, override tetap. Baris `nilai_buta` tidak terhapus.
- [x] Nilai buta laporan yang diganti dari sampel tidak dihapus.
- [x] Tes: lengkapi semua butir satu sampel → override + disetujui + entri `override_log` bercatatan `nilai-buta`; laporan belum lengkap tidak berubah.