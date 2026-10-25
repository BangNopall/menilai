# Log agy untuk Troubleshooting dan Redesain UI Web — Rencana Implementasi

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Semua task wajib mengikuti superpowers:test-driven-development (tes gagal dulu, baru kode). Task 7-9 juga wajib memuat frontend-design:frontend-design.

**Goal:** Setiap proses yang memanggil `agy` meninggalkan jejak terstruktur yang bisa dibaca saat `menilai grade` berjalan dan sesudahnya, dan Web UI menjadi lebih ramah dipakai asisten saat mengunggah, memantau, dan meninjau nilai.

**Architecture:** Satu modul baru `jejak.py` menjadi satu-satunya pintu pencatatan (event dict → JSONL di `data/log/` + callback tampilan untuk CLI/Web). `AgyPenilai`, `CachedPenilai`, dan `grade_folder` menerima objek `Jejak` opsional (default tanpa-aksi, sehingga semua tes lama tetap hijau). UI dibangun ulang di atas token CSS baru tanpa menambah dependensi JS/CDN (spek: tanpa aset eksternal).

**Tech Stack:** Python 3.12, Typer, FastAPI + Jinja2, JS vanila, pytest + httpx (TestClient).

**Spec:** Permintaan pengguna 2026-10-25 (bagian Analisis di bawah) dan `docs/superpowers/specs/2026-10-24-menilai-design.md` (batasan: hanya 127.0.0.1, tanpa aset eksternal, tes otomatis tidak memanggil `agy` sungguhan).

## Analisis Masalah

**Log agy.** Kondisi sekarang, dari kode:
- `AgyPenilai._satu_panggilan` ([agy_runner.py](../../../src/menilai/agy_runner.py)) tidak mencatat apa pun: argv, durasi, exit code, jumlah retry, dan stderr hilang. Stderr dipotong 400 karakter dan hanya muncul bila seluruh retry habis.
- `grade_folder` ([service.py](../../../src/menilai/service.py)) menelan kegagalan per butir menjadi `bukti = ["error: <200 karakter>"]`; error segmentasi dipotong 100-150 karakter. Asisten tidak bisa membedakan timeout, kuota habis, skema tidak valid, atau login kedaluwarsa.
- `CachedPenilai` tidak menandai cache hit/miss, jadi sulit tahu apakah `agy` benar-benar dipanggil ulang.
- CLI hanya mencetak `\r{done}/{total} butir`. Tahap ingest/segmentasi tidak terlihat, dan Web UI tidak punya akses ke detail error sama sekali.

**Solusi:** event terstruktur (satu baris JSON per kejadian) yang selalu ditulis ke berkas, ditampilkan ringkas ke terminal dengan `-v`, diringkas di akhir proses, dan dibaca ulang lewat `menilai log` serta panel di halaman batch. Selama `menilai grade` berjalan, event ditampilkan **langsung (live)** di terminal, termasuk detak "masih menunggu agy" untuk panggilan lambat, dan bisa dipantau dari terminal lain dengan `menilai log --follow`. Prompt dan teks jawaban mahasiswa **tidak** masuk log (privasi, ukuran); yang masuk: id butir, nama berkas, model, argv tanpa prompt, durasi, exit code, token, ekor stderr (maks 2000 karakter).

**UI/UX.** Masalah yang terlihat di `templates/` dan `style.css`:
- Model diisi teks bebas; asisten harus tahu nama persisnya dari `menilai doctor`.
- Unggahan tanpa daftar berkas terpilih, tanpa indikasi progres unggah, dan tanpa umpan balik bila pemeriksaan `agy` menolak model.
- Progres hanya `n/total butir`: tanpa ringkasan error/retry langsung, tanpa estimasi.
- Tabel batch: kolom NIM/nama tidak menempel saat gulir horizontal, tidak ada pencarian, status hanya dibedakan oleh warna.
- Halaman detail: tidak ada pintasan "butir perlu dicek berikutnya", sehingga tinjauan 30+ laporan lambat.
- Gaya generik (biru default, kartu seragam); tidak ada identitas visual.

## Global Constraints

- Python `>=3.12`; tanpa dependensi baru di `pyproject.toml` (font, bila dipakai, disimpan di `src/menilai/web/static/fonts/` dan masuk `package-data`).
- Web hanya `127.0.0.1`; tanpa CDN atau aset eksternal.
- Semua teks antarmuka Bahasa Indonesia, huruf kecil kalimat biasa, kata kerja aktif ("Mulai menilai", bukan "Submit").
- Log tidak boleh memuat prompt, teks jawaban mahasiswa, atau isi gambar.
- Kegagalan menulis log tidak boleh menggagalkan penilaian.
- `pytest -q` (seluruh suite) hijau di akhir tiap task. Berkas `tests/test_kalibrasi.py` sudah punya perubahan lokal yang tidak terkait; jangan disentuh atau di-commit.
- Perilaku `grade`/`serve` tanpa flag baru tetap kompatibel dengan README saat ini.

