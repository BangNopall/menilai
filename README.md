# MENILAI

Sistem auto-penilaian laporan praktikum Pengantar Sistem Operasi (Lab Jaringan Berbasis
Informasi, FILKOM UB). MENILAI membaca laporan mahasiswa (PDF, atau DOCX yang dikonversi),
memetakan isinya ke butir rubrik, lalu meminta model melalui Antigravity CLI (`agy`) menilai
setiap butir berdasarkan kriteria rubrik. Hasilnya adalah **draft nilai per butir** dengan
alasan, bukti, confidence, dan feedback. Asisten tetap meninjau, mengubah, dan menyetujui
nilai sebelum dipakai. Sistem ini tidak mengunggah nilai ke Classroom.

Antarmuka: CLI (`menilai ...`) dan Web UI lokal (`menilai serve`, hanya `127.0.0.1`).

## Yang baru: log `agy` dan tampilan Web UI

Dua perubahan besar terakhir, dalam bahasa sederhana:

**1. Log proses `agy` (untuk memantau dan mencari penyebab error).**
- Saat `menilai grade` berjalan, terminal langsung menampilkan apa yang sedang terjadi:
  berkas dibaca, `agy` dipanggil, hasil tiap butir, retry, dan error. Panggilan `agy` yang
  lambat menampilkan "masih menunggu agy ..." tiap 15 detik, jadi proses yang lama tidak
  terlihat seperti macet. Matikan dengan `--tenang`; tambah detail dengan `-v`.
- Semua kejadian juga disimpan ke berkas di `data/log/`. Isi laporan mahasiswa dan jawaban
  model tidak ikut disimpan.
- Di akhir ada ringkasan: jumlah panggilan `agy`, cache hit, retry, error, token, dan
  durasi. Satu butir yang gagal dihitung sebagai satu error.
- Dari terminal lain, `menilai log --follow -v` mengikuti proses yang sedang berjalan, dan
  `menilai log --errors -v` hanya menampilkan error lengkap dengan pesan dari `agy`.
- Halaman batch di Web UI punya panel log dengan ringkasan dan error terakhir. Batch dari
  `menilai grade` juga tampil di panel ini.

**2. Tampilan Web UI yang lebih mudah dipakai.**
- Halaman Batch: model dipilih dari daftar yang diambil dari `agy`, berkas bisa diseret ke
  area unggah, dan daftar berkas terpilih bisa dihapus satuan sebelum dikirim. Galat tampil
  di dalam form.
- Halaman batch: ada strip ringkasan (jumlah laporan, perlu dicek, bermasalah, error
  `agy`), kotak pencarian, kolom NIM dan nama yang tetap terlihat saat menggulir, dan panel
  log.
- Halaman detail laporan: pintasan keyboard `j`/`k`/`n`, tautan "Butir perlu dicek
  berikutnya", bilah aksi di bawah, dan penjelasan singkat untuk setiap flag.
- Status tidak hanya dibedakan lewat warna (ada simbol dan teks), ada mode gelap, dan tidak
  ada aset dari internet.

