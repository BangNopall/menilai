"""Service layer: ingest -> sectioning -> penilaian paralel -> gabung -> simpan."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path
from typing import Callable

from menilai.jejak import JEJAK_KOSONG, Jejak
from menilai.heuristik import hitung_sinyal, kemiripan
from menilai.ingest import Dokumen, GagalIngest, ingest_docx, ingest_pdf
from menilai.merger import SkorButir, gabung
from menilai.penilai import AgyError, HasilAgy, Penilai, PermintaanNilai
from menilai.rubrik import Rubrik
from menilai.sectioner import JawabanButir, segment
from menilai.store import Store

SELESAI = ("otomatis", "perlu_dicek")
# Status laporan yang perlu perhatian asisten (diringkas di pesan batch).
STATUS_PERHATIAN = ("sebagian", "gagal-nilai", "gagal-ingest", "modul-berbeda")


def ringkas_perhatian(laporan: list[dict]) -> str | None:
    """Mis. "3 laporan perlu perhatian: 1 sebagian, 2 gagal-ingest"; None bila tidak ada."""
    n = {s: sum(1 for r in laporan if r["status"] == s) for s in STATUS_PERHATIAN}
    total = sum(n.values())
    if not total:
        return None
    return f"{total} laporan perlu perhatian: " + ", ".join(f"{v} {k}" for k, v in n.items() if v)


def _fallback_segmentasi(penilai) -> Callable | None:
    fn = getattr(penilai, "segmentasi", None)
    if fn is None:
        fn = getattr(getattr(penilai, "inner", None), "segmentasi", None)
    return fn


def _ingest(path: Path, kerja: Path) -> Dokumen:
    if path.suffix.lower() == ".docx":
        return ingest_docx(path, kerja)
    return ingest_pdf(path, kerja)


def _rel(gambar: Path, kerja: Path) -> str:
    """Path gambar relatif terhadap kerja (posix) bila di dalamnya, selain itu apa adanya."""
    try:
        return Path(gambar).resolve().relative_to(Path(kerja).resolve()).as_posix()
    except ValueError:
        return str(gambar)


def _kemiripan_pasangan(jawaban: dict[str, dict[str, JawabanButir]],
                        rubrik: Rubrik) -> dict[tuple[str, str], tuple[str, float]]:
    """(nim, butir_id) -> (NIM mahasiswa lain yang jawabannya paling mirip, rasio). Hanya rasio > 0.
    Seri: NIM pasangan terkecil (pasangan diperiksa berurutan; hanya rasio yang lebih besar menggeser)."""
    hasil: dict[tuple[str, str], tuple[str, float]] = {}
    for b in rubrik.semua_butir():
        teks = {nim: j[b.id].teks for nim, j in jawaban.items()
                if b.id in j and j[b.id].terpetakan and j[b.id].teks.strip()}
        for (a, c), v in kemiripan(teks).items():
            for x, lain in ((a, c), (c, a)):
                if v > 0 and v > hasil.get((x, b.id), ("", 0.0))[1]:
                    hasil[(x, b.id)] = (lain, v)
    return hasil


def _kemiripan_maks(jawaban: dict[str, dict[str, JawabanButir]], rubrik: Rubrik) -> dict[tuple[str, str], float]:
    """(nim, butir_id) -> kemiripan maksimum terhadap mahasiswa lain."""
    return {k: v for k, (_, v) in _kemiripan_pasangan(jawaban, rubrik).items()}


_LEWATI = object()  # penanda butir yang dilewati karena pembatalan


def grade_folder(
    folder: Path,
    modul: int | None,
    store: Store,
    penilai: Penilai,
    rubrics: dict[int, Rubrik],
    kerja: Path,
    model: str,
    jobs: int = 4,
    progress: Callable[[int, int], None] | None = None,
    batch_id: int | None = None,
    paksa_modul: bool = False,
    jejak: Jejak = JEJAK_KOSONG,
    batal: threading.Event | None = None,
) -> int:
    """Nilai semua .pdf/.docx di ``folder``. ``paksa_modul``: nilai dengan rubrik ``modul``
    walau modul terdeteksi berbeda (dicatat "modul-dipaksa: ..." di alasan).

    Di akhir, status batch ditulis 'selesai' dengan pesan ringkasan laporan bermasalah.
    Bila ``batal`` diset, butir yang belum dimulai dilewati, pekerjaan yang sedang berjalan
    diselesaikan, dan status batch menjadi 'dibatalkan' (dapat dilanjutkan dengan --batch)."""
    folder, kerja = Path(folder), Path(kerja)
    files = sorted(p for p in folder.iterdir()
                   if p.is_file() and p.suffix.lower() in (".pdf", ".docx"))
    model_efektif = getattr(penilai, "model", model)
    fallback = _fallback_segmentasi(penilai)

    # 1. ingest
    hasil_ingest: list[tuple[Path, Dokumen | None, str | None]] = []
    for p in files:
        try:
            hasil_ingest.append((p, _ingest(p, kerja), None))
        except GagalIngest as e:
            hasil_ingest.append((p, None, e.alasan))
        except Exception as e:  # jaring pengaman: satu file tidak boleh menghentikan batch
            hasil_ingest.append((p, None, f"ingest gagal: {e}"))
        if hasil_ingest[-1][1] is None:
            jejak.catat("ingest_gagal", "warn", berkas=p.name, alasan=hasil_ingest[-1][2])
        else:
            jejak.catat("ingest_ok", berkas=p.name)

    if modul is None:
        modul = next((d.modul for _, d, _ in hasil_ingest if d is not None and d.modul), None)
        if modul is None:
            raise ValueError("modul tidak dapat dideteksi; gunakan --modul")
    if modul not in rubrics:
        raise ValueError(f"rubrik modul {modul} tidak ada")
    rubrik = rubrics[modul]
    if batch_id is None:
        batch_id = store.buat_batch(modul, model_efektif, folder=str(folder.resolve()), paksa=paksa_modul)
    else:
        store.set_batch_folder(batch_id, str(folder.resolve()))
        if paksa_modul:
            store.set_batch_paksa(batch_id)
    jejak.catat("batch_mulai", batch=batch_id, modul=modul, model=model_efektif,
                folder=str(folder), n_berkas=len(files))

    # 2. simpan laporan, segmentasi
    graded: list[tuple[int, Dokumen, dict[str, JawabanButir]]] = []
    alasan_map: dict[int, str | None] = {}
    seg_err_map: dict[int, str] = {}
    gagal_nilai: set[int] = set()
    for p, d, alasan in hasil_ingest:
        if d is None:
            store.simpan_laporan(batch_id, None, None, p.name, "gagal-ingest", alasan)
            continue
        catatan = list(d.peringatan)
        if d.modul is not None and d.modul != modul:
            if not paksa_modul:
                catatan.insert(0, f"modul-berbeda: terdeteksi {d.modul}, diminta {modul}")
                store.simpan_laporan(batch_id, d.nim, d.nama, p.name, "modul-berbeda", "; ".join(catatan))
                continue
            catatan.insert(0, f"modul-dipaksa: terdeteksi {d.modul}, diminta {modul}")
        fb = None
        seg_err: list[str] = []
        via_agy: list[bool] = []
        if fallback is not None:
            def fb(dok, rb, _f=fallback, _c=catatan, _e=seg_err, _v=via_agy, _n=p.name):
                _v.append(True)
                try:
                    return _f(dok, rb)
                except AgyError as e:
                    jejak.catat("segmentasi_gagal", "warn", berkas=_n, pesan=str(e) or type(e).__name__)
                    _e.append(str(e)[:150] or type(e).__name__)
                    _c.append(f"segmentasi agy gagal: {_e[0][:100]}")
                    return {}
        try:
            jawab = segment(d, rubrik, fallback=fb)
        except Exception as e:
            jejak.catat("segmentasi_gagal", "warn", berkas=p.name, pesan=str(e) or type(e).__name__)
            store.simpan_laporan(batch_id, d.nim, d.nama, p.name, "gagal-nilai",
                                 f"segmentasi gagal: {str(e)[:200]}")
            continue
        jejak.catat("segmentasi_selesai", berkas=p.name,
                    n_terpetakan=sum(1 for j in jawab.values() if j.terpetakan),
                    via="agy" if via_agy else "heuristik")
        lid = store.simpan_laporan(batch_id, d.nim, d.nama, p.name, "dinilai",
                                   "; ".join(catatan) or None)
        graded.append((lid, d, jawab))
        sudah = {r["butir_id"] for r in store.butir_laporan(lid) if r["status"] in SELESAI}
        for bid, jw in jawab.items():
            if bid in sudah:
                # backfill laporan lama: baris jawaban yang hilang disisipkan, halaman NULL diisi;
                # teks yang sudah ada dan skor tidak pernah ditimpa
                store.sisip_jawaban_bila_tiada(lid, bid, jw.teks, [_rel(g, kerja) for g in jw.gambar],
                                               jw.terpetakan, halaman=jw.halaman)
                store.isi_halaman_jawaban(lid, bid, jw.halaman)
                continue  # resume: jawaban yang sudah dinilai tidak ditimpa
            store.simpan_jawaban(lid, bid, jw.teks, [_rel(g, kerja) for g in jw.gambar], jw.terpetakan,
                                 halaman=jw.halaman)
        alasan_map[lid] = "; ".join(catatan) or None
        if seg_err:
            seg_err_map[lid] = seg_err[0]

    # 3. kemiripan antar mahasiswa
    per_nim = {d.nim: j for _, d, j in graded if d.nim}
    pasangan = _kemiripan_pasangan(per_nim, rubrik)
    mirip = {k: v for k, (_, v) in pasangan.items()}
    # resume: butir yang sudah dinilai sebelum pasangan disimpan diisi pasangannya (hanya bila NULL;
    # skor, flag, dan persetujuan tidak disentuh)
    for lid, d, _ in graded:
        if not d.nim:
            continue
        for r in store.butir_laporan(lid):
            p = pasangan.get((d.nim, r["butir_id"]))
            if r["status"] in SELESAI and r.get("mirip_dengan") is None and p:
                store.isi_mirip(lid, r["butir_id"], p[0], round(p[1], 4))

    # 4. tugas
    tugas: list[tuple[int, Dokumen, str, JawabanButir]] = []
    sinyal_map: dict[tuple[int, str], object] = {}
    selesai_ada: dict[int, dict[str, str]] = {}
    for lid, d, jawab in graded:
        selesai_ada[lid] = {r["butir_id"]: r["status"] for r in store.butir_laporan(lid)}
    butir_by = {b.id: b for b in rubrik.semua_butir()}

    def tandai_gagal(lid, d, e: Exception):
        gagal_nilai.add(lid)
        store.simpan_laporan(batch_id, d.nim, d.nama, d.path.name, "gagal-nilai",
                             f"penilaian gagal: {str(e)[:200]}")

    def simpan(lid, d, b, jw, hasil: HasilAgy | None, err: str | None):
        if lid in gagal_nilai:
            return
        try:
            _simpan(lid, d, b, jw, hasil, err)
        except Exception as e:
            tandai_gagal(lid, d, e)

    def _pasangan_kw(d, bid) -> dict:
        p = pasangan.get((d.nim, bid)) if d.nim else None
        return {"mirip_dengan": p[0], "mirip_skor": round(p[1], 4)} if p else {}

    def _simpan(lid, d, b, jw, hasil: HasilAgy | None, err: str | None):
        if hasil is None and not jw.terpetakan and lid in seg_err_map:
            store.simpan_butir(lid, b.id, None, None, None, "",
                               [f"error: segmentasi {seg_err_map[lid]}"[:200]],
                               ["agy-gagal"], "menunggu", [], 0)
            return
        sinyal = sinyal_map[(lid, b.id)]
        sb: SkorButir = gabung(b, jw, sinyal, hasil, rubrik,
                               kemiripan_maks=mirip.get((d.nim, b.id), 0.0) if d.nim else 0.0)
        store.simpan_butir(
            lid, b.id, sb.rasio_mentah,
            None if sb.skor is None else round(sb.skor, 2),
            hasil.confidence if hasil else None,
            hasil.feedback if hasil else "",
            hasil.bukti if hasil else ([f"error: {err[:200]}"] if err else []),
            sb.flags, sb.status,
            [asdict(k) for k in hasil.kriteria] if hasil else [],
            hasil.tokens if hasil else 0,
            **_pasangan_kw(d, b.id),
        )
        jejak.catat("butir_selesai", batch=batch_id, laporan=d.path.name, butir=b.id,
                    skor=None if sb.skor is None else round(sb.skor, 2),
                    status=sb.status, token=hasil.tokens if hasil else 0)

    for lid, d, jawab in graded:
        try:
            for b in rubrik.semua_butir():
                jw = jawab[b.id]
                sinyal_map[(lid, b.id)] = hitung_sinyal(jw, b)
        except Exception as e:
            tandai_gagal(lid, d, e)
            continue
        for b in rubrik.semua_butir():
            jw = jawab[b.id]
            if selesai_ada[lid].get(b.id) in SELESAI:
                continue
            if not jw.terpetakan:
                simpan(lid, d, b, jw, None, None)
                continue
            tugas.append((lid, d, b.id, jw))

    total = len(tugas)
    if progress:
        progress(0, total)

    def dibatalkan() -> bool:
        return batal is not None and batal.is_set()

    dilewati = 0

    def kerjakan(b, jw, d):
        if dibatalkan():
            return None, _LEWATI
        konteks = f"{d.nim or '-'}/{b.id} {d.path.name}"
        req = PermintaanNilai(butir=b, teks=jw.teks, gambar=list(jw.gambar), model=model_efektif,
                              konteks=konteks, modul=rubrik.modul)
        try:
            return penilai.nilai(req), None
        except Exception as e:  # kegagalan apa pun pada satu butir tidak boleh membatalkan batch
            pesan = str(e) or type(e).__name__
            jejak.catat("butir_gagal", "error", butir=b.id, berkas=d.path.name, pesan=pesan)
            return None, pesan

    done = 0
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        futs = {}
        for lid, d, bid, jw in tugas:
            if dibatalkan():
                dilewati += 1
                continue
            futs[pool.submit(kerjakan, butir_by[bid], jw, d)] = (lid, d, bid, jw)
        for f in as_completed(futs):
            lid, d, bid, jw = futs[f]
            hasil, err = f.result()
            if err is _LEWATI:
                dilewati += 1
                continue
            simpan(lid, d, butir_by[bid], jw, hasil, err)
            done += 1
            if progress:
                progress(done, total)

    # 5. status laporan
    for lid, d, _ in graded:
        if lid in gagal_nilai:
            continue
        ada = {r["butir_id"]: r["status"] for r in store.butir_laporan(lid)}
        if any(ada.get(b.id, "menunggu") == "menunggu" for b in rubrik.semua_butir()):
            store.simpan_laporan(batch_id, d.nim, d.nama, d.path.name, "sebagian", alasan_map[lid])
    if dilewati:
        ringkasan = f"dibatalkan; lanjutkan dengan --batch {batch_id}"
        store.set_batch_status(batch_id, "dibatalkan", ringkasan)
        jejak.catat("batch_selesai", "warn", batch=batch_id, ringkasan=ringkasan)
        return batch_id
    ringkasan = ringkas_perhatian(store.laporan_batch(batch_id))
    store.set_batch_status(batch_id, "selesai", ringkasan)
    jejak.catat("batch_selesai", batch=batch_id, ringkasan=ringkasan)
    return batch_id
