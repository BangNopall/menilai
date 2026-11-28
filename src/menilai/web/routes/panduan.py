"""Halaman Panduan: alur kerja asisten dan penjelasan per halaman (statis, tanpa efek samping)."""
from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/panduan")
def halaman_panduan(request: Request):
    return request.app.state.render(request, "panduan.html")
