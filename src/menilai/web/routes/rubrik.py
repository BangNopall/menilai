from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/rubrik")
def halaman_rubrik(request: Request):
    s = request.app.state
    return s.render(request, "rubrik.html", rubrics=sorted(s.rubrics.items()))