Detailnya ada di bagian [Alur Web UI](#alur-web-ui) dan
[Log dan troubleshooting](#log-dan-troubleshooting) di bawah.

## Kebutuhan

- Python 3.12 atau lebih baru.
- `agy` (Antigravity CLI) terpasang dan sudah login. Jalankan `agy` sekali secara
  interaktif di terminal untuk login, lalu periksa dengan `menilai doctor`. Perintah itu
  menampilkan versi PyMuPDF, versi `agy`, status login, dan daftar model, dan keluar
  dengan kode 1 bila `agy` belum terpasang atau belum login.
- LibreOffice (`soffice`) opsional, hanya untuk laporan `.docx`. Tanpa LibreOffice,
  laporan DOCX ditandai `gagal-ingest` dengan petunjuk untuk mengekspornya ke PDF.

## Instalasi

```sh
python3 -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]'
menilai --help
menilai rubric check
```

Tes otomatis tidak memanggil `agy` sungguhan: `pytest -q`. Smoke test dengan `agy` nyata
diberi label dan dijalankan terpisah dengan `pytest -m agy`.

## Alur kerja

1. **Periksa rubrik.** `menilai rubric check [MODUL]` memvalidasi YAML (total 100, bobot
   butir = bobot bagian, bobot kriteria = 1) dan menampilkan bobot beserta sumbernya.
   Bobot yang belum disahkan rapat diberi tanda `[!]`.
2. **Nilai satu folder.**
   ```sh
   menilai grade FOLDER --modul 2 [--model gemini-4-hydrogen-medium] [--jobs 4]
   ```
   Perintah ini memproses semua `.pdf`/`.docx` di folder, menyimpan hasil ke DB, dan
   mencetak lokasi data yang dipakai. Menjalankannya lagi tidak memanggil ulang `agy` untuk
   butir yang sudah ada di cache.
   - **Model.** Pilih salah satu model dari `menilai doctor`. Level *effort* sudah ada di
     nama model (`gemini-4-hydrogen-high`, `-medium`, `-low`, `gpt-oss-120b-medium`), sehingga
     program tidak mengirim `--effort` untuk model itu (agy menolak kombinasi keduanya).
     Sebelum memproses, `grade` (dan unggahan di Web UI) menjalankan satu pemeriksaan kecil
     ke `agy`; bila model ditolak atau belum login, proses berhenti dengan pesan lengkap dan
     tidak ada batch yang dibuat. `-high` lebih lambat dan lebih boros kuota daripada
     `-medium`/`-low`.
   - **Batas waktu.** `--timeout` (bawaan 600 detik) membatasi lama `agy` menilai satu butir.
     Model "berpikir" seperti `gemini-4-hydrogen-high` kadang butuh lebih dari 3 menit pada
     soal bergambar; bila terpotong, `agy` membalas kosong. Program mengenali ini sebagai
     *waktu habis* (bukan "respons kosong"), mengulang **satu kali** dengan batas 1,5× lebih
     panjang (maksimal 900 detik), dan bila tetap gagal butir berstatus `menunggu` dengan pesan
     "agy melewati batas waktu ...". Untuk batch besar pakai `gemini-4-hydrogen-medium` atau
     `-low` dan `--jobs 2` sampai `3`; lalu lanjutkan butir yang menunggu dengan `--batch ID`.
   - `--resume` melanjutkan batch terakhir modul itu. Butir yang sudah selesai tidak
     dinilai ulang, dan butir `menunggu` (misalnya karena kuota `agy` habis) dicoba lagi.
   - `--batch ID` melanjutkan batch tertentu dan otomatis berarti `--resume`. `FOLDER` boleh
     dihilangkan bila batch itu menyimpan folder sumbernya. Ini juga cara melanjutkan batch
     dari Web UI yang terputus: halaman batch menampilkan perintah lengkapnya, yaitu
     `menilai grade <folder> --modul N --batch ID --data-dir <data>`.
   - `--paksa-modul` menilai semua file dengan rubrik `--modul` walaupun modul di sampul
     berbeda (contoh nyata: laporan Modul 3 yang sampulnya bertuliskan "Modul II"). Laporan
     tetap dinilai dan mendapat catatan `modul-dipaksa: terdeteksi N, diminta M`. Tanpa flag
     ini, laporan seperti itu berstatus `modul-berbeda` dan tidak dinilai.
   - Selama berjalan, event penting dicetak ke stderr (live log) dan semuanya ditulis ke
     `<data-dir>/log/`. `--tenang` mematikan live log, `-v` menambah detail. Lihat
     [Log dan troubleshooting](#log-dan-troubleshooting).
3. **Lihat ringkasan.** `menilai status` menampilkan semua batch, jumlah butir yang perlu
   dicek, status dan pesan batch (misalnya `2 laporan perlu perhatian: 1 sebagian,
   1 gagal-ingest`), serta laporan bermasalah.
4. **Review.** Pilih salah satu:
   - Web UI: `menilai serve [--port 8000]`, lalu buka `http://127.0.0.1:8000`. Lihat
     [Alur Web UI](#alur-web-ui).
   - Terminal: `menilai review --modul N`. Tekan Enter untuk menerima, ketik angka untuk
     override, `s` untuk melewati, `q` untuk keluar.
5. **Ekspor.** `menilai export --modul N --format csv|xlsx [--out FILE]`, atau tombol
   ekspor di halaman batch. Skor override diutamakan. Kolom `total` **hanya terisi bila
   laporan lengkap** (`lengkap=True`). Laporan belum lengkap bila ada butir yang absen,
   `menunggu`, atau `tidak-terpetakan`, kecuali butir itu sudah diselesaikan asisten dengan
   mengisi skor override atau mencentang disetujui. Untuk laporan yang belum lengkap,
   `total` dan subtotal bagian yang memuat butir belum selesai dibiarkan kosong, dan jumlah
   parsial ditulis di kolom `total_sementara`.
6. **Kalibrasi (disarankan sebelum dipakai sungguhan).** Nilai sendiri sekitar 5 laporan
   per modul, lalu jalankan:
   ```sh
   menilai calibrate --gold gold.csv --modul N [--batch ID]
   ```
   Hasilnya MAE per butir dan total, butir bermasalah, serta saran ambang confidence.
   Tanpa `--gold`, `calibrate` membandingkan nilai buta yang diisi di halaman Kalibrasi
   web dengan skor otomatis batch; butir bermasalah butuh minimal 5 nilai buta.
   `gold.csv` lama bisa diimpor sekali menjadi nilai buta lewat form impor di halaman
   Kalibrasi (nilai buta yang sudah diisi tidak ditimpa, kolom `total` dibuang).
   Format `gold.csv` (UTF-8): kolom pertama `nim`, lalu satu kolom per id butir rubrik.
   Sel kosong berarti butir itu tidak dibandingkan.
   ```csv
   nim,t1,t2,l1
   255150301111001,5,8,"7,5"
   ```
   Pemisah `;` juga diterima (otomatis dipakai bila baris header memuat `;` tetapi tidak
   memuat `,`). Dengan pemisah `;`, desimal koma bisa ditulis langsung (`7,5`). Dengan
   pemisah `,`, desimal koma harus diberi tanda kutip (`"7,5"`).

## Alur Web UI

**Halaman Batch (`/`).** Form "Nilai laporan baru": pilih modul, model, jumlah paralel
(jobs), dan opsi "Paksa modul", lalu pilih atau seret berkas `.pdf`/`.docx` ke dropzone
(daftar berkas terpilih bisa dihapus satuan sebelum dikirim). Daftar model diambil dari
`agy` (sama dengan `menilai doctor`); pilih "Model lain…" untuk mengetik nama sendiri. Bila
`agy` belum terpasang/login, daftar tidak tersedia dan nama model diketik manual. Seperti
`grade`, unggahan menjalankan pemeriksaan awal ke `agy` dulu; bila ditolak, halaman form
tampil lagi dengan pesan galat dan tidak ada batch yang dibuat.

**Halaman batch (`/batch/ID`).**
- Strip ringkasan: jumlah laporan, perlu dicek, bermasalah, dan error `agy` (dari log
  batch). Selama batch berjalan strip menampilkan progres `N/M butir` dan memperbarui angka
  error tiap 5 detik; halaman dimuat ulang sendiri saat selesai.
- Filter: Semua, "Perlu dicek saja", "Laporan bermasalah", "Urut kemiripan". Kotak
  pencarian (NIM, nama, berkas) menyaring baris di sisi klien di atas filter itu dan
  membutuhkan JavaScript. Header tabel serta kolom NIM dan nama menempel saat menggulir.
- Panel log (hanya bila batch punya log): ringkasan panggilan/cache/retry/galat/token/durasi
  `agy`, 20 peringatan dan galat terakhir dengan tombol "Hanya error", dan tautan "Buka log
  lengkap".

**Halaman detail (`/laporan/ID`).**
- Pintasan keyboard (tidak aktif saat mengetik di kolom isian): `j` butir berikutnya, `k`
  butir sebelumnya, `n` laporan berikutnya.
- Bilah aksi di bawah menempel dan memuat total (atau "belum lengkap" beserta total
  sementara), jumlah butir perlu dicek dengan tautan "Butir perlu dicek berikutnya"
  (berputar ke awal), serta tautan laporan sebelumnya/berikutnya.
- Setiap flag disertai penjelasan singkat. Butir tanpa skor tidak bisa disetujui sebelum
  skor override diisi.

**Log batch di Web UI.** Setiap batch, baik dari Web UI maupun dari `menilai grade`, menulis log di
`<data-dir>/log/` dan jalurnya dicatat di database sehingga panel log tampil di halaman batch.
Isinya tersedia sebagai JSON di `/batch/ID/log` (parameter `errors=1` dan `tail=N`,
default 200, maksimum 1000); 404 bila batch belum punya log. Dari terminal lain, ikuti
batch yang sedang berjalan dengan `menilai log --follow -v --data-dir <data>` (atau
`--batch ID`).

## Log dan troubleshooting

Setiap run `menilai grade` menulis satu berkas JSONL di `<data-dir>/log/` (ubah dengan
`--log-dir`), satu event per baris. Isi prompt, jawaban `agy`, dan isi laporan tidak ikut
dicatat. Yang dicatat hanya kejadian, konteks (NIM/butir/nama berkas), model, durasi, token,
dan potongan stderr bila `agy` gagal. Di akhir run dicetak lokasi log dan ringkasannya:

```text
Log: data/log/grade-20261025-030405.jsonl
42 panggilan agy, 18 cache hit, 2 retry, 0 error, 51234 token, 6 m 12 d
```

Setiap event punya kolom `t` (waktu UTC), `level` (`info`, `warn`, `error`), dan `jenis`:

| Jenis | Arti |
|---|---|
| `batch_mulai`, `batch_selesai` | Batch dimulai (modul, model, jumlah berkas) dan selesai (ringkasan) |
| `ingest_ok`, `ingest_gagal` | Berkas berhasil/gagal dibaca (`warn` beserta alasannya) |
| `segmentasi_selesai`, `segmentasi_gagal` | Jawaban dipetakan ke butir (heuristik atau `agy`) |
| `seg_cache_hit`, `seg_cache_miss` | Cache segmentasi dipakai atau tidak |
| `cache_hit`, `cache_miss` | Hasil butir diambil dari cache atau perlu memanggil `agy` |
| `agy_cek` | Pemeriksaan awal model/login sebelum batch dibuat |
| `agy_mulai`, `agy_selesai` | Satu panggilan `agy` (argv tanpa prompt, durasi, token) |
| `agy_menunggu` | Detak tiap 15 detik selama `agy` belum menjawab |
| `agy_retry` | Panggilan diulang (`warn`: timeout, kuota, keluaran tidak sesuai skema) |
| `agy_gagal`, `butir_gagal` | `agy` menyerah setelah semua percobaan (`error`); butirnya berstatus `menunggu` |
| `butir_selesai` | Skor dan status satu butir |

**Live log.** Secara default `grade` mencetak event penting ke stderr saat terjadi (mulai
batch, berkas, segmentasi, panggilan `agy`, detak "masih menunggu agy 45 d", cache hit, butir
selesai) beserta semua `warn`/`error`. Formatnya satu baris per event:
`HH:MM:SS [LEVEL] jenis  konteks  detail`. Di terminal, baris progres `N/M butir` ikut
diperbarui di bawahnya. Bila stderr dialihkan ke berkas atau pipa, hanya baris event yang
ditulis (tanpa progres dan tanpa kode kontrol terminal).

- `--tenang` mematikan live log. Berkas log tetap ditulis dan ringkasan tetap dicetak.
- `-v`/`--verbose` menambah detail (model, effort, durasi, token, argv tanpa prompt, stderr
  `agy`) serta event `cache_miss` dan cache segmentasi.

**Membaca log.** `menilai log` mencetak ulang log run terbaru:

```sh
menilai log                    # log run terbaru
menilai log --errors           # hanya event error (mis. agy_gagal beserta stderr-nya, pakai -v)
menilai log --tail 20 -v       # 20 event terakhir, rinci
menilai log --batch 3          # log run terbaru yang memproses batch 3
menilai log --berkas data/log/grade-20261025-030405.jsonl
menilai log --follow -v        # ikuti run yang sedang berjalan (dari terminal lain), Ctrl+C untuk keluar
```

Catatan: tanpa `--berkas`/`--batch`, `--follow` mengikuti log **terbaru pada saat perintah
itu dimulai**. Jalankan setelah `grade` (atau batch Web UI) mulai menulis log, kalau tidak
yang diikuti adalah log run sebelumnya.

Bila belum ada log, perintah keluar dengan kode 1. Langkah troubleshooting yang umum: bila
run terasa macet, lihat apakah detak `agy_menunggu` masih muncul (agy masih bekerja) atau ada
`agy_retry` beruntun (kuota/timeout). Bila banyak butir `menunggu`, jalankan
`menilai log --errors -v` untuk melihat pesan dan stderr `agy`, perbaiki penyebabnya
(misalnya login atau model lewat `menilai doctor`), lalu lanjutkan dengan `--batch ID`. Bila
folder log tidak bisa ditulis, `grade` mencetak satu peringatan dan tetap menilai tanpa
berkas log.

## Lokasi data

Folder data defaultnya `./data`, relatif terhadap folder kerja saat perintah dijalankan.
Gunakan `--data-dir` atau variabel lingkungan `MENILAI_DATA` untuk mengubahnya. `grade` dan
`serve` mencetak lokasi yang dipakai. Isi folder data:

| Lokasi | Isi |
|---|---|
| `data/menilai.db` | Database SQLite: batch, laporan, nilai butir, jawaban, log override |
| `data/kerja/` | Gambar dan hasil konversi yang diekstrak dari laporan (ditampilkan di Web UI) |
| `data/uploads/` | Laporan yang diunggah lewat Web UI (satu subfolder per unggahan) |
| `data/cache/` | Cache hasil `agy` per butir dan cache segmentasi (`seg-*.json`) |
| `data/export/` | Hasil `menilai export` bila `--out` tidak diberikan |
| `data/log/` | Log proses `agy` per run `grade` (`grade-YYYYMMDD-HHMMSS.jsonl`, waktu UTC; akhiran `-02`, `-03`, ... bila beberapa run dimulai pada detik yang sama) |

Folder rubrik dicari dengan urutan berikut: `--rubrics` atau `MENILAI_RUBRICS`, lalu
`./rubrics`, lalu folder `rubrics/` di repo MENILAI (untuk instalasi `pip install -e`). Bila
tidak ada yang ditemukan, perintah keluar dengan kode 1 dan menyebutkan lokasi yang sudah
dicari.

## Privasi

- Isi laporan mahasiswa, yaitu teks dan screenshot per butir, dikirim ke layanan Google
  melalui `agy`. Gunakan hanya sesuai kebijakan lab.
- `agy` berjalan dalam mode plan di folder sementara, tetapi dapat menulis berkas di
  `~/.gemini/antigravity-cli/brain`.
- Folder `data/` dan `tests/fixtures/` berisi data mahasiswa dan diabaikan oleh git.

## Rubrik

Satu file YAML per modul di `rubrics/modulNN.yaml`. Bobot diambil dari hasil rapat
asisten bila sudah ada (`sumber_bobot: rapat`). Bila belum, dipakai default
(`sumber_bobot: default`) yang ditandai "belum disahkan rapat" di CLI dan Web UI.

| Modul | Bagian dan bobot | Sumber |
|---|---|---|
| 1 VPS | Tugas Praktik 70 (2 × 35), Soal Latihan 30 (3 × 10) (Latihan Praktik tidak dinilai: hanya panduan) | **default, belum disahkan rapat** |
| 2 Shell Scripting | Tugas Praktik 70 (8 butir), Soal Latihan 30 (3 × 10) | rapat |
| 3 Process dan Thread | Tugas Praktik 70 (14 poin × 5), Soal Latihan 30 (5 × 6) | rapat |
| 4 Sinkronisasi | Latihan Praktik 70 (Mutex 25, Join 20, Condition Variable 25), Tugas Praktik 30 (3 × 10) | rapat |
| 5 CPU Scheduling | Latihan Praktik 50 (4 butir), Tugas Praktik 50 (5 butir) | rapat |
| 6 Deadlock | Latihan Praktik 20 (2 × 10), Tugas Praktik 60 (8 × 7,5), Soal Latihan 20 (2 × 10) | **default, belum disahkan rapat** |

**Menambah modul:** buat `rubrics/modulNN.yaml` dengan struktur seperti file yang sudah
ada:

```yaml
modul: 7
judul: Nama Modul
sumber_bobot: default        # atau rapat
gerbang_screenshot_maks: 0.3 # butir praktik tanpa screenshot maks 30% bobot
ambang_confidence: 0.6       # di bawah ini -> perlu dicek
bagian:
  - id: tugas
    judul: Tugas Praktik     # dipakai sectioner: "Latihan Praktik", "Tugas Praktik", "Soal Latihan"
    bobot: 100               # total semua bagian harus 100
    butir:
      - id: t1               # "Soal 1" di bawah heading bagian -> t1 (awalan huruf + nomor)
        judul: Judul butir
        bobot: 100           # total butir = bobot bagian
        tipe: praktik        # praktik | teori
        soal: Teks soal
        kriteria:            # total bobot kriteria = 1.0
          - {id: k1, deskripsi: "...", bobot: 1.0}
        kunci_poin: []       # opsional
        keyword: []          # opsional
```

Setelah itu jalankan `menilai rubric check 7`.

## Cara kerja dan batasan yang perlu diketahui

- **Sectioner.** Batas butir diambil dari heading bagian, yaitu "Latihan Praktik(um)",
  "Tugas Praktik(um)", dan "Soal Latihan". Heading dicocokkan ke bagian rubrik menurut
  judul bagian, dan isi seksi yang tidak punya bagian di rubrik dibuang. Di dalam bagian,
  batas diambil dari "Soal N" atau dari jawaban bernomor "N." setelah "Jawab:".
- **Fallback segmentasi agy.** Bila ada butir yang tidak terpetakan oleh heading, `agy`
  diminta memetakan blok laporan ke butir. Hasilnya hanya mengisi butir yang belum
  terpetakan, divalidasi (satu blok tidak boleh dipakai dua butir dan urutannya harus
  mengikuti rubrik), lalu disimpan di cache. Setiap butir yang dipetakan dengan cara ini
  diberi flag **`segmentasi-agy`** dan selalu berstatus perlu dicek.
- **Modul 3 dan 4:** poin berhuruf (Modul 3 Tugas Praktik a–l, Thread a–b) dan sub bab
  Modul 4 (4.4.x Mutex/Join/Condition Variable) belum bisa dipetakan oleh heading.
  Pemetaannya bergantung pada fallback agy, sehingga butirnya diberi flag `segmentasi-agy`
  dan **harus selalu ditinjau**. Butir yang tetap tidak ditemukan diberi skor 0 dengan flag
  `tidak-terpetakan`, dan laporannya "belum lengkap" sampai asisten menyelesaikannya.
- Kegagalan tidak pernah menjadi nol diam-diam. Laporan rusak berstatus `gagal-ingest`.
  Bila `agy` gagal, butir menjadi `menunggu` dan dapat dilanjutkan dengan `--resume` atau
  `--batch`. Kemiripan antarmahasiswa hanya menandai `mirip-tinggi` dan tidak mengubah
  skor.
- Skor otomatis yang berubah saat penilaian ulang menghapus centang "disetujui". Override
  skor dan feedback tetap dipertahankan, dan perubahan ini dicatat di `override_log`.
