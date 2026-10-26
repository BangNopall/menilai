"""Jejak: pencatatan event proses agy ke JSONL (satu berkas per run), tanpa isi prompt/jawaban."""
from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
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


def _hitungan_baru() -> dict:
    return {"panggilan": 0, "cache_hit": 0, "retry": 0, "error": 0, "token": 0, "durasi_ms": 0}


def _hitung_event(hitung: dict, event: dict) -> None:
    jenis = event.get("jenis")
    if jenis == "agy_selesai":
        hitung["panggilan"] += 1
        # agy_runner memancarkan `tokens`; `token` diterima juga
        for kunci, sumber in (("token", ("tokens", "token")), ("durasi_ms", ("durasi_ms",))):
            v = next((event[k] for k in sumber if k in event), None)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                hitung[kunci] += int(v)
    elif jenis == "cache_hit":
        hitung["cache_hit"] += 1
    elif jenis == "agy_retry":
        hitung["retry"] += 1
    # butir_gagal adalah gema agy_gagal (satu kegagalan, dua event): jangan dihitung dua kali
    if event.get("level") == "error" and jenis != "butir_gagal":
        hitung["error"] += 1


def ringkas_event(events) -> dict:
    """Hitung ringkasan dari daftar event (aturan sama dengan Jejak.ringkasan)."""
    hitung = _hitungan_baru()
    for e in events:
        _hitung_event(hitung, e)
    return hitung


# jenis event yang ditampilkan live (CLI dan server web); warn/error selalu ditampilkan
TAMPIL_LIVE = frozenset({
    "batch_mulai", "ingest_ok", "ingest_gagal", "segmentasi_selesai", "agy_mulai", "agy_selesai",
    "cache_hit", "butir_selesai", "batch_selesai", "agy_menunggu",
})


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
        self._hitung = _hitungan_baru()

    def klaim_berkas_awal(self) -> Path | None:
        """Klaim berkas log sekarang (bukan saat event pertama) agar path diketahui lebih awal.

        Mengembalikan path, atau None bila tanpa log_dir / gagal."""
        if self._nulo or self._log_dir is None:
            return None
        with self._kunci:
            if self.path is None:
                try:
                    sekarang = self._jam()
                    stempel = datetime.fromtimestamp(sekarang, timezone.utc).strftime("%Y%m%d-%H%M%S")
                    self._log_dir.mkdir(parents=True, exist_ok=True)
                    self.path = self._klaim_berkas(stempel)
                except Exception:
                    return None
            return self.path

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
                        self._log_dir.mkdir(parents=True, exist_ok=True)
                        self.path = self._klaim_berkas(stempel)
                    with open(self.path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(event, ensure_ascii=False) + "\n")
                except Exception:
                    pass
            if self._tampil is not None:
                try:
                    self._tampil(event)
                except Exception:
                    pass

    def _klaim_berkas(self, stempel: str) -> Path:
        """Buat berkas log baru secara eksklusif; tambahkan -NN bila nama sudah dipakai run lain."""
        n = 1
        while True:
            nama = f"grade-{stempel}.jsonl" if n == 1 else f"grade-{stempel}-{n:02d}.jsonl"
            kandidat = self._log_dir / nama
            try:
                with open(kandidat, "x", encoding="utf-8"):
                    pass
                return kandidat
            except FileExistsError:
                n += 1

    def _hitung_event(self, event: dict) -> None:
        _hitung_event(self._hitung, event)

    def ringkasan(self) -> dict:
        with self._kunci:
            return dict(self._hitung)


def urai_baris(baris: str) -> dict | None:
    """Satu baris JSONL -> dict; baris kosong/rusak/bukan objek -> None."""
    baris = baris.strip()
    if not baris:
        return None
    try:
        e = json.loads(baris)
    except ValueError:
        return None
    return e if isinstance(e, dict) else None


def baca_log(path: Path, hanya_error: bool = False, batas: int | None = None) -> list[dict]:
    """Baca berkas JSONL; baris rusak dilewati. `batas` mengambil N event terakhir."""
    hasil: list[dict] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for baris in f:
            e = urai_baris(baris)
            if e is None:
                continue
            if hanya_error and e.get("level") != "error":
                continue
            hasil.append(e)
    if batas is not None:
        hasil = hasil[-batas:] if batas > 0 else []
    return hasil


def ikuti_log(path: Path, berhenti: threading.Event, tunggu_s: float = 0.5, *,
              mulai: int = 0) -> Iterator[dict]:
    """Seperti `tail -f`: hasilkan event JSONL dari byte `mulai`, lalu event baru saat ditulis.

    Menunggu bila berkas belum ada; baris tanpa newline (setengah tertulis) ditahan sampai
    lengkap; baris rusak dilewati. Berakhir saat `berhenti` diset."""
    path = Path(path)
    f = None
    sisa = b""
    try:
        while not berhenti.is_set():
            if f is None:
                try:
                    f = open(path, "rb")
                except OSError:
                    berhenti.wait(tunggu_s)
                    continue
                if mulai:
                    f.seek(mulai)
            potong = f.read()
            if not potong:
                berhenti.wait(tunggu_s)
                continue
            sisa += potong
            *lengkap, sisa = sisa.split(b"\n")
            for baris in lengkap:
                e = urai_baris(baris.decode("utf-8", errors="replace"))
                if e is not None:
                    yield e
                if berhenti.is_set():
                    return
    finally:
        if f is not None:
            f.close()


