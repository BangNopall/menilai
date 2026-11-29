# Kalibrasi buta: mengukur akurasi tanpa menulis gold.csv

Tanggal: 2026-11-19. Status: diimplementasikan (tiket 01-08 selesai). Turunan siap-agen: `2026-11-19-kalibrasi-buta-spec.md`.

## Maksud

Saat ini akurasi engine hanya bisa diukur dengan `gold.csv` yang ditulis tangan
(`menilai calibrate --gold`, halaman `/kalibrasi`). Dalam praktik baru ada 4 mahasiswa Modul 1,
di bawah `MIN_SAMPEL = 5`, jadi akurasi belum terukur untuk modul mana pun.

Fitur ini membuat pengukuran akurasi menjadi bagian alur kerja web: asisten menilai beberapa
laporan acak tanpa melihat skor engine, dan sistem menghitung akurasi sendiri. Hasilnya dipakai
untuk dua keputusan:

1. Butir yang sering meleset tidak ikut setujui massal.
2. Kriteria rubrik yang sering diputus berbeda oleh `agy` terlihat, supaya rubriknya diperbaiki.

## Tujuan

- Asisten tidak perlu menulis CSV untuk kalibrasi.
- Nilai pembanding tidak bias: asisten menilai tanpa melihat skor, flag, maupun feedback engine.
- Kerja menilai sampel tidak terbuang: nilai sampel menjadi nilai akhir laporan itu.
- Akurasi per butir dan per kriteria tampil di halaman Kalibrasi.

## Bukan tujuan

- Tidak mengubah cara `agy` menilai atau prompt-nya.
- Tidak menyetel ulang bobot atau kriteria rubrik secara otomatis.
- Tidak ada penilaian ganda antar-asisten (inter-rater). Satu asisten cukup.
- Tidak ada padanan CLI untuk input penilaian buta. Paritas repo ini satu arah (CLI ke web).

## Anti-tujuan (gagal walau jalan)

- Flag `kalibrasi-buruk` mengubah skor. Flag hanya mengarahkan ke antrean tinjau.
- Skor, flag, atau feedback engine bocor ke layar penilaian buta.
- Nilai buta dibandingkan dengan `skor_override` (lingkaran: override berasal dari nilai buta itu
  sendiri). Pembanding selalu `skor_otomatis`.
- Flag basi: butir tetap ditandai buruk padahal kalibrasi terbaru sudah baik, atau sebaliknya.

## Keputusan (dari percakapan)

| # | Keputusan |
|---|-----------|
| Q1 | Akurasi dipakai untuk (a) membatasi setujui massal dan (b) menunjukkan kriteria yang perlu diperbaiki. |
| Q2 | Sumber utama: sampel buta di web. Sumber sekunder: `override_log`, ditampilkan sebagai indikator kasar berlabel bias. |
| Q3 | 8 laporan acak per modul, 1 asisten. |
| Q4 | Input hanya di web. `menilai calibrate` tetap ada dan membaca DB. |
| Q5 | Nilai buta dikaitkan ke (modul, NIM, butir), bukan ke batch. Berlaku untuk batch mana pun di modul itu. |
| Q6 | Asisten mencentang terpenuhi/tidak per kriteria; skor dihitung `bobot butir x jumlah bobot kriteria terpenuhi`. Kolom angka opsional menimpa skor hitungan (nilai sebagian). |
| Q7 | Setelah semua butir satu laporan sampel dinilai buta, nilainya ditulis sebagai override + disetujui lewat `Store.set_override` (tercatat di `override_log`). |
| Q8 | Butir dengan MAE > `RASIO_BERMASALAH` (20%) x bobot dan minimal `MIN_SAMPEL` (5) sampel mendapat flag `kalibrasi-buruk`; tidak ikut setujui massal; skor tidak berubah. |
| Q9 | Sampel acak dari laporan berstatus `dinilai`/`sebagian` di batch terpilih; pilihan disimpan; tombol "ganti laporan ini" mengganti satu sampel dengan laporan acak lain. |
| Q10 | `gold.csv` lama diimpor sekali ke tabel nilai buta sebagai angka per butir (tanpa centang kriteria). |
| Q11 | `kalibrasi-buruk` dihitung saat dibaca, seperti `skor_akhir`. Tidak ditulis ke kolom `flag`. |

