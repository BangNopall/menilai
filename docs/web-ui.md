# Web UI terpusat MENILAI

Web UI adalah satu tempat untuk seluruh alur kerja asisten: membuat batch, memantau log, meninjau laporan dengan PDF di samping nilai, mengedit rubrik, kalibrasi, sampai ekspor. Semua fitur memanggil fungsi yang sama dengan CLI (`menilai.operasi`), jadi hasilnya identik.

## Memulai

```bash
menilai serve            # http://127.0.0.1:8000
menilai serve --port 8100
```

- Server hanya mendengarkan `127.0.0.1`. Tidak ada login karena memang tidak ditujukan untuk diakses dari jaringan.
- Port tetap diatur dari CLI (`--port`). Timeout dan jumlah job bawaan diatur di halaman Pengaturan.
- Tidak ada aset dari internet: semua pustaka dan font disajikan dari `static/vendor/` sehingga bekerja offline.

## Panduan pemakaian

Cara memakai setiap halaman, ditulis untuk asisten, ada di halaman **Panduan** di Web UI (`/panduan`, tautan di menu utama). Selain bagian Kalibrasi sementara di bawah, dokumen ini memuat bagian teknis: paritas, model keamanan, pustaka vendor, batas, dan pintasan.

## Kalibrasi (`/kalibrasi`)

Bagian ini akan dipindah ke `/panduan` setelah kalibrasi buta selesai (rencana `2026-11-19-panduan-web/09`). Sampai saat itu, penjelasannya ada di sini.

**Sampel kalibrasi**: pilih batch (bawaan batch terbaru), lalu **Pilih sampel** memilih 8 laporan acak berstatus `dinilai`/`sebagian` (semuanya bila kurang dari 8). Pilihan tersimpan per batch. **Ganti laporan ini** menukar satu sampel dengan laporan layak acak lain; tombolnya tidak muncul bila tidak ada pengganti.

**Penilaian buta**: kolom *Penilaian buta* di daftar sampel menunjukkan progres (butir dinilai dari total butir rubrik) dan membuka layar penilaian buta laporan itu. PDF ada di kiri; di kanan tiap butir menampilkan soal, centang per kriteria, kolom angka opsional, dan tombol halaman jawaban. Skor, flag, feedback, confidence, dan kemiripan engine tidak ditampilkan. Tanpa angka, skor = bobot butir x jumlah bobot kriteria yang dicentang; angka yang diisi (0 sampai bobot butir) menggantikannya. Nilai buta disimpan per modul, NIM, dan butir; menyimpan ulang menimpa yang lama. Butir yang di engine masih `menunggu` tetap bisa dinilai. Laporan tanpa NIM tidak bisa dinilai buta.

**MAE per butir**: di bawah daftar sampel, nilai buta modul itu dibandingkan dengan `skor_otomatis` laporan di batch terpilih yang NIM-nya sama (tidak pernah dengan `skor_override`, termasuk override dari nilai buta). Butir `menunggu` dilewati. Kolom *n* adalah jumlah nilai buta yang dibandingkan. Butir ditandai **bermasalah** bila MAE lebih dari 20% bobot butir dan n minimal 5; butir dengan n di bawah 5 tidak pernah ditandai. Padanan CLI: `menilai calibrate --modul N [--batch ID]` tanpa `--gold`.

**Impor gold set**: unggah CSV gold (kolom pertama `nim`, lalu satu kolom per id butir, mis. `t1,t2,s1`) untuk menyimpan skornya sebagai nilai buta modul itu (`sumber` `impor-csv`, tanpa centang kriteria). Skor harus 0 sampai bobot butir; bila ada yang di luar itu, tidak ada yang disimpan. Nilai buta yang sudah diisi di layar penilaian buta tidak ditimpa. Kolom `total` dibuang dengan peringatan; MAE total dihitung dari jumlah skor butir. Setelah impor, halaman menampilkan MAE per butir dari DB untuk batch pembanding dan saran ambang. `menilai calibrate --gold` tetap hanya membandingkan tanpa menyimpan. **Terapkan ke rubrik** menyimpan ambang saran lewat jalur simpan rubrik yang sama (dengan cadangan).

## Paritas CLI dan web

| CLI | Web |
|---|---|
| `grade` | Batch baru (`POST /batch`), Lanjutkan, Batalkan |
| `log` | Konsol (`/api/konsol/job/{id}/stream`) dan log batch |
| `status` | Beranda (`/`) |
| `review` | Antrean tinjau (`/tinjau/{batch}`) |
| `export` | Ekspor batch dan ekspor per modul (`/ekspor/modul/{modul}.{fmt}`) |
| `calibrate` | Kalibrasi (`/kalibrasi`) |
| `rubric check` | Rubrik (`/rubrik`, validasi `/api/rubrik/{modul}/validasi`) |
| `doctor` | Sistem (`/sistem`) |
| `serve` | Pengaturan (`/pengaturan`): `serve` adalah proses host web, `--timeout` hanya ditimpa pengaturan web bila diisi (kosong = ikuti `--timeout`), `--port` tetap dari CLI |

Registri ini ada di `src/menilai/paritas.py`; `tests/test_paritas.py` gagal bila ada perintah CLI baru tanpa entri atau rute padanannya tidak terdaftar.

## Model keamanan

