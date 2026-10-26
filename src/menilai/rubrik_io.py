"""Baca/tulis rubrik YAML dengan aman (dipakai editor rubrik web).

Penulisan: data divalidasi dengan ``Rubrik.model_validate`` SEBELUM menyentuh disk; bila gagal
``RubrikTidakValid`` dilempar dan tidak ada berkas yang berubah. Bila sukses, berkas lama disalin ke
``<dir>/.riwayat/modulNN-YYYYmmdd-HHMMSS.yaml`` lalu berkas baru ditulis atomik (tmp di direktori
yang sama + ``os.replace``).

Catatan: YAML ditulis ulang dari model, sehingga KOMENTAR pada berkas tulisan tangan TIDAK
dipertahankan. Versi berkomentar selalu tersimpan di ``.riwayat``. ``muat_semua`` hanya meng-glob
``modul*.yaml`` di direktori atas, jadi ``.riwayat`` tidak ikut termuat.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import ValidationError

from menilai.rubrik import Rubrik, RubrikTidakValid


def muat_mentah(path: Path) -> dict:
    """YAML apa adanya sebagai dict (tanpa validasi)."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise RubrikTidakValid(f"{Path(path).name}: {e}") from e
    if not isinstance(data, dict):
        raise RubrikTidakValid(f"{Path(path).name}: isi bukan pemetaan YAML")
    return data


def yaml_dari_rubrik(r: Rubrik) -> str:
    """YAML stabil: urutan kunci mengikuti field model (modul, judul, sumber_bobot, ...)."""
    d = r.model_dump(mode="json")
    urut = {k: d[k] for k in ("modul", "judul", "sumber_bobot", "gerbang_screenshot_maks",
                              "ambang_confidence", "bagian")}
    return yaml.safe_dump(urut, allow_unicode=True, sort_keys=False,
                          width=10**6, default_flow_style=False)


def _cadangkan(dir: Path, lama: Path, nomor: int) -> None:
    riwayat = dir / ".riwayat"
    riwayat.mkdir(exist_ok=True)
    cap = datetime.now().strftime("%Y%m%d-%H%M%S")
    tujuan = riwayat / f"modul{nomor:02d}-{cap}.yaml"
    n = 1
    while tujuan.exists():  # beberapa simpan dalam detik yang sama
        tujuan = riwayat / f"modul{nomor:02d}-{cap}-{n}.yaml"
        n += 1
    shutil.copy2(lama, tujuan)


def simpan_rubrik(dir: Path, data: dict) -> Rubrik:
    try:
        r = Rubrik.model_validate(data)
    except ValidationError as e:
        raise RubrikTidakValid(str(e)) from e
    dir = Path(dir)
    tujuan = dir / f"modul{int(r.modul):02d}.yaml"  # nama dari int tervalidasi: tak bisa keluar dir
    teks = yaml_dari_rubrik(r)
    if tujuan.exists():
        _cadangkan(dir, tujuan, r.modul)
    fd, tmp = tempfile.mkstemp(dir=dir, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(teks)
        os.replace(tmp, tujuan)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return r
