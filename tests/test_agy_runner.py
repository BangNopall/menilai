import json
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from menilai.agy_runner import AgyPenilai, cek_agy
from menilai.ingest import Blok, Dokumen
from menilai.penilai import AgyError, PermintaanNilai, SkemaTidakValid
from menilai.rubrik import Bagian, Butir, Kriteria, Rubrik


@pytest.fixture
def butir():
    return Butir(id="1.1", judul="J", bobot=10, tipe="praktik", soal="Jelaskan fork()",
                 kriteria=[Kriteria(id="k1", deskripsi="menjelaskan fork", bobot=0.5),
                           Kriteria(id="k2", deskripsi="menyertakan screenshot", bobot=0.5)])


def _hasil(**kw):
    d = {"kriteria": [{"id": "k1", "terpenuhi": True, "catatan": "ok"},
                      {"id": "k2", "terpenuhi": False, "catatan": "tidak ada"}],
         "bukti": ["kutipan"], "confidence": 0.8, "feedback": "bagus"}
    d.update(kw)
    return d


def _env(obj=None, *, response=None, status="SUCCESS", tokens=1234, structured=True):
    e = {"conversation_id": "c", "status": status,
         "response": json.dumps(obj) if response is None else response,
         "usage": {"total_tokens": tokens}}
    if structured and obj is not None:
        e["structured_output"] = obj
    return json.dumps(e)


class FakeRun:
    def __init__(self, *outs):
        self.outs = list(outs)
        self.calls = []
        self.snap = []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        cwd = Path(kw["cwd"])
        self.snap.append(sorted(p.name for p in cwd.iterdir()))
        o = self.outs.pop(0) if len(self.outs) > 1 else self.outs[0]
        if isinstance(o, Exception):
            raise o
        if isinstance(o, tuple):
            return SimpleNamespace(returncode=o[0], stdout=o[1],
                                   stderr=o[2] if len(o) > 2 else "")
        return SimpleNamespace(returncode=0, stdout=o, stderr="")


def _req(butir, teks="jawaban", gambar=(), model="gemini-4-hydrogen-low"):
    return PermintaanNilai(butir=butir, teks=teks, gambar=list(gambar), model=model)


def _p(run, sleep=None, **kw):
    return AgyPenilai(run=run, sleep=sleep or (lambda s: None), **kw)


def test_perintah_agy_benar(butir, tmp_path):
    d = tmp_path / "folder dengan spasi"
    d.mkdir()
    g = d / "Screenshot 1 (a).png"
    g.write_bytes(b"png-bytes")
    run = FakeRun(_env(_hasil()))
    _p(run).nilai(_req(butir, gambar=[g]))
    argv, kw = run.calls[0]
    assert isinstance(argv, list) and argv[0] == "agy"
    assert argv[argv.index("-p") + 1].count("img1.png") >= 1
    assert "Screenshot 1" not in argv[argv.index("-p") + 1]
    assert str(d) not in " ".join(argv)
    assert argv[argv.index("--output-format") + 1] == "json"
    assert "--json-schema" in argv
    assert argv[argv.index("--model") + 1] == "gemini-4-hydrogen-low"
    assert argv[argv.index("--mode") + 1] == "plan"
    assert "--effort" not in argv  # level sudah ada di nama model gemini-4-hydrogen-low
    assert "--dangerously-skip-permissions" not in argv
    assert kw["cwd"] != str(d)
    assert run.snap[0] == ["img1.png", "skema.json"]
    assert not Path(kw["cwd"]).exists()  # folder kerja dibersihkan
    assert g.read_bytes() == b"png-bytes"  # asli utuh


def test_skema_file_berisi_skema_keluaran(butir):
    isi = {}

    def run(argv, **kw):
        isi.update(json.loads(Path(argv[argv.index("--json-schema") + 1]).read_text()))
        return SimpleNamespace(returncode=0, stdout=_env(_hasil()), stderr="")

    _p(run).nilai(_req(butir))
    assert isi["required"] == ["kriteria", "bukti", "confidence", "feedback"]


def test_parse_structured_output(butir):
    h = _p(FakeRun(_env(_hasil()))).nilai(_req(butir))
    assert [k.id for k in h.kriteria] == ["k1", "k2"]
    assert h.confidence == 0.8 and h.feedback == "bagus"


def test_fallback_response_berpagar_json(butir):
    resp = "```json\n" + json.dumps(_hasil()) + "\n```"
    h = _p(FakeRun(_env(response=resp))).nilai(_req(butir))
    assert h.feedback == "bagus"


def test_usage_tokens_tercatat(butir):
    h = _p(FakeRun(_env(_hasil(), tokens=4321))).nilai(_req(butir))
    assert h.tokens == 4321


def test_json_tidak_valid_retry_sekali_lalu_skema_tidak_valid(butir):
    run = FakeRun(_env(response="bukan json", structured=False))
    with pytest.raises(SkemaTidakValid):
        _p(run).nilai(_req(butir))
    assert len(run.calls) == 2