## Review Focus

- Dua thread `--jobs 4` menulis log bersamaan: baris JSONL tidak boleh bercampur/terpotong, dan baris progres `\r` di terminal tidak boleh rusak oleh baris live log.
- Output dialihkan ke berkas/pipa (`menilai grade … 2> proses.log`): tidak boleh ada kode kontrol `\r`/ANSI di berkas.
- Panggilan `agy` yang menggantung puluhan detik: terminal harus tetap menunjukkan detak "masih menunggu", dan tidak ada thread pengawas yang tertinggal setelah selesai.
- `menilai log --follow` dijalankan sebelum berkas log dibuat atau saat baris terakhir baru separuh tertulis: tidak boleh crash atau mencetak JSON terpotong.
- Disk penuh/folder log tidak bisa ditulis: `grade` tetap selesai dan memberi satu peringatan, bukan traceback.
- Stderr `agy` sangat besar atau berisi byte non-UTF-8: log tetap valid JSON dan terpotong.
- `GET /batch/{id}/log` dengan id batch milik log lain atau id non-numerik: tidak boleh membaca berkas di luar `data/log/` dan tidak boleh melempar 500.
- Nama laporan/nama mahasiswa berisi `<script>` atau tanda kutip muncul di panel log dan tabel: harus ter-escape.
- Mode gelap: pasangan warna teks/latar lencana status tetap memenuhi kontras WCAG AA (4.5:1).
- Layar sempit (375px): tabel batch dan form unggah tetap bisa dipakai tanpa gulir halaman horizontal.

---

## File Structure

| Berkas | Tanggung jawab |
|---|---|
| `src/menilai/jejak.py` (baru) | `Jejak`: catat event, tulis JSONL, panggil sink tampilan, ringkasan, baca ulang; `format_baris` dan `ikuti_log` untuk live/follow. |
| `src/menilai/agy_runner.py` | Memancarkan event tiap panggilan/retry/kegagalan. |
| `src/menilai/penilai.py` | `PermintaanNilai.konteks`; `CachedPenilai` memancarkan cache hit/miss. |
| `src/menilai/service.py` | Parameter `jejak`; event ingest/segmentasi/butir; pesan error tidak lagi dipotong pendek. |
| `src/menilai/cli.py` | Live log default (`--tenang` untuk mematikan), `--verbose/-v`, `--log-dir`, ringkasan akhir, perintah `menilai log [--follow]`. |
| `src/menilai/web/__init__.py` | Factory memakai `Jejak`; rute `/batch/{id}/log`; daftar model untuk form. |
| `src/menilai/web/static/style.css`, `app.js`, `templates/*.html` | Redesain UI. |
| `tests/test_jejak.py` (baru), `test_agy_runner.py`, `test_penilai.py`, `test_service.py`, `test_cli.py`, `test_web.py` | Tes tiap task. |

---

## BAGIAN A — Logging agy

### Task 1: Modul `jejak` (inti pencatatan)

**Files:**
- Create: `src/menilai/jejak.py`
- Test: `tests/test_jejak.py`

**Interfaces:**
- Produces:
  - `class Jejak(log_dir: Path | None = None, tampil: Callable[[dict], None] | None = None, jam: Callable[[], float] = time.time)`
  - `Jejak.catat(jenis: str, level: str = "info", **kolom) -> None` — menambah `t` (ISO 8601 UTC), `level`, `jenis`; tidak pernah raise; thread-safe.
  - `Jejak.path: Path | None` — berkas JSONL run ini (`<log_dir>/grade-YYYYmmdd-HHMMSS.jsonl`), dibuat saat event pertama.
  - `Jejak.ringkasan() -> dict` — `{"panggilan": int, "cache_hit": int, "retry": int, "error": int, "token": int, "durasi_ms": int}`.
  - `baca_log(path: Path, hanya_error: bool = False, batas: int | None = None) -> list[dict]` — melewati baris rusak.
  - `JEJAK_KOSONG: Jejak` — instance tanpa file dan tanpa sink.
  - Batas: tiap kolom string dipotong 2000 karakter; nilai tak-serialisasi dipaksa `str`.