def _satu_baris(nilai) -> str:
    """Nilai -> teks satu baris (newline/tab/spasi beruntun dilipat jadi satu spasi)."""
    if isinstance(nilai, (list, tuple)):
        nilai = " ".join(str(x) for x in nilai)
    return " ".join(str(nilai).split())


def _jam(t) -> str:
    try:
        return datetime.fromisoformat(str(t)).astimezone().strftime("%H:%M:%S")
    except (TypeError, ValueError):
        return "--:--:--"


def _detik(ms) -> str:
    try:
        return f"{float(ms) / 1000:.1f} d"
    except (TypeError, ValueError):
        return "? d"


# kolom yang sudah dipakai sebagai kerangka baris (tidak diulang di detail generik)
_KERANGKA = {"t", "level", "jenis", "konteks"}
# kolom rinci: hanya tampil bila rinci=True
_RINCI = ("model", "effort", "durasi_ms", "tokens", "token", "exit", "argv_tanpa_prompt", "stderr_tail")


def _detail(e: dict) -> str:
    """Ringkasan singkat per jenis event; jenis tak dikenal: semua kolom sebagai k=v."""
    g = e.get
    j = g("jenis")
    if j == "batch_mulai":
        return f"batch {g('batch')} modul {g('modul')} · {g('n_berkas')} berkas"
    if j in ("ingest_ok", "seg_cache_hit", "seg_cache_miss"):
        return ""
    if j == "ingest_gagal":
        return f"{g('alasan')}"
    if j == "segmentasi_selesai":
        return f"{g('n_terpetakan')} butir terpetakan ({g('via')})"
    if j == "segmentasi_gagal":
        return f"{g('pesan')}"
    if j == "agy_mulai":
        return f"percobaan {g('percobaan')}"
    if j == "agy_selesai":
        return f"selesai (percobaan {g('percobaan')})"
    if j == "agy_menunggu":
        try:
            d = int(float(g("detik_berjalan")))
        except (TypeError, ValueError):
            d = "?"
        return f"masih menunggu agy {d} d"
    if j == "agy_retry":
        return f"ulang ke-{g('percobaan')} ({g('alasan')}), tunggu {g('tunggu_s')} d: {g('pesan')}"
    if j == "agy_gagal":
        return f"{g('kelas')}: {g('pesan')}"
    if j == "agy_cek":
        return f"{g('hasil')}" + (f": {g('pesan')}" if g("pesan") else "")
    if j in ("cache_hit", "cache_miss"):
        return ""
    if j == "butir_selesai":
        return f"skor {g('skor')} · {g('status')}"
    if j == "butir_gagal":
        return f"{g('pesan')}"
    if j == "batch_selesai":
        return f"batch {g('batch')}" + (f": {g('ringkasan')}" if e.get("ringkasan") else "")
    if j == "konsol_mulai":
        return f"perintah {g('perintah')}"
    if j in ("konsol_keluaran", "konsol_selesai"):
        return f"{g('pesan') or ''}"
    sisa = [f"{k}={v}" for k, v in e.items() if k not in _KERANGKA and k not in _RINCI]
    return " ".join(sisa)


def _konteks(e: dict) -> str:
    if e.get("konteks"):
        return str(e["konteks"])
    if e.get("laporan") and e.get("butir"):
        return f"{e['laporan']}/{e['butir']}"
    if e.get("berkas") and e.get("butir"):
        return f"{e['berkas']}/{e['butir']}"
    return str(e.get("berkas") or e.get("butir") or "")


def format_baris(event: dict, rinci: bool = False) -> str:
    """Satu baris `HH:MM:SS [LEVEL] jenis  konteks  detail` (tanpa newline).

    `rinci=True` menambah model, effort, durasi, token, exit, argv (tanpa prompt) dan
    stderr_tail yang dilipat menjadi satu baris."""
    detail = _detail(event)
    bagian = [f"{_jam(event.get('t'))} [{str(event.get('level', 'info')).upper()}] {event.get('jenis', '?')}"]
    for teks in (_konteks(event), detail):
        teks = _satu_baris(teks)
        if teks:
            bagian.append(teks)
    if rinci:
        ekstra = []
        for k in _RINCI:
            v = event.get(k)
            if v is None or v == "" or v == []:
                continue
            if k == "durasi_ms":
                ekstra.append(f"durasi {_detik(v)}")
            elif k in ("tokens", "token"):
                ekstra.append(f"{v} token")
            elif k == "argv_tanpa_prompt":
                ekstra.append(f"argv: {_satu_baris(v)}")
            elif k == "stderr_tail":
                ekstra.append(f"stderr: {_satu_baris(v)}")
            else:
                ekstra.append(f"{k}={_satu_baris(v)}")
        if ekstra:
            bagian.append(" · ".join(ekstra))
    # kerangka (level/jenis) juga bisa berisi teks bebas: jamin tetap satu baris
    return "  ".join(bagian).replace("\n", " ").replace("\r", " ")


JEJAK_KOSONG = Jejak(nulo=True)
