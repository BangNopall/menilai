# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Skill wajib

Di repo ini, selalu muat dua skill berikut sebelum menulis, mengubah, atau meninjau kode maupun teks:

- `andrej-karpathy-skills:karpathy-guidelines`: perubahan sekecil mungkin, asumsi diungkapkan, kriteria sukses yang bisa diverifikasi.
- `antislop:antislop`: tidak ada slop AI di kode, komentar, UI, maupun prosa. Untuk pekerjaan UI web (`src/menilai/web/`) atau teks dokumentasi, muat juga sub-skill antislop yang sesuai (`antislop-ui`, `antislop-copywriting`, `antislop-code`).

## Ringkasan

MENILAI menilai laporan praktikum Pengantar Sistem Operasi (PDF/DOCX) per butir rubrik memakai Antigravity CLI (`agy`). Hasilnya draft nilai yang ditinjau asisten. Ada dua antarmuka: CLI Typer (`menilai`) dan Web UI FastAPI lokal (`menilai serve`, hanya `127.0.0.1`). Kode, identifier, pesan, dan dokumentasi berbahasa Indonesia; pertahankan itu. Commit memakai Conventional Commits dengan deskripsi berbahasa Indonesia (`fix(web): ...`).

## Perintah

```sh
python3 -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]'
pytest -q                                   # semua tes; tidak memanggil agy sungguhan
pytest tests/test_sectioner.py -q           # satu berkas
pytest tests/test_store.py::test_simpan_dan_baca_butir -q   # satu tes
pytest -m agy                               # smoke test dengan agy nyata (butuh agy login)
menilai rubric check [MODUL]                # validasi rubrics/modulNN.yaml
menilai serve --port 8000                   # Web UI
```

`ruff` (aturan `F` saja) berjalan di hook `scripts/pre-commit`; aktifkan sekali dengan `git config core.hooksPath scripts`. Tidak ada formatter.

## Arsitektur

Pipeline penilaian (`service.grade_folder`): `ingest` (PDF lewat PyMuPDF, DOCX dikonversi lewat `soffice`) → `sectioner.segment` (heading bagian dan "Soal N" dipetakan ke id butir; bila ada butir tak terpetakan, fallback ke segmentasi `agy` yang diberi flag `segmentasi-agy`) → penilaian paralel per butir lewat protokol `Penilai` → `merger.gabung` (hasil `agy` + `heuristik` lokal + kemiripan antar-mahasiswa) → `Store` (SQLite).

- **`penilai.py`** berisi kontrak: `PermintaanNilai`, `HasilAgy`, prompt, skema JSON keluaran, validasi, `CachedPenilai` (cache per butir di `data/cache/`, kunci memuat versi rubrik), dan `FakePenilai` untuk tes. **`agy_runner.AgyPenilai`** adalah implementasi nyata; docstring-nya mencatat perilaku `agy` hasil uji manual (mode plan, `--json-schema`, effort sudah ada di nama model, retry timeout 1,5×). Baca itu sebelum mengubah cara `agy` dipanggil.
- **`operasi.py`** adalah lapisan bersama CLI dan Web: mengembalikan data, melempar `OperasiGalat(pesan, kode)`, dan tidak pernah mencetak. `cli.py` dan rute web sama-sama hanya membungkus `operasi.*`. Logika baru masuk ke `operasi`/`service`, bukan ke CLI atau rute.
- **`paritas.py`** adalah registri padanan perintah CLI ↔ rute web. `tests/test_paritas.py` gagal bila perintah CLI baru tidak punya entri atau rutenya tidak terdaftar.
- **`jejak.py`** mencatat event JSONL per run ke `data/log/` (live log stderr, `menilai log`, panel log web, stream konsol). Isi laporan, prompt, dan jawaban model tidak pernah boleh masuk log.
- **`jobs.JobManager`** menjalankan pekerjaan panjang web di thread daemon yang dicatat di DB. Job `berjalan` yang yatim ditandai terputus saat server start.
- **`konsol.py`** menyediakan konsol web dengan perintah daftar putih, argumen pydantic `extra="forbid"`, dan pemanggilan fungsi Python langsung. Shell bebas sengaja tidak ada; jangan ditambahkan.
- **`store.py`** membuka koneksi baru per pemanggilan publik (WAL, foreign keys, busy_timeout). `skor_akhir` tidak disimpan, melainkan dihitung saat dibaca. Override skor dan feedback bertahan saat penilaian ulang, tetapi centang "disetujui" dihapus bila skor otomatis berubah (tercatat di `override_log`).
- **`rubrik.py`** berisi model pydantic dan validasi (total 100, bobot butir = bobot bagian, bobot kriteria = 1). **`rubrik_io.py`** menangani simpan dari editor web: validasi dulu, cadangkan ke `rubrics/.riwayat/`, lalu tulis atomik. Editor menolak simpan basi dengan 409.
- **Web (`src/menilai/web/`)**: `app.create_app` (factory dengan dependency injection: store, rubrics, `penilai_factory`, `jam`, `jobs`) memasang router di `routes/`. Template Jinja dan JS vanilla ada di `static/`. Semua aset di-vendor ke `static/vendor/` dan tes memastikan tidak ada aset eksternal.

## Invarian yang harus dijaga

- Kegagalan tidak boleh diam-diam menjadi nol: laporan rusak berstatus `gagal-ingest`, kegagalan `agy` membuat butir `menunggu` (bisa dilanjutkan dengan `--resume`/`--batch`), dan kemiripan hanya memberi flag `mirip-tinggi` tanpa mengubah skor.
- Ekspor: `total` hanya diisi bila laporan lengkap. Jumlah parsial masuk ke `total_sementara`.
- Keamanan web (`web/keamanan.py`, `docs/web-ui.md` § Model keamanan): host allowlist loopback, cek origin pada POST, header `X-Menilai: 1` wajib pada rute yang memulai job, mengubah rubrik/pengaturan, atau melakukan aksi massal. Path folder lokal dan `/dokumen`/`/gambar` dibatasi lewat `resolve()`. Rute baru dengan efek samping harus mengikuti pola ini.
- Privasi: `data/`, `data-jawaban/`, `daftar-modul/`, dan `tests/fixtures/` berisi data mahasiswa dan diabaikan git. Tes memakai PDF buatan `tests/sintetis.py` (`from sintetis import ...`), bukan data asli.

## Dokumen rujukan

- `CONTEXT.md`: istilah baku dan daftar *Avoid*; baca sebelum menulis teks UI, pesan, atau dokumentasi.
- `CODING_STANDARDS.md`: aturan yang ditegakkan saat code-review.
- `README.md`: alur kerja CLI, format `gold.csv`, struktur YAML rubrik, jenis event log.
- `docs/web-ui.md`: tabel paritas, model keamanan, batas Web UI. Panduan per halaman ada di `/panduan` (`web/templates/panduan.html`).
- `docs/superpowers/specs/` dan `docs/superpowers/plans/<tanggal>-<fitur>/NN-*.md`: desain dan tiket (spec 5.x yang dirujuk di docstring). Kotak centang tiket adalah kriteria selesai; urutan ditentukan baris `Blocked by`.