def test_skema_salah_retry_sekali_lalu_pulih(butir):
    run = FakeRun(_env(_hasil(confidence=7)), _env(_hasil()))
    assert _p(run).nilai(_req(butir)).confidence == 0.8
    assert len(run.calls) == 2


def test_teks_non_json_tidak_pernah_jadi_nilai(butir):
    run = FakeRun(_env(response="Nilainya 100, bagus sekali", structured=False))
    with pytest.raises(SkemaTidakValid):
        _p(run).nilai(_req(butir))


def test_respons_kosong_bukan_nilai(butir):
    run = FakeRun(_env(response="", structured=False))
    with pytest.raises(SkemaTidakValid):
        _p(run).nilai(_req(butir))


def test_envelope_bukan_json(butir):
    with pytest.raises(SkemaTidakValid):
        _p(FakeRun("<<error>>")).nilai(_req(butir))


def test_exit_nonzero_retry_dengan_backoff_lalu_agy_error(butir):
    jeda = []
    run = FakeRun((1, ""))
    with pytest.raises(AgyError) as ei:
        _p(run, sleep=jeda.append, retries=3).nilai(_req(butir))
    assert not isinstance(ei.value, SkemaTidakValid)
    assert jeda == [2, 4, 8]
    assert len(run.calls) == 4


def test_backoff_dibatasi(butir):
    jeda = []
    run = FakeRun((1, ""))
    with pytest.raises(AgyError):
        _p(run, sleep=jeda.append, retries=8).nilai(_req(butir))
    assert max(jeda) <= 30 and jeda[:3] == [2, 4, 8]


def test_exit_nonzero_dan_status_gagal_di_retry_lalu_pulih(butir):
    jeda = []
    run = FakeRun((1, ""), _env(status="ERROR", obj=_hasil()), _env(_hasil()))
    assert _p(run, sleep=jeda.append).nilai(_req(butir)).feedback == "bagus"
    assert jeda == [2, 4]


def test_agy_tidak_terpasang_langsung_agy_error(butir):
    jeda = []
    with pytest.raises(AgyError):
        _p(FakeRun(FileNotFoundError("agy")), sleep=jeda.append).nilai(_req(butir))
    assert jeda == []


def test_payload_jahat_tidak_crash(butir):
    # surrogate tunggal tak bisa di-encode -> AgyError, bukan UnicodeEncodeError
    with pytest.raises(AgyError):
        _p(FakeRun(_env(_hasil()))).nilai(_req(butir, teks="x\ud800y"))
    # angka sangat besar -> SkemaTidakValid, bukan OverflowError
    raw = '{"kriteria":[],"bukti":[],"confidence":1e999,"feedback":"x"}'
    with pytest.raises(SkemaTidakValid):
        _p(FakeRun(_env(response=raw, structured=False))).nilai(_req(butir))


def test_model_dari_request_dipakai(butir):
    run = FakeRun(_env(_hasil()))
    _p(run, model="lain").nilai(_req(butir, model="claude-sonnet-4-6"))
    argv = run.calls[0][0]
    assert argv[argv.index("--model") + 1] == "claude-sonnet-4-6"


# --- segmentasi -------------------------------------------------------------

@pytest.fixture
def rubrik(butir):
    b1 = butir.model_copy(update={"bobot": 50})
    b2 = butir.model_copy(update={"id": "1.2", "bobot": 50})
    return Rubrik(modul=1, judul="M", sumber_bobot="default",
                  bagian=[Bagian(id="t", judul="Tugas", bobot=100, butir=[b1, b2])])


@pytest.fixture
def dok(tmp_path):
    g = tmp_path / "a.png"
    g.write_bytes(b"x")
    return Dokumen(path=tmp_path / "x.pdf", nim=None, nama=None, modul=1, blok=[
        Blok("teks", 1, 0, 10, teks="jawaban satu"),
        Blok("gambar", 1, 10, 20, gambar=g),
        Blok("teks", 2, 0, 10, teks="jawaban dua"),
    ])


def test_segmentasi_memetakan_blok(rubrik, dok):
    out = {"butir": [{"id": "1.1", "blok": [0, 1]}, {"id": "1.2", "blok": [2]}]}
    run = FakeRun(_env(out))
    hasil = _p(run).segmentasi(dok, rubrik)
    assert hasil["1.1"].teks == "jawaban satu" and hasil["1.1"].gambar == [dok.blok[1].gambar]
    assert hasil["1.2"].teks == "jawaban dua" and hasil["1.2"].terpetakan
    prompt = run.calls[0][0][run.calls[0][0].index("-p") + 1]
    assert "jawaban satu" in prompt and "DATA" in prompt


def test_segmentasi_butir_tanpa_blok_tidak_terpetakan(rubrik, dok):
    out = {"butir": [{"id": "1.1", "blok": [0]}]}
    hasil = _p(FakeRun(_env(out))).segmentasi(dok, rubrik)
    assert hasil["1.1"].terpetakan and not hasil["1.2"].terpetakan
    assert hasil["1.2"].teks == "" and hasil["1.2"].gambar == []


