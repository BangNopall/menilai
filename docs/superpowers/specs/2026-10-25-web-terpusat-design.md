# MENILAI Web Terpusat: spesifikasi desain

Tanggal: 2026-10-25 · Status: **menunggu review pengguna** · Jalur: arsitektural
Rencana implementasi: `docs/superpowers/plans/2026-10-25-web-terpusat.md`

## 1. Pemahaman (untuk dikoreksi)

**Tujuan.** Asisten praktikum PSO mengelola seluruh siklus penilaian dari satu tempat, yaitu Web UI: unggah atau pilih laporan, menilai, memantau proses, meninjau tiap laporan sambil melihat PDF-nya, mengatur rubrik dan kalibrasi, lalu mengekspor. Terminal CLI tetap ada, tetapi tidak lagi wajib.

**Pengguna.** Satu asisten (atau beberapa asisten bergantian) di komputer sendiri; `127.0.0.1` saja.

**Kriteria sukses.**
1. Setiap perintah CLI punya padanan di web (tabel paritas §3), dan keduanya memanggil fungsi yang sama.
2. Meninjau satu laporan tidak butuh membuka Classroom atau aplikasi PDF: PDF tampil di samping panel nilai, dan bukti di panel menunjuk ke halaman PDF.
3. Konsol live menampilkan log proses (grade, doctor, dll.) dan bisa menjalankan perintah resmi MENILAI, tanpa shell bebas.
4. Rubrik, kalibrasi, dan pengaturan bisa diubah dari web dengan validasi yang sama dengan CLI.
5. Tampilan lebih cepat dipakai untuk meninjau puluhan laporan berturut-turut (antrean, pintasan papan ketik).

**Asumsi saya (koreksi bila keliru).**
- Tetap FastAPI + Jinja + JS vanila tanpa langkah build; pustaka pihak ketiga (pdf.js, xterm.js, font) di-*vendor* ke `static/vendor/` agar tetap offline. Ini mempertahankan keputusan lama "tanpa aset eksternal".
- Keputusan lama "bobot hanya diubah lewat YAML" (spec 2026-10-24 §1, di luar lingkup) **dibalik**: bobot kini boleh diubah dari web, dengan validator yang sama (total 100, bobot kriteria 1.0).
- "Live terminal" berarti konsol log + peluncur perintah resmi, **bukan** shell interaktif (alasan di §5).
- Tidak ada login; perlindungan tetap host allowlist + cek origin, ditambah header kustom untuk aksi yang menjalankan job.

## 2. Temuan analisis project

| Area | Kondisi sekarang | Dampak |
|---|---|---|
| `cli.py` (543 baris) | Logika `grade` (resolusi batch/folder/model, cek agy, ringkasan) tertanam di fungsi Typer | Web tidak bisa memakainya; harus diekstrak ke fungsi bersama |
| `web/__init__.py` (504 baris) | Satu file memuat semua rute, helper, dan thread batch | Sulit ditambah fitur; dipecah menjadi router per area |
| Batch web | Hanya unggah berkas; tanpa folder lokal, `--resume`, `--timeout`, `--paksa` penuh, batal, hapus | Paritas `grade` belum ada |
| Halaman yang belum ada di web | `calibrate`, `doctor`, `rubric check`, `review` bergaya antrean, `status` lintas batch | Ditambah |
| Rubrik | Halaman hanya baca; `Rubrik.versi()` dipakai sebagai kunci cache, tetapi `serve` menghitung satu hash gabungan semua modul | Edit satu modul akan menghanguskan cache semua modul; kunci cache dibuat per modul |
| PDF | Jawaban tidak menyimpan nomor halaman (`Blok.halaman` ada di ingest, hilang di `JawabanButir`); DOCX dikonversi ke `kerja/docx-*` | Perlu kolom `halaman` dan resolusi berkas PDF yang aman |
| Pembatalan | `grade_folder` tidak bisa dihentikan | Perlu `batal: threading.Event` |
| Tes | 450 lulus, **8 gagal** di `tests/test_kalibrasi.py` | Perubahan belum selesai di working tree (tes kolom `total` pada gold CSV; `kalibrasi.py` belum mengimplementasikannya). Diselesaikan di Task 0 |

