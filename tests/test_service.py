import shutil
import threading
from pathlib import Path

import pymupdf
import pytest

from menilai.export import export_rows, tulis_csv, tulis_xlsx
from menilai.penilai import AgyError, CachedPenilai, FakePenilai, HasilAgy, HasilKriteria
from menilai.rubrik import muat_semua
from menilai.service import grade_folder
from menilai.store import Store

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
NIM = "255150301111001"


@pytest.fixture
def rubrics():
    return muat_semua(ROOT / "rubrics")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


def _pdf_sintetis(path: Path, modul: int):
    doc = pymupdf.open()
    pg = doc.new_page()
    pg.insert_text((72, 100), f"Laporan Praktikum Modul {modul}", fontsize=14)
    pg.insert_text((72, 140), "255150301111009", fontsize=12)
    pg.insert_text((72, 160), "Budi Test", fontsize=12)
    pg.insert_text((72, 200), "Tugas Praktikum", fontsize=12)
    pg.insert_text((72, 220), "Soal 1", fontsize=12)
    pg.insert_text((72, 240), "Jawab: isi", fontsize=12)
    doc.save(path)


def _modul2(dest: Path, nama=f"{NIM}_a.pdf") -> Path:
    src = FIX / "modul2.pdf"
    if src.exists():
        shutil.copy(src, dest / nama)
    else:
        _pdf_sintetis(dest / nama, 2)
    return dest / nama


def _fake(rubrik):
    return FakePenilai({
        b.id: HasilAgy([HasilKriteria(k.id, True, "") for k in b.kriteria], ["bukti"], 0.9, f"fb-{b.id}", 7)
        for b in rubrik.semua_butir()
    })


class Gagal1(FakePenilai):
    """Gagal sekali untuk butir t2 (urutan pertama), selanjutnya normal."""

    def __init__(self, hasil, gagal_id="t2"):
        super().__init__(hasil)
        self.gagal_id = gagal_id
        self.sudah = False
        self.kunci = threading.Lock()

    def nilai(self, req):
        with self.kunci:
            if req.butir.id == self.gagal_id and not self.sudah:
                self.sudah = True
                self.panggilan.append(req)
                raise AgyError("boom")
        return super().nilai(req)


def _run(folder, tmp_path, store, rubrics, penilai, modul=2, **kw):
    return grade_folder(folder, modul, store, penilai, rubrics, tmp_path / "kerja", "m", jobs=2, **kw)


