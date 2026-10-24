"""Merger: gabungkan hasil Agy, heuristik, dan kemiripan menjadi skor butir."""
from __future__ import annotations

from dataclasses import dataclass, field

from menilai.heuristik import Sinyal
from menilai.penilai import HasilAgy
from menilai.rubrik import Butir, Rubrik
from menilai.sectioner import JawabanButir

AMBANG_KONFLIK = 0.5
# Butir yang batasnya ditentukan fallback segmentasi agy (bukan heading): selalu ditinjau.
FLAG_SEGMENTASI_AGY = "segmentasi-agy"


@dataclass
class SkorButir:
    rasio: float | None
    skor: float | None
    flags: list[str] = field(default_factory=list)
    perlu_dicek: bool = False
    status: str = "otomatis"
    # Rasio mentah dari kriteria (di-clamp, sebelum gerbang); None bila tak ada hasil Agy.
    rasio_mentah: float | None = None


def _rasio(butir: Butir, hasil: HasilAgy) -> float:
    bobot = {k.id: k.bobot for k in butir.kriteria}
    total = sum(bobot[h.id] for h in hasil.kriteria if h.terpenuhi and h.id in bobot)
    return min(1.0, max(0.0, total))


def gabung(
    butir: Butir,
    jawaban: JawabanButir,
    sinyal: Sinyal,
    hasil: HasilAgy | None,
    rubrik: Rubrik,
    kemiripan_maks: float = 0.0,
    ambang_kemiripan: float = 0.85,
) -> SkorButir:
    flags: list[str] = []
    mirip = kemiripan_maks >= ambang_kemiripan

    if not jawaban.terpetakan:
        flags.append("tidak-terpetakan")
        if mirip:
            flags.append("mirip-tinggi")
        return SkorButir(0.0, 0.0, flags, True, "perlu_dicek")

    rasio = _rasio(butir, hasil) if hasil is not None else None
    rasio_efektif = rasio
    if rasio is not None and butir.tipe == "praktik" and sinyal.n_gambar == 0:
        rasio_efektif = min(rasio, rubrik.gerbang_screenshot_maks)
        flags.append("tanpa-screenshot")
    elif rasio is None and butir.tipe == "praktik" and sinyal.n_gambar == 0:
        flags.append("tanpa-screenshot")
    if sinyal.placeholder:
        flags.append("placeholder")
    if hasil is not None and hasil.confidence < rubrik.ambang_confidence:
        flags.append("confidence-rendah")
    if sinyal.placeholder and rasio is not None and rasio >= AMBANG_KONFLIK:
        flags.append("konflik-heuristik")
    # Kemiripan tinggi hanya mengarahkan ke antrean review (perlu_dicek);
    # ia TIDAK pernah mengubah skor.
    if mirip:
        flags.append("mirip-tinggi")
    if getattr(jawaban, "sumber", "heading") == "agy":
        flags.append(FLAG_SEGMENTASI_AGY)
    if hasil is None:
        flags.append("agy-gagal")
        return SkorButir(None, None, flags, True, "menunggu", None)

    skor = butir.bobot * rasio_efektif
    perlu = bool(flags)
    return SkorButir(
        rasio_efektif, skor, flags, perlu, "perlu_dicek" if perlu else "otomatis", rasio
    )
