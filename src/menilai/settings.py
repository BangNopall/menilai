"""Pengaturan tersimpan (data/settings.json) untuk web terpusat."""
from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

NAMA_BERKAS = "settings.json"


class Pengaturan(BaseModel):
    model: str = "gemini-4-hydrogen-medium"
    jobs: int = Field(default=4, ge=1, le=16)
    timeout: float | None = Field(default=None, ge=30, le=1800)  # None = ikuti `serve --timeout` / bawaan agy
    tenang: bool = False


def muat(data_dir: Path) -> Pengaturan:
    """Baca pengaturan; berkas hilang atau rusak -> nilai bawaan (tidak melempar)."""
    try:
        teks = (Path(data_dir) / NAMA_BERKAS).read_text(encoding="utf-8")
        return Pengaturan.model_validate_json(teks)
    except (OSError, ValueError, ValidationError):
        return Pengaturan()


def simpan(data_dir: Path, p: Pengaturan) -> None:
    """Tulis atomik: ke berkas .tmp lalu os.replace."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    tujuan = data_dir / NAMA_BERKAS
    tmp = data_dir / (NAMA_BERKAS + ".tmp")
    tmp.write_text(p.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, tujuan)
