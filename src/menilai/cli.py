"""CLI Typer (spec 5.7)."""
from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path

import typer

from menilai.agy_runner import TIMEOUT_BAWAAN, AgyPenilai, cek_agy
from menilai.export import export_rows, tulis_csv, tulis_xlsx
from menilai.jejak import TAMPIL_LIVE, Jejak, baca_log, format_baris, ikuti_log, urai_baris
from menilai.penilai import AgyError, CachedPenilai
from menilai.rubrik import RubrikTidakValid, muat_semua
from menilai.service import grade_folder
from menilai.store import Store

app = typer.Typer(help="MENILAI: auto-penilaian laporan praktikum PSO", no_args_is_help=True)
rubric_app = typer.Typer(help="Perintah rubrik")
app.add_typer(rubric_app, name="rubric")

DataDir = typer.Option(Path("data"), "--data-dir", envvar="MENILAI_DATA",
                       help="Folder data (default ./data relatif terhadap folder kerja)")
RubricsDir = typer.Option(None, "--rubrics", envvar="MENILAI_RUBRICS",
                          help="Folder rubrik (default: ./rubrics, lalu rubrics/ di repo MENILAI)")
# rubrics/ di samping kode sumber (src/menilai/cli.py -> <repo>/rubrics) untuk instalasi editable.
REPO_RUBRICS = Path(__file__).resolve().parents[2] / "rubrics"


def _cari_rubrics(rubrics: Path | None) -> Path:
    if rubrics is not None:
        if not Path(rubrics).is_dir():
            typer.echo(f"Folder rubrik tidak ditemukan: {rubrics}", err=True)
            raise typer.Exit(1)
        return Path(rubrics)
    calon = [Path.cwd() / "rubrics", REPO_RUBRICS]
    for c in calon:
        if c.is_dir():
            return c
    typer.echo("Folder rubrik tidak ditemukan. Dicari: --rubrics / MENILAI_RUBRICS (tidak diisi), "
               + ", ".join(str(c) for c in calon), err=True)
    raise typer.Exit(1)


def _muat(rubrics: Path | None) -> dict:
    folder = _cari_rubrics(rubrics)
    try:
        semua = muat_semua(folder)
    except RubrikTidakValid as e:
        typer.echo(f"Rubrik tidak valid: {e}", err=True)
        raise typer.Exit(1)
    if not semua:
        typer.echo(f"Tidak ada rubrik modulNN.yaml di {folder}", err=True)
        raise typer.Exit(1)
    return semua


def _store(data_dir: Path) -> Store:
    return Store(data_dir / "menilai.db")


# --- live log -----------------------------------------------------------------

# event info yang dicetak live secara default (warn/error selalu dicetak)
TAMPIL_RINCI = TAMPIL_LIVE | {"cache_miss", "seg_cache_hit", "seg_cache_miss"}
HAPUS_BARIS = "\r\x1b[K"


def _stderr_tty() -> bool:
    try:
        return sys.stderr.isatty()
    except (AttributeError, ValueError):
        return False


class _Layar:
    """Baris live dan baris progres di stderr, lewat satu lock.

    TTY: setiap baris live menghapus baris progres, mencetak dirinya, lalu menggambar ulang
    progres. Bukan TTY: tanpa progres, tanpa \\r/ANSI; hanya baris live."""

    def __init__(self, rinci: bool, tty: bool):
        self.rinci = rinci
        self.tty = tty
        self.kunci = threading.Lock()
        self.progres = ""

    def _tulis(self, teks: str, nl: bool = True) -> None:
        # color=True: click tidak membuang kode ANSI (hanya dipakai saat TTY)
        typer.echo(teks, err=True, nl=nl, color=True if self.tty else None)

    def event(self, e: dict) -> None:
        jenis_tampil = TAMPIL_RINCI if self.rinci else TAMPIL_LIVE
        if e.get("level") not in ("warn", "error") and e.get("jenis") not in jenis_tampil:
            return
        baris = format_baris(e, rinci=self.rinci)
        with self.kunci:
            if self.tty:
                self._tulis(HAPUS_BARIS + baris)
                if self.progres:
                    self._tulis(self.progres, nl=False)
            else:
                self._tulis(baris)

    def progress(self, done: int, total: int) -> None:
        if not self.tty:
            return
        with self.kunci:
            self.progres = f"{done}/{total} butir"
            self._tulis(HAPUS_BARIS + self.progres, nl=False)

    def tutup(self) -> None:
        with self.kunci:
            if self.tty and self.progres:
                self._tulis("")
            self.progres = ""