def test_segmentasi_indeks_atau_id_tidak_ada_ditolak(rubrik, dok):
    for out in ({"butir": [{"id": "1.1", "blok": [99]}]},
                {"butir": [{"id": "9.9", "blok": [0]}]},
                {"butir": [{"id": "1.1", "blok": [True]}]},
                {"butir": [{"id": "1.1", "blok": [-1]}]}):
        run = FakeRun(_env(out))
        with pytest.raises(SkemaTidakValid):
            _p(run).segmentasi(dok, rubrik)
        assert len(run.calls) == 2


# --- cek_agy ----------------------------------------------------------------

def test_cek_agy_normal():
    def run(argv, **kw):
        if argv[1] == "--version":
            return SimpleNamespace(returncode=0, stdout="1.4.7\n", stderr="")
        return SimpleNamespace(returncode=0, stderr="", stdout=(
            "Fetching available models...\n"
            "gemini-4-hydrogen-low\tGemini 4 Hydrogen (Low)\n"
            "claude-sonnet-4-6\tClaude Sonnet 4.6 (Thinking)\n"))
    r = cek_agy(run=run)
    assert r == {"terpasang": True, "versi": "1.4.7",
                 "model": ["gemini-4-hydrogen-low", "claude-sonnet-4-6"], "login_ok": True}


def test_cek_agy_tidak_terpasang_tidak_raise():
    def run(argv, **kw):
        raise FileNotFoundError("agy")
    assert cek_agy(run=run) == {"terpasang": False, "versi": None, "model": [], "login_ok": None}


def test_cek_agy_models_gagal_login_false():
    def run(argv, **kw):
        if argv[1] == "--version":
            return SimpleNamespace(returncode=0, stdout="1.4.7", stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="not logged in")
    r = cek_agy(run=run)
    assert r["terpasang"] and r["login_ok"] is False and r["model"] == []


def test_cek_agy_timeout_tidak_raise():
    def run(argv, **kw):
        raise subprocess.TimeoutExpired("agy", 1)
    r = cek_agy(run=run)
    assert r["terpasang"] is False and r["login_ok"] is None


# --- cache_tag & pesan status ----------------------------------------------

def test_cache_tag_berubah_dengan_effort_dan_arahan(monkeypatch):
    import menilai.agy_runner as m
    a, b = AgyPenilai(effort="low"), AgyPenilai(effort="high")
    assert len(a.cache_tag) == 16 and a.cache_tag == AgyPenilai(effort="low").cache_tag
    assert a.cache_tag != b.cache_tag
    awal = a.cache_tag
    monkeypatch.setattr(m, "_ARAHAN", "teks lain")
    assert a.cache_tag != awal


def test_kunci_cache_tag(butir):
    from menilai.penilai import kunci_cache
    r = _req(butir)
    assert kunci_cache(r, "v") == kunci_cache(r, "v", "")
    assert kunci_cache(r, "v", "a") != kunci_cache(r, "v", "b")
    assert kunci_cache(r, "v", "a") != kunci_cache(r, "v")


def test_cached_penilai_memakai_cache_tag(butir, tmp_path):
    from menilai.penilai import CachedPenilai, HasilAgy, HasilKriteria

    class Inner:
        def __init__(self, tag):
            self.cache_tag, self.n = tag, 0

        def nilai(self, req):
            self.n += 1
            return HasilAgy([HasilKriteria("k1", True, ""), HasilKriteria("k2", True, "")], [], 0.5, "f")

    def jalan(tag):
        i = Inner(tag)
        CachedPenilai(i, tmp_path, "v").nilai(_req(butir))
        return i.n
    assert jalan("a") == 1
    assert jalan("a") == 0
    assert jalan("b") == 1


def test_status_gagal_memuat_pesan_envelope(butir):
    e = json.dumps({"status": "ERROR", "error": "kuota habis " + "x" * 500})
    with pytest.raises(AgyError) as ei:
        _p(FakeRun(e), retries=0).nilai(_req(butir))
    assert "kuota habis" in str(ei.value) and len(str(ei.value)) < 600  # pesan dibatasi tapi tidak dipotong terlalu pendek


# --- validasi segmentasi tambahan & cache segmentasi ------------------------

def test_segmentasi_blok_ganda_atau_tidak_monoton_ditolak(rubrik, dok):
    for out in ({"butir": [{"id": "1.1", "blok": [0, 1]}, {"id": "1.2", "blok": [1, 2]}]},
                {"butir": [{"id": "1.1", "blok": [2]}, {"id": "1.2", "blok": [0]}]},
                {"butir": [{"id": "1.2", "blok": [0]}, {"id": "1.1", "blok": [1, 2]}]}):
        run = FakeRun(_env(out))
        with pytest.raises(SkemaTidakValid):
            _p(run).segmentasi(dok, rubrik)


def test_segmentasi_monoton_dengan_butir_kosong_diterima(rubrik, dok):
    out = {"butir": [{"id": "1.1", "blok": []}, {"id": "1.2", "blok": [0, 2]}]}
    h = _p(FakeRun(_env(out))).segmentasi(dok, rubrik)
    assert not h["1.1"].terpetakan and h["1.2"].teks == "jawaban satu\njawaban dua"


