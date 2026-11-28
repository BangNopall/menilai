# Spec: kalibrasi buta

Turunan dari desain `2026-11-19-kalibrasi-buta-design.md`. Label triase: `ready-for-agent`.

## Problem Statement

Asisten tidak tahu seberapa akurat draft nilai dari `agy`. Satu-satunya cara mengukurnya adalah
menulis `gold.csv` dengan tangan di luar aplikasi, lalu mengunggahnya ke halaman Kalibrasi atau
`menilai calibrate --gold`. Itu jarang dilakukan: baru ada 4 mahasiswa Modul 1 di gold, di bawah
batas minimal 5 sampel, jadi akurasi belum terukur untuk modul mana pun.

Akibatnya:

- Setujui massal hanya bersandar pada confidence dan flag engine. Butir yang sistematis meleset
  tetap ikut disetujui massal.
- Kriteria rubrik yang sering diputus berbeda oleh `agy` tidak kelihatan, jadi rubriknya tidak
  pernah diperbaiki.
- Riwayat override tidak bisa menggantikan gold: asisten sudah melihat skor engine sebelum
  menimpa, dan yang ditinjau terutama butir berflag.

## Solution

Kalibrasi menjadi bagian alur kerja web. Untuk batch terpilih, sistem memilih 8 laporan acak.
Asisten membuka tiap laporan sampel di layar penilaian buta: PDF di kiri, butir rubrik di kanan
dengan centang per kriteria dan kolom angka opsional, tanpa skor, flag, feedback, confidence,
atau kemiripan dari engine.

Nilai buta disimpan per (modul, NIM, butir). Begitu semua butir satu laporan sampel punya nilai
buta, nilainya menjadi override yang disetujui untuk laporan itu, jadi kerjanya tidak terbuang.

Halaman Kalibrasi menghitung akurasi dari nilai buta terhadap `skor_otomatis`: MAE per butir,
kriteria yang paling sering berbeda, dan indikator kasar dari riwayat override yang diberi label
bias. Butir dengan MAE di atas 20% bobot dan minimal 5 sampel mendapat flag `kalibrasi-buruk`
yang dihitung saat dibaca. Flag itu mengeluarkan butir dari setujui massal dan memasukkannya ke
antrean tinjau, tanpa mengubah skor.

`gold.csv` lama bisa diimpor sekali ke nilai buta. `menilai calibrate` tanpa `--gold` membaca
nilai buta dari DB.

## User Stories

