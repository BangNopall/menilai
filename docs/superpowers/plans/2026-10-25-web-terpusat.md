# MENILAI Web Terpusat Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Setiap task memakai superpowers:test-driven-development: tes ditulis dan terbukti GAGAL sebelum kode produksi.

**Goal:** Semua fitur CLI MENILAI tersedia di Web UI, ditambah konsol live, penampil PDF di samping panel nilai, editor rubrik/kalibrasi/pengaturan, dan tampilan baru yang cepat dipakai meninjau banyak laporan.

**Architecture:** Logika CLI diekstrak ke `operasi.py` yang dipakai CLI dan web (adapter tipis). Proses panjang dijalankan `JobManager` (thread, batal, log JSONL) dan dialirkan lewat SSE ke xterm.js. Web dipecah menjadi router per area; PDF disajikan dengan Range dan dirender pdf.js; rubrik ditulis balik ke YAML dengan validasi dan cadangan.

**Tech Stack:** Python 3.12+, FastAPI 0.162, Starlette 1.10, Jinja2, SQLite, pydantic 2, PyYAML, JS vanila; vendor: pdfjs-dist, xterm.js (+addon-fit), Atkinson Hyperlegible Next, JetBrains Mono.

**Spec:** `docs/superpowers/specs/2026-10-25-web-terpusat-design.md`

## Global Constraints

- Jalankan tes dengan `.venv/bin/python -m pytest -q` (bawaan: `-m 'not agy'`). Suite penuh harus hijau di akhir setiap task; kegagalan yang bukan akibat task dilaporkan dengan nama.
- Server hanya `127.0.0.1`; host allowlist dan `_cek_origin` tetap berlaku untuk semua rute baru.
- Setiap POST yang memulai job wajib header `X-Menilai: 1`, kalau tidak 403.
- Tidak ada aset dari internet saat runtime; semua pustaka di `src/menilai/web/static/vendor/`, dan `pyproject.toml` `package-data` memuatnya (`web/static/**/*`).
- Teks laporan mahasiswa dan jawaban model tidak pernah ditulis ke log.
- Konsol hanya menjalankan perintah daftar putih: `grade`, `doctor`, `export`, `calibrate`, `rubric-check`, `log`. Tidak ada `shell=True`, tidak ada eksekusi string bebas.
- Bahasa antarmuka dan nama identifier Indonesia, mengikuti kode yang ada (`penilai`, `rubrik`, `jejak`, `laporan`).
- Rubrik yang disimpan harus lolos `Rubrik.model_validate` (total 100, bobot kriteria 1.0); jangan melonggarkan validator.
- Aksesibilitas: fokus keyboard terlihat, status memakai simbol + teks (bukan hanya warna), `prefers-reduced-motion` dan `prefers-color-scheme` dihormati.
- Commit kecil per task; tambahkan baris `Co-Authored-By` sesuai konvensi repo.

## Review Focus

Kondisi yang tersirat spec tetapi paling mungkin merusak pengalaman; tiap baris punya tes di task pemilik (ditandai):

1. Path traversal pada `/dokumen/*` dan "folder lokal" batch: `../`, symlink keluar, berkas non-PDF (Task 6, 13).
2. Dua job `grade` pada batch yang sama diluncurkan bersamaan (klik ganda): harus ditolak 409, bukan merusak DB (Task 3, 6).
3. Rubrik diedit saat batch berjalan atau YAML tidak valid disimpan: batch berjalan tidak berubah; YAML tidak valid ditolak tanpa menyentuh berkas (Task 16, 17).
4. Laporan lama tanpa `halaman`, laporan DOCX, dan PDF yang hilang dari disk: penampil menampilkan pesan jelas, tidak 500 (Task 12, 13, 14).
5. Server dimatikan saat job berjalan: job berstatus `terputus` saat start berikutnya dengan perintah lanjut (Task 3).

---

### Task 0: Stabilkan baseline kalibrasi (8 tes merah)

**Files:**
- Modify: `src/menilai/kalibrasi.py`
- Test: `tests/test_kalibrasi.py` (tes yang sudah ada di working tree; jangan diubah)

**Interfaces:**
- Produces: `bandingkan(gold: Path, store: Store, batch_id: int, rubrik: Rubrik) -> Laporan` menerima kolom opsional `total` pada CSV gold (dibandingkan dengan total nilai akhir laporan), dan `Laporan.mae_total` memakainya.

Latar: 8 tes baru di working tree gagal dengan `Kolom butir tidak dikenal di rubrik: total` karena `kalibrasi.py` belum mengenal kolom `total`. Konfirmasi dengan pengguna bahwa kolom `total` memang dimaksud (lihat `gold.csv` dan diff `tests/test_kalibrasi.py`) sebelum mengimplementasikan.

- [ ] **Step 1: Jalankan tes yang ada dan catat 8 kegagalan**

Run: `.venv/bin/python -m pytest tests/test_kalibrasi.py -q`
Expected: 8 failed, semuanya `ValueError: Kolom butir tidak dikenal di rubrik: total` atau selisih `mae_total`.

- [ ] **Step 2: Implementasikan dukungan kolom `total` di `bandingkan`** (baca tes untuk semantik: `total` bukan butir; `inf`/`nan`/bukan angka ditolak dengan `ValueError("Gold tidak valid ...")`).

- [ ] **Step 3: Jalankan suite penuh**

Run: `.venv/bin/python -m pytest -q`
Expected: 0 failed.

- [ ] **Step 4: Commit**

```bash
git add src/menilai/kalibrasi.py tests/test_kalibrasi.py gold.csv
git commit -m "feat(kalibrasi): dukung kolom total pada gold CSV"
```

---

### Task 1: Ekstrak `operasi.py` (CLI dan web memakai fungsi yang sama)