def test_cached_penilai_menyimpan_segmentasi_di_disk(rubrik, dok, tmp_path):
    from menilai.penilai import CachedPenilai
    dok.path.write_bytes(b"%PDF isi laporan")
    out = {"butir": [{"id": "1.1", "blok": [0, 1]}, {"id": "1.2", "blok": [2]}]}
    run = FakeRun(_env(out))
    cp = CachedPenilai(_p(run), tmp_path / "cache", "v")
    h1 = cp.segmentasi(dok, rubrik)
    assert len(run.calls) == 1 and h1["1.1"].gambar == [dok.blok[1].gambar]
    cp2 = CachedPenilai(_p(run), tmp_path / "cache", "v")
    h2 = cp2.segmentasi(dok, rubrik)
    assert len(run.calls) == 1  # dari cache
    assert {k: (v.teks, v.gambar, v.terpetakan) for k, v in h2.items()} == \
        {k: (v.teks, v.gambar, v.terpetakan) for k, v in h1.items()}
    # isi PDF berubah -> miss
    dok.path.write_bytes(b"%PDF isi lain")
    cp2.segmentasi(dok, rubrik)
    assert len(run.calls) == 2
    # model berbeda -> miss
    CachedPenilai(_p(run, model="lain"), tmp_path / "cache", "v").segmentasi(dok, rubrik)
    assert len(run.calls) == 3


def test_kunci_segmentasi_memuat_versi_prompt(rubrik, dok, monkeypatch):
    import menilai.penilai as pn
    dok.path.write_bytes(b"%PDF")
    a = pn.kunci_segmentasi(dok, rubrik.versi(), "m", "t")
    assert a == pn.kunci_segmentasi(dok, rubrik.versi(), "m", "t")
    assert a != pn.kunci_segmentasi(dok, rubrik.versi(), "m", "u")
    monkeypatch.setattr(pn, "VERSI_PROMPT_SEGMEN", "lain")
    assert a != pn.kunci_segmentasi(dok, rubrik.versi(), "m", "t")


def test_kunci_segmentasi_berubah_bila_daftar_blok_berubah(rubrik, dok):
    import dataclasses
    import menilai.penilai as pn
    dok.path.write_bytes(b"%PDF")
    a = pn.kunci_segmentasi(dok, rubrik.versi(), "m", "t")
    asli = list(dok.blok)
    dok.blok[0], dok.blok[2] = dok.blok[2], dok.blok[0]  # urutan berubah, jumlah sama
    assert a != pn.kunci_segmentasi(dok, rubrik.versi(), "m", "t")
    dok.blok[:] = asli
    assert a == pn.kunci_segmentasi(dok, rubrik.versi(), "m", "t")
    dok.blok[0] = dataclasses.replace(asli[0], teks=(asli[0].teks or "") + "x")
    assert a != pn.kunci_segmentasi(dok, rubrik.versi(), "m", "t")


# --- effort vs nama model, kesalahan konfigurasi, pemeriksaan awal -------------

def _argv_effort(argv):
    return argv[argv.index("--effort") + 1] if "--effort" in argv else None


@pytest.mark.parametrize("model", ["gemini-4-hydrogen-high", "gemini-4-hydrogen-medium",
                                   "gemini-4-hydrogen-low", "gpt-oss-120b-medium"])
def test_model_yang_memuat_level_tidak_dikirimi_effort(butir, model):
    """agy menolak `--model gemini-4-hydrogen-high --effort medium` (level sudah ada di nama model)."""
    run = FakeRun(_env(_hasil()))
    _p(run).nilai(_req(butir, model=model))
    assert _argv_effort(run.calls[0][0]) is None


def test_model_tanpa_level_di_nama_memakai_effort_bawaan_medium(butir):
    run = FakeRun(_env(_hasil()))
    _p(run).nilai(_req(butir, model="claude-sonnet-4-6"))
    assert _argv_effort(run.calls[0][0]) == "medium"


def test_effort_eksplisit_selalu_dikirim(butir):
    run = FakeRun(_env(_hasil()))
    _p(run, effort="high").nilai(_req(butir, model="claude-sonnet-4-6"))
    assert _argv_effort(run.calls[0][0]) == "high"


def test_cache_tag_berbeda_untuk_effort_bawaan_dan_eksplisit():
    assert _p(FakeRun("{}"), effort="high").cache_tag != _p(FakeRun("{}")).cache_tag


class _RunStderr:
    """run palsu yang meniru agy exit 1 dengan pesan di stderr."""
    def __init__(self, stderr, rc=1, stdout=""):
        self.stderr, self.rc, self.stdout, self.calls = stderr, rc, stdout, []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        return SimpleNamespace(returncode=self.rc, stdout=self.stdout, stderr=self.stderr)


PESAN_KONFLIK = ('error: invalid model selection (--model "gemini-4-hydrogen-high" --effort '
                 '"medium"): --model gemini-4-hydrogen-high conflicts with --effort=medium')


