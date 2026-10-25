"""Halaman Sistem: status agy, PyMuPDF, LibreOffice, folder data, dan pemeriksaan rubrik."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from menilai import __version__, operasi
from menilai.web.keamanan import wajib_header

router = APIRouter()


def _cek(request: Request) -> dict:
    """Hasil cek_sistem; kegagalan apa pun dianggap agy tidak terpasang (halaman tidak boleh 500)."""
    try:
        info = operasi.cek_sistem()
    except Exception:
        info = {}
    return {"pymupdf": info.get("pymupdf"), "agy_terpasang": bool(info.get("agy_terpasang")),
            "agy_versi": info.get("agy_versi"), "login_ok": info.get("login_ok"),
            "model": list(info.get("model") or []), "soffice": bool(info.get("soffice"))}


@router.get("/sistem")
def halaman_sistem(request: Request):
    s = request.app.state
    return s.render(request, "sistem.html", info=_cek(request), versi=__version__,
                    data_dir=str(s.data_dir.resolve()), rubrik=operasi.cek_rubrik(s.rubrics))


@router.post("/sistem/segarkan", dependencies=[Depends(wajib_header)])
def segarkan(request: Request):
    request.app.state.segarkan_model()
    return Response(status_code=204)