**Files:**
- Create: `src/menilai/operasi.py`
- Modify: `src/menilai/cli.py` (perintah `grade`, `status`, `export`, `calibrate`, `doctor`, `rubric check` jadi adapter tipis)
- Test: `tests/test_operasi.py`, `tests/test_cli.py` (harus tetap hijau tanpa diubah)

**Interfaces:**
- Produces:
  - `class OperasiGalat(Exception)` dengan `.kode: int` (1 atau 2) dan pesan siap tampil.
  - `siapkan_grade(store: Store, rubrics: dict[int, Rubrik], *, folder: Path | None, modul: int, model: str | None, resume: bool, batch: int | None, paksa_modul: bool) -> RencanaGrade` (dataclass: `folder, batch_id, model, paksa_modul`); melempar `OperasiGalat` untuk semua kasus galat yang kini dicetak di `cli.grade` (batch tak ada, modul beda, folder hilang, FOLDER wajib).
  - `jalankan_grade(rencana: RencanaGrade, *, modul: int, store, rubrics, penilai: Penilai, kerja: Path, jobs: int, progress: Callable | None, jejak: Jejak, batal: threading.Event | None = None) -> int` (id batch).
  - `ringkas_status(store: Store) -> list[dict]` (batch + `n_laporan`, `n_perlu`, `bermasalah: list[dict]`).
  - `ekspor_modul(store, modul: int, rubrik: Rubrik, fmt: Literal["csv","xlsx"], out: Path | None, data_dir: Path) -> tuple[Path, int]`.
  - `kalibrasi(gold: Path, store, rubrik, modul: int, batch: int | None) -> tuple[int, Laporan]`.
  - `cek_sistem() -> dict` (`pymupdf`, `agy_terpasang`, `agy_versi`, `login_ok`, `model: list[str]`, `soffice: bool`).

- [ ] **Step 1: Tulis tes gagal** di `tests/test_operasi.py`:
  - `test_siapkan_grade_batch_modul_berbeda_ditolak`: batch milik modul 2, minta modul 1 → `OperasiGalat` dengan `.kode == 1` dan pesan memuat "milik modul 2".
  - `test_siapkan_grade_tanpa_folder_dan_tanpa_batch_kode_2`: `folder=None, batch=None` → `.kode == 2`.
  - `test_siapkan_grade_resume_memakai_model_dan_folder_batch`: batch tersimpan `model="m-x"`, `folder=<tmp>` → `rencana.model == "m-x"`, `rencana.folder == <tmp>`.
  - `test_ringkas_status_menghitung_perlu_dicek`: dua laporan, satu butir `perlu_dicek` → `n_perlu == 1`.
  - `test_cek_sistem_tanpa_agy_tidak_melempar` (monkeypatch `cek_agy`) → kunci `agy_terpasang` False.

- [ ] **Step 2: Jalankan; harus GAGAL (`ModuleNotFoundError: menilai.operasi`)**

Run: `.venv/bin/python -m pytest tests/test_operasi.py -q`

- [ ] **Step 3: Implementasikan `operasi.py`** dengan memindahkan logika (bukan menyalin ulang) dari `cli.py:190-260` dan perintah lain; `cli.py` mengubah `OperasiGalat` menjadi `typer.echo(..., err=True); raise typer.Exit(kode)`.

- [ ] **Step 4: Jalankan tes baru + `tests/test_cli.py` + suite penuh** → semua hijau (perilaku CLI tidak berubah).

- [ ] **Step 5: Commit** `refactor(cli): ekstrak operasi bersama untuk CLI dan web`

---

### Task 2: Pengaturan tersimpan

**Files:**
- Create: `src/menilai/settings.py`
- Test: `tests/test_settings.py`

**Interfaces:**
- Produces: `class Pengaturan(BaseModel)` dengan `model: str = "gemini-3.8-flash-medium"`, `jobs: int = 4 (1..16)`, `timeout: float = 300 (30..1800)`, `tenang: bool = False`. `muat(data_dir: Path) -> Pengaturan` (berkas `data_dir/settings.json`; hilang atau rusak → bawaan, tidak melempar). `simpan(data_dir: Path, p: Pengaturan) -> None` (tulis atomik).

- [ ] **Step 1: Tes gagal**: `test_muat_tanpa_berkas_memberi_bawaan`; `test_simpan_lalu_muat_sama`; `test_berkas_rusak_memberi_bawaan` (isi `{ngawur`); `test_jobs_di_luar_rentang_ditolak` (`Pengaturan(jobs=99)` → `ValidationError`); `test_simpan_atomik_tidak_meninggalkan_tmp` (tidak ada `*.tmp` di folder).
- [ ] **Step 2: Jalankan; harus GAGAL (import error).**
- [ ] **Step 3: Implementasi** `settings.py` (tulis ke `settings.json.tmp` lalu `os.replace`).
- [ ] **Step 4: Jalankan; harus lulus.**
- [ ] **Step 5: Commit** `feat: pengaturan tersimpan di data/settings.json`

---

### Task 3: JobManager dan pembatalan grade

**Files:**
- Create: `src/menilai/jobs.py`
- Modify: `src/menilai/store.py` (tabel `job`), `src/menilai/service.py` (`batal`)
- Test: `tests/test_jobs.py`, `tests/test_service.py` (tambah tes batal)

**Interfaces:**
- Produces:
  - `Store.buat_job(jenis: str, argumen: dict, batch_id: int | None = None) -> int`, `Store.set_job(job_id, status: str, pesan: str | None = None, log_path: str | None = None)`, `Store.daftar_job(batas: int = 50) -> list[dict]`, `Store.get_job(id) -> dict | None`, `Store.tandai_job_terputus() -> int`.
  - `service.grade_folder(..., batal: threading.Event | None = None)`: bila `batal.is_set()`, butir yang belum dimulai dilewati, batch berstatus `dibatalkan` dengan pesan "dibatalkan; lanjutkan dengan --batch ID".
  - `class JobManager(store: Store, log_dir: Path)`: `mulai(jenis: str, argumen: dict, fungsi: Callable[[Jejak, threading.Event], str | None], batch_id: int | None = None) -> int` (melempar `JobBentrok` bila sudah ada job `berjalan` dengan `batch_id` sama), `batalkan(job_id) -> bool`, `daftar() -> list[dict]`, `log_path(job_id) -> Path | None`.

