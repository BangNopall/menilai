# MENILAI — Sistem Auto-Penilaian Laporan Praktikum PSO

Tanggal: 2026-10-24 · Status: menunggu review pengguna

## 1. Tujuan dan ruang lingkup

Asisten praktikum Pengantar Sistem Operasi (Lab Jaringan Berbasis Informasi, FILKOM UB) menilai laporan praktikum mahasiswa (PDF, atau DOCX yang dikonversi) yang dikumpulkan lewat Google Classroom. Sistem ini menghasilkan **draft nilai per butir** beserta alasan, bukti, tingkat keyakinan, dan feedback personal. Asisten meninjau dan meng-override sebelum nilai dipakai.

**Keputusan yang sudah disepakati**
- Mode: draft + review asisten (bukan otomatis penuh).
- Arsitektur: monolit Python, dua antarmuka (CLI dan Web UI) ke service yang sama.
- Engine hybrid: heuristik lokal + runtime Antigravity CLI (`agy`), tanpa API key eksternal.
- Bobot diambil dari hasil rapat bila ada; bila belum ada, memakai default yang ditandai jelas.

**Di luar lingkup (YAGNI)**
- Unggah nilai otomatis ke Classroom (ekspor CSV/XLSX dan feedback untuk ditempel saja).
- Multi-user, login, atau hosting publik.
- Pengeditan bobot dari UI (bobot hanya diubah lewat file YAML).
  - *Catatan 2026-10-25: dibalik. Bobot kini dapat diubah dari web dengan validator yang sama dengan CLI; lihat `docs/superpowers/specs/2026-10-25-web-terpusat-design.md`.*
- Eksekusi ulang kode mahasiswa. Bukti kebenaran program berasal dari screenshot. Oracle numerik (hitung ulang FCFS/RR/deadlock dari program kunci) adalah tahap lanjut, bukan bagian MVP.

## 2. Temuan dari materi

- Laporan hampir seluruhnya berisi **screenshot terminal** (mis. 22 gambar dalam 17 halaman). Penilaian visual wajib. Teks saja tidak cukup.
- Template laporan **berbeda per modul**. Modul 2 hanya punya "Tugas Praktikum" dan "Soal Latihan". Modul 5 punya "Latihan Praktikum" dan "Tugas Praktikum". Struktur bagian karena itu ditentukan rubrik, bukan di-hardcode.
- Nama file tidak konsisten (`BAB2`, `BABII`, `BAB 5`, `.docx.pdf`). Modul dideteksi dari teks "Laporan Praktikum Modul N". NIM (15 digit) diambil dari awal nama file.
- Gaya jawaban bervariasi (heading "Soal N" atau hanya nomor "5.", "7."), sehingga sectioner harus toleran.
- `agy` 1.4.2 sudah diuji di mesin ini: `-p` dengan `--output-format json`, `--json-schema` (hasil di `structured_output`), pembacaan gambar lewat file di workspace (Gemini 3.8 Flash membaca screenshot FCFS dengan benar), sekitar 3–7 detik per panggilan. Model tersedia: `gemini-3.8-flash-{high,medium,low}`, `claude-sonnet-4-6`, `claude-opus-4-6-thinking`, `gpt-oss-120b-medium`. Docs (Context7: `/websites/antigravity_google_cli`) mengonfirmasi perilaku `--json-schema` dan format event `stream-json`.

## 3. Bobot penilaian

Disimpan sebagai rubrik YAML per modul dengan `sumber_bobot: rapat | default`.

