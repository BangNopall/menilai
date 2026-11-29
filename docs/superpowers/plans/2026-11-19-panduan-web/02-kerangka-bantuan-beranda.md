# 02: Kerangka bantuan, dipasang di Beranda/Batch

Sumber: `docs/superpowers/specs/2026-11-19-panduan-web-design.md`. Istilah mengikuti `CONTEXT.md`.

**What to build:** Di Beranda/Batch, asisten melihat satu kalimat pengantar di bawah judul (fungsi halaman dan langkah berikutnya) dengan tautan "Arti istilah di halaman ini". Di bawahnya ada panel "Cara memakai halaman ini" yang tertutup secara bawaan, berisi langkah bernomor, daftar istilah, dan tautan ke bagian halaman ini di `/panduan`. Istilah di halaman diberi penanda "i" yang membuka panel dan memfokuskan istilahnya. Daftar batch yang kosong menyebut sebabnya dan satu tindakan berikutnya.

Ini tiket tracer: kamus teks bantuan dan makronya dibuat di sini dan dipakai ulang oleh halaman lain.

**Blocked by:** 01 (Halaman /panduan)

**Status:** ready-for-agent

- [x] Satu kamus teks bantuan di modul web bersama, di samping `PENJELASAN_FLAG` (yang dipakai ulang apa adanya): pengantar per halaman, istilah (kunci = istilah `CONTEXT.md`). Kamus masuk konteks template lewat helper `render` yang sudah ada, bukan per rute.
- [x] Satu makro Jinja untuk pengantar + panel (kunci halaman + daftar istilah) dan satu makro untuk penanda "i".
- [x] Panel memakai `<details>` bawaan, tertutup bawaan, tanpa keadaan tersimpan. Bentuk: ringkasan "Cara memakai halaman ini", langkah bernomor, `<dl>` istilah (dari prototype varian C).
- [x] Penanda "i" berupa tautan `#istilah-<kunci>`. Skrip kecil di skrip aplikasi yang sudah ada membuka `<details>` induk saat hash menunjuk ke dalamnya dan memindahkan fokus ke istilah; istilah tujuan diberi garis fokus. Tanpa skrip, tautan tetap melompat ke panel.
- [x] Penanda "i" dan ringkasan panel bisa dijangkau Tab dan dibuka Enter.
- [ ] Gaya memakai token warna yang ada; terbaca di tema terang dan gelap; tidak menimbulkan geser horizontal di layar sempit.
- [x] Daftar batch kosong menampilkan sebab dan satu tindakan.
- [x] Tes lewat `TestClient`: Beranda memuat pengantar dan panel tertutup; setiap penanda "i" menunjuk ke id istilah yang ada di panel halaman yang sama; panel menaut ke anchor Beranda di `/panduan`.