- [ ] **Step 1: Tulis tes gagal** (`tests/test_jejak.py`): `test_catat_menulis_satu_baris_json_per_event`, `test_catat_memotong_kolom_string_2000_karakter`, `test_catat_tidak_raise_bila_folder_tidak_bisa_ditulis` (log_dir menunjuk berkas biasa; assert `catat` kembali normal dan sink tetap dipanggil), `test_catat_thread_aman` (8 thread × 50 event ⇒ 400 baris JSON valid), `test_ringkasan_menghitung_jenis_panggilan_selesai_cache_hit_retry_error`, `test_baca_log_melewati_baris_rusak_dan_menyaring_error`, `test_catat_menerima_bytes_non_utf8_pada_kolom`.
- [ ] **Step 2: Jalankan** `pytest tests/test_jejak.py -v` → FAIL `ModuleNotFoundError: menilai.jejak`.
- [ ] **Step 3: Implementasikan** `jejak.py` per Interfaces. Satu `threading.Lock` melindungi tulis berkas + sink; berkas dibuka mode append per event (tahan crash). `ringkasan` dihitung dari penghitung internal, bukan membaca ulang berkas. Kolom `jenis` yang dihitung: `agy_selesai` (panggilan, token, durasi_ms), `cache_hit`, `agy_retry`, dan level `error`.
- [ ] **Step 4: Jalankan** `pytest -q` → PASS semua.
- [ ] **Step 5: Commit** `git add src/menilai/jejak.py tests/test_jejak.py && git commit -m "feat(jejak): pencatatan event JSONL thread-safe untuk proses agy"`

### Task 2: Instrumentasi `AgyPenilai`

**Files:**
- Modify: `src/menilai/agy_runner.py` (`AgyPenilai.__init__`, `_satu_panggilan`, `_jalankan`, `cek_konfigurasi`)
- Test: `tests/test_agy_runner.py`

**Interfaces:**
- Consumes: `Jejak`, `JEJAK_KOSONG` (Task 1).
- Produces: `AgyPenilai(..., jejak: Jejak = JEJAK_KOSONG, detak_s: float = 15.0)`; atribut `jejak`. Event yang dipancarkan (kolom wajib dalam kurung):
  - `agy_mulai` (model, effort, percobaan, konteks, argv_tanpa_prompt)
  - `agy_selesai` (model, durasi_ms, tokens, percobaan, konteks)
  - `agy_retry` level `warn` (alasan: `timeout|exit|status|skema`, percobaan, tunggu_s, pesan, stderr_tail)
  - `agy_gagal` level `error` (kelas: `AgyError|AgyKonfigurasiError|SkemaTidakValid`, pesan, stderr_tail, exit)
  - `agy_cek` (hasil `ok|gagal`, model, durasi_ms)
  - `agy_menunggu` (konteks, model, detik_berjalan) — **detak** tiap `AgyPenilai.detak_s` detik (default 15, parameter konstruktor) selama satu panggilan `agy` belum kembali, supaya terminal tidak terlihat "macet" saat panggilan lambat. Dipancarkan oleh satu thread pengawas per panggilan yang dihentikan dengan `threading.Event` begitu `run` selesai atau raise (tidak boleh ada thread tersisa).
  - `konteks` diambil dari `self._konteks` (thread-local, diisi oleh `nilai`/`segmentasi` dari `req.konteks`/nama berkas dokumen).
  - `argv_tanpa_prompt`: argv dengan nilai setelah `-p` diganti `"<prompt N karakter>"`.

- [ ] **Step 1: Tulis tes gagal** memakai `FakeRun` yang sudah ada: `test_panggilan_sukses_mencatat_mulai_dan_selesai_dengan_token_dan_durasi`, `test_argv_di_log_tidak_memuat_teks_prompt` (prompt berisi kalimat unik; assert tidak ada di seluruh event), `test_timeout_mencatat_retry_lalu_sukses`, `test_exit_nonzero_mencatat_stderr_tail_maks_2000`, `test_konfigurasi_ditolak_mencatat_agy_gagal_dengan_kelas`, `test_skema_tidak_valid_dua_kali_mencatat_gagal`, `test_cek_konfigurasi_mencatat_agy_cek`, `test_panggilan_lambat_memancarkan_detak_agy_menunggu_berkala` (`detak_s=0.05`, fake `run` tidur 0.3 detik ⇒ ≥3 event `agy_menunggu` dengan `detik_berjalan` menaik), `test_panggilan_cepat_tidak_memancarkan_detak`, `test_thread_detak_berhenti_setelah_panggilan_raise` (assert `threading.active_count()` kembali ke semula). `FakeRun` perlu mendukung `stderr` pada tuple 3-elemen `(code, stdout, stderr)`; ubah helper itu di berkas tes.
- [ ] **Step 2: Jalankan** `pytest tests/test_agy_runner.py -v` → FAIL pada tes baru (event tidak ada), tes lama tetap PASS.
- [ ] **Step 3: Implementasikan** event di titik-titik di atas. `time.monotonic()` untuk durasi. `stderr_tail = stderr[-2000:]`. Pesan `AgyError` tetap seperti sekarang (kompatibel dengan tes lama) tetapi pada event memuat teks lengkap. `_konteks` memakai `threading.local()` agar `--jobs` tidak saling menimpa.
- [ ] **Step 4: Jalankan** `pytest -q` → PASS.
- [ ] **Step 5: Commit** `git commit -am "feat(agy): catat setiap panggilan, retry, dan kegagalan agy ke jejak"`