| Modul | Struktur | Sumber |
|---|---|---|
| 1 (VPS) | Tugas Praktik 70 (2 × 35), Soal Latihan 30 (3 × 10); Latihan Praktik tidak dinilai (panduan tanpa pertanyaan, tidak dijawab di sampel) | **default** (ditentukan asisten pengendali, 2026-10-25) |
| 2 (Shell Scripting) | Tugas Praktik 70: Quoting 5, For loop (soal 3) 5, enam butir lain × 10. Soal Latihan 30: 3 × 10. Total 8 butir tugas. | rapat |
| 3 (Process dan Thread) | Tugas Praktik 70: 14 poin × 5. Soal Latihan 30: 5 soal × 6. | rapat |
| 4 (Sinkronisasi) | Latihan Praktik 70: Mutex 25, Join 20, Condition Variable 25. Tugas Praktik 30: 3 tugas × 10. | rapat |
| 5 (CPU Scheduling) | Latihan Praktik 50, Tugas Praktik 50 (dibagi rata per butir) | rapat (pembagian per butir: default) |
| 6 (Deadlock) | Latihan Praktik 20 (2 × 10), Tugas Praktik 60 (8 × 7,5), Soal Latihan 20 (2 × 10) | **default** (ditentukan asisten pengendali, 2026-10-25) |
| 7 dst. | Dibuat dengan menambah satu file YAML | — |

Aturan: validator menolak rubrik yang totalnya ≠ 100, dan UI/CLI menampilkan badge "belum disahkan rapat" untuk setiap bobot yang `sumber: default`. Jumlah butir sudah dicocokkan dengan modul (Task 12): Modul 3 Tugas Praktik = 14 poin (3.5.1 Process a–l = 12, 3.5.2 Thread a–b = 2), Soal Latihan 5 soal. Modul 6: Latihan Praktik 6.4 berupa langkah 1–7 tanpa pertanyaan (dinilai 2 butir bukti: langkah 4 dan 5), Tugas Praktik 8 langkah, Soal Latihan 2 soal. Modul 1: Tugas Praktik A–B (2 butir), Soal Latihan 1.7 (3 soal); Latihan Praktik 1.4 tidak dinilai; bobot default 70/30 ditentukan asisten pengendali atas permintaan pengguna.

## 4. Arsitektur

```
file → Ingest → Sectioner → Heuristik ─┐
                            Agy Runner ─┴→ Merger → SQLite → (CLI | Web UI review) → Export
```

```
menilai/
  rubrics/modul01.yaml … modul06.yaml
  src/menilai/
    ingest/      pdf/docx → blok teks + gambar + posisi
    sectioner/   blok → butir (berdasarkan rubrik)
    heuristics/  screenshot, placeholder, keyword, kemiripan
    agy/         runner, prompt builder, cache, retry
    grading/     merger, aturan gerbang, antrean review
    store/       SQLite
    export/      CSV/XLSX + feedback
    cli.py       web/
  data/          menilai.db, cache/, kerja/ (gitignored)
  tests/
```

Stack: Python 3.12+ (lingkungan memakai 3.14.3), PyMuPDF (`pymupdf`), python-docx, Typer, FastAPI, HTMX, Jinja, SQLite. Konversi DOCX → PDF memakai LibreOffice bila tersedia, jika tidak, laporan DOCX ditandai `gagal-ingest` dengan petunjuk mengekspor PDF. `agy` dipanggil sebagai subprocess. Antarmuka CLI dan Web UI tipis dan memanggil fungsi service yang sama.

## 5. Komponen

### 5.1 Rubrik
Tiap butir: `id`, `judul`, `bobot`, `tipe` (`praktik` | `teori`), `kriteria` (daftar dengan `id`, deskripsi, `bobot_kriteria`), `kunci_poin`, dan `kode_referensi` opsional (dari repo `praktikum-sistem-operasi`). Penilaian menggunakan rasio bobot kriteria terpenuhi, bukan angka bebas. Draf awal kriteria disusun dari isi modul dan direview pengguna.

### 5.2 Ingest dan Sectioner
- PyMuPDF mengekstrak teks, gambar (dengan bounding box), dan urutan halaman. Teks cover memberi nama, NIM, modul, dan asisten.
- Batas butir ditentukan dari heading "Soal N" dan "Latihan/Tugas Praktikum", dan dari pola jawaban bernomor. Gambar dan teks dipetakan ke butir menurut posisi vertikal dan urutan halaman.
- Jika batas tidak jelas, fallback ke segmentasi oleh agy. Butir yang tetap tidak terpetakan ditandai `perlu dicek`.