1. Sebagai asisten, saya ingin mengukur akurasi engine tanpa menulis CSV, supaya kalibrasi benar-benar dilakukan.
2. Sebagai asisten, saya ingin memilih batch di halaman Kalibrasi, supaya hasilnya sesuai batch yang sedang saya tinjau.
3. Sebagai asisten, saya ingin halaman Kalibrasi memakai batch terakhir modul secara default, supaya tidak perlu memilih tiap kali.
4. Sebagai asisten, saya ingin sistem memilih 8 laporan acak dari batch, supaya sampel tidak bias oleh pilihan saya.
5. Sebagai asisten, saya ingin sampel hanya diambil dari laporan berstatus `dinilai` atau `sebagian`, supaya laporan `gagal-ingest` atau `modul-berbeda` tidak terpilih.
6. Sebagai asisten, saya ingin pilihan sampel tetap sama saat saya kembali ke halaman, supaya progres tidak hilang.
7. Sebagai asisten, saya ingin semua laporan layak terpilih bila jumlahnya kurang dari 8, supaya batch kecil tetap bisa dikalibrasi.
8. Sebagai asisten, saya ingin tombol "ganti laporan ini" untuk satu sampel, supaya laporan yang tidak cocok dijadikan sampel (misalnya PDF rusak sebagian) bisa diganti laporan acak lain.
9. Sebagai asisten, saya ingin tombol ganti tidak muncul bila tidak ada laporan pengganti, supaya tidak ada aksi yang pasti gagal.
10. Sebagai asisten, saya ingin nilai buta laporan yang diganti tetap tersimpan, supaya kerja yang sudah dilakukan tidak hilang.
11. Sebagai asisten, saya ingin melihat progres tiap sampel (butir dinilai dari total), supaya tahu mana yang belum selesai.
12. Sebagai asisten, saya ingin membuka layar penilaian buta untuk satu sampel, dengan PDF laporan di kiri dan butir rubrik di kanan.
13. Sebagai asisten, saya ingin layar buta tidak menampilkan skor, flag, feedback, confidence, atau kemiripan engine, supaya penilaian saya tidak terpengaruh.
14. Sebagai asisten, saya ingin melihat teks soal tiap butir di layar buta, supaya tahu apa yang dinilai.
15. Sebagai asisten, saya ingin mencentang terpenuhi/tidak per kriteria, supaya penilaian mengikuti rubrik.
16. Sebagai asisten, saya ingin skor butir dihitung dari bobot butir kali jumlah bobot kriteria yang terpenuhi, supaya tidak menghitung manual.
17. Sebagai asisten, saya ingin kolom angka opsional yang menimpa skor hitungan, supaya bisa memberi nilai sebagian.
18. Sebagai asisten, saya ingin lompat ke halaman jawaban butir di PDF, supaya tidak menggulir mencari jawaban.
19. Sebagai asisten, saya ingin bisa menilai butir yang engine-nya masih `menunggu`, karena penilaian buta tidak butuh skor engine.
20. Sebagai asisten, saya ingin menyimpan ulang nilai buta satu butir untuk menimpa yang lama, supaya kesalahan bisa diperbaiki.
21. Sebagai asisten, saya ingin nilai buta yang lengkap untuk satu laporan otomatis menjadi override yang disetujui, supaya 8 laporan sampel langsung selesai.
22. Sebagai asisten, saya ingin override dari nilai buta tercatat di `override_log` dengan catatan `nilai-buta`, supaya jejaknya terlihat dan bisa dibedakan dari override biasa.
23. Sebagai asisten, saya ingin override ditulis walau nilainya sama dengan skor engine, supaya status disetujui konsisten untuk semua sampel.
24. Sebagai asisten, saya ingin override dari nilai buta mengikuti aturan override biasa saat penilaian ulang (centang disetujui hilang bila `skor_otomatis` berubah, override tetap), supaya tidak ada aturan khusus yang harus diingat.
25. Sebagai asisten, saya ingin nilai buta berlaku untuk batch mana pun di modul yang sama, supaya penilaian ulang tidak membuang kalibrasi.
26. Sebagai asisten, saya ingin melihat MAE per butir untuk batch terpilih, supaya tahu butir mana yang meleset.
27. Sebagai asisten, saya ingin MAE dibandingkan dengan `skor_otomatis`, bukan `skor_override`, supaya angkanya tidak membandingkan nilai buta dengan dirinya sendiri.
28. Sebagai asisten, saya ingin butir `menunggu` dilewati dalam MAE, supaya kegagalan engine tidak terbaca sebagai selisih.
29. Sebagai asisten, saya ingin butir dengan MAE di atas 20% bobot dan minimal 5 sampel ditandai bermasalah dengan teks, bukan hanya warna.
30. Sebagai asisten, saya ingin butir dengan kurang dari 5 sampel tidak pernah ditandai buruk, supaya sampel kecil tidak memberi alarm palsu.
31. Sebagai asisten, saya ingin melihat kriteria yang paling sering diputus berbeda oleh engine, supaya tahu kriteria rubrik mana yang perlu diperjelas.
32. Sebagai penyusun rubrik, saya ingin perbandingan kriteria hanya memakai nilai buta dengan versi rubrik yang sama, supaya perubahan rubrik tidak mencampur data.
33. Sebagai asisten, saya ingin nilai buta dari versi rubrik lama tetap dipakai untuk MAE skor, supaya data lama tidak terbuang.
34. Sebagai asisten, saya ingin indikator kasar dari `override_log` berlabel "bias, hanya petunjuk", supaya tidak saya baca sebagai akurasi sebenarnya.
35. Sebagai asisten, saya ingin indikator kasar tidak menghitung override yang berasal dari nilai buta, supaya tidak ada data ganda.
36. Sebagai asisten, saya ingin butir berflag `kalibrasi-buruk` tidak ikut setujui massal, supaya butir yang sering meleset diperiksa manual.
37. Sebagai asisten, saya ingin butir `kalibrasi-buruk` muncul di antrean tinjau, supaya saya menemukannya.
38. Sebagai asisten, saya ingin flag `kalibrasi-buruk` tampil di tabel, detail, dan layar tinjau seperti flag lain.
39. Sebagai asisten, saya ingin flag `kalibrasi-buruk` tidak pernah mengubah skor, supaya flag hanya mengarahkan perhatian.
40. Sebagai asisten, saya ingin flag hilang begitu MAE butir turun di bawah ambang (setelah nilai buta diperbaiki atau batch dinilai ulang), tanpa langkah tambahan, supaya flag tidak basi.
41. Sebagai asisten, saya ingin batch tanpa NIM sampel yang cocok tidak punya flag `kalibrasi-buruk`, supaya flag hanya muncul dari data yang ada.
42. Sebagai asisten, saya ingin mengimpor `gold.csv` lama dari halaman Kalibrasi, supaya data yang sudah ada ikut dipakai.
43. Sebagai asisten, saya ingin impor tidak menimpa nilai buta yang sudah saya isi di web, supaya kerja baru tidak tertimpa data lama.
44. Sebagai asisten, saya ingin diberi peringatan bahwa kolom `total` di `gold.csv` dibuang, supaya tahu MAE total dihitung dari jumlah butir.
45. Sebagai asisten, saya ingin MAE dari `gold.csv` yang diimpor sama dengan hasil `--gold` saat ini, supaya impor bisa dipercaya.
46. Sebagai asisten, saya ingin `gold.csv` tidak valid ditolak dengan pesan di form, bukan galat 500.
47. Sebagai pengguna CLI, saya ingin `menilai calibrate --modul N [--batch ID]` tanpa `--gold` membaca nilai buta dari DB, supaya hasil CLI sama dengan halaman web.
48. Sebagai pengguna CLI, saya ingin `menilai calibrate --gold` tetap bekerja seperti sekarang.
49. Sebagai pemilik sistem, saya ingin semua POST kalibrasi (pilih/ganti sampel, simpan nilai buta, impor CSV) menolak permintaan tanpa header `X-Menilai: 1` atau dengan origin asing, supaya situs lain tidak bisa mengubah nilai.
50. Sebagai pemilik sistem, saya ingin id laporan atau batch yang tidak ada atau di luar rentang menghasilkan 404/400, bukan 500.