def test_kesalahan_konfigurasi_model_tidak_diulang(butir):
    from menilai.penilai import AgyKonfigurasiError
    run = _RunStderr(PESAN_KONFLIK)
    slept = []
    with pytest.raises(AgyKonfigurasiError) as ei:
        AgyPenilai(run=run, sleep=slept.append).nilai(_req(butir))
    assert len(run.calls) == 1 and slept == []
    assert "conflicts with --effort=medium" in str(ei.value)  # pesan tidak terpotong


def test_konfigurasi_error_adalah_agy_error():
    from menilai.penilai import AgyKonfigurasiError
    assert issubclass(AgyKonfigurasiError, AgyError)


def test_kesalahan_konfigurasi_lewat_envelope_status_error_juga_tidak_diulang(butir):
    from menilai.penilai import AgyKonfigurasiError
    env = json.dumps({"status": "ERROR", "response": "", "error":
                      'invalid model selection (--model "x")'})
    run = _RunStderr("", rc=0, stdout=env)
    with pytest.raises(AgyKonfigurasiError):
        AgyPenilai(run=run, sleep=lambda s: None).nilai(_req(butir))
    assert len(run.calls) == 1


def test_cek_konfigurasi_sukses_tanpa_gambar_dan_skema():
    run = FakeRun(json.dumps({"status": "SUCCESS", "response": "ok",
                              "usage": {"total_tokens": 10}}))
    _p(run, model="gemini-4-hydrogen-high").cek_konfigurasi()
    argv = run.calls[0][0]
    assert "--model" in argv and argv[argv.index("--model") + 1] == "gemini-4-hydrogen-high"
    assert _argv_effort(argv) is None and "--json-schema" not in argv
    assert len(run.calls) == 1


def test_cek_konfigurasi_gagal_langsung_dengan_pesan_lengkap():
    from menilai.penilai import AgyKonfigurasiError
    run = _RunStderr(PESAN_KONFLIK)
    with pytest.raises(AgyKonfigurasiError, match="conflicts with"):
        AgyPenilai(model="gemini-4-hydrogen-high", effort="medium", run=run,
                   sleep=lambda s: None).cek_konfigurasi()
    assert len(run.calls) == 1


def test_cek_konfigurasi_tidak_terpasang():
    run = FakeRun(FileNotFoundError("agy"))
    with pytest.raises(AgyError):
        _p(run).cek_konfigurasi()


# --- jejak / log event --------------------------------------------------------

class _Rekam:
    """Jejak palsu: menampung event dalam list."""
    def __init__(self):
        self.events = []

    def catat(self, jenis, level="info", **kolom):
        self.events.append({"jenis": jenis, "level": level, **kolom})

    def jenis(self, j):
        return [e for e in self.events if e["jenis"] == j]


def _pj(run, jejak, **kw):
    return AgyPenilai(run=run, sleep=lambda s: None, jejak=jejak, **kw)


def test_panggilan_sukses_mencatat_mulai_dan_selesai_dengan_token_dan_durasi(butir):
    j = _Rekam()
    req = _req(butir)
    _pj(FakeRun(_env(_hasil(), tokens=777)), j).nilai(req)
    mulai, selesai = j.jenis("agy_mulai"), j.jenis("agy_selesai")
    assert len(mulai) == 1 and len(selesai) == 1
    assert mulai[0]["model"] == "gemini-4-hydrogen-low" and mulai[0]["percobaan"] == 1
    assert "effort" in mulai[0] and "konteks" in mulai[0] and "argv_tanpa_prompt" in mulai[0]
    assert selesai[0]["tokens"] == 777 and selesai[0]["durasi_ms"] >= 0
    assert selesai[0]["model"] == "gemini-4-hydrogen-low" and selesai[0]["percobaan"] == 1


def test_argv_di_log_tidak_memuat_teks_prompt(butir):
    j = _Rekam()
    kalimat = "Kalimat-unik-xyzzy-plugh yang tidak boleh bocor ke log"
    _pj(FakeRun(_env(_hasil())), j).nilai(_req(butir, teks=kalimat))
    argv = j.jenis("agy_mulai")[0]["argv_tanpa_prompt"]
    assert any(a.startswith("<prompt ") and a.endswith(" karakter>") for a in argv)
    assert kalimat not in repr(j.events) and "xyzzy" not in repr(j.events)


def test_konteks_dari_request_masuk_event(butir):
    j = _Rekam()
    req = _req(butir)
    req.konteks = "255150/1.2 laporan.pdf"
    _pj(FakeRun(_env(_hasil())), j).nilai(req)
    assert j.jenis("agy_mulai")[0]["konteks"] == "255150/1.2 laporan.pdf"
    assert j.jenis("agy_selesai")[0]["konteks"] == "255150/1.2 laporan.pdf"


def test_konteks_per_thread_tidak_bocor_antar_thread(butir):
    j = _Rekam()
    jalan = threading.Barrier(2)

    def lambat(argv, **kw):
        jalan.wait(timeout=5)  # kedua thread sedang di dalam panggilan bersamaan
        return FakeRun(_env(_hasil()))(argv, **kw)

    p = _pj(lambat, j)

    def kerja(label):
        req = _req(butir)
        req.konteks = label
        p.nilai(req)

    ts = [threading.Thread(target=kerja, args=(l,)) for l in ("A/1.1 a.pdf", "B/1.1 b.pdf")]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    assert sorted(e["konteks"] for e in j.jenis("agy_mulai")) == ["A/1.1 a.pdf", "B/1.1 b.pdf"]
    assert sorted(e["konteks"] for e in j.jenis("agy_selesai")) == ["A/1.1 a.pdf", "B/1.1 b.pdf"]


