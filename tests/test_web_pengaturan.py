"""Task 19b: halaman Pengaturan (data/settings.json lewat web)."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from menilai import settings
from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Menilai": "1"}


@pytest.fixture
def env(tmp_path):
    rubrics = muat_semua(ROOT / "rubrics")
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    app = create_app(st, rubrics, kerja, lambda m: FakePenilai({}),
                     daftar_model=lambda: ["gemini-4-hydrogen-medium", "gemini-4-hydrogen-low"],
                     rubrics_dir=ROOT / "rubrics")
    return {"c": TestClient(app, base_url="http://localhost:8123"), "data": tmp_path / "data", "app": app}


def _berkas(env):
    p = env["data"] / settings.NAMA_BERKAS
    return p.read_text(encoding="utf-8") if p.exists() else None


def _post(env, **kw):
    isi = {"model": "gemini-4-hydrogen-low", "jobs": 2, "timeout": 600, "tenang": True}
    isi.update(kw)
    return env["c"].post("/pengaturan", json=isi, headers=H)


def test_get_menampilkan_nilai_tersimpan_dan_informasi(env):
    settings.simpan(env["data"], settings.Pengaturan(model="gemini-4-hydrogen-low", jobs=3, timeout=450, tenang=True))
    t = env["c"].get("/pengaturan").text
    assert 'name="jobs"' in t and re.search(r'name="jobs"[^>]*value="3"', t)
    assert re.search(r'name="timeout"[^>]*value="450"', t)
    assert re.search(r'name="tenang"[^>]*checked', t)
    assert re.search(r'<option value="gemini-4-hydrogen-low" selected', t)
    assert "Model lain" in t and "Kembalikan bawaan" in t
    assert str((env["data"]).resolve()) in t and "8123" in t and str(ROOT / "rubrics") in t
    assert "batch berikutnya" in t
    assert re.search(r'aria-current="page"[^>]*>\s*Pengaturan', t)


def test_get_tanpa_rubrics_dir_dan_model_tersimpan_di_luar_daftar(tmp_path):
    rubrics = muat_semua(ROOT / "rubrics")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    app = create_app(Store(tmp_path / "data" / "m.db"), rubrics, kerja, lambda m: FakePenilai({}),
                     daftar_model=lambda: ["a-1"])
    settings.simpan(tmp_path / "data", settings.Pengaturan(model="x-khusus"))
    t = TestClient(app, base_url="http://localhost").get("/pengaturan").text
    assert "tidak diketahui" in t
    assert re.search(r'name="model_lain"[^>]*value="x-khusus"', t)
    assert re.search(r'<option value="__lain__" selected', t)


def test_post_valid_menyimpan(env):
    r = _post(env)
    assert r.status_code == 200 and r.json()["ok"] is True
    assert r.json()["nilai"] == {"model": "gemini-4-hydrogen-low", "jobs": 2, "timeout": 600.0, "tenang": True}
    p = settings.muat(env["data"])
    assert (p.model, p.jobs, p.timeout, p.tenang) == ("gemini-4-hydrogen-low", 2, 600, True)


@pytest.mark.parametrize("kw,field", [
    ({"jobs": 99}, "jobs"), ({"jobs": 0}, "jobs"), ({"jobs": "abc"}, "jobs"), ({"jobs": 2.5}, "jobs"),
    ({"timeout": 5}, "timeout"), ({"timeout": 99999}, "timeout"), ({"timeout": "x"}, "timeout"),
    ({"model": "a; rm -rf /"}, "model"), ({"model": ""}, "model"), ({"model": "$(x)"}, "model"),
])
def test_post_tidak_valid_ditolak_dan_berkas_tidak_berubah(env, kw, field):
    awal = settings.Pengaturan(jobs=5)
    settings.simpan(env["data"], awal)
    sebelum = _berkas(env)
    r = _post(env, **kw)
    assert r.status_code == 400
    d = r.json()
    assert d["ok"] is False and field in d["galat"] and d["galat"][field]
    assert _berkas(env) == sebelum


def test_post_tidak_valid_tanpa_berkas_tidak_membuat_berkas(env):
    assert _post(env, jobs=99).status_code == 400
    assert _berkas(env) is None


def test_post_tanpa_header_403_dan_tidak_menyimpan(env):
    r = env["c"].post("/pengaturan", json={"model": "m", "jobs": 2, "timeout": 60, "tenang": False})
    assert r.status_code == 403 and _berkas(env) is None


def test_post_terlalu_besar_dan_bukan_json(env):
    assert env["c"].post("/pengaturan", content=b"x" * 20000, headers={**H, "Content-Type": "application/json"}).status_code == 413
    assert env["c"].post("/pengaturan", content=b"{rusak", headers={**H, "Content-Type": "application/json"}).status_code == 400
    assert env["c"].post("/pengaturan", json=[1, 2], headers=H).status_code == 400
    assert _berkas(env) is None


def test_model_lain_dari_json_dipangkas(env):
    r = _post(env, model="  model-baru-7  ")
    assert r.status_code == 200 and settings.muat(env["data"]).model == "model-baru-7"


def test_form_batch_memakai_pengaturan_tersimpan(env):
    _post(env, model="gemini-4-hydrogen-low", jobs=3, timeout=450, tenang=True)
    t = env["c"].get("/").text
    assert 'name="jobs" type="number" min="1" max="16" value="3"' in t
    assert 'value="450' in t
    assert re.search(r'<option value="gemini-4-hydrogen-low" selected', t)
    assert re.search(r'name="tenang" checked', t)


def test_kembalikan_bawaan(env):
    _post(env)
    b = settings.Pengaturan()
    r = _post(env, model=b.model, jobs=b.jobs, timeout=b.timeout, tenang=b.tenang)
    assert r.status_code == 200 and settings.muat(env["data"]) == b
    t = env["c"].get("/pengaturan").text
    assert "data-bawaan" in t and 'data-bawaan-model="gemini-4-hydrogen-medium"' in t


def test_menu_pengaturan_aktif_dan_palet(env):
    nav = re.search(r'<nav [^>]*aria-label="Menu utama"[^>]*>(.*?)</nav>', env["c"].get("/").text, re.S).group(1)
    assert re.search(r'<a [^>]*href="/pengaturan"', nav)
    assert "/pengaturan" in {h["href"] for h in env["c"].get("/api/cari").json()}


def test_pattern_model_valid_di_regexp_v_chrome():
    """Di mode /v, `\\-` di dalam kelas karakter tidak sah; hyphen harus di akhir tanpa escape."""
    import re
    from pathlib import Path
    akar = Path(__file__).resolve().parent.parent / "src/menilai/web/templates"
    for nama in ("pengaturan.html", "batch.html"):
        pola = re.findall(r'pattern="([^"]*)"', (akar / nama).read_text())
        assert pola, nama
        for p in pola:
            assert "\\-" not in p, (nama, p)
            assert re.fullmatch(p, "gemini-4-hydrogen:x/y_z")
            assert not re.fullmatch(p, "-awal")


# ---- I2: timeout kosong = ikuti serve --timeout ----
def test_post_timeout_kosong_disimpan_none(env):
    for nilai in ("", None, "  "):
        r = _post(env, timeout=nilai)
        assert r.status_code == 200 and r.json()["nilai"]["timeout"] is None
        assert settings.muat(env["data"]).timeout is None


def test_post_tanpa_kunci_timeout_none(env):
    isi = {"model": "m", "jobs": 2, "tenang": False}
    assert env["c"].post("/pengaturan", json=isi, headers=H).status_code == 200
    assert settings.muat(env["data"]).timeout is None


def test_halaman_pengaturan_timeout_kosong_dan_petunjuk(env):
    t = env["c"].get("/pengaturan").text
    m = re.search(r'<input[^>]*name="timeout"[^>]*>', t)
    assert m and 'value=""' in m.group(0) and "required" not in m.group(0)
    assert "ikuti `serve --timeout`" in t or "ikuti <code>serve --timeout</code>" in t
    assert 'data-bawaan-timeout=""' in t


def test_halaman_batch_timeout_kosong_placeholder_bawaan_server(env):
    t = env["c"].get("/").text
    m = re.search(r'<input[^>]*name="timeout"[^>]*>', t)
    assert m and 'value=""' in m.group(0) and 'placeholder="bawaan server"' in m.group(0)
