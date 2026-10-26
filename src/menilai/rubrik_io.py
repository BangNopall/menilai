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
import re
import shutil
import tempfile
import threading
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import ValidationError

from menilai.rubrik import Rubrik, RubrikTidakValid

MODUL_MIN, MODUL_MAKS = 1, 999
# Satu kunci per proses: cadangan + penggantian berkas dari dua simpan serentak tidak saling menyela.
_KUNCI_SIMPAN = threading.Lock()


def path_rubrik(dir: Path, modul: int) -> Path:
    """Nama kanonik untuk modul BARU. Modul yang sudah ada ditulis ke berkas sumbernya (cari_berkas)."""
    return Path(dir) / f"modul{int(modul):02d}.yaml"


def _modul_berkas(p: Path) -> int | None:
    try:
        m = muat_mentah(p).get("modul")
    except (RubrikTidakValid, OSError):
        return None
    return m if isinstance(m, int) and not isinstance(m, bool) else None


def cari_berkas(dir: Path, modul: int) -> Path | None:
    """Berkas ``modul*.yaml`` (seperti glob muat_semua) yang ISINYA modul ini; kanonik didahulukan."""
    kanonik = path_rubrik(dir, modul)
    calon = [kanonik] + [p for p in sorted(Path(dir).glob("modul*.yaml")) if p != kanonik]
    for p in calon:
        if p.is_file() and _modul_berkas(p) == modul:
            return p
    return None


def _nama_bernomor(dir: Path, modul: int) -> list[Path]:
    """Berkas yang namanya bernomor modul ini (modul8.yaml, modul08.yaml), apa pun isinya."""
    hasil = []
    for p in sorted(Path(dir).glob("modul*.yaml")):
        cocok = re.fullmatch(r"modul0*(\d+)\.yaml", p.name)
        if cocok and int(cocok.group(1)) == modul:
            hasil.append(p)
    return hasil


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


def simpan_rubrik(dir: Path, data: dict, expected_modul: int | None = None,
                  harus_baru: bool = False) -> Rubrik:
    """Validasi lalu tulis ke berkas sumber modul itu (``cari_berkas``), atau ``modulNN.yaml`` untuk
    modul baru (cadangan dulu bila ada; atomik; mode 0644).

    ``expected_modul``: modul yang sedang diedit; isi dengan modul lain ditolak.
    ``harus_baru``: tolak bila berkas modul itu sudah ada (modul baru dari salinan)."""
    try:
        r = Rubrik.model_validate(data)
    except ValidationError as e:
        raise RubrikTidakValid(str(e)) from e
    if not MODUL_MIN <= r.modul <= MODUL_MAKS:
        raise RubrikTidakValid(f"nomor modul {r.modul} harus {MODUL_MIN}..{MODUL_MAKS}")
    if expected_modul is not None and r.modul != expected_modul:
        raise RubrikTidakValid(f"isi rubrik untuk modul {r.modul}, bukan modul {expected_modul} yang diedit")
    dir = Path(dir)
    teks = yaml_dari_rubrik(r)
    with _KUNCI_SIMPAN:
        sumber = cari_berkas(dir, r.modul)
        if harus_baru:
            ada = [sumber] if sumber else []
            ada += [p for p in _nama_bernomor(dir, r.modul) if p not in ada]
            if ada:
                raise RubrikTidakValid(f"rubrik modul {r.modul} sudah ada ({', '.join(p.name for p in ada)})")
        # Modul yang sudah ada ditulis kembali ke berkas sumbernya (bisa bernama tak kanonik, mis.
        # modul2.yaml), supaya tidak muncul berkas kedua yang membuat muat_semua menolak "duplikat".
        tujuan = sumber or path_rubrik(dir, r.modul)  # nama dari int tervalidasi: tak bisa keluar dir
        if sumber is None and tujuan.exists():
            raise RubrikTidakValid(f"{tujuan.name} berisi rubrik lain (bukan modul {r.modul}); "
                                   f"ganti nama berkas itu dulu")
        if tujuan.exists():
            _cadangkan(dir, tujuan, r.modul)
        fd, tmp = tempfile.mkstemp(dir=dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(teks)
            os.chmod(tmp, 0o644)  # mkstemp memberi 0600; rubrik biasa dibaca siapa saja
            os.replace(tmp, tujuan)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return r
