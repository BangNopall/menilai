# Panduan di Web UI: setiap halaman menjelaskan dirinya sendiri

Tanggal: 2026-11-19. Status: siap dikerjakan (`ready-for-agent`). Istilah mengikuti `CONTEXT.md`.

## Problem Statement

Asisten yang baru memakai MENILAI tidak tahu fungsi tiap halaman, arti istilah di layar, atau
langkah berikutnya. Panduan per halaman sudah ditulis, tetapi hanya ada di `docs/web-ui.md`, yang
tidak terlihat dari dalam web. Di halaman, penjelasan hanya ada untuk flag. Status, confidence,
skor otomatis/akhir, override, alasan total kosong, dan alasan sebuah butir tidak ikut setujui
massal tidak dijelaskan di mana pun.

Kata "status" juga dipakai untuk empat hal berbeda (status laporan, butir, batch, job), dan
nilainya tampil sebagai kode (`perlu_dicek`, `gagal-ingest`). Orang baru melihat "sebagian" dan
"perlu_dicek" berdampingan tanpa tahu bahwa yang satu tentang laporan dan yang lain tentang butir.

## Solution

Setiap halaman memuat tiga hal:

1. **Kalimat pengantar** satu baris di bawah judul: fungsi halaman dan langkah berikutnya. Selalu
   tampil, tidak bisa disembunyikan.
2. **Panel "Cara memakai halaman ini"**, tertutup secara bawaan. Isinya langkah singkat dan arti
   istilah yang muncul di halaman itu. Kalimat pengantar memuat tautan "Arti istilah di halaman
   ini" yang membuka panel. Setiap istilah di halaman diberi penanda kecil "i" yang membuka panel
   dan melompat ke istilahnya.
3. **Keadaan kosong yang memberi arahan**: setiap daftar kosong menyebut sebabnya dan satu
   tindakan berikutnya.

Ditambah:

- Label status selalu menyebut pemiliknya ("Status laporan", "Status butir"). Nilainya tampil
  dalam kata biasa ("perlu dicek"); kode aslinya ada di panel.
- **Langkah berikutnya yang dihitung dari data**, hanya di Beranda dan Tabel batch.
- Halaman **`/panduan`** berisi alur kerja asisten dari unggah sampai ekspor. Bagian "Panduan per
  halaman" dipindah dari `docs/web-ui.md` ke halaman ini; `docs/web-ui.md` tinggal memuat bagian
  teknis dan menaut ke `/panduan`.
- Penjelasan flag tetap tampil di samping flag, tidak dipindah ke panel.

## User Stories