### Task 3: Cache hit/miss dan konteks permintaan

**Files:**
- Modify: `src/menilai/penilai.py` (`PermintaanNilai`, `CachedPenilai`)
- Modify: `src/menilai/agy_runner.py:nilai` (meneruskan `req.konteks`)
- Test: `tests/test_penilai.py`

**Interfaces:**
- Produces: `PermintaanNilai.konteks: str = ""` (label seperti `"255150…/1.2 berkas.pdf"`; **tidak** ikut `kunci_cache`). `CachedPenilai(inner, cache_dir, rubrik_versi, jejak: Jejak = JEJAK_KOSONG)`; event `cache_hit` / `cache_miss` (butir, konteks); segmentasi memakai `seg_cache_hit` / `seg_cache_miss` (berkas).

- [ ] **Step 1: Tulis tes gagal:** `test_kunci_cache_tidak_berubah_oleh_konteks`, `test_cached_penilai_mencatat_cache_miss_lalu_cache_hit`, `test_segmentasi_cache_hit_dan_miss_tercatat`.
- [ ] **Step 2: Jalankan** `pytest tests/test_penilai.py -v` → FAIL.
- [ ] **Step 3: Implementasikan** field baru dan event; `Jejak` diteruskan ke `inner` bila `inner` punya atribut `jejak` yang masih `JEJAK_KOSONG` (satu sumber kebenaran untuk pemanggil).
- [ ] **Step 4: Jalankan** `pytest -q` → PASS.
- [ ] **Step 5: Commit** `git commit -am "feat(penilai): event cache hit/miss dan konteks permintaan"`

### Task 4: Event `grade_folder` dan pesan error utuh

**Files:**
- Modify: `src/menilai/service.py:grade_folder` (parameter `jejak: Jejak = JEJAK_KOSONG`, `kerjakan`, `simpan`, blok ingest/segmentasi)
- Test: `tests/test_service.py`

**Interfaces:**
- Consumes: `Jejak`; `PermintaanNilai.konteks`.
- Produces: event `batch_mulai` (batch, modul, model, folder, n_berkas), `ingest_ok` / `ingest_gagal` (berkas, alasan), `segmentasi_selesai` (berkas, n_terpetakan, via: `heuristik|agy`), `butir_selesai` (batch, laporan, butir, skor, status, token), `butir_gagal` level `error` (butir, berkas, pesan penuh), `batch_selesai` (ringkasan laporan bermasalah). `kerjakan` mengisi `konteks` pada `PermintaanNilai`.
- Tidak berubah: format `bukti = ["error: …"]` di DB tetap dipotong 200 karakter; teks penuh hanya di log.

- [ ] **Step 1: Tulis tes gagal** dengan `FakePenilai` dan `Jejak(tampil=list.append)`: `test_event_ingest_gagal_untuk_pdf_rusak`, `test_event_butir_gagal_memuat_pesan_error_penuh_lebih_dari_200_karakter`, `test_event_batch_mulai_dan_batch_selesai_berurutan`, `test_konteks_permintaan_memuat_nim_butir_dan_berkas`.
- [ ] **Step 2: Jalankan** `pytest tests/test_service.py -v` → FAIL.
- [ ] **Step 3: Implementasikan** pemancaran event; nilai default `JEJAK_KOSONG` menjaga tes lama.
- [ ] **Step 4: Jalankan** `pytest -q` → PASS.
- [ ] **Step 5: Commit** `git commit -am "feat(service): event ingest, segmentasi, dan butir ke jejak"`

### Task 5: CLI — live log, ringkasan, dan `menilai log --follow`

**Files:**
- Modify: `src/menilai/cli.py` (`grade`, `serve`, perintah baru `log`)
- Modify: `src/menilai/jejak.py` (fungsi `ikuti_log`, formatter `format_baris`)
- Modify: `README.md` (bagian Alur kerja: log dan cara troubleshooting)
- Test: `tests/test_cli.py`, `tests/test_jejak.py`