def test_grade_folder_end_to_end_modul2(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    fake = _fake(rubrics[2])
    prog = []
    bid = _run(d, tmp_path, store, rubrics, fake, progress=lambda a, b: prog.append((a, b)))
    lap = store.laporan_batch(bid)
    assert len(lap) == 1 and lap[0]["nim"] == NIM
    butir = store.butir_laporan(lap[0]["id"])
    assert len(butir) == len(rubrics[2].semua_butir())
    total = sum(b["skor_akhir"] or 0 for b in butir)
    assert 0 < total <= 100
    assert all(b["skor_otomatis"] == round(b["skor_otomatis"], 2) for b in butir if b["skor_otomatis"] is not None)
    assert prog[-1][0] == prog[-1][1]
    assert all(r.model == "m" for r in fake.panggilan)


def test_pdf_rusak_tidak_menghentikan_batch(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    (d / "255150301111002_rusak.pdf").write_bytes(b"bukan pdf")
    bid = _run(d, tmp_path, store, rubrics, _fake(rubrics[2]))
    st = {r["file"]: r for r in store.laporan_batch(bid)}
    assert len(st) == 2
    rusak = st["255150301111002_rusak.pdf"]
    assert rusak["status"] == "gagal-ingest" and rusak["alasan"]
    assert st[f"{NIM}_a.pdf"]["status"] == "dinilai"


def test_nim_ganda_tidak_saling_menimpa(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d, f"{NIM}_a.pdf")
    _modul2(d, f"{NIM}_b.pdf")
    bid = _run(d, tmp_path, store, rubrics, _fake(rubrics[2]))
    lap = store.laporan_batch(bid)
    assert len(lap) == 2
    assert all("nim-ganda" in r["flag"] for r in lap)
    assert all(store.butir_laporan(r["id"]) for r in lap)


def test_grade_ulang_memakai_cache_dan_tidak_menduplikasi(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    fake = _fake(rubrics[2])
    cp = CachedPenilai(fake, tmp_path / "cache", rubrics[2].versi())
    bid = _run(d, tmp_path, store, rubrics, cp)
    n = len(fake.panggilan)
    assert n > 0
    bid2 = _run(d, tmp_path, store, rubrics, cp, batch_id=bid)
    assert bid2 == bid and len(fake.panggilan) == n
    assert len(store.laporan_batch(bid)) == 1
    # batch baru: cache melayani, penilai dalam tidak dipanggil lagi
    bid3 = _run(d, tmp_path, store, rubrics, cp)
    assert bid3 != bid and len(fake.panggilan) == n
    assert len(store.butir_laporan(store.laporan_batch(bid3)[0]["id"])) == len(rubrics[2].semua_butir())


def test_butir_menunggu_dilanjutkan(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    p1 = Gagal1(_fake(rubrics[2]).hasil)
    bid = _run(d, tmp_path, store, rubrics, p1)
    lid = store.laporan_batch(bid)[0]["id"]
    t2 = next(b for b in store.butir_laporan(lid) if b["butir_id"] == "t2")
    assert t2["status"] == "menunggu" and t2["skor_otomatis"] is None
    assert "agy-gagal" in t2["flag"] and t2["bukti"][0].startswith("error: boom")
    assert store.laporan_batch(bid)[0]["status"] == "sebagian"
    p2 = _fake(rubrics[2])
    _run(d, tmp_path, store, rubrics, p2, batch_id=bid)
    assert [r.butir.id for r in p2.panggilan] == ["t2"]
    t2 = next(b for b in store.butir_laporan(lid) if b["butir_id"] == "t2")
    assert t2["status"] != "menunggu" and t2["skor_otomatis"] is not None


def test_modul_berbeda_ditandai(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _pdf_sintetis(d / "255150301111009_x.pdf", 5)
    fake = _fake(rubrics[2])
    bid = _run(d, tmp_path, store, rubrics, fake, modul=2)
    lap = store.laporan_batch(bid)[0]
    assert lap["status"] == "modul-berbeda"
    assert "modul-berbeda: terdeteksi 5, diminta 2" in lap["alasan"]
    assert store.butir_laporan(lap["id"]) == [] and fake.panggilan == []


def test_peringatan_disimpan_di_alasan(tmp_path, store, rubrics, monkeypatch):
    import menilai.service as svc
    from menilai.ingest import ingest_pdf

    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)

    def fake_ingest(p, k):
        dok = ingest_pdf(p, k)
        dok.peringatan = ["gambar h001 tidak bisa didekode", "lain"]
        return dok

    monkeypatch.setattr(svc, "ingest_pdf", fake_ingest)
    bid = _run(d, tmp_path, store, rubrics, _fake(rubrics[2]))
    assert store.laporan_batch(bid)[0]["alasan"] == "gambar h001 tidak bisa didekode; lain"


def test_modul_none_memakai_modul_terdeteksi(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    bid = grade_folder(d, None, store, _fake(rubrics[2]), rubrics, tmp_path / "k", "m", jobs=1)
    assert store.batch_terakhir(2) == bid


def test_export_memakai_override(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    bid = _run(d, tmp_path, store, rubrics, _fake(rubrics[2]))
    lid = store.laporan_batch(bid)[0]["id"]
    sebelum = export_rows(store, 2, rubrics[2])[0]
    store.set_override(lid, "t1", 1.0, "feedback manual", True)
    r = export_rows(store, 2, rubrics[2], batch_id=bid)[0]
    assert r["t1"] == 1.0 and r["total"] == round(sebelum["total"] - sebelum["t1"] + 1.0, 2)
    assert "t1: feedback manual" in r["feedback"] and r["nim"] == NIM
    assert r["lengkap"] is True
    tulis_csv([r], tmp_path / "o.csv")
    tulis_xlsx([r], tmp_path / "o.xlsx")
    assert (tmp_path / "o.csv").read_text(encoding="utf-8-sig").startswith("nim,nama")
    from openpyxl import load_workbook
    assert load_workbook(tmp_path / "o.xlsx").active["A2"].value == NIM


def test_export_total_parsial_bila_menunggu(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    bid = _run(d, tmp_path, store, rubrics, Gagal1(_fake(rubrics[2]).hasil))
    r = export_rows(store, 2, rubrics[2], batch_id=bid)[0]
    assert r["lengkap"] is False and r["t2"] is None


def test_kemiripan_menandai_tanpa_mengubah_skor(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d, f"{NIM}_a.pdf")
    _modul2(d, "255150301111002_b.pdf")
    bid = _run(d, tmp_path, store, rubrics, _fake(rubrics[2]))
    semua = [b for r in store.laporan_batch(bid) for b in store.butir_laporan(r["id"])]
    assert any("mirip-tinggi" in b["flag"] for b in semua)
    mirip = next(b for b in semua if "mirip-tinggi" in b["flag"] and b["skor_otomatis"] is not None)
    assert mirip["skor_otomatis"] > 0


class GagalSekali(FakePenilai):
    def __init__(self, hasil, exc, gagal_id="t2"):
        super().__init__(hasil)
        self.exc, self.gagal_id = exc, gagal_id

    def nilai(self, req):
        if req.butir.id == self.gagal_id:
            raise self.exc
        return super().nilai(req)


@pytest.mark.parametrize("exc", [OSError("disk"), ValueError("rusak")])
def test_exception_non_agy_tidak_membatalkan_batch(tmp_path, store, rubrics, exc):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    bid = _run(d, tmp_path, store, rubrics, GagalSekali(_fake(rubrics[2]).hasil, exc))
    lap = store.laporan_batch(bid)[0]
    butir = {b["butir_id"]: b for b in store.butir_laporan(lap["id"])}
    assert len(butir) == len(rubrics[2].semua_butir())
    assert butir["t2"]["status"] == "menunggu" and "agy-gagal" in butir["t2"]["flag"]
    assert butir["t2"]["bukti"][0].startswith("error:")
    assert butir["t1"]["skor_otomatis"] is not None
    assert lap["status"] == "sebagian"


def test_segmentasi_yang_error_tidak_menghentikan_laporan_lain(tmp_path, store, rubrics, monkeypatch):
    import menilai.service as svc
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d, f"{NIM}_a.pdf")
    _modul2(d, "255150301111002_b.pdf")
    asli = svc.segment

    def segment(dok, rubrik, fallback=None):
        if dok.path.name.endswith("_a.pdf"):
            raise RuntimeError("segment meledak")
        return asli(dok, rubrik, fallback=fallback)

    monkeypatch.setattr(svc, "segment", segment)
    bid = _run(d, tmp_path, store, rubrics, _fake(rubrics[2]))
    st = {r["file"]: r for r in store.laporan_batch(bid)}
    assert st[f"{NIM}_a.pdf"]["status"] == "gagal-nilai" and "segment meledak" in st[f"{NIM}_a.pdf"]["alasan"]
    b = st["255150301111002_b.pdf"]
    assert b["status"] == "dinilai" and store.butir_laporan(b["id"])


def test_laporan_dengan_butir_absen_ditandai_sebagian(tmp_path, store, rubrics, monkeypatch):
    import menilai.service as svc
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    asli = svc.gabung

    def gabung(butir, *a, **k):
        if butir.id == "t3":
            raise RuntimeError("gabung meledak")
        return asli(butir, *a, **k)

    monkeypatch.setattr(svc, "gabung", gabung)
    bid = _run(d, tmp_path, store, rubrics, _fake(rubrics[2]))
    assert store.laporan_batch(bid)[0]["status"] == "gagal-nilai"


class FbGagal(FakePenilai):
    def segmentasi(self, dok, rubrik):
        raise AgyError("agy mati")


class FbOk(FakePenilai):
    def segmentasi(self, dok, rubrik):
        from menilai.sectioner import JawabanButir
        return {b.id: JawabanButir(b.id, "jawaban", [], True) for b in rubrik.semua_butir()}


def test_segmentasi_agy_gagal_membuat_butir_menunggu_dan_dilanjutkan(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _pdf_sintetis(d / "255150301111009_x.pdf", 2)
    hasil = _fake(rubrics[2]).hasil
    p1 = FbGagal(hasil)
    bid = _run(d, tmp_path, store, rubrics, p1)
    lap = store.laporan_batch(bid)[0]
    butir = {b["butir_id"]: b for b in store.butir_laporan(lap["id"])}
    menunggu = {k for k, b in butir.items() if b["status"] == "menunggu"}
    assert menunggu and len(menunggu) < len(butir)
    for k in menunggu:
        assert butir[k]["skor_otomatis"] is None and butir[k]["flag"] == ["agy-gagal"]
        assert butir[k]["bukti"][0].startswith("error: segmentasi")
    assert lap["status"] == "sebagian"
    p2 = FbOk(hasil)
    _run(d, tmp_path, store, rubrics, p2, batch_id=bid)
    assert {r.butir.id for r in p2.panggilan} == menunggu
    assert all(b["status"] != "menunggu" for b in store.butir_laporan(lap["id"]))


def test_grade_ulang_mempertahankan_override(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    bid = _run(d, tmp_path, store, rubrics, _fake(rubrics[2]))
    lid = store.laporan_batch(bid)[0]["id"]
    store.set_override(lid, "t1", 1.0, "manual", True)
    _run(d, tmp_path, store, rubrics, _fake(rubrics[2]), batch_id=bid)
    t1 = next(b for b in store.butir_laporan(lid) if b["butir_id"] == "t1")
    assert t1["skor_override"] == 1.0 and t1["feedback_override"] == "manual" and t1["disetujui"]


def test_export_baris_tanpa_butir_bernilai_kosong_bukan_nol(tmp_path, store, rubrics):
    d = tmp_path / "in"
    d.mkdir()
    (d / "255150301111002_rusak.pdf").write_bytes(b"bukan pdf")
    bid = _run(d, tmp_path, store, rubrics, _fake(rubrics[2]))
    r = export_rows(store, 2, rubrics[2], batch_id=bid)[0]
    assert r["total"] is None and r["lengkap"] is False
    assert all(r[f"subtotal_{b.id}"] is None for b in rubrics[2].bagian)


def test_export_sel_formula_dan_karakter_kontrol_aman(tmp_path):
    from openpyxl import load_workbook
    rows = [{"nim": "1", "nama": '=HYPERLINK("http://x","k")', "feedback": "a\x0bb\x0c", "total": 5.0,
             "neg": "-2+3", "ok": "biasa"}]
    tulis_csv(rows, tmp_path / "o.csv")
    tulis_xlsx(rows, tmp_path / "o.xlsx")
    baris = (tmp_path / "o.csv").read_text(encoding="utf-8-sig").splitlines()
    assert "'=HYPERLINK" in baris[1] and "\x0b" not in baris[1]
    ws = load_workbook(tmp_path / "o.xlsx").active
    c = ws["B2"]
    assert c.data_type == "s" and c.value.startswith("'=HYPERLINK")
    assert ws["C2"].value == "ab"
    assert ws["F2"].value == "biasa" and ws["E2"].value.startswith("'-")
    assert ws["D2"].value == 5.0


def test_grade_folder_menyimpan_jawaban_untuk_ui(rubrics, store, tmp_path):
    d = tmp_path / "in"
    d.mkdir()
    _modul2(d)
    kerja = tmp_path / "kerja"
    bid = grade_folder(d, 2, store, _fake(rubrics[2]), rubrics, kerja, "m", jobs=1)
    lid = store.laporan_batch(bid)[0]["id"]
    j = store.jawaban_laporan(lid)
    assert set(j) == {b.id for b in rubrics[2].semua_butir()}
    for v in j.values():
        for g in v["gambar"]:
            assert not Path(g).is_absolute() and (kerja / g).is_file()