### 5.3 Heuristik lokal (deterministik, tanpa LLM)
- jumlah screenshot per butir, dan placeholder template yang masih tersisa ("Lampirkan screenshot…", "Tuliskan jawaban…")
- panjang jawaban dan keyword teori (mis. "convoy effect", "race condition", "deadlock")
- kelengkapan cover dan format nama file
- **kemiripan antar mahasiswa** (indikasi plagiat). Hanya sebagai sinyal untuk asisten, tidak mengurangi nilai otomatis.

### 5.4 Agy Runner
Satu panggilan per butir:
`agy -p <prompt> --output-format json --json-schema <skema> --model <model> --effort <level>`

Masukan prompt: soal, kriteria dan kunci dari rubrik, teks jawaban mahasiswa, dan path gambar butir itu di folder kerja sementara. Keluaran (skema tervalidasi):
```json
{"kriteria": [{"id": "...", "terpenuhi": true, "catatan": "..."}],
 "bukti": ["apa yang terlihat di screenshot"],
 "confidence": 0.0,
 "feedback": "1-3 kalimat untuk mahasiswa"}
```
Rasio dihitung dari bobot kriteria yang terpenuhi, bukan dari angka yang diberikan model.

Keandalan: konkurensi dibatasi (`--jobs`), cache berdasarkan hash (butir + gambar + rubrik + prompt + model) sehingga penilaian ulang gratis, retry dengan backoff, satu retry bila skema tidak valid, dan model dapat dipilih per tipe butir (mis. Gemini Flash untuk praktik, model yang lebih kuat untuk esai atau butir yang ragu). Isi laporan diperlakukan sebagai **data**. Prompt menegaskan bahwa instruksi di dalam jawaban mahasiswa diabaikan, dan keluaran dipaksa lewat skema. `agy` berjalan tanpa izin edit file (mode terbatas) dan hanya membaca folder kerja butir itu.

### 5.5 Merger
- `skor_butir = bobot_butir × rasio_agy`.
- Gerbang heuristik (default, dapat diatur per rubrik): butir `praktik` tanpa screenshot dibatasi maksimal ~30% dari bobot butir.
- Antrean `perlu dicek`: confidence di bawah ambang, konflik heuristik vs agy, butir tidak terpetakan, kemiripan tinggi, modul terdeteksi ≠ modul diminta.
- Skor asli agy dan override asisten disimpan terpisah untuk audit.

### 5.6 Data model (SQLite)
`batch` → `laporan` (NIM, nama, modul, file, status) → `butir_nilai` (butir_id, rasio_agy, skor_otomatis, skor_override, feedback, confidence, bukti, flag, status). Tabel pendukung: `cache_agy` (hash → keluaran mentah) dan `override_log`.

### 5.7 CLI

| Perintah | Fungsi |
|---|---|
| `menilai rubric check [modul]` | Validasi YAML dan tampilkan bobot beserta sumbernya |
| `menilai grade <folder> --modul N [--model] [--jobs]` | Ingest, nilai, simpan ke DB (idempoten) |
| `menilai status` | Ringkasan batch dan antrean `perlu dicek` |
| `menilai review` | Review dan override di terminal |
| `menilai export --modul N --format csv\|xlsx` | Ekspor nilai akhir dan feedback |
| `menilai serve [--port 8000]` | Jalankan Web UI |
| `menilai doctor` | Cek `agy` terpasang dan login, model, PyMuPDF |
| `menilai calibrate --gold <file>` | Bandingkan skor sistem dengan penilaian manual |

### 5.8 Web UI
FastAPI + HTMX + Jinja, tanpa build frontend, hanya di `127.0.0.1`, tanpa login.
- **Batch:** unggah folder atau PDF, pilih modul dan model, progress langsung lewat SSE.
- **Tabel nilai:** baris per mahasiswa, kolom per butir, warna menurut status (otomatis, perlu dicek, override), filter "perlu dicek saja", urutan menurut kemiripan.
- **Detail review:** halaman laporan dan screenshot di kiri. Di kanan: skor agy, kriteria terpenuhi atau tidak, bukti, confidence, sinyal heuristik, feedback. Asisten dapat mengubah skor dan feedback dan mencentang "disetujui".
- **Tab rubrik:** hanya baca, dengan badge bobot default.
- **Ekspor:** CSV/XLSX dan feedback per mahasiswa yang mudah disalin.