## 3. Paritas CLI → web

| CLI | Web (halaman) | Catatan |
|---|---|---|
| `grade FOLDER --modul --model --jobs --timeout --resume --batch --paksa-modul --live/--tenang -v --log-dir` | **Batch baru** (unggah ATAU pilih folder di komputer ini), tombol **Lanjutkan**, **Batalkan**, **Nilai ulang yang menunggu** | Pilih folder lokal: path dicek ada dan bukan symlink keluar; boleh kosong lalu unggah |
| `log --batch --berkas --errors --tail --follow -v` | **Konsol** dan panel log di batch | SSE, ikuti otomatis |
| `status` | **Beranda** (daftar batch + antrean + masalah) | Menggantikan daftar batch sekarang |
| `review --modul` | **Antrean tinjau** (`/tinjau/{batch}`): satu butir per layar, Enter terima, angka override, `s` lewati | Mode fokus di dalam ruang kerja tinjau |
| `export --modul --format --out` | Tombol ekspor di batch **dan** ekspor per modul (batch terakhir) | Tulis ke `data/export/` dan unduh |
| `calibrate --gold --modul --batch` | **Kalibrasi**: unggah CSV gold, tabel MAE, saran ambang, tombol "Terapkan ke rubrik" | |
| `rubric check` | **Rubrik** (validasi langsung saat mengetik) | |
| `doctor` | **Sistem**: agy, login, model, PyMuPDF, LibreOffice, lokasi data | |
| `serve --port --timeout` | Pengaturan: timeout dan jobs bawaan disimpan di `data/settings.json` | Port tetap dari CLI |

Aturan penjaga: tes `test_paritas.py` membaca daftar perintah Typer dan gagal bila ada perintah tanpa entri di registri paritas, sehingga fitur CLI baru tidak terlupa.

## 4. Arsitektur

```
        ┌── cli.py (Typer, adapter tipis) ──┐
        │                                   ├─► operasi.py  (fungsi bersama)
        └── web/ (router per area) ─────────┘      │
                                                   ├─► service.grade_folder (+ batal)
   jobs.py (JobManager: thread, batal, event) ◄────┤   store, rubrik, kalibrasi, export
   settings.py (data/settings.json)                └─► jejak (log JSONL) ─► SSE ─► xterm.js
   rubrik_io.py (tulis YAML + cadangan + validasi)
   dokumen.py (resolusi PDF laporan yang aman)
```

Unit baru, masing-masing satu tanggung jawab:
- `operasi.py`: `jalankan_grade(...)`, `ringkas_status(store)`, `antrean_tinjau(...)`, `ekspor_modul(...)`, `kalibrasi(...)`, `cek_sistem()`, `cek_rubrik(...)`. Mengembalikan data, tidak mencetak.
- `jobs.py`: `JobManager.mulai(jenis, fungsi, args) -> Job`, `.batalkan(id)`, `.daftar()`, tabel `job` di SQLite (status: antre, berjalan, selesai, gagal, dibatalkan, terputus).
- `settings.py`: `Pengaturan` (pydantic) + `muat(data_dir)` / `simpan(...)`.
- `rubrik_io.py`: `simpan_rubrik(dir, rubrik_dict) -> Rubrik` (validasi, cadangan `rubrics/.riwayat/modulNN-<cap>.yaml`, tulis atomik), `muat_mentah(path)`.
- `dokumen.py`: `berkas_pdf(laporan, batch, kerja) -> Path | None`.
- `web/`: `app.py` (factory, middleware), `routes/{batch,laporan,tinjau,rubrik,kalibrasi,konsol,sistem,pengaturan,dokumen}.py`.