## Implementation Decisions

- **Penyimpanan.** Dua tabel baru di `Store`, dibuat dengan `CREATE TABLE IF NOT EXISTS` seperti
  tabel lain:
  - `sampel_kalibrasi(batch_id, laporan_id, urutan)`, kunci `(batch_id, laporan_id)`: pilihan acak
    per batch yang disimpan.
  - `nilai_buta(modul, nim, butir_id, skor, kriteria, rubrik_versi, sumber, waktu)`, kunci
    `(modul, nim, butir_id)`. `kriteria` berupa JSON `[{"id", "terpenuhi"}]`, atau `[]` untuk
    impor CSV. `sumber` bernilai `buta` atau `impor-csv`. Menyimpan ulang menimpa baris.
  - Tidak ada tabel hasil kalibrasi. Tidak ada kolom flag baru.
- **Pembanding per batch.** Untuk batch X, MAE butir dihitung dari `nilai_buta` modul X terhadap
  `skor_otomatis` laporan di batch X dengan NIM yang sama. Selalu `skor_otomatis`, tidak pernah
  `skor_override`.
- **Flag `kalibrasi-buruk` dihitung saat dibaca**, seperti `skor_akhir`. Syarat: MAE >
  `RASIO_BERMASALAH` (0,20) x bobot butir dan n >= `MIN_SAMPEL` (5). Pembacanya: setujui massal
  (dikecualikan seperti flag di `FLAG_TAK_AMAN_MASSAL`), antrean tinjau, dan tampilan flag di
  tabel/detail/tinjau. Skor tidak disentuh.
- **Modul perhitungan kalibrasi.** Fungsi `bandingkan` dipecah: pembacaan sumber (CSV atau DB)
  terpisah dari perbandingan. Perbandingan menerima `gold` berbentuk peta NIM ke peta butir ke
  skor. Perilaku `--gold` tidak berubah. Tambahan:
  - Selisih per kriteria: untuk nilai buta dengan `rubrik_versi` sama dengan rubrik saat ini,
    hitung berapa kali centang asisten berbeda dari `kriteria` engine di `butir_nilai`.
  - Indikator kasar: per butir, rata-rata `|skor_baru - skor_otomatis_lama|` dari `override_log`
    untuk entri dengan `skor_baru` tidak kosong dan `catatan` bukan `nilai-buta`.
- **Lapisan operasi** (dipakai CLI dan web, mengembalikan data, melempar `OperasiGalat`):
  pilih sampel untuk batch (n = 8), ganti satu sampel, simpan nilai buta satu butir (kriteria
  plus skor opsional), impor `gold.csv` untuk satu modul, dan `kalibrasi` yang tanpa `gold`
  membaca DB.
- **Sampel.** Diambil acak dari laporan `dinilai`/`sebagian` di batch. Bila kurang dari 8, ambil
  semua. Ganti memilih laporan acak lain yang belum menjadi sampel; nilai buta laporan lama tetap.
  Cara seed acak bebas, asalkan pilihan yang tersimpan stabil.
- **Skor nilai buta.** Bila kolom angka kosong: bobot butir x jumlah bobot kriteria terpenuhi.
  Bila diisi: angka itu dipakai, divalidasi dalam rentang 0..bobot butir.