- **Host allowlist**: header `Host` harus loopback (`127.0.0.1`, `localhost`, `[::1]`); menangkis DNS rebinding.
- **Cek origin**: permintaan `POST` lintas situs (`Sec-Fetch-Site: cross-site`, atau `Origin` yang tidak sama dengan `Host`) ditolak.
- **Header `X-Menilai: 1`**: wajib pada rute yang memulai job (`POST /batch`, aksi konsol `/api/konsol/jalankan` dan batalnya), mengubah rubrik atau pengaturan (`POST /rubrik/baru`, `/rubrik/{modul}`, `/kalibrasi/terapkan`, `/pengaturan`), memilih atau mengganti sampel kalibrasi (`/kalibrasi/batch/{id}/sampel`, `.../sampel/{laporan}/ganti`), menyimpan nilai buta (`.../sampel/{laporan}/butir/{butir}`) atau mengimpor gold (`POST /kalibrasi`), atau aksi massal/lintas batch (setujui massal, urungkan butir, `/sistem/segarkan`, dan Lanjutkan/Nilai ulang/Batalkan/Hapus batch). Form lintas situs tidak dapat memasangnya; JS halaman memasangnya lewat `Menilai.kirim`. Rute tinjau serta simpan/reset override per butir tidak memakai header ini; itu dilindungi oleh host allowlist dan cek origin saja.
- **Konsol tanpa shell**: konsol hanya menjalankan perintah daftar putih (`grade`, `doctor`, `export`, `calibrate`, `rubric-check`, `log`) dengan argumen yang divalidasi pydantic (`extra="forbid"`), dan memanggil fungsi MENILAI langsung, tidak lewat shell. Shell bebas sengaja tidak ada: server tanpa login yang menjalankan shell sembarang berarti situs mana pun yang berhasil menembus pemeriksaan origin dapat menjalankan perintah di komputer Anda. Teks laporan tidak pernah ditulis ke log.
- **Folder lokal**: path harus absolut (atau `~`), `..` dinormalisasi lebih dulu, folder harus ada, bukan symlink, dan berkas di dalamnya yang symlink harus menunjuk ke dalam folder itu.
- **`/dokumen/{id}.pdf`**: hanya berkas `.pdf` yang setelah `resolve()` berada di bawah folder batch atau folder kerja. Gambar bukti (`/gambar/...`) juga dibatasi ke folder kerja.
- **Tanpa aset eksternal**: tes memastikan template tidak memuat skrip, gaya, atau font dari luar.

## Pustaka vendor

Disalin apa adanya ke `src/menilai/web/static/vendor/` (rincian dan teks lisensi lengkap di `LICENSE.txt` tiap folder).

| Pustaka | Versi | Lisensi |
|---|---|---|
| `@xterm/xterm` | 6.0.0 | MIT |
| `@xterm/addon-fit` | 0.11.0 | MIT |
| `pdfjs-dist` | 6.4.299 | Apache 2.0 |
| `@fontsource/atkinson-hyperlegible-next`, `@fontsource/jetbrains-mono` | 5.3.0 | SIL OFL 1.1 |

Ukuran kira-kira: pdf.js 1,7 MB, xterm 0,5 MB, font 0,1 MB.

## Batas yang diketahui

- Dirancang untuk satu penonton per halaman, di satu komputer. Dua tab yang mengedit hal yang sama saling menimpa (rubrik dilindungi versi dasar; yang lain tidak).
- Penampil PDF hanya satu instance per halaman (di Bandingkan, sisi B hanya tautan), dan penanda halaman bergantung pada nomor halaman yang tersimpan saat penilaian.
- Pengaturan: yang terakhir menyimpan menang (*last-save-wins*).
- **Batalkan** hanya efektif untuk `grade`; job `doctor`, `export`, `calibrate`, `rubric-check` berjalan sampai selesai.
- Menyimpan rubrik dari web membuang komentar YAML (cadangan berkomentar ada di `rubrics/.riwayat/`).
- Tidak ada shell interaktif di konsol.
- Jangan **Hapus** atau **Lanjutkan** batch yang sedang dinilai oleh proses CLI (`menilai grade`): web hanya melihat job miliknya sendiri, jadi tidak tahu ada proses CLI yang berjalan. Hapus bisa menghapus berkas atau menimbulkan galat relasi data; Lanjutkan bisa menilai butir yang sama dua kali.

## Pintasan papan ketik

| Tombol | Di mana | Fungsi |
|---|---|---|
| `Ctrl/Cmd+K` | Semua halaman | Buka/tutup palet |
| `` ` `` | Semua halaman (bukan saat mengetik) | Buka/tutup laci konsol |
| `Esc` | Laci konsol (hanya bila fokus di dalam laci), palet | Tutup |
| `j` / `k` | Detail laporan | Butir berikut / sebelumnya |
| `n` | Detail laporan | Laporan berikutnya |
| `Enter` | Antrean tinjau | Terima (atau simpan override bila skor diketik) |
| `s` | Antrean tinjau | Lewati |
| `q` | Antrean tinjau | Keluar antrean |
| `+` / `-` | Penampil PDF (fokus) | Zoom |
| `Enter` | Kolom halaman penampil | Lompat ke halaman |
| Panah kiri/kanan, `Home`, `End` | Pembagi panel | Ubah lebar panel PDF |
| Panah atas/bawah, `Enter` | Palet | Pilih, buka |