def test_segmentasi_konteks_nama_berkas(rubrik, dok):
    j = _Rekam()
    peta = {"butir": [{"id": "1.1", "blok": [0]}, {"id": "1.2", "blok": [2]}]}
    _pj(FakeRun(_env(peta)), j).segmentasi_peta(dok, rubrik)
    assert j.jenis("agy_mulai")[0]["konteks"] == "x.pdf"


def test_timeout_mencatat_retry_lalu_sukses(butir):
    j = _Rekam()
    run = FakeRun(subprocess.TimeoutExpired("agy", 1), _env(_hasil()))
    _pj(run, j).nilai(_req(butir))
    r = j.jenis("agy_retry")
    assert len(r) == 1 and r[0]["level"] == "warn"
    assert r[0]["alasan"] == "timeout" and r[0]["percobaan"] == 1 and r[0]["tunggu_s"] == 2.0
    assert "pesan" in r[0] and "stderr_tail" in r[0]
    assert [e["percobaan"] for e in j.jenis("agy_mulai")] == [1, 2]
    assert len(j.jenis("agy_selesai")) == 1


def test_exit_nonzero_mencatat_stderr_tail_maks_2000(butir):
    j = _Rekam()
    err = "A" * 3000 + "AKHIR"
    run = FakeRun((1, "", err), _env(_hasil()))
    _pj(run, j).nilai(_req(butir))
    r = j.jenis("agy_retry")[0]
    assert r["alasan"] == "exit" and len(r["stderr_tail"]) == 2000
    assert r["stderr_tail"].endswith("AKHIR")


def test_konfigurasi_ditolak_mencatat_agy_gagal_dengan_kelas(butir):
    from menilai.penilai import AgyKonfigurasiError
    j = _Rekam()
    with pytest.raises(AgyKonfigurasiError):
        _pj(FakeRun((2, "", PESAN_KONFLIK)), j).nilai(_req(butir))
    g = j.jenis("agy_gagal")
    assert len(g) == 1 and g[0]["level"] == "error"
    assert g[0]["kelas"] == "AgyKonfigurasiError" and "conflicts with" in g[0]["pesan"]
    assert g[0]["exit"] == 2 and "conflicts with" in g[0]["stderr_tail"]
    assert j.jenis("agy_retry") == []


def test_agy_error_setelah_retry_habis_mencatat_gagal(butir):
    j = _Rekam()
    with pytest.raises(AgyError):
        _pj(FakeRun((1, "", "boom")), j, retries=1).nilai(_req(butir))
    g = j.jenis("agy_gagal")
    assert len(g) == 1 and g[0]["kelas"] == "AgyError" and g[0]["exit"] == 1
    assert len(j.jenis("agy_retry")) == 1


def test_skema_tidak_valid_dua_kali_mencatat_gagal(butir):
    j = _Rekam()
    with pytest.raises(SkemaTidakValid):
        _pj(FakeRun(_env(response="bukan json", structured=False)), j).nilai(_req(butir))
    assert [e["alasan"] for e in j.jenis("agy_retry")] == ["skema"]
    g = j.jenis("agy_gagal")
    assert len(g) == 1 and g[0]["kelas"] == "SkemaTidakValid" and g[0]["level"] == "error"


def test_cek_konfigurasi_mencatat_agy_cek():
    j = _Rekam()
    run = FakeRun(json.dumps({"status": "SUCCESS", "response": "ok",
                              "usage": {"total_tokens": 10}}))
    _pj(run, j, model="gemini-4-hydrogen-high").cek_konfigurasi()
    c = j.jenis("agy_cek")
    assert len(c) == 1 and c[0]["hasil"] == "ok" and c[0]["model"] == "gemini-4-hydrogen-high"
    assert c[0]["durasi_ms"] >= 0
    j2 = _Rekam()
    with pytest.raises(AgyError):
        _pj(_RunStderr(PESAN_KONFLIK), j2).cek_konfigurasi()
    assert j2.jenis("agy_cek")[0]["hasil"] == "gagal"


def test_panggilan_lambat_memancarkan_detak_agy_menunggu_berkala(butir):
    j = _Rekam()
    inner = FakeRun(_env(_hasil()))

    def lambat(argv, **kw):
        time.sleep(0.3)
        return inner(argv, **kw)

    _pj(lambat, j, detak_s=0.05).nilai(_req(butir))
    w = j.jenis("agy_menunggu")
    assert len(w) >= 3
    d = [e["detik_berjalan"] for e in w]
    assert d == sorted(d) and d[0] < d[-1]
    assert all(e["model"] == "gemini-4-hydrogen-low" and "konteks" in e for e in w)


def test_panggilan_cepat_tidak_memancarkan_detak(butir):
    j = _Rekam()
    _pj(FakeRun(_env(_hasil())), j, detak_s=5).nilai(_req(butir))
    assert j.jenis("agy_menunggu") == []


