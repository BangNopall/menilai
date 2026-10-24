"""Model rubrik penilaian dan pemuatnya (YAML -> pydantic)."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ValidationError, model_validator

EPS = 1e-6


class RubrikTidakValid(ValueError):
    """Rubrik gagal divalidasi (struktur atau bobot)."""


class Kriteria(BaseModel):
    id: str
    deskripsi: str
    bobot: float


class Butir(BaseModel):
    id: str
    judul: str
    bobot: float
    tipe: Literal["praktik", "teori"]
    soal: str
    kriteria: list[Kriteria]
    kunci_poin: list[str] = []
    kode_referensi: str | None = None
    keyword: list[str] = []

    @model_validator(mode="after")
    def _cek_kriteria(self):
        total = sum(k.bobot for k in self.kriteria)
        if abs(total - 1.0) > EPS:
            raise ValueError(f"butir {self.id}: total bobot kriteria {total} != 1.0")
        return self


class Bagian(BaseModel):
    id: str
    judul: str
    bobot: float
    butir: list[Butir]

    @model_validator(mode="after")
    def _cek_butir(self):
        total = sum(b.bobot for b in self.butir)
        if abs(total - self.bobot) > EPS:
            raise ValueError(f"bagian {self.id}: total butir {total} != bobot {self.bobot}")
        return self


class Rubrik(BaseModel):
    modul: int
    judul: str
    sumber_bobot: Literal["rapat", "default"]
    bagian: list[Bagian]
    gerbang_screenshot_maks: float = 0.3
    ambang_confidence: float = 0.6

    @model_validator(mode="after")
    def _cek_total(self):
        total = sum(b.bobot for b in self.bagian)
        if abs(total - 100) > EPS:
            raise ValueError(f"total bobot {total} != 100")
        return self

    def semua_butir(self) -> list[Butir]:
        return [b for bag in self.bagian for b in bag.butir]

    def versi(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


def muat_rubrik(path: Path) -> Rubrik:
    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return Rubrik.model_validate(data)
    except (ValidationError, yaml.YAMLError) as e:
        raise RubrikTidakValid(f"{path.name}: {e}") from e


def muat_semua(dir: Path) -> dict[int, Rubrik]:
    hasil: dict[int, Rubrik] = {}
    for p in sorted(Path(dir).glob("modul*.yaml")):
        r = muat_rubrik(p)
        if r.modul in hasil:
            raise RubrikTidakValid(f"modul {r.modul} duplikat ({p.name})")
        hasil[r.modul] = r
    return hasil
