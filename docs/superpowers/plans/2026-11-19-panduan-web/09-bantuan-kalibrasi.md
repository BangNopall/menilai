# 09: Bantuan di halaman Kalibrasi

Sumber: `docs/superpowers/specs/2026-11-19-panduan-web-design.md`. Istilah mengikuti `CONTEXT.md`.

**What to build:** Halaman Kalibrasi (versi kalibrasi buta) memuat pengantar dan panel bantuan dengan istilahnya (sampel, nilai buta, MAE, `kalibrasi-buruk`, indikator kasar). Bagian Kalibrasi di `/panduan` ditulis.

**Blocked by:** 02 (Kerangka bantuan), dan fitur kalibrasi buta (`docs/superpowers/specs/2026-11-19-kalibrasi-buta-spec.md`) selesai.

**Status:** ready-for-agent

- [ ] Pengantar + panel tertutup bawaan di halaman Kalibrasi dan layar penilaian buta, menaut ke anchor Kalibrasi di `/panduan`.
- [ ] Panel di layar penilaian buta tidak memuat skor, flag, atau feedback engine.
- [ ] Flag `kalibrasi-buruk` punya penjelasan (tes cakupan tiket 03 menangkapnya).
- [ ] Bagian Kalibrasi di `/panduan` ditulis (anchor `kalibrasi`; balik asersi `id="kalibrasi" not in` di `tests/test_web_ui.py`).
- [ ] Bagian sementara `## Kalibrasi` dihapus dari `docs/web-ui.md`.
- [ ] Tes `TestClient`: pengantar, panel tertutup, "i" valid.
