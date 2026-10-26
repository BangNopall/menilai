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

## Panduan per halaman

### Batch dan beranda (`/`)
Daftar batch, status, jumlah perlu dicek, dan masalah lintas batch (padanan `status`). **Batch baru** menerima unggahan PDF/DOCX **atau** path folder di komputer ini (mis. `/Users/saya/classroom/modul1`). Opsi: modul, model, jobs, timeout, paksa modul, mode tenang. Pada batch yang ada: **Lanjutkan** (`--resume`), **Nilai ulang yang menunggu**, **Batalkan**, **Hapus**, dan panel log. Tombol ekspor CSV/XLSX per batch ada di halaman batch.

### Tinjau / antrean (`/tinjau`, `/tinjau/{batch}`)
Satu butir per layar, urut dari yang paling perlu dicek. PDF laporan tampil di samping panel nilai. Pintasan: `Enter` terima skor otomatis (atau simpan override bila kolom skor terisi), `s` lewati, `q` keluar dari antrean. Ketik angka di kolom skor lalu `Enter` untuk override.

### Detail laporan (`/laporan/{id}`)
Panel PDF (pdf.js) di kiri: zoom, lompat halaman, cari teks. Klik sebuah butir untuk melompat ke halaman jawabannya; klik kutipan bukti untuk menyorotnya di PDF (bila teks tidak cocok persis, hanya melompat ke halaman). Laporan lama tanpa nomor halaman dibuka di halaman 1; nilai ulang untuk mendapat tautan halaman. Riwayat perubahan per butir tersedia dengan tombol **Urungkan**.

### Konsol (laci dan `/konsol`)
Laci konsol ada di setiap halaman (tombol `` ` ``), halaman penuh `/konsol` memuat riwayat job. Log mengalir langsung (xterm.js). Dari konsol Anda dapat menjalankan perintah resmi dari **daftar putih**: `grade`, `doctor`, `export`, `calibrate`, `rubric-check`, `log`. Argumen divalidasi (pydantic, `extra="forbid"`) dan perintah memanggil fungsi MENILAI langsung, tidak lewat shell. **Tidak ada shell bebas** dengan sengaja: server tanpa login yang menjalankan shell sembarang berarti situs mana pun yang berhasil menembus pemeriksaan origin dapat menjalankan perintah di komputer Anda. Teks laporan tidak pernah ditulis ke log.

### Rubrik (`/rubrik`, `/rubrik/{modul}/ubah`)
Editor terstruktur dan editor YAML dengan validasi langsung (padanan `rubric check`, validator yang sama: total 100, bobot kriteria 1.0). Bobot kini dapat diubah dari web. Penyimpanan memakai **versi dasar**: bila rubrik berubah sejak editor dimuat (mis. diedit dari CLI atau tab lain), server menjawab **409** dan Anda memuat ulang dulu. Setiap simpan membuat cadangan di `rubrics/.riwayat/modulNN-<cap waktu>.yaml`. Peringatan: menyimpan dari editor menulis ulang YAML, sehingga **komentar YAML hilang** dari berkas utama (versi berkomentar tetap ada di `.riwayat`). Perubahan berlaku untuk batch berikutnya; job yang sedang berjalan memakai rubrik lamanya.

### Kalibrasi (`/kalibrasi`)
Unggah CSV gold (kolom pertama `nim`, lalu satu kolom per id butir, mis. `t1,t2,s1`; opsional kolom `total`), lihat tabel MAE per butir dan saran ambang. **Terapkan ke rubrik** menyimpan ambang saran lewat jalur simpan rubrik yang sama (dengan cadangan).

### Sistem (`/sistem`)
Status `agy`, login, model, PyMuPDF, LibreOffice, dan lokasi data (padanan `doctor`). **Segarkan** menjalankan ulang pemeriksaan.

### Pengaturan (`/pengaturan`)
Model, jobs, timeout, dan mode tenang bawaan; disimpan di `data/settings.json` dan dipakai sebagai nilai awal form Batch baru. Nilai di luar rentang ditolak. Timeout kosong (bawaan) berarti mengikuti `menilai serve --timeout`; timeout hanya menimpa `serve --timeout` bila diisi.

### Palet perintah (`Ctrl+K` / `Cmd+K`)
Cari laporan (nama, NIM), butir, dan perintah/halaman dari mana saja. `Panah atas/bawah` memilih, `Enter` membuka, `Esc` atau `Ctrl/Cmd+K` menutup.

### Bandingkan (`/bandingkan/{laporan}/{butir}`)
Untuk butir bertanda `mirip-tinggi`: buka dua jawaban berdampingan pada halaman yang mirip. Bila laporan lawan punya NIM ganda, dipilih yang paling mirip. Penampil interaktif hanya untuk sisi A; sisi B berupa tautan ke halaman terkait dengan tombol **Tukar sisi**.

### Setujui massal dan urungkan
Di halaman batch: pilih ambang confidence, **Hitung** untuk pratinjau "N butir akan disetujui", lalu **Setujui**. Server menghitung ulang dan menolak (409) bila jumlahnya berubah sejak pratinjau. Setiap perubahan tercatat di riwayat butir dan dapat diurungkan satu per satu; urungkan tidak menyetujui skor otomatis yang baru.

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
- **Header `X-Menilai: 1`**: wajib pada rute yang memulai job (`POST /batch`, aksi konsol `/api/konsol/jalankan` dan batalnya), mengubah rubrik atau pengaturan (`POST /rubrik/baru`, `/rubrik/{modul}`, `/kalibrasi/terapkan`, `/pengaturan`), atau aksi massal/lintas batch (setujui massal, urungkan butir, `/sistem/segarkan`, dan Lanjutkan/Nilai ulang/Batalkan/Hapus batch). Form lintas situs tidak dapat memasangnya; JS halaman memasangnya lewat `Menilai.kirim`. Rute tinjau, simpan/reset override per butir, dan unggah kalibrasi (`POST /kalibrasi`, hanya membandingkan) tidak memakai header ini; itu dilindungi oleh host allowlist dan cek origin saja.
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
