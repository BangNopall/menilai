"""JobManager: menjalankan pekerjaan panjang (grade, kalibrasi, ...) di thread daemon dan mencatatnya di DB."""
from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from menilai.jejak import Jejak
from menilai.store import Store


class JobBentrok(Exception):
    """Sudah ada job berjalan untuk batch yang sama."""


class JobDibatalkan(Exception):
    """Dilempar fungsi job bila pembatalan benar-benar menghentikan pekerjaan (pesan = ringkasan)."""


class JobManager:
    def __init__(self, store: Store, log_dir: Path):
        self.store = store
        self.log_dir = Path(log_dir)
        self._kunci = threading.Lock()
        self._aktif: dict[int, tuple[threading.Event, int | None]] = {}

    def mulai(self, jenis: str, argumen: dict,
              fungsi: Callable[[Jejak, threading.Event], str | None],
              batch_id: int | None = None,
              tampil: Callable[[dict], None] | None = None) -> int:
        """Jalankan ``fungsi(jejak, batal)`` di thread daemon; mengembalikan id job.

        ``tampil``: sink event Jejak (mis. cetak ke terminal server, simpan path log batch).

        Melempar JobBentrok bila sudah ada job berjalan dengan ``batch_id`` yang sama."""
        batal = threading.Event()
        with self._kunci:  # cek + daftar atomik: tidak ada dua job pada batch yang sama
            if batch_id is not None and any(b == batch_id for _, b in self._aktif.values()):
                raise JobBentrok(f"batch {batch_id} sedang dinilai oleh job lain")
            job_id = self.store.buat_job(jenis, argumen, batch_id)
            self._aktif[job_id] = (batal, batch_id)
        try:
            jejak = Jejak(self.log_dir, tampil=tampil)
            if jenis != "grade":  # grade memakai penamaan bawaan Jejak (grade-<stempel>.jsonl)
                self.log_dir.mkdir(parents=True, exist_ok=True)
                jejak.path = self.log_dir / f"job-{job_id}.jsonl"
                jejak.path.touch()
            else:
                jejak.klaim_berkas_awal()
            if jejak.path is not None:  # path diketahui dan tersimpan sebelum job mulai berjalan
                self.store.set_job(job_id, "berjalan", None, str(jejak.path))
            threading.Thread(target=self._jalankan, args=(job_id, fungsi, jejak, batal),
                             name=f"job-{job_id}", daemon=True).start()
        except BaseException as e:
            with self._kunci:
                self._aktif.pop(job_id, None)
            try:
                self.store.set_job(job_id, "gagal", f"gagal memulai: {e}")
            except Exception:
                pass
            raise
        return job_id

    def _jalankan(self, job_id: int, fungsi, jejak: Jejak, batal: threading.Event) -> None:
        status, pesan = "selesai", None
        try:
            pesan = fungsi(jejak, batal)
        except JobDibatalkan as e:
            status, pesan = "dibatalkan", str(e) or None
        except BaseException as e:  # job apa pun tidak boleh mematikan manager
            status, pesan = "gagal", str(e) or type(e).__name__
        log = str(jejak.path) if jejak.path is not None else None
        try:
            for percobaan in (1, 2):
                try:
                    self.store.set_job(job_id, status, pesan, log)
                    break
                except Exception as e:
                    if percobaan == 2:
                        jejak.catat("job_status_gagal_disimpan", "warn", job=job_id,
                                    status=status, pesan=str(e) or type(e).__name__)
        finally:
            with self._kunci:
                self._aktif.pop(job_id, None)

    def batalkan(self, job_id: int) -> bool:
        """Minta job berhenti; False bila job tidak sedang berjalan."""
        with self._kunci:
            if job_id not in self._aktif:
                return False
            self._aktif[job_id][0].set()
            return True

    def aktif(self, job_id: int) -> bool:
        """Apakah job ini sedang terdaftar (berjalan) di proses ini."""
        with self._kunci:
            return job_id in self._aktif

    def aktif_untuk_batch(self, batch_id: int) -> int | None:
        """Id job yang sedang berjalan untuk batch ini (di proses ini), atau None."""
        with self._kunci:
            return next((j for j, (_, b) in self._aktif.items() if b == batch_id), None)

    def daftar(self) -> list[dict]:
        return self.store.daftar_job()

    def log_path(self, job_id: int) -> Path | None:
        j = self.store.get_job(job_id)
        if j is None or not j.get("log_path"):
            return None
        return Path(j["log_path"])
