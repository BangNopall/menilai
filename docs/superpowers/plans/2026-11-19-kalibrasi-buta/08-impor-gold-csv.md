# 08: Impor gold.csv ke nilai buta

Sumber: `docs/superpowers/specs/2026-11-19-kalibrasi-buta-spec.md` (desain: `2026-11-19-kalibrasi-buta-design.md`). Istilah mengikuti `CONTEXT.md`.

**What to build:** Form unggah `gold.csv` di halaman Kalibrasi berubah dari "bandingkan tanpa menyimpan" menjadi impor: baris CSV disimpan sebagai nilai buta modul itu, lalu halaman menampilkan MAE dari DB. CLI `--gold` tetap membandingkan tanpa menyimpan.

**Blocked by:** 05 (MAE dari DB)

**Status:** done

- [x] Operasi impor (`path`, `modul`) memakai validasi pembaca CSV yang ada; CSV tidak valid tampil sebagai galat di form, bukan 500. Batas ukuran dan tipe berkas yang ada tetap berlaku.
- [x] Baris impor: `sumber = impor-csv`, `kriteria = []`, `rubrik_versi` kosong, sehingga tidak ikut selisih kriteria.
- [x] Baris dengan `sumber = buta` yang sudah ada tidak ditimpa.
- [x] Kolom `total` dibuang dengan peringatan yang terlihat; MAE total dihitung dari jumlah butir.
- [x] POST impor mengikuti model keamanan (origin + `X-Menilai: 1`), tanpa berkas sementara tertinggal.
- [x] Tes yang ada untuk form unggah web disesuaikan dengan perilaku impor; tes CLI `--gold` tidak berubah.
- [x] Tes: MAE per butir setelah impor sama dengan `bandingkan` lewat `--gold` untuk CSV yang sama; baris `buta` tidak tertimpa; peringatan `total`.
