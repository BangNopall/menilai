"""Jejak: pencatatan event proses agy ke JSONL (satu berkas per run), tanpa isi prompt/jawaban."""
from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

BATAS_KOLOM = 2000


def _bersihkan(nilai):
    """Paksa nilai agar serialisasi-JSON aman: string dipotong, bytes didekode, lainnya str."""
    if isinstance(nilai, bool) or nilai is None or isinstance(nilai, (int, float)):
        return nilai
    if isinstance(nilai, (bytes, bytearray)):
        nilai = bytes(nilai).decode("utf-8", errors="replace")
    elif isinstance(nilai, (list, tuple)):
        return [_bersihkan(x) for x in nilai]
    elif isinstance(nilai, dict):
        return {str(k): _bersihkan(v) for k, v in nilai.items()}
    elif not isinstance(nilai, str):
        try:
            nilai = str(nilai)
        except Exception:
            nilai = "<tak-terbaca>"
    return nilai[:BATAS_KOLOM]


class Jejak:
    def __init__(
        self,
        log_dir: Path | None = None,
        tampil: Callable[[dict], None] | None = None,
        jam: Callable[[], float] = time.time,
        *,
        nulo: bool = False,
    ):
        # nulo: instance no-op bersama (tanpa hitungan, tanpa kunci, tanpa berkas/sink).
        self._nulo = nulo
        self._log_dir = Path(log_dir) if log_dir is not None else None
        self._tampil = tampil
        self._jam = jam
        self._kunci = threading.Lock()
        self.path: Path | None = None
        self._hitung = {"panggilan": 0, "cache_hit": 0, "retry": 0, "error": 0, "token": 0, "durasi_ms": 0}

    def catat(self, jenis: str, level: str = "info", **kolom) -> None:
        """Catat satu event. Tidak pernah raise; thread-safe."""
        if self._nulo:
            return
        try:
            self._catat(jenis, level, kolom)
        except Exception:
            pass

    def _catat(self, jenis: str, level: str, kolom: dict) -> None:
        sekarang = self._jam()
        event = {
            "t": datetime.fromtimestamp(sekarang, timezone.utc).isoformat(timespec="milliseconds"),
            "level": _bersihkan(level),
            "jenis": _bersihkan(jenis),
        }
        for k, v in kolom.items():
            event[str(k)] = _bersihkan(v)
        with self._kunci:
            self._hitung_event(event)
            if self._log_dir is not None:
                try:
                    if self.path is None:
                        stempel = datetime.fromtimestamp(sekarang, timezone.utc).strftime("%Y%m%d-%H%M%S")
                        self.path = self._log_dir / f"grade-{stempel}.jsonl"
                        self._log_dir.mkdir(parents=True, exist_ok=True)
                    with open(self.path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(event, ensure_ascii=False) + "\n")
                except Exception:
                    pass
            if self._tampil is not None:
                try:
                    self._tampil(event)
                except Exception:
                    pass

    def _hitung_event(self, event: dict) -> None:
        jenis = event["jenis"]
        if jenis == "agy_selesai":
            self._hitung["panggilan"] += 1
            for kunci in ("token", "durasi_ms"):
                v = event.get(kunci)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    self._hitung[kunci] += int(v)
        elif jenis == "cache_hit":
            self._hitung["cache_hit"] += 1
        elif jenis == "agy_retry":
            self._hitung["retry"] += 1
        if event["level"] == "error":
            self._hitung["error"] += 1

    def ringkasan(self) -> dict:
        with self._kunci:
            return dict(self._hitung)


def baca_log(path: Path, hanya_error: bool = False, batas: int | None = None) -> list[dict]:
    """Baca berkas JSONL; baris rusak dilewati. `batas` mengambil N event terakhir."""
    hasil: list[dict] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for baris in f:
            baris = baris.strip()
            if not baris:
                continue
            try:
                e = json.loads(baris)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            if hanya_error and e.get("level") != "error":
                continue
            hasil.append(e)
    if batas is not None:
        hasil = hasil[-batas:] if batas > 0 else []
    return hasil


JEJAK_KOSONG = Jejak(nulo=True)
