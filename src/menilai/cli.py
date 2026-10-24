"""CLI Typer (spec 5.7)."""
from __future__ import annotations

from pathlib import Path

import typer

from menilai.agy_runner import AgyPenilai, cek_agy
from menilai.export import export_rows, tulis_csv, tulis_xlsx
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
    resume: bool = typer.Option(False, "--resume", help="Lanjutkan batch terakhir modul ini"),
    batch: int = typer.Option(None, "--batch", help="Lanjutkan batch ID ini (menyiratkan --resume)"),
    paksa_modul: bool = typer.Option(False, "--paksa-modul",
                                     help="Nilai dengan rubrik --modul walau modul di sampul berbeda"),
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
    penilai = CachedPenilai(AgyPenilai(model=model), data_dir / "cache", semua[modul].versi())
    # Periksa model/login dulu: kombinasi yang ditolak agy tidak boleh baru ketahuan setelah
    # ratusan butir gagal dan berstatus "menunggu".
    typer.echo(f"Memeriksa agy (model {model})...")
    try:
        penilai.cek_konfigurasi()
    except AgyError as e:
        typer.echo(f"agy tidak bisa dipakai: {e}", err=True)
        typer.echo("Jalankan `menilai doctor` untuk melihat model yang tersedia dan status login.", err=True)
        raise typer.Exit(1)

    def prog(done: int, total: int):
        typer.echo(f"\r{done}/{total} butir", nl=False)

    bid = grade_folder(folder, modul, store, penilai, semua, data_dir / "kerja", model,
                       jobs=jobs, progress=prog, batch_id=batch_id, paksa_modul=paksa_modul)
    typer.echo(f"\nBatch {bid} selesai")
    pesan = (store.get_batch(bid) or {}).get("pesan")
    if pesan:
        typer.echo(pesan)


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

    def factory(model: str):
        return CachedPenilai(AgyPenilai(model=model), data_dir / "cache", versi)

    web = create_app(store, semua, data_dir / "kerja", factory)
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