### Keputusan pembangun (dari tinjauan dokumen; boleh dikoreksi pemilik)

- **Pembanding per batch.** Untuk batch X, MAE butir dihitung dari `nilai_buta` modul X
  terhadap `skor_otomatis` laporan di batch X dengan NIM yang sama. Flag `kalibrasi-buruk` di
  batch X memakai hasil itu. Konsekuensi: flag tidak pernah basi (dinilai ulang = dihitung ulang
  saat dibaca), dan batch tanpa NIM sampel yang cocok tidak punya flag. Tabel `hasil_kalibrasi`
  tidak dibuat. Halaman `/kalibrasi` memakai batch yang dipilih (default batch terakhir modul).
- **Override dari nilai buta mengikuti aturan override biasa.** Penilaian ulang yang mengubah
  `skor_otomatis` menghapus centang disetujui; override tetap. Baris `nilai_buta` tidak terhapus.
  Override tetap ditulis walau sama dengan skor engine. Entri `override_log`-nya diberi
  `catatan = "nilai-buta"` (kolom yang sudah ada) supaya dikecualikan dari indikator kasar.
- **Sampel.** Bila laporan layak kurang dari 8, ambil semuanya; tombol "ganti" disembunyikan bila
  tidak ada pengganti. Penilaian buta tidak butuh `skor_otomatis`, jadi butir `menunggu` tetap bisa
  dinilai; Q7 berlaku saat semua butir laporan punya `nilai_buta`. Butir `menunggu` dilewati dalam
  MAE (perilaku `butir_menunggu` yang sudah ada). Nilai buta laporan yang diganti tidak dihapus.
- **Impor `gold.csv`.** Baris `buta` yang sudah ada tidak ditimpa. Kolom `total` dibuang dengan
  peringatan (MAE total tetap dihitung dari jumlah butir). Baris impor punya `kriteria = []` dan
  `rubrik_versi` kosong, sehingga tidak ikut perbandingan kriteria.

## Pendekatan yang dipertimbangkan

- **A. Hitung akurasi dari `override_log` saja.** Tanpa kerja tambahan, tetapi bias: asisten
  melihat skor engine dulu, dan yang ditinjau terutama butir berflag. Dipakai hanya sebagai
  indikator kasar.
- **B. Sampel buta di web (dipilih).** Satu-satunya yang memberi pembanding tidak bias dengan
  kerja kecil (8 laporan), dan kerjanya sekaligus menyelesaikan 8 laporan itu.
- **C. Template `gold.csv` terisi otomatis.** Paling kecil, tetapi tetap mengisi CSV di luar
  aplikasi dan tidak memberi data per kriteria.

## Desain

### Data (SQLite, `store.py`)

Tabel baru, dibuat dengan `CREATE TABLE IF NOT EXISTS` seperti tabel lain:

- `sampel_kalibrasi(batch_id, laporan_id, urutan, PRIMARY KEY(batch_id, laporan_id))`:
  pilihan acak per batch yang disimpan.
- `nilai_buta(modul, nim, butir_id, skor, kriteria TEXT JSON, rubrik_versi, sumber, waktu,
  PRIMARY KEY(modul, nim, butir_id))`. `sumber` = `buta` atau `impor-csv`. `kriteria` berisi
  `[{"id", "terpenuhi"}]` atau `[]` untuk impor CSV. Menyimpan ulang menimpa baris.
`kalibrasi-buruk` untuk batch X dihitung saat dibaca: `nilai_buta` modul X dibandingkan dengan
`skor_otomatis` batch X (lihat "Keputusan pembangun"). Tempat yang harus ikut membacanya: `Store.setujui_massal` (dikecualikan seperti `FLAG_TAK_AMAN_MASSAL`),
`Store.antrean_review`, dan tampilan flag di tabel/detail/tinjau (`_flag.html`).

