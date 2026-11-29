# Standar kode (dibaca saat code-review)

Hal mekanis dijaga alat: `ruff` (impor dan variabel mati) lewat hook `scripts/pre-commit`, serta tes di `tests/` (paritas CLI ↔ web, aset eksternal, cakupan bantuan). Di bawah ini hanya penilaian yang tidak bisa dijadikan tes.

- Logika baru masuk ke `operasi.py` atau `service.py`. `cli.py` dan rute web hanya membungkus.
- Rute web dengan efek samping mengikuti pola `web/keamanan.py` (header `X-Menilai`, cek origin, path lewat `resolve()`).
- Teks UI, pesan, dan dokumentasi memakai istilah `CONTEXT.md` dan menghindari kata di daftar *Avoid*. Status selalu disebut bersama pemiliknya.
- Perubahan perilaku sebuah halaman memperbarui kamus bantuan (`web/templates/_bantuan.html` dan sumber kamusnya), `/panduan`, dan tabel di `docs/web-ui.md`.
- Isi laporan, prompt, dan jawaban model tidak masuk `jejak`.
- Kegagalan tidak menjadi nol diam-diam: laporan rusak berstatus `gagal-ingest`, kegagalan `agy` membuat butir `menunggu`.