def _siapkan_log_dir(log_dir: Path) -> Path | None:
    """Pastikan folder log bisa ditulis; bila tidak: satu peringatan, lanjut tanpa berkas log."""
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=log_dir):
            pass
        return log_dir
    except OSError as e:
        typer.echo(f"Peringatan: log tidak bisa ditulis ke {log_dir} ({e}); "
                   "penilaian tetap jalan tanpa berkas log", err=True)
        return None


def _durasi(detik: float) -> str:
    if detik < 60:
        return f"{detik:.1f} d"
    m, d = divmod(int(detik), 60)
    if m < 60:
        return f"{m} m {d:02d} d"
    j, m = divmod(m, 60)
    return f"{j} j {m:02d} m"


def _ringkasan_jejak(r: dict, detik: float) -> str:
    return (f"{r['panggilan']} panggilan agy, {r['cache_hit']} cache hit, {r['retry']} retry, "
            f"{r['error']} error, {r['token']} token, {_durasi(detik)}")


@rubric_app.command("check")
def rubric_check(modul: int = typer.Argument(None), rubrics: Path = RubricsDir):
    """Validasi rubrik dan tampilkan bobot beserta sumbernya."""
    semua = _muat(rubrics)
    if modul is not None:
        if modul not in semua:
            typer.echo(f"Rubrik modul {modul} tidak ditemukan", err=True)
            raise typer.Exit(1)
        semua = {modul: semua[modul]}
    for m, r in sorted(semua.items()):
        typer.echo(f"Modul {m}: {r.judul} (sumber bobot: {r.sumber_bobot})")
        if r.sumber_bobot == "default":
            typer.echo("  [!] Bobot default, belum disahkan rapat asisten")
        for bag in r.bagian:
            typer.echo(f"  {bag.judul}: {bag.bobot:g}")
            for b in bag.butir:
                typer.echo(f"    {b.id} {b.judul}: {b.bobot:g}")
        typer.echo(f"  Total: {sum(b.bobot for b in r.bagian):g}")