**Interfaces:**
- Consumes: `Jejak`, `baca_log`, `Jejak.ringkasan`.
- Produces:
  - `format_baris(event: dict, rinci: bool = False) -> str` di `jejak.py`: `HH:MM:SS [LEVEL] jenis  konteks  detail` satu baris; `rinci=True` menambah model, durasi, token, dan `stderr_tail` (dilipat jadi satu baris).
  - `ikuti_log(path: Path, berhenti: threading.Event, tunggu_s: float = 0.5) -> Iterator[dict]`: seperti `tail -f`, menunggu berkas muncul, menahan baris setengah-tertulis sampai lengkap, berakhir saat `berhenti` diset.
  - `menilai grade … [--live/--tenang] [--verbose/-v] [--log-dir PATH]`. **Live log aktif secara default** (`--tenang` mematikannya): setiap event bertingkat `info` yang bermakna (`batch_mulai`, `ingest_ok/gagal`, `segmentasi_selesai`, `agy_mulai`, `agy_selesai`, `cache_hit`, `butir_selesai`, `batch_selesai`) serta semua `warn`/`error` dicetak ke stderr saat terjadi, termasuk detak `agy_menunggu` ("masih menunggu agy 45 d · 255150…/1.2"). `-v` menambah detail (`rinci=True`) dan event `cache_miss`/`agy_mulai` lengkap dengan argv tanpa prompt. Berkas JSONL selalu ditulis; di akhir dicetak `Log: <path>` dan ringkasan `N panggilan agy, X cache hit, Y retry, Z error, T token, durasi`.
  - Baris live dan baris progres hidup berdampingan: progres dicetak hanya bila stderr adalah TTY; setiap baris live menghapus baris progres (`\r\x1b[K`), mencetak dirinya, lalu menggambar ulang progres. Bila bukan TTY (dialihkan ke berkas/pipa), progres `\r` tidak dicetak dan hanya baris live yang keluar. Semua pencetakan lewat satu lock.
  - `menilai log [--batch ID | --berkas PATH] [--errors] [--tail N] [--follow/-f] [--verbose/-v]`: mencetak ulang log; tanpa argumen: log terbaru; `--follow` mengikuti log run yang sedang berjalan dari terminal lain (Ctrl+C keluar dengan kode 0). Tidak ada log → pesan jelas dan exit 1.
  - `serve` membuat `Jejak(log_dir)` per batch unggahan lewat factory (Task 6); pada `serve`, event live juga dicetak ke terminal server (satu sumber format yang sama).

- [ ] **Step 1: Tulis tes gagal** (`CliRunner`, `AgyPenilai` diganti fake seperti tes `test_cli_grade_*` yang ada): `test_grade_menulis_jsonl_dan_mencetak_ringkasan_log`, `test_grade_live_default_mencetak_event_saat_terjadi_berurutan` (urutan `batch_mulai` sebelum `butir_selesai` pada output), `test_grade_live_menampilkan_detak_agy_menunggu`, `test_grade_tenang_tidak_mencetak_event_individual_tapi_tetap_menulis_jsonl`, `test_grade_verbose_menambah_detail_model_dan_durasi`, `test_grade_non_tty_tidak_mencetak_karakter_carriage_return_progres`, `test_grade_tetap_selesai_bila_log_dir_tidak_bisa_ditulis` (assert exit 0 dan satu peringatan), `test_log_errors_hanya_menampilkan_level_error`, `test_log_tanpa_berkas_exit_1_dengan_pesan`, `test_log_follow_menampilkan_event_baru_yang_ditulis_setelah_mulai` (thread menulis event ke JSONL; `ikuti_log` mengembalikannya sebelum `berhenti` diset). Di `tests/test_jejak.py`: `test_ikuti_log_menunggu_berkas_belum_ada`, `test_ikuti_log_menahan_baris_setengah_tertulis`, `test_format_baris_satu_baris_tanpa_newline_dari_stderr_tail`.
- [ ] **Step 2: Jalankan** `pytest tests/test_cli.py -v` → FAIL.
- [ ] **Step 3: Implementasikan** opsi dan perintah; `serve`'s `factory` menerima `jejak`. Perbarui README (satu bagian "Log dan troubleshooting": lokasi, skema event, contoh `menilai log --errors`).
- [ ] **Step 4: Jalankan** `pytest -q` → PASS. Smoke manual (tanpa `agy` sungguhan di tes): terminal 1 `menilai grade sampel5 --modul 1`, terminal 2 `menilai log --follow -v` pada mesin pengguna.
- [ ] **Step 5: Commit** `git commit -am "feat(cli): flag -v, ringkasan log, dan perintah menilai log"`

### Task 6: Log di Web UI

