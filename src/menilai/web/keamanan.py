"""Pemeriksaan keamanan Web UI: host loopback, same-origin, nama berkas, header job."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from fastapi import HTTPException, Request

from menilai.web.umum import HOST_OK


def _host_ok(host: str) -> bool:
    """Host header tanpa port harus loopback (menangkis DNS rebinding)."""
    if host.startswith("["):
        nama = host[:host.find("]") + 1]
    else:
        nama = host.rsplit(":", 1)[0] if ":" in host else host
    return nama.lower() in HOST_OK



def _cek_origin(request: Request) -> None:
    """CSRF-lite: POST harus same-origin (Origin cocok dengan Host) atau tanpa Origin."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "permintaan lintas situs ditolak")
    if origin is None:
        return
    if origin == "null" or urlparse(origin).netloc != request.headers.get("host", ""):
        raise HTTPException(403, "origin tidak cocok")


def _nama_aman(nama: str | None) -> str | None:
    dasar = (nama or "").replace("\\", "/").rsplit("/", 1)[-1]
    dasar = re.sub(r"[^\w.\- ()]", "_", dasar).lstrip(". ").strip()
    if Path(dasar).suffix.lower() not in (".pdf", ".docx") or len(dasar) <= 4:
        return None
    return dasar[:150]


def wajib_header(request: Request) -> None:
    """Job hanya boleh dimulai dengan header `X-Menilai: 1` (form lintas situs tak bisa mengirimnya)."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if request.headers.get("x-menilai") != "1":
        raise HTTPException(403, "header X-Menilai: 1 wajib")
