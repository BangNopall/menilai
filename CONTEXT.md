# MENILAI

Penilaian laporan praktikum Pengantar Sistem Operasi per butir rubrik. Engine membuat draft nilai;
asisten meninjau dan memutuskan nilai akhir.

## Penilaian

**Rubrik**:
Daftar bagian, butir, dan kriteria beserta bobotnya untuk satu modul. Total bobot 100.

**Bagian**:
Kelompok butir dalam rubrik, mis. Tugas Praktik atau Soal Latihan.

**Butir**:
Satu soal yang dinilai, dengan bobot dan daftar kriteria.
_Avoid_: soal (untuk unit penilaian), item

**Kriteria**:
Syarat terpenuhi/tidak di dalam butir; skor butir = bobot butir x jumlah bobot kriteria terpenuhi.

**Batch**:
Satu kali penilaian sekumpulan laporan untuk satu modul.
_Avoid_: run, job (job adalah pekerjaan latar di web)

**Laporan**:
Satu berkas PDF/DOCX milik satu mahasiswa di dalam batch.

**Skor otomatis**:
Skor butir dari engine, sebelum keputusan asisten.

**Override**:
Skor atau feedback yang ditulis asisten dan mengalahkan skor otomatis.
_Avoid_: koreksi, revisi

**Disetujui**:
Tanda bahwa asisten sudah memeriksa butir dan menerima skornya.

**Skor akhir**:
Override bila ada, selain itu skor otomatis.

**Flag**:
Penanda alasan sebuah butir perlu dilihat manusia. Flag tidak pernah mengubah skor.

**Confidence**:
Tingkat yakin engine terhadap skornya sendiri, 0 sampai 1.

## Status

"Status" selalu disebut bersama pemiliknya; keempat jenis di bawah ini berbeda.

**Status laporan**:
`dinilai`, `sebagian` (ada butir menunggu), `gagal-ingest` (berkas tak terbaca), `gagal-nilai`,
`modul-berbeda` (laporan modul lain).

**Status butir**:
`otomatis` (aman tanpa flag), `perlu_dicek` (ada flag), `menunggu` (belum ada skor).

**Status batch**:
`selesai` atau `dibatalkan`.

**Status job**:
Keadaan pekerjaan latar di web, mis. `berjalan` atau `terputus`.