- [ ] **Step 1: Tes gagal**:
  - `test_mulai_job_mencatat_selesai`: fungsi mengembalikan "ok" → `get_job` status `selesai`, pesan "ok".
  - `test_fungsi_melempar_menjadi_gagal`: status `gagal`, pesan = isi exception, thread tidak mati.
  - `test_job_ganda_pada_batch_sama_ditolak`: fungsi menunggu `Event`; panggilan kedua dengan `batch_id` sama → `JobBentrok`.
  - `test_batalkan_men-set_event_dan_status_dibatalkan`.
  - `test_tandai_job_terputus_saat_start`: baris `berjalan` dari proses lama → `terputus`.
  - `test_grade_folder_batal_menghentikan_butir_baru` (di `test_service.py`): `batal` sudah di-set sebelum mulai → tidak ada panggilan `penilai.nilai`, `get_batch(...).status == "dibatalkan"`.
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi** `jobs.py` (thread daemon per job, `Jejak(log_dir, ...)` per job; log job non-grade ke `job-<id>.jsonl`), tabel `job` dengan migrasi `CREATE TABLE IF NOT EXISTS`, dan pengecekan `batal` di `grade_folder` sebelum submit tiap butir dan di awal `kerjakan`.
- [ ] **Step 4: Jalankan tes baru dan suite penuh.**
- [ ] **Step 5: Commit** `feat(jobs): JobManager, tabel job, pembatalan grade`

---

### Task 4: Pecah `web/__init__.py` menjadi router (refactor tanpa perilaku baru)

**Files:**
- Create: `src/menilai/web/app.py`, `src/menilai/web/routes/{__init__,batch,laporan,rubrik}.py`, `src/menilai/web/keamanan.py` (`_host_ok`, `_cek_origin`, `_nama_aman`, `wajib_header`)
- Modify: `src/menilai/web/__init__.py` (hanya re-ekspor `create_app`, `uvicorn_args`, `perintah_lanjut`, `PENJELASAN_FLAG`, `perlu_dicek`)
- Test: `tests/test_web.py`, `tests/test_web_ui.py` (tidak diubah, harus tetap hijau), `tests/test_keamanan.py`

**Interfaces:**
- Produces: `wajib_header(request: Request) -> None` (dependency; 403 bila `X-Menilai` tidak ada pada metode non-GET yang memulai job). `create_app(store, rubrics, kerja, penilai_factory, log_dir=None, daftar_model=None, jam=time.monotonic, jobs: JobManager | None = None) -> FastAPI` tetap kompatibel dengan pemanggil lama.

- [ ] **Step 1: Tes gagal** `tests/test_keamanan.py`: `test_post_job_tanpa_header_403`, `test_post_job_dengan_header_lolos_cek_header`, `test_host_bukan_loopback_400`, `test_origin_lintas_situs_403` (perilaku lama dipertahankan).
- [ ] **Step 2: Jalankan; header test GAGAL, sisanya lulus (karakterisasi).**
- [ ] **Step 3: Pindahkan kode** per area ke router (`APIRouter`), tanpa mengubah rute atau markup; `create_app` menyusun middleware dan memasang router. Router menerima dependensi lewat `app.state` (store, rubrics, kerja, jobs).
- [ ] **Step 4: Suite penuh hijau** (`tests/test_web.py` dan `tests/test_web_ui.py` utuh adalah bukti tidak ada regresi).
- [ ] **Step 5: Commit** `refactor(web): pecah rute menjadi router per area`

---

### Task 5: Shell dan token desain

**Files:**
- Create: `src/menilai/web/static/vendor/fonts/*.woff2` (Atkinson Hyperlegible Next, JetBrains Mono; lisensi OFL disimpan di `static/vendor/fonts/LICENSE.txt`), `src/menilai/web/static/tokens.css`
- Modify: `src/menilai/web/templates/base.html`, `src/menilai/web/static/style.css`, `pyproject.toml` (`package-data` memuat `web/static/**/*`)
- Test: `tests/test_web_ui.py` (tambah)

**Interfaces:**
- Produces: landmark `<nav aria-label="Menu utama">` vertikal dengan tautan `Batch`, `Tinjau`, `Rubrik`, `Kalibrasi`, `Sistem`, `Pengaturan` (`aria-current="page"` pada aktif); `<aside id="laci-konsol" hidden>` slot untuk Task 8; blok Jinja `{% block ruang_kerja %}`; token CSS (`--kertas`, `--tinta`, `--garis`, `--pensil`, `--koreksi`, `--galat`, `--lulus`) di `:root` dengan override gelap lewat `@media (prefers-color-scheme: dark)`.

- [ ] **Step 1: Tes gagal**: `test_nav_memuat_enam_menu` (GET `/` → keenam label + `href`), `test_menu_aktif_ditandai`, `test_tokens_css_terlayani` (`/static/tokens.css` 200 memuat `--pensil`), `test_font_vendor_terlayani` (`/static/vendor/fonts/` berkas pertama 200), `test_tidak_ada_url_eksternal` (tidak ada `http://` atau `https://` di `base.html`, `style.css`, `tokens.css` kecuali di komentar lisensi).
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi** shell (nav kiri, area kerja, slot laci) mengikuti §7 spec; menu yang belum punya halaman mengarah ke rute yang dibuat task berikutnya (sementara 404 disembunyikan lewat flag `fitur_aktif` di konteks template sampai task itu selesai).
- [ ] **Step 4: Verifikasi visual di browser pane** (`mcp__Claude_Browser__*`): terang dan gelap, lebar 1280 dan 390, fokus keyboard terlihat, kontras teks ≥ 4.5:1 (periksa dengan `javascript_tool` menghitung rasio token). Catat tangkapan layar di PR.
- [ ] **Step 5: Suite penuh hijau; commit** `feat(ui): shell baru dan token desain`