def test_thread_detak_berhenti_setelah_panggilan_raise(butir):
    j = _Rekam()
    awal = set(threading.enumerate())

    def meledak(argv, **kw):
        time.sleep(0.15)
        raise subprocess.TimeoutExpired("agy", 1)

    with pytest.raises(AgyError):
        _pj(meledak, j, detak_s=0.05, retries=0).nilai(_req(butir))
    assert set(threading.enumerate()) <= awal  # tak ada thread baru yang tersisa


# --- privasi: keluaran model tidak boleh bocor ke event log -----------------
PENANDA = "RAHASIA-MAHASISWA-XYZ"


def _semua_teks(x):
    if isinstance(x, dict):
        return " ".join(_semua_teks(v) for v in x.values())
    if isinstance(x, (list, tuple)):
        return " ".join(_semua_teks(v) for v in x)
    return str(x)


def _tanpa_penanda(j, penanda=PENANDA):
    assert j.events
    assert penanda not in _semua_teks(j.events)


def test_respons_bukan_json_tidak_membocorkan_isi_ke_event(butir):
    j = _Rekam()
    run = FakeRun(_env(response=f"jawaban mahasiswa: {PENANDA} bukan json", structured=False))
    with pytest.raises(AgyError) as ei:
        _pj(run, j, retries=0).nilai(_req(butir))
    _tanpa_penanda(j)
    assert PENANDA not in str(ei.value)


@pytest.mark.parametrize("ubah", [
    lambda: _hasil(kriteria=[{"id": PENANDA, "terpenuhi": True, "catatan": "x"}]),
    lambda: _hasil(confidence=PENANDA),
    lambda: _hasil(confidence=[PENANDA]),
])
def test_json_tak_sesuai_skema_tidak_membocorkan_nilai_model(butir, ubah):
    j = _Rekam()
    run = FakeRun(_env(ubah()))
    with pytest.raises(AgyError) as ei:
        _pj(run, j, retries=0).nilai(_req(butir))
    _tanpa_penanda(j)
    assert PENANDA not in str(ei.value)


def test_segmentasi_tak_valid_tidak_membocorkan_nilai_model(rubrik, dok):
    for out in ({"butir": [{"id": PENANDA, "blok": [0]}]},
                {"butir": [{"id": "1.1", "blok": [PENANDA]}]}):
        j = _Rekam()
        with pytest.raises(SkemaTidakValid) as ei:
            _pj(FakeRun(_env(out)), j).segmentasi(dok, rubrik)
        _tanpa_penanda(j)
        assert PENANDA not in str(ei.value)


def test_keluaran_tak_bisa_diproses_hanya_menyebut_tipe_galat(butir, monkeypatch):
    import menilai.agy_runner as ar

    def meledak(raw, b):
        raise ValueError(f"nilai aneh {PENANDA}")
    monkeypatch.setattr(ar, "validasi_hasil", meledak)
    j = _Rekam()
    with pytest.raises(AgyError) as ei:
        _pj(FakeRun(_env(_hasil())), j, retries=0).nilai(_req(butir))
    _tanpa_penanda(j)
    assert PENANDA not in str(ei.value) and "ValueError" in str(ei.value)


# --- batas waktu: dipotong sebelum selesai menjawab ---------------------------

def _env_kosong(durasi):
    """agy 'berhasil' tapi tanpa jawaban karena dipotong --print-timeout."""
    return json.dumps({"status": "SUCCESS", "response": "", "duration_seconds": durasi,
                       "usage": {"total_tokens": 13100}})


def _print_timeout(argv):
    return argv[argv.index("--print-timeout") + 1]


def test_batas_waktu_bawaan_600_detik(butir):
    run = FakeRun(_env(_hasil()))
    _p(run).nilai(_req(butir))
    assert _print_timeout(run.calls[0][0]) == "600s"
    assert run.calls[0][1]["timeout"] == 615


def test_balasan_kosong_mendekati_batas_dikenali_waktu_habis_dan_diulang_lebih_lama(butir):
    jeda = []
    run = FakeRun(_env_kosong(184.0), _env(_hasil()))
    hasil = _p(run, sleep=jeda.append, timeout=180).nilai(_req(butir))
    assert hasil.feedback == "bagus"
    assert [_print_timeout(c[0]) for c in run.calls] == ["180s", "270s"]  # 180 x 1,5
    assert [c[1]["timeout"] for c in run.calls] == [195, 285]
    assert jeda == [2]


def test_dua_kali_waktu_habis_menjadi_agy_waktu_habis_dengan_pesan_jelas(butir):
    from menilai.penilai import AgyWaktuHabis
    run = FakeRun(_env_kosong(184.0), _env_kosong(274.0))  # kedua kali terpotong di batasnya
    with pytest.raises(AgyWaktuHabis) as ei:
        _p(run, timeout=180).nilai(_req(butir))
    assert len(run.calls) == 2  # hanya satu ulangan, bukan 4 percobaan
    pesan = str(ei.value)
    assert "180" in pesan and "270" in pesan and "batas waktu" in pesan
    assert "-medium" in pesan and "--timeout" in pesan  # saran perbaikan
    assert isinstance(ei.value, AgyError) and not isinstance(ei.value, SkemaTidakValid)