1. As an asisten baru, I want satu kalimat di bawah judul setiap halaman, so that saya tahu fungsi halaman itu tanpa membaca README.
2. As an asisten baru, I want kalimat itu menyebut langkah berikutnya, so that saya tahu harus mengklik apa.
3. As an asisten berpengalaman, I want panel bantuan tertutup secara bawaan, so that ruang kerja Tinjau tidak terdorong ke bawah setiap kali halaman dibuka.
4. As an asisten, I want tautan "Arti istilah di halaman ini" di kalimat pengantar, so that saya bisa membuka semua penjelasan sekaligus.
5. As an asisten, I want penanda "i" di samping istilah yang membuka panel dan melompat ke istilah itu, so that saya mendapat penjelasan tepat di istilah yang membingungkan.
6. As an asisten yang memakai papan ketik, I want penanda "i" dan ringkasan panel bisa dijangkau dengan Tab dan dibuka dengan Enter, so that bantuan tidak hanya untuk pengguna tetikus.
7. As an asisten, I want istilah tujuan terlihat jelas setelah melompat, so that saya tidak perlu mencarinya di dalam panel.
8. As an asisten, I want penjelasan Status butir (otomatis, perlu dicek, menunggu), so that saya tahu butir mana yang harus saya putuskan.
9. As an asisten, I want penjelasan Status laporan (dinilai, sebagian, gagal-ingest, gagal-nilai, modul-berbeda), so that saya tahu kenapa sebuah laporan tidak punya total.
10. As an asisten, I want penjelasan Status batch dan Status job, so that saya tahu apakah sebuah batch masih berjalan, selesai, dibatalkan, atau terputus.
11. As an asisten, I want label status selalu menyebut pemiliknya, so that saya tidak tertukar antara status laporan dan status butir.
12. As an asisten, I want nilai status tampil sebagai kata biasa, so that layar tidak penuh kode bergaris bawah.
13. As an asisten, I want kode asli status tetap tercantum di panel, so that saya bisa mencocokkannya dengan ekspor dan perintah CLI.
14. As an asisten, I want penjelasan Skor otomatis, Skor akhir, dan Override, so that saya tahu nilai mana yang masuk ekspor.
15. As an asisten, I want penjelasan Confidence dan hubungannya dengan ambang rubrik, so that saya tahu kapan angka itu patut dicurigai.
16. As an asisten, I want penjelasan Disetujui, so that saya tahu apa yang berubah saat saya menekan Terima.
17. As an asisten, I want penjelasan kenapa sebuah butir tidak ikut setujui massal, so that saya tidak mengira tombolnya rusak.
18. As an asisten, I want penjelasan kenapa total kosong dan apa arti total sementara, so that saya tidak mengekspor nilai yang belum lengkap tanpa sadar.
19. As an asisten, I want penjelasan flag tetap tampil di samping flag, so that alasan butir perlu dicek terlihat tanpa klik.
20. As an asisten, I want di Beranda kalimat seperti "Batch 3 punya 12 butir perlu dicek" dengan tautan ke Tinjau, so that saya langsung tahu pekerjaan yang tersisa.
21. As an asisten, I want di Beranda kalimat "Mulai dengan memilih folder laporan" bila belum ada batch, so that halaman kosong tidak membingungkan.
22. As an asisten, I want di Tabel batch kalimat seperti "2 laporan belum lengkap, jadi total kosong" dengan tautan ke butirnya, so that saya tahu apa yang menghalangi ekspor lengkap.
23. As an asisten, I want di Tabel batch kalimat "Semua laporan lengkap; siap diekspor" bila tidak ada yang tertunda, so that saya tahu kapan pekerjaan selesai.
24. As an asisten, I want setiap daftar kosong (batch, antrean tinjau, hasil cari, log, rubrik) menyebut sebab dan satu tindakan berikutnya, so that "tidak ada data" tidak terlihat seperti galat.
25. As an asisten baru, I want halaman `/panduan` yang menjelaskan alur kerja dari unggah sampai ekspor, so that saya bisa belajar sekali dari awal sampai akhir.
26. As an asisten, I want tautan ke `/panduan` di menu utama, so that panduan lengkap selalu bisa dijangkau.
27. As an asisten, I want panel di setiap halaman menaut ke bagian halaman itu di `/panduan`, so that saya bisa membaca lebih panjang bila perlu.
28. As a pengembang, I want semua teks bantuan ada di satu kamus bersama pola penjelasan flag yang sudah ada, so that teks tidak tersebar di template.
29. As a pengembang, I want tes yang gagal bila sebuah flag atau nilai status tidak punya penjelasan, so that flag atau status baru tidak bisa dirilis tanpa teks.
30. As a pengembang, I want `docs/web-ui.md` hanya memuat bagian teknis, so that panduan pengguna tidak ditulis dua kali.
31. As an asisten yang memakai mode gelap, I want panel dan penanda "i" terbaca di kedua tema, so that bantuan tidak hilang saat tema berganti.
32. As an asisten di layar sempit, I want panel dan kalimat pengantar tidak membuat halaman bergeser ke samping, so that Tinjau tetap bisa dipakai di laptop kecil.

## Implementation Decisions

- **Satu kamus teks bantuan** di modul web bersama (tempat `PENJELASAN_FLAG` berada). Isinya:
  pengantar per halaman (kunci = nama halaman), istilah (kunci = istilah di `CONTEXT.md`),
  penjelasan setiap nilai status per pemilik, dan label kata biasa untuk setiap nilai status.
  `PENJELASAN_FLAG` dipakai ulang apa adanya. Kamus dimasukkan ke konteks template oleh helper
  `render` yang sudah ada, sehingga rute tidak perlu diubah satu per satu.
- **Satu makro Jinja** untuk kalimat pengantar + panel, dipanggil sekali per halaman dengan kunci
  halaman dan daftar istilah yang muncul di halaman itu. **Satu makro** untuk penanda "i".
  Lencana status yang sudah ada menerima label kata biasa; kode asli tidak lagi tampil di lencana.