**Files:**
- Modify: `src/menilai/web/__init__.py` (factory, `_jalankan`, rute baru)
- Modify: `src/menilai/web/templates/batch_detail`-halaman `tabel.html` (panel log, ditata ulang di Task 9)
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: `Jejak`, `baca_log`.
- Produces: `GET /batch/{batch_id}/log?errors=1&tail=200` → JSON `{"event": [...], "ringkasan": {...}}`; 404 bila batch atau log tidak ada. Jalur log berasal dari kolom baru `batch.log_path` di store (`Store.set_batch_log(batch_id, path)`, `get_batch` mengembalikannya), **bukan** dari input pengguna. Panel di `tabel.html` menampilkan ringkasan dan maks 20 event `warn/error` terakhir, dengan tautan "Buka log lengkap".

- [ ] **Step 1: Tulis tes gagal:** `test_store_menyimpan_log_path_batch` (di `tests/test_store.py`), `test_rute_log_mengembalikan_event_batch`, `test_rute_log_404_untuk_batch_tanpa_log`, `test_rute_log_id_non_numerik_422_bukan_500`, `test_panel_log_meng_escape_nama_berkas_berbahaya` (event dengan `<script>`), `test_unggahan_membuat_log_untuk_batch`.
- [ ] **Step 2: Jalankan** `pytest tests/test_web.py tests/test_store.py -v` → FAIL.
- [ ] **Step 3: Implementasikan** migrasi kolom (ikuti pola migrasi yang sudah ada di `store.py`; `ALTER TABLE … ADD COLUMN` aman untuk DB lama), rute, dan panel.
- [ ] **Step 4: Jalankan** `pytest -q` → PASS.
- [ ] **Step 5: Commit** `git commit -am "feat(web): rute dan panel log agy per batch"`

---

## BAGIAN B — Redesain UI/UX

> Sebelum Task 7: baca ulang skill `frontend-design:frontend-design`. Arahan desain di bawah sudah melewati tahap tinjau-terhadap-brief; jika saat membangun ada bagian yang terasa generik, revisi dan catat alasannya di komentar atas `style.css`.

### Rencana desain (hasil tahap perencanaan)

- **Subjek & tugas utama:** asisten praktikum menilai puluhan laporan sekaligus; pekerjaan utamanya *memindai tabel, menemukan yang perlu dicek, memutuskan cepat*. Dipakai berjam-jam, sering malam hari, di laptop.
- **Konsep:** "lembar koreksi". Bukan kertas krem; latar abu kebiruan dingin dengan garis tabel seperti kertas milimeter tipis, tinta biru-hitam untuk teks, dan **satu** aksen merah koreksi (tinta pulpen guru) hanya untuk hal yang perlu tindakan (perlu dicek, error). Status lain memakai bentuk (ikon/pola) selain warna.
- **Warna (token di `:root`, ada varian gelap):** `--kertas #EEF1F4`, `--tinta #14202E`, `--garis #C9D1DA`, `--koreksi #C23B22` (perlu tindakan), `--sah #1F6F5C` (disetujui/otomatis), `--biru-pena #2D4FA3` (override/tautan). Pasangan teks-latar status divalidasi kontras ≥ 4.5:1 oleh tes (Task 7).
- **Tipografi:** satu keluarga sans yang di-bundle lokal (OFL, subset Latin) untuk teks, memakai `font-variant-numeric: tabular-nums` untuk semua angka nilai; heading memakai bobot dan ukuran skala 1.25 tanpa huruf kapital semua. Fallback `system-ui`.
- **Tata letak:** bilah atas ringkas; halaman Batch dua kolom (riwayat | unggah) dengan dropzone besar; tabel batch memakai kolom NIM/nama *sticky*; halaman detail dua panel (jawaban | penilaian) dengan bilah aksi tetap di bawah. Rata kiri; angka rata kanan.
- **Satu momen berani:** strip ringkasan di atas tabel batch (jumlah laporan, perlu dicek, error agy, retry) yang hidup mengikuti progres; selebihnya tenang. Gerak hanya pada respons aksi (progres, buka panel log); `prefers-reduced-motion` dihormati.

### Task 7: Token desain, kerangka halaman, dan tes kontras

**Files:**
- Modify: `src/menilai/web/static/style.css` (ditulis ulang), `templates/base.html`
- Create: `src/menilai/web/static/fonts/*` (satu keluarga woff2, lisensi OFL disertakan)
- Modify: `pyproject.toml` (`package-data` memuat `web/static/fonts/*`)
- Test: `tests/test_web_ui.py` (baru)

**Interfaces:**
- Produces: kelas dasar yang dipakai task 8-10: `.bilah-atas`, `.halaman`, `.kartu`, `.lencana[data-status]`, `.strip-ringkasan`, `.tombol`, `.tombol-utama`, `.visually-hidden`. Fungsi tes `kontras(hex_a: str, hex_b: str) -> float` (rumus WCAG) di `tests/test_web_ui.py`.

