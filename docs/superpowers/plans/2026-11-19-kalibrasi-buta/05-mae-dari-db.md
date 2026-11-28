# 05: MAE dari nilai buta di halaman Kalibrasi dan CLI

Sumber: `docs/superpowers/specs/2026-11-19-kalibrasi-buta-spec.md` (desain: `2026-11-19-kalibrasi-buta-design.md`). Istilah mengikuti `CONTEXT.md`.

**What to build:** Halaman Kalibrasi menampilkan MAE per butir untuk batch terpilih, dihitung dari nilai buta modul itu terhadap `skor_otomatis` laporan di batch dengan NIM yang sama. Butir di atas ambang ditandai dengan teks. `menilai calibrate --modul N [--batch ID]` tanpa `--gold` mencetak hasil yang sama dari DB.

**Blocked by:** 01 (Pisah sumber gold), 03 (Layar penilaian buta)

**Status:** done

- [x] Sumber gold dari DB: peta NIM → butir → skor dari `nilai_buta` modul batch.
- [x] Pembanding selalu `skor_otomatis`, tidak pernah `skor_override` (termasuk override dari tiket 04).
- [x] Butir `menunggu` dilewati.
- [x] Butir bermasalah: MAE > 20% bobot dan n ≥ 5. Butir dengan n < 5 tidak pernah ditandai.
- [x] Operasi `kalibrasi` tanpa `gold` membaca DB; CLI dan web sama-sama membungkusnya. `--gold` tetap seperti sekarang.
- [x] Entri paritas `calibrate` tetap halaman Kalibrasi; tes paritas lolos.
- [x] Tes (seam modul kalibrasi + `Store`): MAE memakai `skor_otomatis` walau ada override; ambang 20%/n ≥ 5; n < 5 tidak ditandai; CLI tanpa `--gold` mencetak tabel dari DB.