---

### Task 6: Siklus batch di web (paritas `grade`, `--resume`, `--batch`)

**Files:**
- Create: `src/menilai/web/routes/batch_aksi.py`
- Modify: `src/menilai/web/templates/batch.html`, `tabel.html`, `src/menilai/store.py` (`hapus_batch`)
- Test: `tests/test_web_batch_aksi.py`

**Interfaces:**
- Consumes: `operasi.siapkan_grade/jalankan_grade` (Task 1), `JobManager` (Task 3), `Pengaturan` (Task 2), `wajib_header` (Task 4).
- Produces: rute `POST /batch` (sudah ada, menerima juga `folder_lokal: str`, `timeout: float`, `tenang`), `POST /batch/{id}/lanjut`, `POST /batch/{id}/batal`, `POST /batch/{id}/nilai-ulang-menunggu`, `POST /batch/{id}/hapus` (konfirmasi: field `konfirmasi=HAPUS`), `Store.hapus_batch(batch_id) -> None` (hapus laporan, butir, jawaban, override_log terkait; berkas di `uploads/` dihapus hanya bila di bawah `data/uploads`).

- [ ] **Step 1: Tes gagal**:
  - `test_folder_lokal_valid_membuat_batch` (folder tmp berisi PDF sintetis dari `tests/sintetis.py`) → 303 ke `/batch/{id}`.
  - `test_folder_lokal_tidak_ada_400_pesan_di_form`.
  - `test_folder_lokal_symlink_ke_luar_ditolak` dan `test_folder_dengan_dotdot_dinormalisasi_lalu_dicek` (Review Focus 1).
  - `test_lanjut_batch_menjalankan_job_dengan_model_batch`.
  - `test_dua_lanjut_beruntun_409` (Review Focus 2).
  - `test_batal_mengubah_status_dibatalkan`.
  - `test_hapus_tanpa_konfirmasi_400`; `test_hapus_membersihkan_laporan_dan_butir`.
  - `test_aksi_tanpa_header_x_menilai_403`.
- [ ] **Step 2: Jalankan; harus GAGAL (404 rute).**
- [ ] **Step 3: Implementasi** rute dan form (tab "Unggah" / "Folder di komputer ini", opsi lanjutan: timeout, jobs, paksa-modul, tenang; nilai awal dari `Pengaturan`). Tombol "Batalkan" dan "Lanjutkan" di halaman batch sesuai status.
- [ ] **Step 4: Suite penuh hijau; verifikasi manual** di browser: buat batch dari `sampel5/` dengan `FakePenilai`/model tes, batalkan, lanjutkan.
- [ ] **Step 5: Commit** `feat(web): folder lokal, lanjutkan, batalkan, hapus batch`

---

### Task 7: Backend konsol (SSE dan peluncur perintah)

**Files:**
- Create: `src/menilai/web/routes/konsol.py`, `src/menilai/konsol.py` (daftar putih)
- Test: `tests/test_konsol.py`

**Interfaces:**
- Produces:
  - `konsol.PERINTAH: dict[str, type[BaseModel]]` (kunci `grade|doctor|export|calibrate|rubric-check|log`, model argumen pydantic dengan `extra="forbid"`).
  - `konsol.siapkan(nama: str, argumen: dict) -> tuple[str, Callable[[Jejak, threading.Event], str | None]]` (validasi; melempar `ValueError`).
  - Rute: `POST /api/konsol/jalankan` body JSON `{"perintah": str, "argumen": {...}}` → `{"job_id": int}`; `GET /api/konsol/job` → daftar; `GET /api/konsol/job/{id}/stream` → SSE (`text/event-stream`), tiap event `data: {json baris ber-ANSI}`, event penutup `event: selesai`; `POST /api/konsol/job/{id}/batal`.
  - Fungsi murni `ke_ansi(event: dict) -> str` (warna: info abu, warn kuning, error merah) memakai `jejak.format_baris`.

- [ ] **Step 1: Tes gagal**:
  - `test_perintah_di_luar_daftar_putih_400` (`{"perintah": "rm", ...}`).
  - `test_argumen_ekstra_ditolak` (`{"perintah":"doctor","argumen":{"x":1}}` → 422/400).
  - `test_tanpa_header_403`.
  - `test_doctor_job_selesai_dan_stream_berakhir_selesai` (monkeypatch `cek_agy`; baca stream sampai `event: selesai`).
  - `test_stream_job_tidak_ada_404`.
  - `test_ke_ansi_error_berwarna_merah` (`"\x1b[31m"` ada) dan `test_ke_ansi_tidak_memuat_teks_laporan` (event dengan kolom `teks` tidak muncul).
  - `test_tidak_memakai_shell` (patch `subprocess.run/Popen` agar gagal bila dipanggil; menjalankan `doctor`/`rubric-check` tetap sukses).
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi.** Stream memakai `jejak.ikuti_log` pada `JobManager.log_path(id)`; thread-aman, menutup bila klien putus (`request.is_disconnected()`). Gunakan `StreamingResponse(media_type="text/event-stream")` seperti `/progress` yang ada (kompatibel; `fastapi.sse.EventSourceResponse` opsional).
- [ ] **Step 4: Suite penuh hijau.**
- [ ] **Step 5: Commit** `feat(konsol): peluncur perintah daftar putih dan stream SSE`

---

### Task 8: Konsol di UI (xterm.js)