- [ ] **Step 1: Tulis tes gagal:** `test_token_status_memenuhi_kontras_4_5_mode_terang_dan_gelap` (parse token dari `style.css`: tiap pasangan `--status-X-teks`/`--status-X-latar`), `test_tidak_ada_aset_eksternal` (tidak ada `http://`/`https://`/`@import url(` di CSS/HTML/JS), `test_halaman_memuat_lompat_ke_konten_dan_lang_id`, `test_font_terbundel_ada_di_static`, `test_fokus_terlihat_didefinisikan` (CSS memuat `:focus-visible`), `test_reduced_motion_dihormati`.
- [ ] **Step 2: Jalankan** `pytest tests/test_web_ui.py -v` → FAIL.
- [ ] **Step 3: Implementasikan** token, kerangka `base.html` (tautan "Lompat ke konten", navigasi dengan `aria-current`), dan CSS dasar. Pertahankan nama kelas yang masih dipakai `test_web.py`, atau perbarui tes itu pada commit yang sama bila selektornya berubah.
- [ ] **Step 4: Jalankan** `pytest -q` → PASS.
- [ ] **Step 5: Verifikasi visual** di panel browser (`preview_start`): terang dan gelap, lebar 375px dan 1280px; simpan catatan hasil di PR.
- [ ] **Step 6: Commit** `git commit -am "feat(ui): token desain, kerangka halaman, dan tes kontras"`

### Task 8: Halaman Batch — unggah dan pilih model

**Files:**
- Modify: `src/menilai/web/templates/batch.html`, `static/app.js`, `web/__init__.py` (menyediakan `daftar_model`)
- Test: `tests/test_web.py`, `tests/test_web_ui.py`

**Interfaces:**
- Consumes: `cek_agy()` (sudah ada; hasil di-cache 60 detik di factory app agar halaman tidak lambat).
- Produces: `create_app(..., daftar_model: Callable[[], list[str]] | None = None)`; form memakai `<select name="model">` berisi `daftar_model()`, dengan opsi terakhir "Model lain…" yang membuka input teks; bila `agy` tidak tersedia, jatuh ke input teks plus catatan "agy belum terpasang atau belum login" (`aria-live="polite"`). Dropzone menampilkan daftar berkas terpilih (nama, ukuran, tombol hapus) dan jumlah total; pesan galat unggahan ditampilkan di dalam form (bukan halaman kosong).

- [ ] **Step 1: Tulis tes gagal:** `test_form_memakai_select_model_dari_daftar_model`, `test_form_jatuh_ke_input_teks_bila_daftar_kosong_dengan_catatan`, `test_model_lain_tetap_divalidasi_regex_di_server` (model berbahaya ⇒ 400), `test_dropzone_punya_label_dan_input_file_terhubung`, `test_riwayat_batch_kosong_menampilkan_ajakan_unggah`, `test_galat_pemeriksaan_agy_ditampilkan_di_form`.
- [ ] **Step 2: Jalankan** → FAIL.
- [ ] **Step 3: Implementasikan** template, JS daftar berkas (tanpa dependensi; fallback tanpa JS tetap bisa kirim form), dan cache daftar model.
- [ ] **Step 4: Jalankan** `pytest -q` → PASS.
- [ ] **Step 5: Verifikasi visual** (panel browser) alur unggah dengan `sampel5/`; **Step 6: Commit** `git commit -am "feat(ui): form unggah dengan pilihan model dan daftar berkas"`

### Task 9: Halaman tabel batch — strip ringkasan, filter, dan panel log

**Files:**
- Modify: `templates/tabel.html`, `static/app.js`, `static/style.css`, `web/__init__.py` (data ringkasan)
- Test: `tests/test_web.py`, `tests/test_web_ui.py`

**Interfaces:**
- Consumes: rute log dan panel (Task 6); `ringkas` yang sudah ada.
- Produces: `.strip-ringkasan` berisi empat angka (laporan, perlu dicek, bermasalah, error agy dari `Jejak.ringkasan`); kolom NIM+nama sticky; kotak cari (`<input type="search">`, filter sisi klien atas `data-baris`); lencana status memuat teks + ikon (bukan warna saja); progres SSE memperbarui strip tanpa memuat ulang halaman sampai `selesai`; panel log (`<details>`) memuat event terbaru dari `/batch/{id}/log` dengan tombol "Hanya error".

