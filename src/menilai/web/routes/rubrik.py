from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter()


def _nomor(nilai: str | None) -> int | None:
    try:
        return int(nilai) if nilai is not None else None
    except ValueError:
        return None


@router.get("/rubrik")
def halaman_rubrik(request: Request):
    s = request.app.state
    q = request.query_params
    return s.render(request, "rubrik.html", rubrics=sorted(s.rubrics.items()),
                    bisa_ubah=s.rubrics_dir is not None,
                    disimpan=_nomor(q.get("disimpan")), ambang=_nomor(q.get("ambang")))