- **Nilai buta menjadi override.** Saat semua butir laporan sampel punya `nilai_buta`, tulis
  override dan disetujui lewat `Store.set_override` untuk tiap butir, dengan `catatan =
  "nilai-buta"` di `override_log`. Override tetap ditulis walau sama dengan skor engine.
  Selanjutnya mengikuti aturan override biasa.
- **Impor `gold.csv`.** Validasi memakai pembaca gold yang sudah ada. Baris `buta` yang sudah ada
  tidak ditimpa. Kolom `total` dibuang dengan peringatan. Baris impor: `kriteria = []`,
  `rubrik_versi` kosong, `sumber = impor-csv`. Pemicu impor (form web atau perintah) diputuskan
  pembangun.
- **Web.**
  - Halaman Kalibrasi: pilih batch; daftar sampel dengan progres; tombol ganti; MAE per butir;
    kriteria paling sering berbeda; indikator kasar berlabel "bias, hanya petunjuk"; form impor.
  - Halaman penilaian buta per laporan sampel: panel PDF yang sudah ada di kiri; per butir soal,
    centang kriteria, kolom angka opsional, lompat ke halaman jawaban. Template tidak menerima
    data skor/flag/feedback/confidence/kemiripan engine sama sekali.
  - Semua POST baru mengikuti model keamanan web: cek origin dan header `X-Menilai: 1`.
- **CLI.** `menilai calibrate --modul N [--batch ID]` tanpa `--gold` membaca DB. Entri paritas
  `calibrate` tetap halaman Kalibrasi; tidak ada perintah CLI untuk input nilai buta.

## Testing Decisions

- Tes menguji perilaku yang terlihat dari luar: HTML yang dirender, status HTTP, isi DB lewat API
  publik `Store`, dan hasil fungsi kalibrasi. Tidak menguji fungsi internal atau bentuk query.
- **Seam 1: aplikasi web** (`create_app` + `TestClient`, `Store` SQLite di `tmp_path`,
  `FakePenilai`). Prior art: tes halaman Kalibrasi web dan tes aksi batch web. Yang dites:
  - HTML layar buta tidak memuat skor, flag, feedback, confidence, atau kemiripan engine (isi
    butir dengan nilai unik yang mudah dicari di HTML).
  - Pilihan sampel stabil antar-permintaan; laporan `gagal-ingest`/`modul-berbeda` tidak terpilih;
    kurang dari 8 laporan layak berarti semuanya terpilih dan tombol ganti tidak muncul.
  - Menyimpan semua butir satu sampel menulis override + disetujui dan entri `override_log`
    bercatatan `nilai-buta`.
  - Setujui massal mengecualikan butir `kalibrasi-buruk`, skornya tidak berubah, dan butir itu ikut
    lagi setelah nilai buta diperbaiki sehingga MAE turun.
  - Menilai ulang batch sehingga MAE berubah langsung mengubah flag.
  - POST tanpa `X-Menilai` atau dengan origin asing ditolak.
- **Seam 2: modul kalibrasi dan operasi dengan `Store` nyata.** Prior art: tes kalibrasi yang ada
  (termasuk tes CLI `calibrate`). Yang dites:
  - Kalibrasi DB memakai `skor_otomatis`, bukan `skor_override`.
  - Ambang: MAE > 20% bobot dengan n >= 5 ditandai; n < 5 tidak pernah ditandai.
  - Butir `menunggu` dilewati.
  - Impor `gold.csv` menghasilkan MAE per butir yang sama dengan `bandingkan` lewat `--gold`;
    baris `buta` tidak tertimpa; kolom `total` menghasilkan peringatan.
  - Selisih kriteria hanya dari nilai buta dengan versi rubrik saat ini.
  - Indikator kasar mengabaikan entri `nilai-buta`.
  - `menilai calibrate` tanpa `--gold` membaca DB.
- Tes paritas yang ada harus tetap lulus tanpa entri baru.

## Out of Scope

- Mengubah cara `agy` menilai atau prompt-nya.
- Menyetel ulang bobot atau kriteria rubrik secara otomatis.
- Penilaian ganda antar-asisten (inter-rater).
- Perintah CLI untuk input nilai buta.
- Menulis `kalibrasi-buruk` ke kolom `flag` atau menyimpan hasil kalibrasi.

## Further Notes

- Anti-tujuan yang harus dijaga: flag mengubah skor; data engine bocor ke layar buta; nilai buta
  dibandingkan dengan `skor_override`; flag basi.
- Keputusan pembangun di dokumen desain (pembanding per batch, aturan override, sampel, impor)
  boleh dikoreksi pemilik sebelum implementasi.
- Repo ini belum punya issue tracker yang dikonfigurasi, jadi spec ini disimpan sebagai berkas.
