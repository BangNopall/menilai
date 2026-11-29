"""Penyimpanan SQLite (spec 5.6).

Konkurensi: satu koneksi baru per pemanggilan publik (aman lintas thread), mode WAL,
foreign_keys ON, busy_timeout 5000 ms. skor_akhir tidak disimpan; dihitung saat dibaca.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from collections.abc import Collection
from pathlib import Path

_SKEMA = """
CREATE TABLE IF NOT EXISTS batch (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    modul INTEGER NOT NULL,
    model TEXT NOT NULL,
    dibuat TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS job (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jenis TEXT NOT NULL,
    argumen TEXT NOT NULL DEFAULT '{}',
    batch_id INTEGER,
    status TEXT NOT NULL DEFAULT 'berjalan',
    pesan TEXT,
    log_path TEXT,
    dibuat TEXT NOT NULL,
    selesai TEXT
);
CREATE TABLE IF NOT EXISTS laporan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES batch(id),
    nim TEXT, nama TEXT, file TEXT NOT NULL,
    status TEXT NOT NULL, alasan TEXT,
    flag TEXT NOT NULL DEFAULT '[]',
    UNIQUE(batch_id, file)
);
CREATE TABLE IF NOT EXISTS butir_nilai (
    laporan_id INTEGER NOT NULL REFERENCES laporan(id),
    butir_id TEXT NOT NULL,
    rasio_agy REAL, skor_otomatis REAL, skor_override REAL,
    feedback TEXT, feedback_override TEXT,
    confidence REAL,
    bukti TEXT NOT NULL DEFAULT '[]',
    flag TEXT NOT NULL DEFAULT '[]',
    kriteria TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL,
    tokens INTEGER NOT NULL DEFAULT 0,
    disetujui INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (laporan_id, butir_id)
);
CREATE TABLE IF NOT EXISTS jawaban (
    laporan_id INTEGER NOT NULL REFERENCES laporan(id),
    butir_id TEXT NOT NULL,
    teks TEXT NOT NULL DEFAULT '',
    gambar TEXT NOT NULL DEFAULT '[]',
    terpetakan INTEGER NOT NULL DEFAULT 1,
    halaman INTEGER,
    PRIMARY KEY (laporan_id, butir_id)
);
CREATE TABLE IF NOT EXISTS override_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    laporan_id INTEGER NOT NULL, butir_id TEXT NOT NULL,
    skor_lama REAL, skor_baru REAL,
    feedback_lama TEXT, feedback_baru TEXT,
    disetujui INTEGER NOT NULL,
    waktu TEXT NOT NULL,
    catatan TEXT,
    disetujui_lama INTEGER,
    skor_otomatis_lama REAL
);
CREATE TABLE IF NOT EXISTS sampel_kalibrasi (
    batch_id INTEGER NOT NULL REFERENCES batch(id),
    laporan_id INTEGER NOT NULL REFERENCES laporan(id),
    urutan INTEGER NOT NULL,
    PRIMARY KEY (batch_id, laporan_id)
);
CREATE TABLE IF NOT EXISTS nilai_buta (
    modul INTEGER NOT NULL,
    nim TEXT NOT NULL,
    butir_id TEXT NOT NULL,
    skor REAL NOT NULL,
    kriteria TEXT NOT NULL,
    rubrik_versi TEXT,
    sumber TEXT NOT NULL,
    waktu TEXT NOT NULL,
    laporan_id INTEGER,
    PRIMARY KEY (modul, nim, butir_id)
);
"""

_JSON = ("bukti", "flag", "kriteria")
_CATATAN_OTOMATIS = "auto score changed; approval cleared"
_CATATAN_URUNGKAN = "urungkan"
# Flag yang membuat butir TIDAK ikut setujui massal: butuh mata manusia.
# Minimum dari spec: mirip-tinggi, placeholder, konflik-heuristik. Ditambah yang skornya tak bisa
# dipercaya: tidak-terpetakan (jawaban tak ditemukan, skor 0), tanpa-screenshot (skor dibatasi gerbang),
# agy-gagal (penilaian gagal), segmentasi-agy (potongan jawaban ditebak). confidence-rendah sengaja
# TIDAK dikecualikan: ambang pilihan asisten yang menentukannya.
FLAG_TAK_AMAN_MASSAL = frozenset({"mirip-tinggi", "placeholder", "konflik-heuristik", "tidak-terpetakan",
                                  "tanpa-screenshot", "agy-gagal", "segmentasi-agy"})
# Dihitung saat dibaca dari MAE nilai buta (kalibrasi.butir_kalibrasi_buruk), tidak pernah ditulis ke kolom flag.
FLAG_KALIBRASI_BURUK = "kalibrasi-buruk"
FLAG_NIM_GANDA = "nim-ganda"  # ditambahkan simpan_laporan, bukan merger
# Nilai status per pemilik (CONTEXT.md). Kamus label web (web/umum.LABEL_STATUS) harus memuat semuanya.
STATUS_LAPORAN = ("dinilai", "sebagian", "gagal-ingest", "gagal-nilai", "modul-berbeda")
STATUS_BUTIR = ("otomatis", "perlu_dicek", "menunggu")
STATUS_BATCH = ("berjalan", "selesai", "dibatalkan", "gagal", "terputus")
STATUS_JOB = STATUS_BATCH
CATATAN_NILAI_BUTA = "nilai-buta"  # override_log: override yang berasal dari nilai buta lengkap


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k in _JSON:
        if k in d and isinstance(d[k], str):
            d[k] = json.loads(d[k])
    if "skor_otomatis" in d:
        d["skor_akhir"] = d["skor_override"] if d["skor_override"] is not None else d["skor_otomatis"]
    if "disetujui" in d:
        d["disetujui"] = bool(d["disetujui"])
    return d


def _job(r: dict) -> dict:
    try:
        r["argumen"] = json.loads(r.get("argumen") or "{}")
    except ValueError:
        r["argumen"] = {}
    return r


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._tx() as c:
            for stmt in _SKEMA.split(";\n"):
                if stmt.strip():
                    c.execute(stmt)
            ada = {r["name"] for r in c.execute("PRAGMA table_info(batch)").fetchall()}
            for kol in ("status", "pesan", "folder"):
                if kol not in ada:
                    c.execute(f"ALTER TABLE batch ADD COLUMN {kol} TEXT")
            if "log_path" not in ada:
                c.execute("ALTER TABLE batch ADD COLUMN log_path TEXT")
            if "paksa" not in ada:
                c.execute("ALTER TABLE batch ADD COLUMN paksa INTEGER NOT NULL DEFAULT 0")
            ada = {r["name"] for r in c.execute("PRAGMA table_info(jawaban)").fetchall()}
            if "halaman" not in ada:
                c.execute("ALTER TABLE jawaban ADD COLUMN halaman INTEGER")
            ada = {r["name"] for r in c.execute("PRAGMA table_info(butir_nilai)").fetchall()}
            if "mirip_dengan" not in ada:  # NIM laporan lain yang jawabannya paling mirip (bukan vonis)
                c.execute("ALTER TABLE butir_nilai ADD COLUMN mirip_dengan TEXT")
            if "mirip_skor" not in ada:
                c.execute("ALTER TABLE butir_nilai ADD COLUMN mirip_skor REAL")
            ada = {r["name"] for r in c.execute("PRAGMA table_info(override_log)").fetchall()}
            if "catatan" not in ada:
                c.execute("ALTER TABLE override_log ADD COLUMN catatan TEXT")
            if "disetujui_lama" not in ada:
                c.execute("ALTER TABLE override_log ADD COLUMN disetujui_lama INTEGER")
            if "skor_otomatis_lama" not in ada:  # skor otomatis saat entri dibuat (anti-setujui skor yang belum ditinjau)
                c.execute("ALTER TABLE override_log ADD COLUMN skor_otomatis_lama REAL")
            ada = {r["name"] for r in c.execute("PRAGMA table_info(nilai_buta)").fetchall()}
            if "laporan_id" not in ada:  # laporan sampel tempat nilai buta diberikan; kosong = impor/lama
                c.execute("ALTER TABLE nilai_buta ADD COLUMN laporan_id INTEGER")

    @contextmanager
    def _tx(self):
        c = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA busy_timeout=5000")
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")
        finally:
            c.close()

    def buat_batch(self, modul: int, model: str, folder: str | None = None, paksa: bool = False) -> int:
        """``folder``: folder sumber laporan (untuk melanjutkan batch dengan --batch).
        ``paksa``: batch dinilai dengan --paksa-modul (dipakai lagi saat dilanjutkan)."""
        with self._tx() as c:
            return c.execute("INSERT INTO batch(modul, model, dibuat, folder, paksa) VALUES (?,?,?,?,?)",
                             (modul, model, _now(), folder, int(bool(paksa)))).lastrowid

    def set_batch_paksa(self, batch_id: int) -> None:
        with self._tx() as c:
            c.execute("UPDATE batch SET paksa=1 WHERE id=?", (batch_id,))

    def set_batch_log(self, batch_id: int, path: str) -> None:
        """Catat jalur berkas log JSONL batch (diisi server, bukan input pengguna)."""
        with self._tx() as c:
            c.execute("UPDATE batch SET log_path=? WHERE id=?", (path, batch_id))

    def set_batch_folder(self, batch_id: int, folder: str) -> None:
        """Isi folder sumber batch bila belum tercatat (batch lama)."""
        with self._tx() as c:
            c.execute("UPDATE batch SET folder=? WHERE id=? AND folder IS NULL", (folder, batch_id))

    def set_batch_status(self, batch_id: int, status: str, pesan: str | None = None) -> None:
        with self._tx() as c:
            c.execute("UPDATE batch SET status=?, pesan=? WHERE id=?", (status, pesan, batch_id))

    def hapus_batch(self, batch_id: int, uploads: Path | None = None) -> None:
        """Hapus batch beserta laporan, butir, jawaban, dan override_log-nya (satu transaksi).

        Folder sumber ikut dihapus hanya bila ``uploads`` diberikan dan folder itu berada di
        bawah ``uploads`` (setelah resolve; bukan ``uploads`` sendiri, bukan symlink).
        Folder lokal milik pengguna tidak pernah disentuh. Riwayat job dibiarkan."""
        info = self.get_batch(batch_id)
        lain: list[str] = []
        with self._tx() as c:
            sub = "SELECT id FROM laporan WHERE batch_id=?"
            for tabel in ("override_log", "jawaban", "butir_nilai"):
                c.execute(f"DELETE FROM {tabel} WHERE laporan_id IN ({sub})", (batch_id,))
            c.execute("DELETE FROM sampel_kalibrasi WHERE batch_id=?", (batch_id,))
            c.execute("DELETE FROM laporan WHERE batch_id=?", (batch_id,))
            c.execute("DELETE FROM batch WHERE id=?", (batch_id,))
            lain = [r["folder"] for r in c.execute("SELECT folder FROM batch WHERE folder IS NOT NULL")]
        folder = (info or {}).get("folder")
        if uploads is None or not folder:
            return
        try:
            p = Path(folder)
            asli, akar = p.resolve(), Path(uploads).resolve()
            if p.is_symlink() or not p.is_dir() or asli == akar or not asli.is_relative_to(akar):
                return
            for f in lain:  # batch lain yang memakai folder ini (atau isinya / pemuatnya) tetap butuh berkasnya
                q = Path(f).resolve()
                if q.is_relative_to(asli) or asli.is_relative_to(q):
                    return
            shutil.rmtree(asli)
        except OSError:
            pass  # berkas unggahan yang tertinggal tidak menggagalkan penghapusan data

    def tandai_terputus(self, pesan) -> int:
        """Batch yang tertinggal 'berjalan' dari proses sebelumnya -> 'terputus'.

        ``pesan``: teks, atau fungsi (baris batch -> teks) untuk pesan per batch."""
        with self._tx() as c:
            rows = c.execute("SELECT * FROM batch WHERE status='berjalan'").fetchall()
            for r in rows:
                teks = pesan(dict(r)) if callable(pesan) else pesan
                c.execute("UPDATE batch SET status='terputus', pesan=? WHERE id=?", (teks, r["id"]))
            return len(rows)

    def buat_job(self, jenis: str, argumen: dict, batch_id: int | None = None) -> int:
        with self._tx() as c:
            return c.execute(
                "INSERT INTO job(jenis, argumen, batch_id, status, dibuat) VALUES (?,?,?,'berjalan',?)",
                (jenis, json.dumps(argumen, ensure_ascii=False, default=str), batch_id, _now())).lastrowid

    def set_job(self, job_id: int, status: str, pesan: str | None = None,
                log_path: str | None = None) -> None:
        """Ubah status/pesan job; ``log_path`` hanya ditimpa bila diberikan.
        Status selain 'berjalan' mengisi waktu selesai."""
        with self._tx() as c:
            c.execute(
                "UPDATE job SET status=?, pesan=?, log_path=COALESCE(?, log_path), "
                "selesai=CASE WHEN ?='berjalan' THEN NULL ELSE ? END WHERE id=?",
                (status, pesan, log_path, status, _now(), job_id))

    def get_job(self, job_id: int) -> dict | None:
        if not -(2**63) <= job_id < 2**63:  # di luar INTEGER SQLite: pasti tidak ada (hindari OverflowError)
            return None
        rows = self._all("SELECT * FROM job WHERE id=?", (job_id,))
        return _job(rows[0]) if rows else None

    def daftar_job(self, batas: int = 50) -> list[dict]:
        """Job terbaru dulu."""
        return [_job(r) for r in self._all("SELECT * FROM job ORDER BY id DESC LIMIT ?", (batas,))]

    def tandai_job_terputus(self) -> int:
        """Job yang tertinggal 'berjalan' dari proses sebelumnya -> 'terputus'."""
        with self._tx() as c:
            return c.execute(
                "UPDATE job SET status='terputus', pesan='terputus: server berhenti', selesai=? "
                "WHERE status='berjalan'", (_now(),)).rowcount

    def simpan_laporan(self, batch_id: int, nim: str | None, nama: str | None, file: str,
                       status: str, alasan: str | None = None) -> int:
        with self._tx() as c:
            c.execute(
                "INSERT INTO laporan(batch_id, nim, nama, file, status, alasan) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(batch_id, file) DO UPDATE SET nim=excluded.nim, nama=excluded.nama, "
                "status=excluded.status, alasan=excluded.alasan", (batch_id, nim, nama, file, status, alasan))
            lid = c.execute("SELECT id FROM laporan WHERE batch_id=? AND file=?", (batch_id, file)).fetchone()[0]
            if nim:
                rows = c.execute("SELECT id, flag FROM laporan WHERE batch_id=? AND nim=?", (batch_id, nim)).fetchall()
                if len(rows) > 1:
                    for r in rows:
                        fl = json.loads(r["flag"])
                        if FLAG_NIM_GANDA not in fl:
                            c.execute("UPDATE laporan SET flag=? WHERE id=?",
                                      (json.dumps(fl + [FLAG_NIM_GANDA]), r["id"]))
            return lid

    def simpan_butir(self, laporan_id: int, butir_id: str, rasio: float | None,
                     skor_otomatis: float | None, confidence: float | None, feedback: str,
                     bukti: list[str], flag: list[str], status: str, kriteria: list[dict],
                     tokens: int, mirip_dengan: str | None = None, mirip_skor: float | None = None) -> None:
        """Upsert hasil otomatis. Override/feedback asisten dipertahankan, tetapi bila
        skor_otomatis berubah, persetujuan (disetujui) dihapus dan dicatat di override_log.
        ``mirip_dengan``/``mirip_skor``: NIM laporan lain di batch yang jawabannya paling mirip dan rasionya
        (untuk halaman Bandingkan); ikut diperbarui bersama hasil otomatis. Penilaian ulang tanpa pasangan
        (tidak ada jawaban lain yang mirip) MENGOSONGKAN keduanya ke NULL, sama seperti flag yang ikut ditimpa."""
        with self._tx() as c:
            lama = c.execute("SELECT skor_otomatis, skor_override, feedback_override, disetujui "
                             "FROM butir_nilai WHERE laporan_id=? AND butir_id=?",
                             (laporan_id, butir_id)).fetchone()
            if lama is not None and lama["disetujui"] and lama["skor_otomatis"] != skor_otomatis:
                c.execute("UPDATE butir_nilai SET disetujui=0 WHERE laporan_id=? AND butir_id=?",
                          (laporan_id, butir_id))
                c.execute("INSERT INTO override_log(laporan_id, butir_id, skor_lama, skor_baru, "
                          "feedback_lama, feedback_baru, disetujui, waktu, catatan, disetujui_lama, "
                          "skor_otomatis_lama) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (laporan_id, butir_id, lama["skor_override"], lama["skor_override"],
                           lama["feedback_override"], lama["feedback_override"], 0, _now(),
                           _CATATAN_OTOMATIS, 1, lama["skor_otomatis"]))
            c.execute(
                "INSERT INTO butir_nilai(laporan_id, butir_id, rasio_agy, skor_otomatis, confidence, feedback, "
                "bukti, flag, kriteria, status, tokens, mirip_dengan, mirip_skor) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(laporan_id, butir_id) DO UPDATE SET rasio_agy=excluded.rasio_agy, "
                "skor_otomatis=excluded.skor_otomatis, confidence=excluded.confidence, "
                "feedback=excluded.feedback, bukti=excluded.bukti, flag=excluded.flag, "
                "kriteria=excluded.kriteria, status=excluded.status, tokens=excluded.tokens, "
                "mirip_dengan=excluded.mirip_dengan, mirip_skor=excluded.mirip_skor",
                (laporan_id, butir_id, rasio, skor_otomatis, confidence, feedback,
                 json.dumps(bukti), json.dumps(flag), json.dumps(kriteria), status, tokens,
                 mirip_dengan, mirip_skor))

    def isi_mirip(self, laporan_id: int, butir_id: str, nim: str, skor: float) -> None:
        """Backfill pasangan mirip untuk butir lama (NULL) saat batch dilanjutkan; tidak pernah menimpa
        pasangan yang sudah ada, dan skor/flag/persetujuan tidak disentuh."""
        with self._tx() as c:
            c.execute("UPDATE butir_nilai SET mirip_dengan=?, mirip_skor=? "
                      "WHERE laporan_id=? AND butir_id=? AND mirip_dengan IS NULL",
                      (nim, skor, laporan_id, butir_id))

    def cari_laporan(self, q: str, batas: int = 20) -> list[dict]:
        """Laporan yang NIM, nama, atau nama berkasnya memuat ``q`` (tanpa membedakan huruf besar).
        Wildcard LIKE di ``q`` di-escape; NIM berawalan ``q`` didahulukan, lalu batch terbaru.
        Hanya kolom identitas yang dikembalikan (tanpa jawaban/feedback)."""
        pola = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        isi, awal = f"%{pola}%", f"{pola}%"
        return self._all(
            "SELECT l.id, l.nim, l.nama, l.file, l.batch_id, b.modul FROM laporan l JOIN batch b ON b.id=l.batch_id "
            "WHERE l.nim LIKE ? ESCAPE '\\' OR l.nama LIKE ? ESCAPE '\\' OR l.file LIKE ? ESCAPE '\\' "
            "ORDER BY CASE WHEN l.nim LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END, l.batch_id DESC, l.id LIMIT ?",
            (isi, isi, isi, awal, max(0, int(batas))))

    def set_override(self, laporan_id: int, butir_id: str, skor: float | None,
                     feedback: str | None, disetujui: bool, catatan: str | None = None) -> None:
        """skor/feedback None = tidak diubah. skor_otomatis tidak pernah disentuh. ``catatan`` masuk override_log."""
        with self._tx() as c:
            self._tulis_override(c, laporan_id, butir_id, skor, feedback, disetujui, catatan)

    @staticmethod
    def _tulis_override(c, laporan_id: int, butir_id: str, skor: float | None, feedback: str | None,
                        disetujui: bool, catatan: str | None) -> None:
        r = c.execute("SELECT skor_override, feedback_override, disetujui, skor_otomatis FROM butir_nilai "
                      "WHERE laporan_id=? AND butir_id=?", (laporan_id, butir_id)).fetchone()
        if r is None:
            raise KeyError((laporan_id, butir_id))
        baru_s = r["skor_override"] if skor is None else skor
        baru_f = r["feedback_override"] if feedback is None else feedback
        c.execute("UPDATE butir_nilai SET skor_override=?, feedback_override=?, disetujui=? "
                  "WHERE laporan_id=? AND butir_id=?",
                  (baru_s, baru_f, int(disetujui), laporan_id, butir_id))
        c.execute("INSERT INTO override_log(laporan_id, butir_id, skor_lama, skor_baru, feedback_lama, "
                  "feedback_baru, disetujui, waktu, catatan, disetujui_lama, skor_otomatis_lama) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (laporan_id, butir_id, r["skor_override"], baru_s, r["feedback_override"],
                   baru_f, int(disetujui), _now(), catatan, r["disetujui"], r["skor_otomatis"]))

    def hapus_override(self, laporan_id: int, butir_id: str) -> None:
        """Kembalikan butir ke nilai otomatis: hapus override skor/feedback dan persetujuan."""
        with self._tx() as c:
            r = c.execute("SELECT skor_override, feedback_override, disetujui, skor_otomatis FROM butir_nilai "
                          "WHERE laporan_id=? AND butir_id=?", (laporan_id, butir_id)).fetchone()
            if r is None:
                raise KeyError((laporan_id, butir_id))
            c.execute("UPDATE butir_nilai SET skor_override=NULL, feedback_override=NULL, disetujui=0 "
                      "WHERE laporan_id=? AND butir_id=?", (laporan_id, butir_id))
            c.execute("INSERT INTO override_log(laporan_id, butir_id, skor_lama, skor_baru, feedback_lama, "
                      "feedback_baru, disetujui, waktu, disetujui_lama, skor_otomatis_lama) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (laporan_id, butir_id, r["skor_override"], None, r["feedback_override"],
                       None, 0, _now(), r["disetujui"], r["skor_otomatis"]))

    def setujui_massal(self, batch_id: int, ambang: float, laporan_id: int | None = None,
                       hanya_hitung: bool = False, kalibrasi_buruk: Collection[str] = ()) -> int:
        """Setujui sekaligus butir yang aman disetujui tanpa dibuka satu per satu; kembalikan jumlahnya.

        Syarat butir: status ``perlu_dicek``, belum disetujui, punya skor_akhir, ``confidence >= ambang``,
        tidak berflag apa pun dari ``FLAG_TAK_AMAN_MASSAL``, dan butir_id-nya tidak di ``kalibrasi_buruk``. Semua persetujuan ditulis dalam SATU
        transaksi (semua atau tidak sama sekali); tiap butir dicatat di override_log dengan
        catatan ``setujui-massal`` beserta keadaan sebelumnya. ``hanya_hitung`` tidak mengubah apa pun.
        ``laporan_id`` membatasi ke satu laporan."""
        if not -(2**63) <= batch_id < 2**63 or (laporan_id is not None and not -(2**63) <= laporan_id < 2**63):
            return 0
        sql = ("SELECT b.laporan_id, b.butir_id, b.skor_override, b.feedback_override, b.confidence, b.flag, b.skor_otomatis "
               "FROM butir_nilai b JOIN laporan l ON l.id=b.laporan_id "
               "WHERE l.batch_id=? AND b.status='perlu_dicek' AND b.disetujui=0 "
               "AND COALESCE(b.skor_override, b.skor_otomatis) IS NOT NULL AND b.confidence IS NOT NULL")
        args: list = [batch_id]
        if laporan_id is not None:
            sql += " AND b.laporan_id=?"
            args.append(laporan_id)
        with self._tx() as c:
            layak = [r for r in c.execute(sql + " ORDER BY b.laporan_id, b.rowid", args).fetchall()
                     if r["confidence"] >= ambang and r["butir_id"] not in kalibrasi_buruk
                     and not FLAG_TAK_AMAN_MASSAL.intersection(json.loads(r["flag"]))]
            if hanya_hitung:
                return len(layak)
            for r in layak:
                c.execute("UPDATE butir_nilai SET disetujui=1 WHERE laporan_id=? AND butir_id=?",
                          (r["laporan_id"], r["butir_id"]))
                c.execute("INSERT INTO override_log(laporan_id, butir_id, skor_lama, skor_baru, feedback_lama, "
                          "feedback_baru, disetujui, waktu, catatan, disetujui_lama, skor_otomatis_lama) "
                          "VALUES (?,?,?,?,?,?,?,?,?,0,?)",
                          (r["laporan_id"], r["butir_id"], r["skor_override"], r["skor_override"],
                           r["feedback_override"], r["feedback_override"], 1, _now(), "setujui-massal",
                           r["skor_otomatis"]))
            return len(layak)

    def riwayat_butir(self, laporan_id: int, butir_id: str) -> list[dict]:
        """Perubahan satu butir dari override_log, terbaru dulu (id menurun)."""
        if not -(2**63) <= laporan_id < 2**63:
            return []
        with self._read() as c:
            rows = c.execute("SELECT * FROM override_log WHERE laporan_id=? AND butir_id=? ORDER BY id DESC",
                             (laporan_id, butir_id)).fetchall()
        return [dict(r) for r in rows]

    def butir_beririwayat(self, laporan_id: int) -> set[str]:
        """butir_id di laporan ini yang punya entri riwayat (untuk menampilkan tombol Urungkan)."""
        if not -(2**63) <= laporan_id < 2**63:
            return set()
        with self._read() as c:
            return {r[0] for r in c.execute(
                "SELECT DISTINCT butir_id FROM override_log WHERE laporan_id=?", (laporan_id,)).fetchall()}

    def urungkan(self, laporan_id: int, butir_id: str) -> bool:
        """Kembalikan butir ke keadaan SEBELUM perubahan terakhir yang belum dibatalkan.

        Aturan: riwayat hanya bertambah. Entri ``urungkan`` membatalkan satu entri biasa terdekat di
        bawahnya yang belum dibatalkan (seperti tumpukan), jadi urungkan berulang berjalan mundur
        dan entri urungkan sendiri tidak pernah dibatalkan (tanpa redo, tanpa putaran). Pencabutan
        persetujuan otomatis oleh sistem (skor otomatis berubah) tidak bisa diurungkan: menyalakan
        kembali persetujuan atas skor lain menyesatkan. Hasil False bila tidak ada yang bisa diurungkan."""
        if not -(2**63) <= laporan_id < 2**63:
            return False
        with self._tx() as c:
            cur = c.execute("SELECT skor_override, feedback_override, disetujui, skor_otomatis FROM butir_nilai "
                            "WHERE laporan_id=? AND butir_id=?", (laporan_id, butir_id)).fetchone()
            if cur is None:
                return False
            log = c.execute("SELECT * FROM override_log WHERE laporan_id=? AND butir_id=? ORDER BY id DESC",
                            (laporan_id, butir_id)).fetchall()
            tunda, target, sebelumnya = 0, None, 0
            for i, e in enumerate(log):
                if e["catatan"] == _CATATAN_URUNGKAN:
                    tunda += 1
                elif tunda:
                    tunda -= 1
                else:
                    target = e
                    sebelumnya = log[i + 1]["disetujui"] if i + 1 < len(log) else 0
                    break
            if target is None or target["catatan"] == _CATATAN_OTOMATIS:
                return False
            lama_setuju = target["disetujui_lama"] if target["disetujui_lama"] is not None else sebelumnya
            if lama_setuju and target["skor_lama"] is None:
                # Memulihkan persetujuan ATAS SKOR OTOMATIS: hanya sah bila skor itu masih yang sama
                # dengan saat entri dibuat. Skor berubah -> tolak (tidak ada yang diurungkan); tanpa
                # catatan skor (baris lama) -> konservatif, pulihkan tanpa persetujuan.
                snap = target["skor_otomatis_lama"]
                if snap is not None and snap != cur["skor_otomatis"]:
                    return False
                if snap is None:
                    lama_setuju = 0
            c.execute("UPDATE butir_nilai SET skor_override=?, feedback_override=?, disetujui=? "
                      "WHERE laporan_id=? AND butir_id=?",
                      (target["skor_lama"], target["feedback_lama"], lama_setuju, laporan_id, butir_id))
            c.execute("INSERT INTO override_log(laporan_id, butir_id, skor_lama, skor_baru, feedback_lama, "
                      "feedback_baru, disetujui, waktu, catatan, disetujui_lama, skor_otomatis_lama) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (laporan_id, butir_id, cur["skor_override"], target["skor_lama"],
                       cur["feedback_override"], target["feedback_lama"], lama_setuju, _now(),
                       _CATATAN_URUNGKAN, cur["disetujui"], cur["skor_otomatis"]))
            return True

    def simpan_jawaban(self, laporan_id: int, butir_id: str, teks: str, gambar: list[str],
                       terpetakan: bool, halaman: int | None = None) -> None:
        """Teks jawaban dan path gambar (relatif terhadap folder kerja) untuk halaman review."""
        with self._tx() as c:
            c.execute(
                "INSERT INTO jawaban(laporan_id, butir_id, teks, gambar, terpetakan, halaman) "
                "VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(laporan_id, butir_id) DO UPDATE SET teks=excluded.teks, "
                "gambar=excluded.gambar, terpetakan=excluded.terpetakan, halaman=excluded.halaman",
                (laporan_id, butir_id, teks, json.dumps(gambar), int(terpetakan), halaman))

    def sisip_jawaban_bila_tiada(self, laporan_id: int, butir_id: str, teks: str, gambar: list[str],
                                 terpetakan: bool, halaman: int | None = None) -> None:
        """Resume laporan sangat lama tanpa baris jawaban: sisipkan teks/gambar/halaman dari segmentasi
        baru. Baris yang sudah ada tidak pernah ditimpa; tabel nilai tidak disentuh."""
        with self._tx() as c:
            c.execute(
                "INSERT INTO jawaban(laporan_id, butir_id, teks, gambar, terpetakan, halaman) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(laporan_id, butir_id) DO NOTHING",
                (laporan_id, butir_id, teks, json.dumps(gambar), int(terpetakan), halaman))

    def isi_halaman_jawaban(self, laporan_id: int, butir_id: str, halaman: int | None) -> None:
        """Backfill halaman untuk jawaban lama (NULL); tidak pernah menimpa nilai yang sudah ada."""
        if halaman is None:
            return
        with self._tx() as c:
            c.execute("UPDATE jawaban SET halaman=? WHERE laporan_id=? AND butir_id=? AND halaman IS NULL",
                      (halaman, laporan_id, butir_id))

    def jawaban_laporan(self, laporan_id: int) -> dict[str, dict]:
        if not -(2**63) <= laporan_id < 2**63:  # di luar INTEGER SQLite: pasti tidak ada (hindari OverflowError)
            return {}
        with self._read() as c:
            rows = c.execute("SELECT * FROM jawaban WHERE laporan_id=?", (laporan_id,)).fetchall()
        return {r["butir_id"]: {"teks": r["teks"], "gambar": json.loads(r["gambar"]),
                                "terpetakan": bool(r["terpetakan"]), "halaman": r["halaman"]} for r in rows}

    def get_laporan(self, laporan_id: int) -> dict | None:
        if not -(2**63) <= laporan_id < 2**63:  # di luar INTEGER SQLite: pasti tidak ada
            return None
        rows = self._all("SELECT * FROM laporan WHERE id=?", (laporan_id,))
        return rows[0] if rows else None

    def get_batch(self, batch_id: int) -> dict | None:
        if not -(2**63) <= batch_id < 2**63:  # di luar INTEGER SQLite: pasti tidak ada (hindari OverflowError)
            return None
        rows = self._all("SELECT * FROM batch WHERE id=?", (batch_id,))
        return rows[0] if rows else None

    @contextmanager
    def _read(self):
        """Koneksi baca: tanpa BEGIN IMMEDIATE, tidak menunggu penulis (WAL)."""
        c = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA busy_timeout=5000")
            yield c
        finally:
            c.close()

    def _all(self, sql: str, args: tuple) -> list[dict]:
        with self._read() as c:
            return [_row(r) for r in c.execute(sql, args).fetchall()]

    def laporan_batch(self, batch_id: int) -> list[dict]:
        if not -(2**63) <= batch_id < 2**63:  # di luar INTEGER SQLite: pasti tidak ada (hindari OverflowError)
            return []
        return self._all("SELECT * FROM laporan WHERE batch_id=? ORDER BY id", (batch_id,))

    def butir_laporan(self, laporan_id: int) -> list[dict]:
        if not -(2**63) <= laporan_id < 2**63:  # di luar INTEGER SQLite: pasti tidak ada (hindari OverflowError)
            return []
        return self._all("SELECT * FROM butir_nilai WHERE laporan_id=? ORDER BY rowid", (laporan_id,))

    def antrean_review(self, batch_id: int, kalibrasi_buruk: Collection[str] = ()) -> list[dict]:
        """Butir berflag, berstatus menunggu/perlu_dicek, atau butir_id-nya di ``kalibrasi_buruk``, yang belum
        disetujui. Butir ``kalibrasi_buruk`` mendapat flag ``kalibrasi-buruk`` di hasil (tidak disimpan)."""
        if not -(2**63) <= batch_id < 2**63:  # di luar INTEGER SQLite: pasti tidak ada (hindari OverflowError)
            return []
        buruk = sorted(kalibrasi_buruk)
        rows = self._all(
            "SELECT b.*, l.nim, l.nama, l.file FROM butir_nilai b JOIN laporan l ON l.id=b.laporan_id "
            "WHERE l.batch_id=? AND b.disetujui=0 AND (b.flag != '[]' OR b.status IN ('menunggu','perlu_dicek') "
            f"OR b.butir_id IN ({','.join('?' * len(buruk))})) ORDER BY l.id, b.rowid", (batch_id, *buruk))
        for r in rows:
            if r["butir_id"] in kalibrasi_buruk:
                r["flag"].append(FLAG_KALIBRASI_BURUK)
        return rows

    def sampel_batch(self, batch_id: int) -> list[dict]:
        """Laporan sampel kalibrasi batch, urut sesuai pilihan."""
        if not -(2**63) <= batch_id < 2**63:  # di luar INTEGER SQLite: pasti tidak ada (hindari OverflowError)
            return []
        return self._all("SELECT l.* FROM sampel_kalibrasi s JOIN laporan l ON l.id=s.laporan_id "
                         "WHERE s.batch_id=? ORDER BY s.urutan", (batch_id,))

    def simpan_sampel(self, batch_id: int, laporan_ids: list[int]) -> None:
        """Simpan pilihan sampel, kecuali batch sudah punya sampel (dua permintaan bersamaan: yang pertama menang)."""
        with self._tx() as c:
            if c.execute("SELECT 1 FROM sampel_kalibrasi WHERE batch_id=?", (batch_id,)).fetchone():
                return
            c.executemany("INSERT INTO sampel_kalibrasi(batch_id, laporan_id, urutan) VALUES (?,?,?)",
                          [(batch_id, lid, i) for i, lid in enumerate(laporan_ids)])

    def ganti_sampel(self, batch_id: int, lama: int, baru: int) -> bool:
        """False bila sampel sudah berubah lebih dulu (``lama`` bukan sampel lagi atau ``baru`` sudah sampel)."""
        with self._tx() as c:
            if c.execute("SELECT 1 FROM sampel_kalibrasi WHERE batch_id=? AND laporan_id=?",
                         (batch_id, baru)).fetchone():
                return False
            return c.execute("UPDATE sampel_kalibrasi SET laporan_id=? WHERE batch_id=? AND laporan_id=?",
                             (baru, batch_id, lama)).rowcount == 1

    def simpan_nilai_buta(self, modul: int, nim: str, butir_id: str, skor: float, kriteria: list[dict],
                          rubrik_versi: str | None, sumber: str) -> None:
        """Upsert nilai buta satu butir; menyimpan ulang menimpa baris lama."""
        with self._tx() as c:
            self._tulis_nilai_buta(c, modul, nim, butir_id, skor, kriteria, rubrik_versi, sumber, None)

    @staticmethod
    def _tulis_nilai_buta(c, modul: int, nim: str, butir_id: str, skor: float, kriteria: list[dict],
                          rubrik_versi: str | None, sumber: str, laporan_id: int | None) -> None:
        c.execute("INSERT OR REPLACE INTO nilai_buta(modul, nim, butir_id, skor, kriteria, rubrik_versi, sumber, "
                  "waktu, laporan_id) VALUES (?,?,?,?,?,?,?,?,?)",
                  (modul, nim, butir_id, skor, json.dumps(kriteria), rubrik_versi, sumber, _now(), laporan_id))

    def simpan_nilai_buta_sampel(self, laporan_id: int, modul: int, nim: str, butir_id: str, skor: float,
                                 kriteria: list[dict], rubrik_versi: str, wajib: set[str]) -> None:
        """Simpan nilai buta yang diberikan di laporan sampel ini. Begitu semua butir ``wajib`` punya nilai buta
        dari laporan ini (bukan dari batch lain atau impor), nilainya menjadi override yang disetujui dalam
        transaksi yang sama. Butir yang sudah pernah mendapatkannya hanya diperbarui saat butir itu sendiri
        disimpan ulang, jadi persetujuan yang dicabut penilaian ulang tidak dinyalakan lagi diam-diam."""
        with self._tx() as c:
            self._tulis_nilai_buta(c, modul, nim, butir_id, skor, kriteria, rubrik_versi, "buta", laporan_id)
            buta = {r["butir_id"]: r["skor"] for r in c.execute(
                "SELECT butir_id, skor FROM nilai_buta WHERE modul=? AND nim=? AND laporan_id=?",
                (modul, nim, laporan_id))}
            if not wajib <= buta.keys():
                return
            sudah = {r["butir_id"] for r in c.execute(
                "SELECT DISTINCT butir_id FROM override_log WHERE laporan_id=? AND catatan=?",
                (laporan_id, CATATAN_NILAI_BUTA))}
            # butir tanpa baris butir_nilai (belum pernah dinilai engine) tidak punya tempat override
            for r in c.execute("SELECT butir_id FROM butir_nilai WHERE laporan_id=?", (laporan_id,)).fetchall():
                bi = r["butir_id"]
                if bi in buta and (bi == butir_id or bi not in sudah):
                    self._tulis_override(c, laporan_id, bi, buta[bi], None, True, CATATAN_NILAI_BUTA)

    def override_log_batch(self, batch_id: int) -> list[dict]:
        """Semua entri override_log laporan di batch, urut id."""
        return self._all("SELECT o.* FROM override_log o JOIN laporan l ON l.id = o.laporan_id "
                         "WHERE l.batch_id=? ORDER BY o.id", (batch_id,))

    def nilai_buta(self, modul: int, nim: str) -> dict[str, dict]:
        """Nilai buta satu mahasiswa per butir_id; ``kriteria`` sudah di-decode."""
        return {r["butir_id"]: r for r in self._all("SELECT * FROM nilai_buta WHERE modul=? AND nim=?", (modul, nim))}

    def batch_terakhir(self, modul: int) -> int | None:
        with self._read() as c:
            r = c.execute("SELECT MAX(id) FROM batch WHERE modul=?", (modul,)).fetchone()
            return r[0]

    def daftar_batch(self) -> list[dict]:
        return self._all("SELECT * FROM batch ORDER BY id", ())