- [ ] **Step 1: Tulis tes gagal:** `test_strip_ringkasan_menampilkan_jumlah_perlu_dicek_dan_bermasalah`, `test_baris_tabel_membawa_data_cari_nim_dan_nama`, `test_lencana_status_punya_teks_dan_ikon_aria_hidden`, `test_panel_log_ada_dan_terhubung_ke_rute_log`, `test_tabel_dalam_wadah_gulir_dengan_kolom_sticky_kelas`, `test_batch_tanpa_laporan_menampilkan_keadaan_kosong_dengan_petunjuk`.
- [ ] **Step 2: Jalankan** → FAIL.
- [ ] **Step 3: Implementasikan.** Pencarian murni JS; logika filter server (`?perlu_dicek`, `?masalah`) tetap.
- [ ] **Step 4: Jalankan** `pytest -q` → PASS.
- [ ] **Step 5: Verifikasi visual** di 375px (tabel menggulir di dalam wadah, bukan halaman) dan gelap; **Step 6: Commit** `git commit -am "feat(ui): strip ringkasan, pencarian, dan panel log di tabel batch"`

### Task 10: Halaman detail laporan — alur tinjau cepat

**Files:**
- Modify: `templates/detail.html`, `static/app.js`, `static/style.css`, `web/__init__.py`
- Test: `tests/test_web.py`, `tests/test_web_ui.py`

**Interfaces:**
- Produces: tautan "Butir perlu dicek berikutnya" (`#b-<id>` butir `perlu_dicek`/`menunggu` pertama setelah posisi sekarang; server menyediakan `next_perlu: str | None`); pintasan papan ketik `j`/`k` (butir berikut/sebelumnya) dan `n` (laporan berikutnya) yang nonaktif saat fokus di `input/textarea`; bilah aksi tetap berisi total dan tombol "Simpan semua"; kelas alasan (`flag`) dijelaskan dengan teks bantuan singkat berbahasa biasa (kamus `PENJELASAN_FLAG` di `web/__init__.py`).

- [ ] **Step 1: Tulis tes gagal:** `test_detail_menyediakan_tautan_butir_perlu_dicek_berikutnya`, `test_detail_tanpa_butir_perlu_dicek_tidak_menampilkan_tautan`, `test_flag_dikenal_dijelaskan_dan_flag_asing_tampil_apa_adanya`, `test_pintasan_papan_ketik_didokumentasikan_di_halaman` (daftar pintasan di elemen bantuan), `test_form_override_meng_escape_input_dan_menolak_skor_di_luar_rentang` (perilaku server sudah ada: tes mengunci agar tidak regresi).
- [ ] **Step 2: Jalankan** → FAIL pada tes baru.
- [ ] **Step 3: Implementasikan** (JS vanila, tanpa dependensi).
- [ ] **Step 4: Jalankan** `pytest -q` → PASS.
- [ ] **Step 5: Verifikasi visual** di panel browser, termasuk navigasi papan ketik; **Step 6: Commit** `git commit -am "feat(ui): alur tinjau cepat di halaman detail laporan"`

### Task 11: Verifikasi akhir dan dokumentasi

**Files:**
- Modify: `README.md` (tangkapan alur UI baru, pintasan, lokasi log)

- [ ] **Step 1:** `pytest -q` seluruh suite → PASS; laporkan nama tes apa pun yang merah, termasuk yang tidak terkait.
- [ ] **Step 2:** Jalankan `menilai serve` pada `data-sampel/`, telusuri semua halaman di terang/gelap, 375px dan 1280px; pastikan konsol browser tanpa galat dan tanpa permintaan jaringan eksternal (`read_network_requests`).
- [ ] **Step 3:** Jalankan `pytest -m agy` sekali di mesin pengguna yang sudah login `agy`, lalu `menilai log` untuk memastikan jejak nyata terbaca.
- [ ] **Step 4: Commit** `git commit -am "docs: log agy dan panduan UI baru"`

---

## Self-Review

- **Cakupan permintaan:** (1) log agy + live log di CLI (Task 2 detak, Task 5 live/follow) → Task 1-6; (2) UI/UX user friendly dengan frontend-design → Task 7-10; TDD → tiap task punya langkah tes-gagal-dulu; plan ini sendiri tanpa perubahan kode.
- **Konsistensi tipe:** `Jejak`/`JEJAK_KOSONG` (Task 1) dipakai identik di Task 2-6; `PermintaanNilai.konteks` (Task 3) dipakai Task 4; `daftar_model` dan `/batch/{id}/log` didefinisikan di Task 6/8 dan dikonsumsi Task 9.
- **Catatan urutan:** Task 6 menyentuh `tabel.html` hanya minimal (tautan/panel polos); penataan akhir di Task 9.
- **Risiko:** migrasi kolom `log_path` pada DB lama (ditangani di Task 6 dengan tes migrasi); font terbundel menambah ukuran paket (subset Latin saja).
