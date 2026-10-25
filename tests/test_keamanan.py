from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from menilai.penilai import FakePenilai
from menilai.rubrik import muat_semua
from menilai.store import Store
from menilai.web import create_app
from menilai.web.keamanan import wajib_header

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client(tmp_path):
    st = Store(tmp_path / "data" / "m.db")
    kerja = tmp_path / "data" / "kerja"
    kerja.mkdir(parents=True)
    app = create_app(st, muat_semua(ROOT / "rubrics"), kerja, lambda m: FakePenilai())
    return TestClient(app, base_url="http://127.0.0.1")


def _app_job():
    app = FastAPI()

    @app.post("/job", dependencies=[Depends(wajib_header)])
    def job():
        return {"ok": True}

    @app.get("/lihat", dependencies=[Depends(wajib_header)])
    def lihat():
        return {"ok": True}

    return TestClient(app, base_url="http://127.0.0.1")


def test_post_job_tanpa_header_403():
    c = _app_job()
    assert c.post("/job").status_code == 403
    assert c.get("/lihat").status_code == 200


def test_post_job_dengan_header_lolos_cek_header():
    assert _app_job().post("/job", headers={"X-Menilai": "1"}).status_code == 200


def test_host_bukan_loopback_400(client):
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400
    assert client.get("/").status_code == 200


def test_origin_lintas_situs_403(client):
    r = client.post("/batch", headers={"origin": "http://evil.example"}, data={"modul": "2"})
    assert r.status_code == 403
    r = client.post("/batch", headers={"sec-fetch-site": "cross-site"}, data={"modul": "2"})
    assert r.status_code == 403