@app.command()
def grade(
    folder: Path = typer.Argument(None, exists=True, file_okay=False,
                                  help="Folder laporan (boleh dihilangkan bila --batch menyimpan folder)"),
    modul: int = typer.Option(..., "--modul"),
    model: str = typer.Option(None, "--model", help="Model agy (default: model batch saat melanjutkan)"),
    jobs: int = typer.Option(4, "--jobs"),
    timeout: float = typer.Option(TIMEOUT_BAWAAN, "--timeout",
                                  help="Batas waktu agy per butir (detik); model -high bisa butuh >3 menit"),
    resume: bool = typer.Option(False, "--resume", help="Lanjutkan batch terakhir modul ini"),
    batch: int = typer.Option(None, "--batch", help="Lanjutkan batch ID ini (menyiratkan --resume)"),
    paksa_modul: bool = typer.Option(False, "--paksa-modul",
                                     help="Nilai dengan rubrik --modul walau modul di sampul berbeda"),
    live: bool = typer.Option(True, "--live/--tenang",
                              help="Cetak event penting ke stderr saat terjadi (default: live)"),
    verbose: bool = typer.Option(False, "--verbose", "-v",
                                 help="Live log rinci: model, durasi, token, argv, cache_miss"),
    log_dir: Path = typer.Option(None, "--log-dir", help="Folder log JSONL (default: <data-dir>/log)"),
    data_dir: Path = DataDir,
    rubrics: Path = RubricsDir,
):
    """Ingest, nilai, simpan ke DB (idempoten)."""
    semua = _muat(rubrics)
    if modul not in semua:
        typer.echo(f"Rubrik modul {modul} tidak ditemukan", err=True)
        raise typer.Exit(1)
    typer.echo(f"Data: {data_dir.resolve()}")
    store = _store(data_dir)
    if batch is not None:
        info = store.get_batch(batch)
        if info is None:
            typer.echo(f"Batch {batch} tidak ditemukan", err=True)
            raise typer.Exit(1)
        if info["modul"] != modul:
            typer.echo(f"Batch {batch} milik modul {info['modul']}, bukan modul {modul}", err=True)
            raise typer.Exit(1)
        if folder is None:
            if not info.get("folder"):
                typer.echo(f"Batch {batch} tidak menyimpan folder sumber; berikan FOLDER", err=True)
                raise typer.Exit(1)
            folder = Path(info["folder"])
            if not folder.is_dir():
                typer.echo(f"Folder batch {batch} tidak ada lagi: {folder}", err=True)
                raise typer.Exit(1)
        batch_id = batch
    else:
        batch_id = store.batch_terakhir(modul) if resume else None
        if resume and batch_id is None:
            typer.echo("Belum ada batch untuk dilanjutkan; membuat batch baru")
        info = store.get_batch(batch_id) if batch_id is not None else None
    if info is not None:
        model = model or info["model"]
        paksa_modul = paksa_modul or bool(info.get("paksa"))
    if folder is None:
        typer.echo("FOLDER wajib diisi (atau gunakan --batch ID dari batch yang menyimpan folder)", err=True)
        raise typer.Exit(2)
    model = model or "gemini-3.8-flash-medium"
    awal = time.monotonic()
    layar = _Layar(rinci=verbose, tty=_stderr_tty())
    jejak = Jejak(_siapkan_log_dir(log_dir or data_dir / "log"), tampil=layar.event if live else None)
    penilai = CachedPenilai(AgyPenilai(model=model, jejak=jejak, timeout=timeout), data_dir / "cache",
                            semua[modul].versi(), jejak=jejak)
    # Periksa model/login dulu: kombinasi yang ditolak agy tidak boleh baru ketahuan setelah
    # ratusan butir gagal dan berstatus "menunggu".
    typer.echo(f"Memeriksa agy (model {model})...")
    try:
        penilai.cek_konfigurasi()
    except AgyError as e:
        typer.echo(f"agy tidak bisa dipakai: {e}", err=True)
        typer.echo("Jalankan `menilai doctor` untuk melihat model yang tersedia dan status login.", err=True)
        if jejak.path is not None and jejak.path.exists():
            typer.echo(f"Log: {jejak.path}", err=True)
        raise typer.Exit(1)

    try:
        bid = grade_folder(folder, modul, store, penilai, semua, data_dir / "kerja", model,
                           jobs=jobs, progress=layar.progress, batch_id=batch_id,
                           paksa_modul=paksa_modul, jejak=jejak)
    finally:
        layar.tutup()
    if jejak.path is not None and jejak.path.exists():
        try:
            store.set_batch_log(bid, str(jejak.path))  # panel log Web UI juga melayani batch dari CLI
        except Exception:
            pass
    typer.echo(f"Batch {bid} selesai")
    pesan = (store.get_batch(bid) or {}).get("pesan")
    if pesan:
        typer.echo(pesan)
    if jejak.path is not None and jejak.path.exists():
        typer.echo(f"Log: {jejak.path}")
    typer.echo(_ringkasan_jejak(jejak.ringkasan(), time.monotonic() - awal))


def _log_terbaru(folder: Path) -> Path | None:
    # nama berkas memuat cap waktu UTC mulai run -> urutan nama = urutan mulai
    semua = sorted(folder.glob("grade-*.jsonl"), key=lambda p: p.stem) if folder.is_dir() else []
    return semua[-1] if semua else None


def _log_batch(folder: Path, batch_id: int) -> Path | None:
    """Run log (terbaru dulu) yang memuat event batch_mulai untuk batch ini."""
    if not folder.is_dir():
        return None
    for p in sorted(folder.glob("grade-*.jsonl"), key=lambda p: p.stem, reverse=True):
        try:
            events = baca_log(p)
        except OSError:
            continue
        if any(e.get("jenis") == "batch_mulai" and e.get("batch") == batch_id for e in events):
            return p
    return None