Data: kolom baru `jawaban.halaman INTEGER`, `jawaban.bukti_halaman` tidak perlu (bukti dicari lewat teks). Tabel baru `job`. Migrasi mengikuti pola `ALTER TABLE ... ADD COLUMN` yang sudah ada di `Store.__init__`.

## 5. Konsol live: keputusan keamanan

Shell interaktif (PTY) lewat browser memberi eksekusi kode bebas ke siapa pun yang bisa membuat browser asisten mengirim permintaan. Mitigasi host/origin yang ada melindungi dari situs lain, tetapi satu celah XSS (mis. teks laporan mahasiswa yang lolos escape) berarti kendali penuh atas komputer. Karena itu:

- **Konsol = log + peluncur perintah resmi.** Daftar putih: `grade`, `doctor`, `export`, `calibrate`, `rubric check`, `log`. Argumen divalidasi pydantic, tidak pernah lewat shell (`subprocess` dengan list argumen, atau langsung memanggil `operasi`).
- Semua POST yang memulai job wajib header `X-Menilai: 1` (memaksa preflight CORS).
- Output dirender xterm.js (ANSI, scrollback 5000 baris, FitAddon), sumbernya SSE dari berkas log JSONL job memakai `ikuti_log`. Teks laporan tidak pernah masuk log (aturan lama dipertahankan).
- Laci konsol ada di setiap halaman (tombol `` ` ``), plus halaman penuh `/konsol` dengan riwayat job.
- Jika di kemudian hari butuh shell sungguhan, itu fitur terpisah dengan token acak per sesi; **tidak** termasuk rencana ini.

## 6. Penampil PDF

- pdf.js (`pdfjs-dist`) di-vendor; `GlobalWorkerOptions.workerSrc = "/static/vendor/pdfjs/pdf.worker.min.mjs"`. `getDocument({url})` memakai range request, jadi `/dokumen/{laporan_id}.pdf` harus melayani `Range` (Starlette `FileResponse` mendukungnya).
- Rute `/dokumen/{laporan_id}.pdf`: berkas dicari dari `batch.folder / laporan.file`; untuk `.docx` dari hasil konversi di `kerja/docx-*`. Path harus berada di bawah `batch.folder` atau `kerja` setelah `resolve()`; selain `.pdf` ditolak.
- Ruang kerja tinjau: panel kiri PDF (zoom, halaman, cari teks), panel kanan butir. Klik butir atau bukti → lompat ke halaman jawaban (`jawaban.halaman`); bukti berbentuk kutipan teks → disorot lewat pencarian teks pdf.js bila ketemu, bila tidak hanya lompat halaman.
- Laporan lama tanpa `halaman`: penampil tetap terbuka di halaman 1 dengan catatan "nilai ulang untuk tautan halaman".

## 7. Arah desain visual

Subjek: meja koreksi asisten praktikum; pekerjaan utama adalah membandingkan jawaban dengan bukti, berjam-jam, di layar laptop.

- **Palet**: Kertas `#F1F4F3`, Tinta `#16272B`, Garis `#C9D3D1`, Pensil biru (aksi) `#2B4FB8`, Koreksi ambar (perlu dicek) `#A96A12`, Galat `#B02A2A`, Lulus `#1E7A4C`. Mode gelap: Tinta jadi latar `#10191B`, aksen diterangkan.
- **Tipografi**: satu keluarga UI, *Atkinson Hyperlegible Next* (terbaca untuk lembar angka dan teks pendek; bukan font bawaan generik), angka tabular untuk skor; konsol memakai *JetBrains Mono* (di sinilah monospace memang berfungsi). Skala 13/15/17/22/30, panjang baris < 75 karakter.
- **Tata letak**: bilah kiri sempit (Batch, Tinjau, Rubrik, Kalibrasi, Sistem, Pengaturan) + area kerja; laci konsol di bawah.

```
┌────┬──────────────────────────────────────────────┐
│Nav │ Batch 7 · Modul 1  [perlu dicek 12] [galat 0]│
│    ├──────────────────────┬───────────────────────┤
│    │  PDF (pdf.js)        │ t1  SSH ke VPS   35   │
│    │  hal 3/17  − + cari  │ skor otomatis 28.0    │
│    │  ┌────────────────┐  │ kriteria k1 ✓ k2 ✗    │
│    │  │ (bukti disorot)│  │ bukti: "ssh user@…" ↗ │
│    │  └────────────────┘  │ override [ 30 ] ✔ Enter│
├────┴──────────────────────┴───────────────────────┤
│ ▸ Konsol  grade batch 7 · 41/60 butir  (xterm)    │
└───────────────────────────────────────────────────┘
```

- **Satu hal yang berani**: skor ditulis sebagai coretan margin di sisi PDF (angka besar di pinggir halaman tempat jawaban berada), sehingga mata tidak berpindah jauh antara bukti dan nilai. Sisanya tenang: tanpa kartu seragam, tanpa gradien, tanpa animasi masuk. Gerak hanya untuk respons aksi (laci konsol membuka, simpan berhasil). `prefers-reduced-motion` dihormati.
- Ditinjau terhadap bawaan umum: bukan krem + terakota, bukan hitam + hijau asam, bukan koran berbaris; label status memakai simbol + teks, bukan huruf kapital berjarak; tidak ada tanda panah di setiap tombol. Kata antarmuka tetap bahasa Indonesia sehari-hari (aksi: "Simpan", "Nilai ulang", "Batalkan").

## 8. Inovasi yang diusulkan

Masuk rencana (nilai tinggi, kecil):
1. **Sorot bukti di PDF** (§6).
2. **Setujui massal** butir confidence ≥ ambang pada satu laporan atau satu batch, dengan pratinjau jumlah dan bisa dibatalkan (memakai `override_log`).
3. **Riwayat perubahan butir** dari `override_log` + tombol urungkan.
4. **Bandingkan berdampingan** untuk flag `mirip-tinggi`: buka laporan lain pada halaman jawaban yang mirip.
5. **Pencarian global** dan palet perintah (`Cmd/Ctrl+K`): lompat ke NIM, nama, butir, halaman, atau menjalankan job.

Backlog (tidak dikerjakan sekarang, minta persetujuan terpisah): nilai ulang satu butir dengan model lain, templat feedback, ekspor ZIP feedback per mahasiswa siap tempel, perkiraan sisa waktu dan token, cadangan/pulihkan folder data, diff rubrik beserta dampak ke cache.

## 9. Pengujian

TDD murni pada logika (operasi, jobs, settings, rubrik_io, dokumen, store). Rute web diuji dengan `TestClient` (pola `tests/test_web.py`). JS vanila diuji lewat kontrak markup (atribut `data-*`, ID) di `test_web_ui.py` seperti yang sudah ada; perilaku visual (pdf.js, xterm, desain) diverifikasi di browser pane dengan daftar periksa tertulis per task. `agy` sungguhan hanya dipakai di tes berpenanda `agy`.

## 10. Risiko

- **Ukuran vendor** pdf.js (~3 MB) dan font: dapat diterima untuk aplikasi lokal; dicatat di README.
- **Hot-reload rubrik** saat batch berjalan: job memegang salinan rubrik saat mulai; edit hanya berlaku untuk job berikutnya, dan UI memberi tahu.
- **Pembatalan**: butir yang sedang dikerjakan `agy` selesai dulu (subprocess tidak dibunuh); status akhir `dibatalkan`, bisa dilanjutkan.
- **Paralelisme tulis SQLite**: sudah aman (koneksi per panggilan, WAL); job baru memakai pola yang sama.