## 6. Error handling

Prinsip: kegagalan tidak boleh menjadi nilai nol yang diam-diam.

| Kasus | Perilaku |
|---|---|
| PDF rusak, terenkripsi, atau scan tanpa teks | `gagal-ingest`, batch lanjut, alasan tampil di UI |
| DOCX tanpa LibreOffice | `gagal-ingest` dengan petunjuk ekspor PDF |
| Butir tidak ditemukan | Skor 0 "tidak dikerjakan" dan masuk antrean review |
| `agy` timeout, kuota habis, atau belum login | Retry dengan backoff. Jika tetap gagal, butir `menunggu` dan dapat dilanjutkan dengan `grade` lagi tanpa mengulang yang selesai |
| Keluaran tidak sesuai skema | Retry sekali, lalu `perlu dicek` |
| Rubrik tidak valid | Berhenti sebelum memanggil `agy` |
| Modul terdeteksi ≠ modul diminta | Ditandai, tidak dinilai diam-diam dengan rubrik yang salah |

## 7. Testing

- **Unit:** validator rubrik (bobot rapat Modul 2–5 sebagai test tetap), merger dan gerbang, sectioner, heuristik kemiripan.
- **Fixture nyata:** 12 sampel laporan di `PROGRAM-MENILAI` dan unduhan Modul 2. Target: tiap butir terpetakan dengan jumlah gambar yang benar.
- **Agy palsu:** runner berbasis antarmuka, test memakai implementasi palsu dengan JSON tetap. CI tidak butuh login atau kuota.
- **Smoke test nyata (manual, berlabel):** 1–2 laporan dengan `agy` sungguhan untuk memastikan kontrak skema masih berlaku.
- **Kalibrasi:** asisten menilai sendiri ~5 laporan per modul sebagai gold set. `menilai calibrate` melaporkan selisih per butir untuk menyetel ambang confidence dan gerbang. Ini cara yang dipakai untuk membuktikan akurasi, dan sebaiknya dikerjakan sebelum dipakai menilai sungguhan.

## 8. Batasan dan risiko

- Kualitas bergantung pada keterbacaan screenshot. Gambar buram atau terpotong menurunkan confidence dan masuk antrean review.
- Kualitas penilaian semantik bergantung pada kelengkapan kriteria di rubrik. Menyusun kriteria adalah investasi awal yang bisa dibantu dari isi modul.
- Laporan mahasiswa diproses lewat layanan Google melalui `agy`.
- Perilaku `agy` (model, kuota, flag) dapat berubah antar versi. Runner diisolasi di satu modul dan `menilai doctor` memeriksa kontraknya.
- Kuota `agy` untuk satu batch belum diukur. Penggunaan token per butir dicatat di DB agar bisa diperkirakan.

## 9. Urutan pembangunan

1. Rubrik (validator + YAML Modul 2 dan 5), ingest, dan sectioner. Dapat diuji tanpa LLM.
2. Heuristik dan merger, dengan agy palsu.
3. Agy runner nyata, CLI `grade`, `status`, `export`, `doctor`.
4. Web UI review.
5. `calibrate`, lalu rubrik Modul 1, 3, 4, 6 dan modul berikutnya.

Sasaran vertikal pertama adalah Modul 2 dan 5 karena sampelnya sudah ada.

## 10. Pertanyaan terbuka

- Konfirmasi bobot default Modul 1 dan 6 (Bagian 3) saat rapat berikutnya.
- Jumlah butir Modul 3 dan 6 sudah dicocokkan (lihat Bagian 3). Bobot default Modul 1 (70/30) dan Modul 6 (20/60/20) sudah ditentukan dan menunggu review pengguna. Sectioner belum memetakan poin berhuruf (Modul 3 a–l) dan sub-pertanyaan bernomor di dalam sub bab (Modul 4 4.4.x), serta Soal Latihan bila ada juga bagian Latihan Praktik (Modul 6).
- Ambang confidence dan batas gerbang screenshot disetel dari hasil kalibrasi.