- **Panel** memakai `<details>` bawaan browser (tertutup bawaan, Enter/Space membuka, tanpa
  keadaan tersimpan). Penanda "i" adalah tautan `href="#istilah-<kunci>"`. Skrip kecil di skrip
  aplikasi yang sudah ada membuka `<details>` induk saat hash menunjuk ke dalamnya, lalu
  memindahkan fokus ke istilah itu. Tanpa skrip, tautan tetap melompat ke ringkasan panel.
- **Bentuk panel** berasal dari prototype varian C (sudah dibuang): ringkasan "Cara memakai
  halaman ini", daftar langkah bernomor, lalu daftar istilah `<dl>`; istilah tujuan diberi garis
  fokus saat dituju. Gaya memakai token warna yang sudah ada; tanpa warna baru.
- **Langkah berikutnya berbasis data** hanya di Beranda dan Tabel batch, dihitung di lapisan
  `operasi` dari data yang sudah ada (antrean tinjau, ringkasan perhatian, ringkasan ekspor
  "lengkap"), lalu dikirim ke template sebagai satu kalimat + tautan. Tidak ada kueri baru di rute.
- **Halaman `/panduan`**: rute GET baru tanpa efek samping, template statis. Tautan di menu utama.
  Bagian "Panduan per halaman" di `docs/web-ui.md` dipindah ke template ini dan ditulis ulang untuk
  asisten; `docs/web-ui.md` diganti satu paragraf yang menaut ke `/panduan`.
- **Paritas**: `/panduan` tidak punya padanan CLI dan tidak perlu entri (paritas satu arah,
  CLI ke web).
- **Urutan pengerjaan halaman**: Beranda/Batch, Tinjau, Detail laporan, Tabel/Ekspor, Rubrik,
  Sistem, Pengaturan, Konsol, Bandingkan. **Kalibrasi dikerjakan terakhir**, setelah fitur
  kalibrasi buta (`2026-11-19-kalibrasi-buta-design.md`) selesai.
- Teks mengikuti antislop-copywriting: kalimat pendek, tanpa em dash, tanpa kata promosi,
  istilah sesuai `CONTEXT.md`.

## Testing Decisions

- Uji perilaku yang terlihat dari luar, yaitu HTML yang dikembalikan aplikasi, bukan struktur
  makro atau isi kamus. **Satu seam**: aplikasi FastAPI lewat `TestClient` dengan store dan rubrik
  sintetis. Ini pola yang sama dengan `tests/test_web_ui.py`, `tests/test_web_tinjau.py`, dan
  `tests/test_web.py`.
- Tes yang ditulis:
  - Setiap halaman memuat kalimat pengantar dan panel yang tertutup bawaan; setiap penanda "i"
    menaut ke id istilah yang ada di panel halaman yang sama.
  - Setiap flag yang bisa dikeluarkan pipeline dan setiap nilai status punya penjelasan. Daftar
    flag diambil dari sumbernya (merger, store), bukan disalin ke tes.
  - Lencana status menampilkan label kata biasa, bukan kode bergaris bawah.
  - Beranda: tanpa batch menampilkan arahan memulai; dengan butir perlu dicek menampilkan jumlah
    dan tautan ke Tinjau.
  - Tabel batch: laporan belum lengkap menampilkan jumlah dan alasan total kosong; semua lengkap
    menampilkan "siap diekspor".
  - `/panduan` merespons 200 dan ada di menu utama.
  - Tes yang sudah ada tetap lolos, termasuk "tidak ada aset eksternal" dan tes paritas.
- Pemeriksaan manual sekali di browser: kedua tema, lebar ponsel, dan papan ketik saja (Tab ke
  "i", Enter, panel terbuka, fokus di istilah).

## Out of Scope

- Tur pertama kali (sorotan langkah demi langkah).
- Tombol menyembunyikan panduan atau mengingat panel terbuka/tertutup.
- Panduan untuk halaman Kalibrasi versi sekarang (ditulis bersama kalibrasi buta).
- Mengganti nama status di kode, DB, ekspor, atau CLI. Hanya label tampilan yang berubah.
- Terjemahan ke bahasa lain.
- Perubahan pada penjelasan flag yang sudah ada, kecuali flag tanpa penjelasan yang ditemukan tes.

## Further Notes

- Prototype tiga varian (badge "?", penjelasan selalu tampil, satu panel) diuji di halaman Tinjau
  dengan data nyata; varian panel dipilih. Prototype dibuang atas keputusan pemilik dan tidak
  disimpan di cabang mana pun.
- Pelacak isu belum dikonfigurasi di repo ini, jadi spec ini disimpan sebagai berkas, bukan isu.