@app.command("log")
def log_cmd(
    batch: int = typer.Option(None, "--batch", help="Log run terbaru dari batch ID ini"),
    berkas: Path = typer.Option(None, "--berkas", help="Berkas log JSONL tertentu"),
    errors: bool = typer.Option(False, "--errors", help="Hanya event bertingkat error"),
    tail: int = typer.Option(None, "--tail", help="Hanya N event terakhir"),
    follow: bool = typer.Option(False, "--follow", "-f", help="Ikuti log yang sedang ditulis (Ctrl+C keluar)"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Tampilkan detail (model, durasi, token, stderr)"),
    log_dir: Path = typer.Option(None, "--log-dir", help="Folder log (default: <data-dir>/log)"),
    data_dir: Path = DataDir,
):
    """Tampilkan log proses agy (default: run terbaru)."""
    if batch is not None and berkas is not None:
        typer.echo("Pilih salah satu: --batch atau --berkas", err=True)
        raise typer.Exit(2)
    folder = log_dir or data_dir / "log"
    if berkas is not None:
        path = berkas
        if not path.is_file() and not follow:
            typer.echo(f"Berkas log tidak ditemukan: {path}", err=True)
            raise typer.Exit(1)
    elif batch is not None:
        path = _log_batch(folder, batch)
        if path is None:
            typer.echo(f"Log untuk batch {batch} tidak ditemukan di {folder}", err=True)
            raise typer.Exit(1)
    else:
        path = _log_terbaru(folder)
        if path is None:
            typer.echo(f"Belum ada log di {folder}. Log dibuat saat `menilai grade` berjalan.", err=True)
            raise typer.Exit(1)
    typer.echo(f"Log: {path}", err=True)

    def cetak(e: dict) -> None:
        if not errors or e.get("level") == "error":
            typer.echo(format_baris(e, rinci=verbose))

    if not follow:
        for e in baca_log(path, hanya_error=errors, batas=tail):
            cetak(e)
        return

    mulai = 0
    if tail is not None and path.is_file():
        # cuplikan awal dan titik mulai mengikuti dari satu pembacaan yang sama: tanpa dobel
        isi = path.read_bytes()
        mulai = isi.rfind(b"\n") + 1
        awal = [e for e in map(urai_baris, isi[:mulai].decode("utf-8", errors="replace").split("\n"))
                if e is not None and (not errors or e.get("level") == "error")]
        for e in (awal[-tail:] if tail > 0 else []):
            cetak(e)
    berhenti = threading.Event()
    try:
        for e in ikuti_log(path, berhenti, mulai=mulai):
            cetak(e)
    except KeyboardInterrupt:
        pass
    finally:
        berhenti.set()


@app.command()
def status(data_dir: Path = DataDir):
    """Ringkasan batch dan antrean perlu dicek."""
    store = _store(data_dir)
    batches = store.daftar_batch()
    if not batches:
        typer.echo("Belum ada batch")
        return
    for b in batches:
        lap = store.laporan_batch(b["id"])
        antre = store.antrean_review(b["id"])
        typer.echo(f"Batch {b['id']} modul {b['modul']} model {b['model']} ({b['dibuat']}): "
                   f"{len(lap)} laporan, {len(antre)} butir perlu dicek")
        if b.get("status"):
            typer.echo(f"  [{b['status']}] {b.get('pesan') or ''}".rstrip())
        for r in lap:
            if r["status"] not in ("dinilai",) or r["alasan"] or r["flag"]:
                typer.echo(f"  {r['file']} [{r['status']}] {r['alasan'] or ''} {' '.join(r['flag'])}".rstrip())


@app.command()
def review(
    modul: int = typer.Option(..., "--modul"),
    data_dir: Path = DataDir,
    rubrics: Path = RubricsDir,
):
    """Review dan override di terminal."""
    semua = _muat(rubrics)
    if modul not in semua:
        typer.echo(f"Rubrik modul {modul} tidak ditemukan", err=True)
        raise typer.Exit(1)
    store = _store(data_dir)
    bid = store.batch_terakhir(modul)
    if bid is None:
        typer.echo("Belum ada batch")
        raise typer.Exit(1)
    bobot = {b.id: b.bobot for b in semua[modul].semua_butir()}
    antre = store.antrean_review(bid)
    typer.echo(f"{len(antre)} butir perlu ditinjau")
    for i, r in enumerate(antre, 1):
        typer.echo(f"\n[{i}/{len(antre)}] {r['nim']} {r['nama']} butir {r['butir_id']} "
                   f"(maks {bobot.get(r['butir_id'])})")
        typer.echo(f"  skor otomatis: {r['skor_otomatis']}  confidence: {r['confidence']}  status: {r['status']}")
        typer.echo(f"  flag: {', '.join(r['flag']) or '-'}")
        for bk in r["bukti"]:
            typer.echo(f"  bukti: {bk}")
        typer.echo(f"  feedback: {r['feedback']}")
        while True:
            jawab = typer.prompt("Enter=terima, angka=override, s=lewati, q=keluar", default="",
                                 show_default=False).strip().lower()
            if jawab == "q":
                return
            if jawab == "s":
                break
            if jawab == "":
                if r["skor_akhir"] is None:
                    typer.echo("  Butir belum bernilai; masukkan angka atau s")
                    continue
                store.set_override(r["laporan_id"], r["butir_id"], None, None, True)
                break
            try:
                v = float(jawab.replace(",", "."))
            except ValueError:
                typer.echo("  Masukan tidak dikenali")
                continue
            if not 0 <= v <= bobot.get(r["butir_id"], 0):
                typer.echo(f"  Skor harus 0..{bobot.get(r['butir_id'])}")
                continue
            store.set_override(r["laporan_id"], r["butir_id"], v, None, True)
            break


@app.command()
def export(
    modul: int = typer.Option(..., "--modul"),
    format: str = typer.Option("csv", "--format"),
    out: Path = typer.Option(None, "--out"),
    data_dir: Path = DataDir,
    rubrics: Path = RubricsDir,
):
    """Ekspor nilai akhir dan feedback."""
    if format not in ("csv", "xlsx"):
        typer.echo("Format harus csv atau xlsx", err=True)
        raise typer.Exit(2)
    semua = _muat(rubrics)
    if modul not in semua:
        typer.echo(f"Rubrik modul {modul} tidak ditemukan", err=True)
        raise typer.Exit(1)
    rows = export_rows(_store(data_dir), modul, semua[modul])
    if not rows:
        typer.echo("Belum ada data untuk modul ini", err=True)
        raise typer.Exit(1)
    out = out or data_dir / "export" / f"modul{modul}.{format}"
    (tulis_csv if format == "csv" else tulis_xlsx)(rows, out)
    typer.echo(f"Ditulis: {out} ({len(rows)} baris)")


@app.command()
def calibrate(
    gold: Path = typer.Option(..., "--gold", exists=True, dir_okay=False, help="CSV gold: nim + kolom per butir"),
    modul: int = typer.Option(..., "--modul"),
    batch: int = typer.Option(None, "--batch", help="ID batch (default: terakhir untuk modul)"),
    data_dir: Path = DataDir,
    rubrics: Path = RubricsDir,
):
    """Bandingkan skor otomatis dengan gold set manual."""
    from menilai.kalibrasi import RASIO_BERMASALAH, bandingkan

    semua = _muat(rubrics)
    if modul not in semua:
        typer.echo(f"Rubrik modul {modul} tidak ditemukan", err=True)
        raise typer.Exit(1)
    store = _store(data_dir)
    bid = batch if batch is not None else store.batch_terakhir(modul)
    if bid is None:
        typer.echo("Belum ada batch", err=True)
        raise typer.Exit(1)
    info = store.get_batch(bid)
    if info is None or info["modul"] != modul:
        typer.echo(f"Batch {bid} tidak ditemukan untuk modul {modul}", err=True)
        raise typer.Exit(1)
    try:
        lap = bandingkan(gold, store, bid, semua[modul])
    except ValueError as e:
        typer.echo(f"Gold tidak valid: {e}", err=True)
        raise typer.Exit(1)
    bobot = {b.id: b.bobot for b in semua[modul].semua_butir()}
    typer.echo(f"Batch {bid}, modul {modul}")
    typer.echo(f"{'butir':<12}{'MAE':>8}{'bobot':>8}  flag")
    for b, m in lap.mae_per_butir.items():
        flag = "bermasalah" if b in lap.butir_bermasalah else ""
        typer.echo(f"{b:<12}{m:>8.2f}{bobot[b]:>8g}  {flag}".rstrip())
    if lap.mae_total is None:
        typer.echo("MAE total: n/a (tidak ada butir yang dibandingkan)")
    else:
        typer.echo(f"MAE total: {lap.mae_total:.2f}")
    typer.echo(f"(bermasalah = MAE > {RASIO_BERMASALAH:.0%} bobot butir)")
    if lap.total_gold:
        typer.echo(f"{'total':<12}{'gold':>8}{'sistem':>8}{'selisih':>9}  nim")
        for r in lap.total_gold:
            typer.echo(f"{'total':<12}{r['gold']:>8g}{r['sistem']:>8g}{r['selisih']:>9g}  {r['nim']}")
        typer.echo(f"MAE total (gold total): {lap.mae_total_gold:.2f}")
    if lap.total_tidak_lengkap:
        typer.echo(f"Total sistem belum lengkap (tidak dibandingkan): {', '.join(lap.total_tidak_lengkap)}")
    if lap.nim_tidak_ada:
        typer.echo(f"NIM gold tidak ada di batch: {', '.join(lap.nim_tidak_ada)}")
    if lap.butir_tidak_ada:
        typer.echo(f"Butir gold tanpa data di batch: {', '.join(lap.butir_tidak_ada)}")
    if lap.nim_tanpa_pasangan:
        typer.echo(f"NIM gold tanpa pasangan skor: {', '.join(lap.nim_tanpa_pasangan)}")
    if lap.nim_ganda_batch:
        typer.echo(f"NIM ganda/kosong di batch (dikecualikan): {', '.join(lap.nim_ganda_batch)}")
    if lap.butir_menunggu:
        typer.echo(f"Butir menunggu (dikecualikan): {', '.join(lap.butir_menunggu)}")
    if lap.saran_ambang_confidence is None:
        typer.echo("Saran ambang confidence: tidak tersedia (data kurang atau tidak ada ambang yang memenuhi)")
    else:
        typer.echo(f"Saran ambang confidence: {lap.saran_ambang_confidence:g}")


@app.command()
def serve(
    port: int = typer.Option(8000, "--port"),
    timeout: float = typer.Option(TIMEOUT_BAWAAN, "--timeout",
                                  help="Batas waktu agy per butir (detik); model -high bisa butuh >3 menit"),
    data_dir: Path = DataDir,
    rubrics: Path = RubricsDir,
):
    """Jalankan Web UI (hanya 127.0.0.1)."""
    import hashlib

    import uvicorn

    from menilai.web import create_app, uvicorn_args

    semua = _muat(rubrics)
    store = _store(data_dir)
    versi = hashlib.sha256("".join(r.versi() for _, r in sorted(semua.items())).encode()).hexdigest()

    def factory(model: str, jejak: Jejak | None = None):
        if jejak is None:
            return CachedPenilai(AgyPenilai(model=model, timeout=timeout), data_dir / "cache", versi)
        return CachedPenilai(AgyPenilai(model=model, jejak=jejak, timeout=timeout), data_dir / "cache", versi, jejak=jejak)

    web = create_app(store, semua, data_dir / "kerja", factory,
                     daftar_model=lambda: cek_agy()["model"])
    typer.echo(f"Data: {data_dir.resolve()}")
    typer.echo(f"MENILAI: http://127.0.0.1:{port}")
    uvicorn.run(web, **uvicorn_args(port))


@app.command()
def doctor():
    """Cek agy terpasang/login, model, PyMuPDF."""
    import pymupdf

    info = cek_agy()
    typer.echo(f"PyMuPDF: {pymupdf.VersionBind}")
    typer.echo(f"agy terpasang: {info['terpasang']} (versi {info['versi']})")
    typer.echo(f"login: {info['login_ok']}")
    typer.echo(f"model: {', '.join(info['model']) or '-'}")
    if not info["terpasang"] or not info["login_ok"]:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
