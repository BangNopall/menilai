# 04: Langkah berikutnya berbasis data di Beranda

Sumber: `docs/superpowers/specs/2026-11-19-panduan-web-design.md`. Istilah mengikuti `CONTEXT.md`.

**What to build:** Beranda menampilkan satu kalimat langkah berikutnya yang dihitung dari data, dengan tautan. Bila ada butir perlu dicek: "Batch 3 punya 12 butir perlu dicek" dengan tautan ke Tinjau batch itu. Bila belum ada batch: "Mulai dengan memilih folder laporan".

**Blocked by:** 02 (Kerangka bantuan)

**Status:** ready-for-agent

- [ ] Kalimat + tautan dihitung di lapisan `operasi` dari data yang sudah ada (antrean tinjau, ringkasan perhatian), bukan kueri baru di rute.
- [ ] Tanpa batch: arahan memulai.
- [ ] Dengan butir perlu dicek: jumlah dan tautan ke Tinjau.
- [ ] Tes `TestClient` untuk kedua keadaan di atas.