### Perhitungan (`kalibrasi.py`)

- `bandingkan` dipecah: pembacaan sumber (CSV atau DB) terpisah dari perbandingan. Perbandingan
  menerima `gold: dict[nim, dict[butir_id, float]]` dan tetap membandingkan dengan `skor_otomatis`.
  Perilaku `--gold` tidak berubah.
- Tambahan: selisih per kriteria. Untuk nilai buta dengan `rubrik_versi` sama dengan versi rubrik
  saat ini, hitung per kriteria berapa kali centang asisten berbeda dari `kriteria` engine di
  `butir_nilai`. Nilai buta dengan versi rubrik lain tetap dipakai untuk MAE skor, tetapi tidak
  untuk perbandingan kriteria.
- Indikator kasar dari `override_log`: per butir, rata-rata `|skor_baru - skor_otomatis_lama|`
  untuk entri dengan `skor_baru` tidak kosong, tidak termasuk entri yang berasal dari nilai buta.

### Operasi (`operasi.py`)

Fungsi baru, mengembalikan data dan melempar `OperasiGalat`:
`pilih_sampel(batch_id, n=8)`, `ganti_sampel(batch_id, laporan_id)`,
`simpan_nilai_buta(laporan_id, butir_id, kriteria, skor_opsional)`,
`impor_gold_csv(path, modul)`, dan `kalibrasi` yang tanpa `gold` membaca DB.

### Web

- `/kalibrasi`: pilih batch; daftar 8 sampel dengan progres (butir dinilai / total); tombol
  "ganti laporan ini"; hasil MAE per butir, kriteria paling sering berbeda, indikator kasar
  berlabel "bias, hanya petunjuk"; form impor `gold.csv`.
- `/kalibrasi/sampel/{laporan_id}`: penilaian buta. Panel PDF yang sudah ada (`_panel_pdf.html`)
  di kiri; di kanan per butir: soal, kriteria sebagai centang, kolom angka opsional, lompat ke
  halaman jawaban. Tidak menampilkan skor, flag, feedback, confidence, atau kemiripan engine.
- POST yang menyimpan nilai buta, memilih/mengganti sampel, dan impor CSV mengikuti model keamanan
  (`web/keamanan.py`): cek origin dan header `X-Menilai: 1`.

### CLI

`menilai calibrate --modul N [--batch ID]` tanpa `--gold` membaca nilai buta dari DB.
Dengan `--gold` sama seperti sekarang. Entri paritas `calibrate` tetap `/kalibrasi`.

## Tes (kriteria sukses)

- Halaman penilaian buta tidak memuat skor/flag/feedback engine (cek HTML).
- Menyimpan semua butir satu laporan sampel menulis override + disetujui dan entri `override_log`.
- Kalibrasi DB memakai `skor_otomatis`, bukan `skor_override`.
- Butir dengan MAE > 20% bobot dan n >= 5 dikecualikan dari `setujui_massal`; skornya tidak berubah;
  setelah nilai buta diperbaiki sehingga MAE turun, butir itu ikut setujui massal lagi.
- Butir dengan n < 5 tidak pernah ditandai buruk.
- Impor `gold.csv` lama menghasilkan MAE per butir yang sama dengan `bandingkan(--gold)` saat ini.
- Menilai ulang batch sehingga MAE berubah langsung mengubah flag tanpa langkah tambahan.
- Pilihan sampel stabil antar-permintaan; laporan `gagal-ingest`/`modul-berbeda` tidak terpilih.
- POST tanpa `X-Menilai` ditolak.

## Diserahkan ke pembangun

Nama rute/fungsi persis, tata letak halaman, cara seed acak, dan migrasi impor CSV sekali jalan
(tombol web atau perintah) boleh diputuskan pembangun selama sesuai keputusan di atas.