def test_subprocess_timeout_diperlakukan_sama_satu_ulangan_lebih_lama(butir):
    run = FakeRun(subprocess.TimeoutExpired("agy", 1), _env(_hasil()))
    _p(run, timeout=100).nilai(_req(butir))
    assert [_print_timeout(c[0]) for c in run.calls] == ["100s", "150s"]


def test_dua_kali_subprocess_timeout_agy_waktu_habis(butir):
    from menilai.penilai import AgyWaktuHabis
    run = FakeRun(subprocess.TimeoutExpired("agy", 1))
    with pytest.raises(AgyWaktuHabis):
        _p(run, timeout=100).nilai(_req(butir))
    assert len(run.calls) == 2


def test_waktu_habis_tanpa_ulangan_bila_retries_nol(butir):
    from menilai.penilai import AgyWaktuHabis
    run = FakeRun(_env_kosong(600.0))
    with pytest.raises(AgyWaktuHabis):
        _p(run, retries=0).nilai(_req(butir))
    assert len(run.calls) == 1


def test_batas_waktu_ulangan_dibatasi_900_detik(butir):
    run = FakeRun(_env_kosong(700.0), _env(_hasil()))
    _p(run, timeout=700).nilai(_req(butir))
    assert _print_timeout(run.calls[1][0]) == "900s"


def test_balasan_kosong_yang_cepat_bukan_waktu_habis(butir):
    """Kosong setelah 5 detik bukan karena batas waktu: tetap jalur 'respons kosong' (satu ulangan)."""
    run = FakeRun(_env_kosong(5.0))
    with pytest.raises(SkemaTidakValid, match="kosong"):
        _p(run, timeout=180).nilai(_req(butir))
    assert len(run.calls) == 2
    assert [_print_timeout(c[0]) for c in run.calls] == ["180s", "180s"]  # batas waktu tidak dinaikkan


def test_jawaban_valid_di_dekat_batas_tetap_diterima(butir):
    """Lambat tapi selesai (jawaban ada) tidak boleh dianggap waktu habis."""
    run = FakeRun(_env(_hasil()).replace('"usage"', '"duration_seconds": 179, "usage"'))
    assert _p(run, timeout=180).nilai(_req(butir)).feedback == "bagus"
    assert len(run.calls) == 1


# agy sungguhan saat terpotong: stderr "[agy] print timeout after Ns with turn in progress;
# returning partial output", envelope SUCCESS, response "" dan duration_seconds 0.
PESAN_POTONG = "[agy] print timeout after 180s with turn in progress; returning partial output"


class _RunBerurut:
    def __init__(self, *hasil):
        self.hasil, self.calls = list(hasil), []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        stdout, stderr = self.hasil.pop(0) if len(self.hasil) > 1 else self.hasil[0]
        return SimpleNamespace(returncode=0, stdout=stdout, stderr=stderr)


def test_pesan_print_timeout_di_stderr_dikenali_walau_durasi_di_envelope_nol(butir):
    potong = (_env_kosong(0), PESAN_POTONG)
    run = _RunBerurut(potong, (_env(_hasil()), ""))
    hasil = AgyPenilai(run=run, sleep=lambda s: None, timeout=180).nilai(_req(butir))
    assert hasil.feedback == "bagus"
    assert [_print_timeout(c[0]) for c in run.calls] == ["180s", "270s"]


def test_pesan_print_timeout_dengan_jawaban_parsial_tidak_dipercaya(butir):
    """Jawaban parsial (JSON terpotong) tidak boleh dinilai; ulangi dengan batas lebih panjang."""
    parsial = json.dumps({"status": "SUCCESS", "response": '{"kriteria": [{"id": "k1", "terp',
                          "duration_seconds": 0, "usage": {"total_tokens": 5}})
    run = _RunBerurut((parsial, PESAN_POTONG), (_env(_hasil()), ""))
    hasil = AgyPenilai(run=run, sleep=lambda s: None, timeout=180).nilai(_req(butir))
    assert hasil.feedback == "bagus"
    assert [_print_timeout(c[0]) for c in run.calls] == ["180s", "270s"]  # batas dinaikkan


def test_pesan_print_timeout_dua_kali_agy_waktu_habis(butir):
    from menilai.penilai import AgyWaktuHabis
    run = _RunBerurut((_env_kosong(0), PESAN_POTONG))
    with pytest.raises(AgyWaktuHabis):
        AgyPenilai(run=run, sleep=lambda s: None, timeout=180).nilai(_req(butir))
    assert len(run.calls) == 2


def test_stderr_biasa_tanpa_pesan_potong_tidak_dianggap_waktu_habis(butir):
    run = _RunBerurut((_env(_hasil()), "peringatan lain yang tidak berkaitan"))
    assert AgyPenilai(run=run, sleep=lambda s: None).nilai(_req(butir)).feedback == "bagus"
    assert len(run.calls) == 1