**Files:**
- Create: `src/menilai/web/static/vendor/xterm/{xterm.js,xterm.css,addon-fit.js}`, `src/menilai/web/static/konsol.js`, `src/menilai/web/templates/konsol.html`, `src/menilai/web/templates/_laci.html`
- Modify: `base.html` (sertakan `_laci.html`), `routes/konsol.py` (`GET /konsol` halaman penuh)
- Test: `tests/test_web_ui.py` (tambah)

**Interfaces:**
- Consumes: rute Task 7.
- Produces: laci `#laci-konsol` di semua halaman (pintasan `` ` ``), kontrak markup `data-konsol-perintah` pada tombol "Jalankan" dan `data-job-id` pada baris riwayat; `konsol.js` mengekspos `window.Konsol.buka(jobId)`.

- [ ] **Step 1: Tes gagal**: `test_halaman_konsol_memuat_xterm_vendor` (`/konsol` 200, memuat `/static/vendor/xterm/xterm.js`), `test_laci_ada_di_halaman_batch` (`id="laci-konsol"`), `test_vendor_xterm_terlayani`, `test_form_jalankan_memuat_hanya_perintah_daftar_putih` (opsi `<select>` = kunci `PERINTAH`).
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi.** Vendor: ambil `@xterm/xterm` dan `@xterm/addon-fit` versi tetap (>= 2 minggu, mis. via `npm pack`; **minta persetujuan pengguna sebelum mengunduh**, nama berkas dan sumber disebut); `Terminal({scrollback: 5000, convertEol: true, disableStdin: true, fontFamily: "JetBrains Mono"})`, `FitAddon` pada resize; `EventSource` ke stream; tombol Batalkan; riwayat job di kiri.
- [ ] **Step 4: Verifikasi di browser pane**: jalankan `doctor` dari halaman Konsol, lihat output berwarna mengalir, laci terbuka/tutup dengan `` ` ``, resize jendela, tidak ada error konsol (`read_console_messages`).
- [ ] **Step 5: Suite penuh hijau; commit** `feat(ui): konsol live xterm.js dan laci konsol`

---

### Task 9: Sistem (doctor, rubric check) dan beranda status

**Files:**
- Create: `src/menilai/web/routes/sistem.py`, `templates/sistem.html`
- Modify: `routes/batch.py` (`/` memakai `operasi.ringkas_status`), `templates/batch.html`
- Test: `tests/test_web_sistem.py`

**Interfaces:**
- Consumes: `operasi.cek_sistem`, `operasi.cek_rubrik(rubrics) -> list[dict]` (per modul: `modul, judul, sumber_bobot, bagian: [...], total`), `operasi.ringkas_status`.
- Produces: `GET /sistem` (kartu: agy terpasang/login/model, PyMuPDF, LibreOffice, folder data, versi); `POST /sistem/segarkan` (hapus cache daftar model); beranda menampilkan per batch: jumlah laporan, perlu dicek, laporan bermasalah, status job.

- [ ] **Step 1: Tes gagal**: `test_sistem_menampilkan_status_agy` (monkeypatch `cek_sistem`: login_ok False → teks "belum login" + petunjuk), `test_sistem_agy_tidak_terpasang_tidak_500`, `test_beranda_menampilkan_jumlah_perlu_dicek_per_batch`, `test_beranda_tanpa_batch_menampilkan_ajakan_membuat`.
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi.**
- [ ] **Step 4: Suite penuh hijau; commit** `feat(web): halaman Sistem dan beranda status`

---

### Task 10: Kalibrasi di web

**Files:**
- Create: `src/menilai/web/routes/kalibrasi.py`, `templates/kalibrasi.html`
- Test: `tests/test_web_kalibrasi.py`

**Interfaces:**
- Consumes: `operasi.kalibrasi` (Task 1), `rubrik_io.simpan_rubrik` (Task 16, untuk "Terapkan"; tombol dinonaktifkan sampai Task 16 selesai, lalu diaktifkan di Task 17).
- Produces: `GET /kalibrasi`, `POST /kalibrasi` (multipart: `gold`, `modul`, `batch` opsional) → halaman hasil: tabel `butir, MAE, bobot, bermasalah`, `MAE total`, daftar NIM/butir yang tidak cocok, saran ambang confidence.

- [ ] **Step 1: Tes gagal**: `test_kalibrasi_unggah_gold_menampilkan_mae` (gold dari `tests/test_kalibrasi.py` fixture), `test_kalibrasi_tanpa_batch_untuk_modul_pesan_jelas`, `test_gold_tidak_valid_menampilkan_galat_di_form_bukan_500`, `test_butir_bermasalah_ditandai_dengan_teks_bukan_hanya_warna`.
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi** (batas ukuran unggahan 2 MB, hanya `.csv`).
- [ ] **Step 4: Suite penuh hijau; commit** `feat(web): halaman kalibrasi`

---

### Task 11: Ekspor per modul

**Files:**
- Modify: `routes/batch.py`, `templates/batch.html`
- Test: `tests/test_web.py` (tambah)

**Interfaces:**
- Consumes: `operasi.ekspor_modul`.
- Produces: `GET /ekspor/modul/{modul}.{csv|xlsx}` (batch terakhir modul; 404 jika belum ada), header unduhan `modul{N}.csv`.

- [ ] **Step 1: Tes gagal**: `test_ekspor_modul_csv_mengunduh_baris_batch_terakhir`, `test_ekspor_modul_tanpa_batch_404`, `test_ekspor_format_tidak_dikenal_404`.
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi; Step 4: suite hijau; Step 5: commit** `feat(web): ekspor per modul`

---

### Task 12: Simpan nomor halaman jawaban

**Files:**
- Modify: `src/menilai/store.py`, `src/menilai/sectioner.py`, `src/menilai/service.py`
- Test: `tests/test_store.py`, `tests/test_sectioner.py`, `tests/test_service.py`

**Interfaces:**
- Produces: `JawabanButir.halaman: int | None = None` (halaman blok teks/gambar pertama pada butir); `Store.simpan_jawaban(laporan_id, butir_id, teks, gambar, terpetakan, halaman: int | None = None)`; `Store.jawaban_laporan(...)[butir_id]["halaman"]`. Migrasi: kolom `halaman INTEGER` ditambahkan ke tabel `jawaban` bila belum ada (data lama bernilai NULL).

- [ ] **Step 1: Tes gagal**: `test_jawaban_menyimpan_halaman`; `test_migrasi_menambah_kolom_halaman_pada_db_lama` (buat DB dengan skema lama via SQL, buka `Store`, kolom ada, baris lama `halaman is None`); `test_sectioner_mengisi_halaman_dari_blok_pertama` (dokumen sintetis dengan jawaban di hal. 3); `test_service_meneruskan_halaman_ke_store`.
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi.**
- [ ] **Step 4: Suite penuh hijau; commit** `feat(store): simpan halaman jawaban`

---

### Task 13: Penyaji PDF yang aman

**Files:**
- Create: `src/menilai/dokumen.py`, `src/menilai/web/routes/dokumen.py`
- Test: `tests/test_dokumen.py`

**Interfaces:**
- Produces: `berkas_pdf(laporan: dict, batch: dict, kerja: Path) -> Path | None` (PDF asli di `batch["folder"]/laporan["file"]`; untuk `.docx`, hasil konversi terbaru di `kerja/docx-*` yang cocok; `None` bila tidak ada, bila `resolve()` keluar dari `batch.folder` / `kerja`, atau bukan `.pdf`). Rute `GET /dokumen/{laporan_id}.pdf` (200 `application/pdf` dengan `Accept-Ranges: bytes`, 404 dengan JSON `{"alasan": "..."}`).

- [ ] **Step 1: Tes gagal**:
  - `test_pdf_asli_terlayani_dengan_range` (`Range: bytes=0-99` → 206, panjang 100).
  - `test_laporan_docx_memakai_hasil_konversi`.
  - `test_file_pdf_hilang_404_alasan_jelas` (Review Focus 4).
  - `test_nama_file_dengan_dotdot_tidak_keluar_folder` dan `test_symlink_keluar_folder_ditolak` (Review Focus 1).
  - `test_bukan_pdf_ditolak` (laporan.file berakhiran `.png`).
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi; Step 4: suite hijau; Step 5: commit** `feat(web): penyaji PDF laporan dengan Range`

---

### Task 14: Ruang kerja tinjau dengan penampil PDF

**Files:**
- Create: `static/vendor/pdfjs/{pdf.min.mjs,pdf.worker.min.mjs}`, `static/penampil.js`
- Modify: `templates/detail.html`, `routes/laporan.py` (konteks: `halaman` tiap butir, `pdf_url`, `pdf_ada: bool`), `static/app.js` (pintasan), `style.css`
- Test: `tests/test_web_ui.py`, `tests/test_web.py`

**Interfaces:**
- Consumes: `/dokumen/{id}.pdf` (Task 13), `jawaban.halaman` (Task 12).
- Produces: markup kontrak: `#penampil-pdf[data-src][data-halaman-awal]`, tiap butir `section.butir[data-halaman]`, tiap bukti `li[data-kutipan]`; `window.Penampil.lompat(halaman: number)` dan `.sorot(kutipan: string)`; layout dua panel dengan pembagi yang bisa digeser (`role="separator"`, panah kiri/kanan mengubah lebar).

- [ ] **Step 1: Tes gagal**:
  - `test_detail_memuat_penampil_dengan_src_dokumen` (`data-src="/dokumen/{id}.pdf"`).
  - `test_butir_membawa_data_halaman` (jawaban halaman 3 → `data-halaman="3"`).
  - `test_laporan_lama_tanpa_halaman_tidak_500_dan_ada_catatan` (Review Focus 4: teks "nilai ulang untuk tautan halaman").
  - `test_pdf_hilang_menampilkan_pesan_bukan_penampil_kosong`.
  - `test_bukti_memuat_data_kutipan_ter-escape` (kutipan berisi `<script>` ter-escape).
  - `test_vendor_pdfjs_terlayani_dengan_tipe_javascript` (`.mjs` → `text/javascript`).
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi.** Vendor `pdfjs-dist` versi tetap (minta persetujuan pengguna untuk unduhan); `GlobalWorkerOptions.workerSrc` ke berkas worker lokal; render halaman ke `<canvas>` + lapisan teks (`TextLayer`) untuk pencarian/penyorotan; muat malas (hanya halaman terlihat); zoom (`+`/`-`/lebar halaman), kotak cari, klik butir/bukti memanggil `lompat`/`sorot`. Skor besar sebagai coretan margin sesuai §7.
- [ ] **Step 4: Verifikasi di browser pane** dengan laporan dari `sampel5/`: PDF tampil, klik butir melompat ke halaman benar, bukti tersorot, pembagi bisa digeser dengan keyboard, tidak ada error konsol, kinerja: 17 halaman tidak memblokir input.
- [ ] **Step 5: Suite penuh hijau; commit** `feat(ui): ruang kerja tinjau dengan penampil PDF`

---

### Task 15: Antrean tinjau (padanan `menilai review`)

**Files:**
- Create: `routes/tinjau.py`, `templates/tinjau.html`
- Modify: `static/app.js`
- Test: `tests/test_web_tinjau.py`

**Interfaces:**
- Consumes: `operasi.antrean_tinjau(store, rubrik, batch_id) -> list[dict]`, `Store.set_override`.
- Produces: `GET /tinjau/{batch_id}?i=N` (satu butir per layar bersama PDF pada halaman jawaban), `POST /tinjau/{batch_id}/{laporan_id}/{butir_id}` dengan `aksi=terima|override|lewati` (+`skor`), redirect ke butir berikutnya; `GET /tinjau` memilih batch terakhir yang punya antrean.

- [ ] **Step 1: Tes gagal**: `test_antrean_menampilkan_butir_pertama_dan_hitungan` ("1/3"), `test_terima_menyetujui_skor_otomatis_dan_maju`, `test_terima_butir_tanpa_skor_ditolak_400` (padanan CLI: "Butir belum bernilai"), `test_override_di_luar_rentang_400` (0..bobot), `test_lewati_tidak_mengubah_data`, `test_antrean_kosong_menampilkan_selesai`.
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi** (pintasan: Enter terima, angka+Enter override, `s` lewati, `q` keluar ke tabel).
- [ ] **Step 4: Suite penuh hijau; commit** `feat(web): antrean tinjau butir`

---

### Task 16: Penulisan rubrik yang aman dan kunci cache per modul

**Files:**
- Create: `src/menilai/rubrik_io.py`
- Modify: `src/menilai/cli.py` (`serve`: kunci cache per modul), `src/menilai/penilai.py` jika perlu agar `CachedPenilai` menerima peta versi per modul
- Test: `tests/test_rubrik_io.py`, `tests/test_penilai.py`

**Interfaces:**
- Produces:
  - `muat_mentah(path: Path) -> dict`.
  - `simpan_rubrik(dir: Path, data: dict) -> Rubrik`: validasi `Rubrik.model_validate`; gagal → `RubrikTidakValid` dan berkas **tidak disentuh**; sukses → salin berkas lama ke `dir/.riwayat/modulNN-YYYYmmdd-HHMMSS.yaml`, tulis atomik (`.tmp` + `os.replace`), kembalikan `Rubrik`.
  - `yaml_dari_rubrik(r: Rubrik) -> str`.
  - `CachedPenilai(..., rubrik_versi: str | Callable[[int], str])` — kunci cache memakai versi rubrik modul butir tersebut.

- [ ] **Step 1: Tes gagal**:
  - `test_simpan_rubrik_valid_menulis_dan_membuat_cadangan`.
  - `test_simpan_rubrik_total_bukan_100_ditolak_berkas_tidak_berubah` (bandingkan hash berkas, Review Focus 3).
  - `test_simpan_rubrik_bobot_kriteria_tidak_1_ditolak`.
  - `test_simpan_atomik_gagal_di_tengah_tidak_merusak` (monkeypatch `os.replace` melempar → berkas asli utuh).
  - `test_komentar_yaml_tidak_hilang_diganti_catatan_riwayat` (komentar tidak dipertahankan: tes mendokumentasikan bahwa cadangan menyimpan versi berkomentar).
  - `test_ubah_satu_modul_tidak_mengubah_kunci_cache_modul_lain` (`kunci_cache` modul 2 sama sebelum/sesudah edit modul 1).
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi.**
- [ ] **Step 4: Suite penuh hijau (termasuk `tests/test_rubrik_semua.py`); commit** `feat(rubrik): penulisan aman dengan cadangan; cache per modul`

---

### Task 17: Editor rubrik di web

**Files:**
- Create: `routes/rubrik_edit.py`, `templates/rubrik_edit.html`, `static/rubrik.js`
- Modify: `templates/rubrik.html`, `routes/rubrik.py`, `templates/kalibrasi.html` (aktifkan "Terapkan saran ambang")
- Test: `tests/test_web_rubrik.py`

**Interfaces:**
- Consumes: `rubrik_io` (Task 16), `app.state.rubrics` (diganti atomik setelah simpan).
- Produces: `GET /rubrik/{modul}/ubah` (tab **Formulir**: bobot bagian/butir, kriteria, kata kunci; tab **YAML**: isi mentah), `POST /api/rubrik/{modul}/validasi` (JSON `{ok: bool, galat: [str], total: float}`), `POST /rubrik/{modul}` (simpan), `POST /rubrik/baru` (modul baru dari salinan modul lain), `POST /kalibrasi/terapkan` (`modul`, `ambang_confidence` → simpan).

- [ ] **Step 1: Tes gagal**:
  - `test_validasi_langsung_melaporkan_total_dan_galat` (total 90 → `ok False`, galat memuat "total bobot 90").
  - `test_simpan_valid_memperbarui_rubrics_di_memori_dan_cadangan`.
  - `test_simpan_tidak_valid_400_dan_form_mempertahankan_isian`.
  - `test_batch_berjalan_tetap_memakai_rubrik_lama` (Review Focus 3: job dimulai, rubrik diedit, penilai job masih melihat `versi()` lama).
  - `test_edit_menandai_sumber_bobot_rapat_atau_default_sesuai_pilihan_dan_badge_tampil`.
  - `test_modul_baru_dari_salinan_butuh_nomor_unik` (nomor sudah ada → 400).
  - `test_terapkan_saran_ambang_mengubah_hanya_ambang`.
- [ ] **Step 2: Jalankan; harus GAGAL.**
- [ ] **Step 3: Implementasi.** Validasi langsung dengan debounce 300 ms memanggil rute validasi; total bagian dan total 100 tampil real-time dengan teks (bukan hanya warna); peringatan "perubahan berlaku untuk batch berikutnya".
- [ ] **Step 4: Verifikasi di browser pane**: ubah bobot hingga total ≠ 100 (tombol Simpan nonaktif + pesan), perbaiki, simpan, cek berkas di `rubrics/` dan cadangan di `.riwayat/`.
- [ ] **Step 5: Suite penuh hijau; commit** `feat(web): editor rubrik dengan validasi langsung`

---

### Task 18: Setujui massal dan riwayat perubahan butir

**Files:**
- Modify: `src/menilai/store.py`, `routes/laporan.py`, `routes/batch.py`, `templates/detail.html`, `templates/tabel.html`
- Test: `tests/test_store.py`, `tests/test_web.py`

**Interfaces:**
- Produces: `Store.setujui_massal(batch_id: int, ambang: float, laporan_id: int | None = None, hanya_hitung: bool = False) -> int` (jumlah butir; hanya butir `perlu_dicek` ber-`skor_akhir` dengan `confidence >= ambang`, tanpa flag `mirip-tinggi`/`placeholder`/`konflik-heuristik`, mencatat ke `override_log` dengan `catatan="setujui-massal"`); `Store.riwayat_butir(laporan_id, butir_id) -> list[dict]`; `Store.urungkan(laporan_id, butir_id) -> bool` (kembalikan ke keadaan sebelum entri terakhir).
- Rute: `POST /batch/{id}/setujui-massal` (`ambang`, `pratinjau=1` → JSON `{jumlah}`), `GET /laporan/{id}/butir/{b}/riwayat`, `POST /laporan/{id}/butir/{b}/urungkan`.

- [ ] **Step 1: Tes gagal**: `test_setujui_massal_hanya_di_atas_ambang`, `test_setujui_massal_melewati_butir_berflag_mirip`, `test_pratinjau_tidak_mengubah_data`, `test_setujui_massal_tercatat_di_riwayat`, `test_urungkan_mengembalikan_skor_override_sebelumnya`, `test_urungkan_tanpa_riwayat_false`.
- [ ] **Step 2: Jalankan; harus GAGAL. Step 3: Implementasi** (dialog konfirmasi menampilkan jumlah dari pratinjau). **Step 4: suite hijau; Step 5: commit** `feat(tinjau): setujui massal, riwayat, urungkan`

---

### Task 19: Bandingkan berdampingan dan palet perintah

**Files:**
- Create: `routes/bandingkan.py`, `templates/bandingkan.html`, `static/palet.js`, `routes/cari.py`
- Modify: `heuristik.py`/`service.py` hanya bila perlu menyimpan pasangan paling mirip (`butir_nilai.flag` sudah memuat `mirip-tinggi`; pasangan disimpan sebagai kolom `mirip_dengan` TEXT)
- Test: `tests/test_web_bandingkan.py`

**Interfaces:**
- Produces: `GET /bandingkan/{laporan_id}/{butir_id}` (jawaban teks dua laporan berdampingan + dua penampil PDF pada halamannya); `GET /api/cari?q=` → `[{jenis: "laporan"|"butir"|"modul"|"aksi", label, href}]` maks 20 (cocok NIM, nama, file, id butir, nama halaman); palet `Cmd/Ctrl+K` memakai rute ini.

- [ ] **Step 1: Tes gagal**: `test_bandingkan_menampilkan_dua_jawaban`, `test_bandingkan_tanpa_pasangan_pesan_jelas`, `test_cari_nim_parsial`, `test_cari_membatasi_20_hasil`, `test_cari_query_kosong_mengembalikan_aksi_umum`, `test_cari_tidak_menyertakan_isi_jawaban` (privasi/ukuran).
- [ ] **Step 2: Jalankan; harus GAGAL. Step 3: Implementasi. Step 4: suite hijau + verifikasi browser (buka palet, ketik NIM, Enter). Step 5: commit** `feat(ui): bandingkan berdampingan dan palet perintah`

---

### Task 20: Penjaga paritas dan dokumentasi

**Files:**
- Create: `tests/test_paritas.py`, `src/menilai/paritas.py`
- Modify: `README.md` (bagian "Web UI terpusat", ukuran vendor, pintasan, keamanan konsol), `docs/superpowers/specs/2026-10-24-menilai-design.md` (catatan: bobot kini boleh diubah dari web)

**Interfaces:**
- Produces: `paritas.PETA: dict[str, str]` (nama perintah CLI → rute web utama). Tes memuat `menilai.cli.app`, mengambil seluruh perintah (termasuk `rubric check`), dan memastikan tiap perintah punya entri `PETA` dan rutenya terdaftar di aplikasi.

- [ ] **Step 1: Tes gagal**: `test_setiap_perintah_cli_punya_padanan_web`, `test_rute_padanan_terdaftar` (`GET`/`POST` ada di `app.routes`), `test_perintah_baru_tanpa_entri_menggagalkan` (tambahkan perintah dummy ke salinan Typer app → gagal).
- [ ] **Step 2: Jalankan; harus GAGAL. Step 3: Implementasi + dokumentasi.**
- [ ] **Step 4: Suite penuh hijau; jalankan alur akhir di browser**: batch baru dari folder → konsol mengalir → tinjau dengan PDF → edit rubrik → kalibrasi → ekspor. Catat hasil per langkah.
- [ ] **Step 5: Commit** `test: penjaga paritas CLI dan web; dokumentasi`

---

## Self-Review

- **Cakupan spec:** §3 paritas → Task 1, 6, 9, 10, 11, 15, 17, 20; §5 konsol → 7, 8; §6 PDF → 12, 13, 14; rubrik/pengaturan → 2, 16, 17; desain → 5; inovasi §8 → 14 (sorot bukti), 18, 19; baseline → 0.
- **Tanda tangan konsisten:** `JobManager.mulai(jenis, argumen, fungsi, batch_id)` dipakai Task 6 dan 7; `operasi.*` dipakai Task 6, 9, 10, 11, 15; `rubrik_io.simpan_rubrik` dipakai Task 10 (tombol terapkan) dan 17.
- **Ketergantungan:** 0 → 1 → (2, 3) → 4 → 5 → 6 → 7 → 8 → 9 → 10 → 11 → 12 → 13 → 14 → 15 → 16 → 17 → 18 → 19 → 20. Task 12–14 (PDF) dan 16–17 (rubrik) tidak saling bergantung, boleh paralel setelah Task 4 bila memakai worktree terpisah.
- **Proporsi:** tidak ada badan fungsi; hanya tanda tangan, nama tes, dan nilai yang ditentukan spec.
- **Hal yang sengaja belum diputuskan (butuh jawaban pengguna):** lihat pesan pengantar review.
