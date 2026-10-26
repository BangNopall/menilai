"""Pemeriksaan folder laporan lokal (dipakai halaman Batch, konsol web, dan CLI); tanpa dependensi web."""
from __future__ import annotations

import os
from pathlib import Path

EKSTENSI = (".pdf", ".docx")
PESAN_UPLOAD = "Folder ini milik batch unggahan; lanjutkan batch itu dari halaman Batch."


class FolderTidakValid(ValueError):
    """Folder laporan ditolak; pesannya (bahasa Indonesia) siap ditampilkan ke pengguna."""


def periksa_folder_lokal(teks: str, data_dir: Path | None = None) -> Path:
    """Folder lokal yang sah -> path aslinya (resolve). Melempar ``FolderTidakValid`` dengan pesan.

    Aturan: path absolut (``~`` boleh); ``..`` dinormalisasi secara leksikal LEBIH DULU, lalu
    hasilnya yang diperiksa: harus ada, berupa folder, dan bukan symlink. Berkas .pdf/.docx di
    dalamnya yang berupa symlink harus menunjuk ke dalam folder itu sendiri. Symlink pada folder
    leluhur (mis. /tmp -> /private/tmp di macOS) dibiarkan; yang disimpan dan dinilai adalah
    path hasil resolve, jadi yang dicek sama dengan yang dipakai.

    ``data_dir`` (bila ada): folder di bawah ``<data_dir>/uploads`` ditolak karena milik batch unggahan
    (menghapus batch lain bisa ikut menghapus berkasnya)."""
    mentah = (teks or "").strip()
    if "\x00" in mentah:
        raise FolderTidakValid("Path folder tidak valid.")
    p = os.path.expanduser(mentah)
    if not os.path.isabs(p):
        raise FolderTidakValid("Tulis path lengkap folder, mulai dari / (atau ~).")
    normal = Path(os.path.normpath(p))
    if normal.is_symlink():
        raise FolderTidakValid(f"Folder {normal} adalah symlink. Pilih folder aslinya.")
    if not normal.exists():
        raise FolderTidakValid(f"Folder tidak ditemukan: {normal}")
    if not normal.is_dir():
        raise FolderTidakValid(f"Bukan folder: {normal}")
    try:
        asli = normal.resolve(strict=True)
        isi = sorted(asli.iterdir())
    except OSError:
        raise FolderTidakValid(f"Folder tidak bisa dibaca: {normal}")
    if data_dir is not None:
        try:
            if asli.is_relative_to((Path(data_dir) / "uploads").resolve()):
                raise FolderTidakValid(PESAN_UPLOAD)
        except OSError:
            pass
    keluar, ada = [], False
    for x in isi:
        if x.suffix.lower() not in EKSTENSI:
            continue
        if x.is_symlink():
            try:
                tujuan = x.resolve(strict=True)
            except OSError:
                keluar.append(x.name)
                continue
            if not tujuan.is_relative_to(asli):
                keluar.append(x.name)
                continue
        ada = ada or x.is_file()
    if keluar:
        raise FolderTidakValid("Folder berisi symlink ke luar folder: " + ", ".join(keluar[:5])
                               + ". Salin berkas aslinya ke folder ini.")
    if not ada:
        raise FolderTidakValid(f"Folder tidak berisi berkas .pdf atau .docx: {normal}")
    return asli
