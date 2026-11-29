"""Konstanta dan helper murni Web UI (dipakai app, router, dan re-ekspor di menilai.web)."""
from __future__ import annotations

import inspect
import math
import re
import shlex
import sys
from pathlib import Path

from menilai.jejak import TAMPIL_LIVE, format_baris
from menilai.kalibrasi import MIN_SAMPEL, RASIO_BERMASALAH
from menilai.store import FLAG_TAK_AMAN_MASSAL

HERE = Path(__file__).resolve().parent
STATUS_MASALAH = ("gagal-ingest", "modul-berbeda", "gagal-nilai", "sebagian")
EKSTENSI_GAMBAR = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
MODEL_DEFAULT = "gemini-4-hydrogen-medium"
MODEL_LAIN = "__lain__"  # nilai opsi "Model lain..." pada select model
CACHE_MODEL_DETIK = 60
CACHE_MODEL_GAGAL_DETIK = 10
_MODEL_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/\-]{0,79}$")
HOST_OK = {"localhost", "127.0.0.1", "[::1]"}
PESAN_TERPUTUS = "proses terhenti, lanjutkan dengan `{perintah}`"
STATUS_PERLU_DICEK = ("perlu_dicek", "menunggu")
# Menu yang halamannya belum dibuat: tampil nonaktif (tanpa href) sampai task-nya menyalakan flag ini.
# Menu yang tidak tercantum dianggap aktif.
FITUR_AKTIF: dict[str, bool] = {"tinjau": True, "kalibrasi": True, "sistem": True, "pengaturan": True}

# Penjelasan berbahasa biasa untuk flag yang dikeluarkan pipeline (merger.gabung dan
# Store.simpan_laporan untuk nim-ganda) serta kalibrasi-buruk yang dihitung saat dibaca.
# Flag lain tampil apa adanya tanpa penjelasan.
PENJELASAN_FLAG: dict[str, str] = {
    "tidak-terpetakan": "Jawaban untuk butir ini tidak ditemukan di laporan, jadi skornya 0 sampai diperiksa.",
    "mirip-tinggi": "Jawaban sangat mirip dengan laporan lain di batch ini. Skor tidak diubah; periksa kemungkinan salinan.",
    "tanpa-screenshot": "Butir praktik tanpa screenshot. Skor otomatis dibatasi sampai bukti gambar diperiksa.",
    "placeholder": "Jawaban tampak masih berisi teks templat atau isian kosong, bukan jawaban sendiri.",
    "confidence-rendah": "Penilai otomatis kurang yakin dengan skornya. Cocokkan jawaban dengan kriteria.",
    "konflik-heuristik": "Jawaban tampak seperti templat, tetapi penilai otomatis memberi skor tinggi. Salah satunya keliru.",
    "segmentasi-agy": "Judul soal tidak terbaca, jadi potongan jawaban ini ditentukan agy. Pastikan potongannya benar.",
    "agy-gagal": "Penilai otomatis gagal menilai butir ini. Isi skor sendiri atau nilai ulang batch.",
    "nim-ganda": "NIM yang sama muncul di lebih dari satu laporan di batch ini.",
    "kalibrasi-buruk": "Di batch ini skor otomatis butir ini rata-rata meleset lebih dari 20% bobot dari nilai buta "
                       "asisten. Skor tidak diubah; periksa sendiri sebelum menyetujui.",
}


# Label kata biasa dan penjelasan tiap nilai status, per pemilik (CONTEXT.md). Kode tetap dipakai di
# DB, ekspor, dan CLI; label hanya untuk tampilan. Daftar kodenya: store.STATUS_*.
LABEL_STATUS: dict[str, dict[str, tuple[str, str]]] = {
    "laporan": {
        "dinilai": ("dinilai", "Semua butir laporan ini sudah dinilai."),
        "sebagian": ("sebagian", "Ada butir yang belum dinilai karena penilai otomatis gagal. "
                                 "Lanjutkan batch atau isi skornya sendiri."),
        "gagal-ingest": ("gagal dibaca", "Berkas tidak bisa dibaca, jadi tidak ada butir yang dinilai."),
        "gagal-nilai": ("gagal dinilai", "Laporan terbaca, tetapi penilaiannya gagal seluruhnya."),
        "modul-berbeda": ("modul berbeda", "Laporan ini tampak milik modul lain, jadi tidak dinilai."),
    },
    "butir": {
        "otomatis": ("otomatis", "Skor dari penilai otomatis dan tidak ada flag."),
        "perlu_dicek": ("perlu dicek", "Ada flag pada butir ini. Periksa sebelum menyetujui."),
        "menunggu": ("menunggu", "Butir belum punya skor otomatis. Isi skor sendiri atau lanjutkan batch."),
    },
    "batch": {
        "berjalan": ("berjalan", "Batch sedang dinilai."),
        "selesai": ("selesai", "Semua laporan di batch sudah diproses."),
        "dibatalkan": ("dibatalkan", "Penilaian dihentikan sebelum semua laporan diproses."),
        "gagal": ("gagal", "Penilaian berhenti karena galat. Pesannya tertera di halaman batch."),
        "terputus": ("terputus", "Server berhenti saat batch berjalan. Lanjutkan dengan perintah di halaman batch."),
    },
    "job": {
        "berjalan": ("berjalan", "Pekerjaan latar sedang berjalan."),
        "selesai": ("selesai", "Pekerjaan latar selesai."),
        "dibatalkan": ("dibatalkan", "Pekerjaan dihentikan sebelum selesai."),
        "gagal": ("gagal", "Pekerjaan berhenti karena galat. Pesannya tertera di riwayat proses."),
        "terputus": ("terputus", "Server berhenti saat pekerjaan berjalan."),
    },
}


def _arti_status(pemilik: str) -> str:
    """Label di halaman, kode aslinya (untuk mencocokkan dengan ekspor dan CLI), dan artinya."""
    return " ".join(f"{lab} ({kode}): {pen}" if lab != kode else f"{kode}: {pen}"
                    for kode, (lab, pen) in LABEL_STATUS[pemilik].items())


# Teks bantuan per halaman, dipasang ke konteks template oleh `render` (makro di _bantuan.html).
# "istilah": kunci = istilah CONTEXT.md; "halaman": pengantar satu kalimat, langkah bernomor, dan
# anchor bagian halaman itu di /panduan.
BANTUAN: dict[str, dict] = {
    "halaman": {
        "beranda": {
            "pengantar": "Beranda mencatat semua batch penilaian dan menjadi tempat memulai yang baru. "
                         "Isi formulir Nilai laporan baru, lalu buka batch untuk meninjau butir yang perlu dicek.",
            "langkah": [
                "Pilih modul dan model di formulir Nilai laporan baru.",
                "Unggah laporan PDF atau DOCX, atau isi path folder di komputer ini.",
                "Tekan Mulai menilai dan tunggu batch selesai.",
                "Buka batch, lalu tinjau butir yang perlu dicek.",
                "Ekspor CSV atau XLSX setelah semua laporan lengkap.",
            ],
            "panduan": "beranda",
        },
        "tinjau": {
            "pengantar": "Tinjau menampilkan satu butir yang perlu keputusan Anda, bersama halaman PDF tempat jawabannya.",
            "langkah": [
                "Baca jawaban mahasiswa dan bukti per kriteria.",
                "Tekan Terima bila skor otomatis sudah benar.",
                "Atau ketik skor lalu tekan Override.",
                "Tekan Lewati untuk memutuskan nanti.",
            ],
            "panduan": "tinjau",
        },
        "detail": {
            "pengantar": "Detail laporan menampilkan PDF mahasiswa dan semua butirnya. Periksa skor tiap butir, lalu terima atau override.",
            "langkah": [
                "Pilih sebuah butir untuk melompat ke halaman jawabannya di PDF.",
                "Baca bukti per kriteria dan feedback.",
                "Tekan Terima bila skor otomatis sudah benar, atau ketik skor lalu Override.",
                "Pindah butir dengan j dan k, pindah laporan dengan n.",
            ],
            "panduan": "detail-laporan",
        },
        "tabel": {
            "pengantar": "Tabel batch menampilkan nilai semua laporan dalam batch ini, butir demi butir, dan menjadi tempat mengekspor.",
            "langkah": [
                "Cari laporan yang total-nya kosong atau yang berstatus bermasalah.",
                "Buka laporan itu, lalu isi skor atau setujui butir yang belum selesai.",
                "Tekan Ekspor CSV atau Ekspor XLSX setelah semua laporan lengkap.",
            ],
            "panduan": "tabel-ekspor",
        },
        "rubrik": {
            "pengantar": "Rubrik berisi butir dan bobot setiap modul. Tekan Ubah untuk mengubahnya; perubahan berlaku untuk batch berikutnya.",
            "langkah": [
                "Cari kartu modul yang dipakai batch Anda.",
                "Periksa bobot butir dan lencana bobot rapat.",
                "Tekan Ubah untuk membuka editor, lalu simpan setelah validasi lolos.",
                "Untuk modul baru, salin rubrik yang ada di bagian Modul baru.",
            ],
            "panduan": "rubrik",
        },
        "sistem": {
            "pengantar": "Sistem memeriksa yang dibutuhkan untuk menilai. Buka halaman ini dulu bila penilaian gagal dimulai.",
            "langkah": [
                "Periksa baris agy: harus terpasang dan sudah login.",
                "Pasang atau login sesuai petunjuk di bawah baris yang bertanda silang.",
                "Muat ulang halaman, atau tekan Periksa ulang daftar model.",
            ],
            "panduan": "sistem",
        },
        "pengaturan": {
            "pengantar": "Pengaturan menyimpan nilai bawaan untuk batch baru dan perintah di Konsol. Tekan Simpan setelah mengubahnya.",
            "langkah": [
                "Ubah model, jumlah proses paralel, batas waktu, atau mode tenang.",
                "Tekan Simpan. Batch yang sedang berjalan tidak berubah.",
                "Tekan Kembalikan bawaan untuk membuang semua perubahan.",
            ],
            "panduan": "pengaturan",
        },
        "konsol": {
            "pengantar": "Konsol menjalankan perintah MENILAI dari daftar tetap dan menampilkan lognya. Tidak ada shell.",
            "langkah": [
                "Pilih perintah, lalu isi argumennya.",
                "Tekan Jalankan dan ikuti log di panel Log.",
                "Pilih proses lama di Riwayat proses untuk membaca lognya.",
                "Tekan Batalkan untuk menghentikan proses yang sedang berjalan.",
            ],
            "panduan": "konsol",
        },
        "laci": {
            "pengantar": "Laci konsol menampilkan log proses tanpa meninggalkan halaman ini. Tekan ` untuk membuka atau menutupnya.",
            "langkah": [
                "Pilih proses dari daftar di kepala laci.",
                "Baca lognya di bawah. Tekan Batalkan bila proses masih berjalan.",
                "Buka Halaman Konsol untuk menjalankan perintah.",
            ],
            "panduan": "konsol",
        },
        "bandingkan": {
            "pengantar": "Bandingkan menampilkan dua jawaban yang mirip berdampingan. Periksa sendiri apakah salinan; skor tidak diubah.",
            "langkah": [
                "Baca jawaban sisi A dan sisi B.",
                "Buka laporan lengkap bila perlu, lalu terima atau override skornya di sana.",
                "Tekan Tukar sisi untuk melihat PDF laporan lawan di penampil.",
            ],
            "panduan": "bandingkan",
        },
        "kalibrasi": {
            "pengantar": "Kalibrasi mengukur seberapa jauh skor otomatis meleset dari penilaian Anda sendiri pada beberapa laporan sampel.",
            "langkah": [
                "Pilih batch, lalu tekan Pilih sampel.",
                "Buka tiap laporan sampel dan nilai butirnya tanpa melihat skor otomatis.",
                "Baca MAE per butir di bawah daftar sampel.",
                "Periksa butir yang bertanda bermasalah sebelum menyetujui skornya.",
            ],
            "panduan": "kalibrasi",
        },
        "nilai-buta": {
            "pengantar": "Layar ini meminta skor Anda sendiri untuk tiap butir. Nilai otomatis disembunyikan supaya tidak memengaruhi Anda.",
            "langkah": [
                "Baca butir dan jawabannya di PDF.",
                "Centang kriteria yang terpenuhi, atau isi skor sendiri.",
                "Tekan simpan di tiap butir. Menyimpan ulang menimpa nilai lama.",
                "Kembali ke Daftar sampel setelah semua butir terisi.",
            ],
            "panduan": "kalibrasi",
        },
    },
    "istilah": {
        "batch": ("Batch", "Satu kali penilaian sekumpulan laporan untuk satu modul."),
        "laporan": ("Laporan", "Satu berkas PDF atau DOCX milik satu mahasiswa di dalam batch."),
        "status-butir": ("Status butir", _arti_status("butir") + " Kolom Perlu dicek menghitung butir yang belum "
                         "Anda setujui."),
        "status-laporan": ("Status laporan", _arti_status("laporan") + " Kolom Bermasalah menghitung laporan yang "
                           "statusnya bukan dinilai atau yang punya alasan atau flag."),
        "status-batch": ("Status batch", _arti_status("batch")),
        "skor-otomatis": ("Skor otomatis", "Skor butir dari penilai otomatis, sebelum keputusan Anda."),
        "skor-akhir": ("Skor akhir", "Override bila ada, selain itu skor otomatis. Skor inilah yang diekspor."),
        "override": ("Override", "Skor atau feedback yang Anda tulis. Mengalahkan skor otomatis dan bertahan saat batch "
                                 "dinilai ulang."),
        "confidence": ("Confidence", "Tingkat yakin penilai otomatis terhadap skornya, 0 sampai 1. Butir di bawah "
                       "ambang_confidence rubrik modul ini berstatus perlu dicek. Setujui massal juga hanya menyentuh "
                       "butir yang confidence-nya mencapai ambang itu."),
        "disetujui": ("Disetujui", "Tanda bahwa Anda sudah memeriksa butir dan menerima skornya. Terima dan override "
                      "menandai butir disetujui. Butir yang disetujui keluar dari antrean. Tanda ini dihapus bila skor "
                      "otomatis berubah karena penilaian ulang."),
        "setujui-massal": ("Tidak ikut setujui massal", "Setujui massal melewati butir yang confidence-nya di bawah "
                           "ambang, yang berflag " + ", ".join(sorted(FLAG_TAK_AMAN_MASSAL)) + ", atau yang termasuk "
                           "butir kalibrasi-buruk. Butir itu harus Anda tinjau satu per satu."),
        "total-kosong": ("Total kosong dan total sementara", "Total laporan hanya terisi bila semua butirnya sudah punya skor dan tidak ada butir tidak terpetakan atau segmentasi-agy yang belum Anda tinjau. Selama syarat itu belum terpenuhi, total kosong dan jumlah butir yang sudah berskor tampil sebagai total sementara. Isi skor atau setujui butir itu untuk mendapat total lengkap."),
        "bobot-rapat": ("Bobot rapat", "Bobot butir hasil rapat asisten. Modul berlencana belum disahkan masih memakai "
                        "bobot bawaan, yang bisa berubah setelah rapat."),
        "ambang-confidence": ("Ambang confidence", "Batas confidence per modul, 0 sampai 1. Butir di bawah batas ini perlu dicek "
                              "dan tidak ikut setujui massal. Perubahan berlaku untuk batch berikutnya."),
        "gerbang-screenshot": ("Gerbang screenshot", "Batas skor butir praktik yang jawabannya tanpa screenshot, sebagai bagian dari "
                               "bobot butir (0,3 berarti paling tinggi 30%). Butirnya berflag tanpa-screenshot."),
        "agy": ("agy", "Antigravity CLI, penilai otomatis yang dipanggil MENILAI. Harus terpasang dan sudah login."),
        "libreoffice": ("LibreOffice", "Dipakai (perintah soffice) untuk mengubah laporan .docx menjadi PDF. Laporan .pdf "
                        "tidak membutuhkannya."),
        "model": ("Model bawaan", "Model agy yang menilai. Isian di form batch bisa menggantinya per batch."),
        "proses-paralel": ("Jumlah proses paralel", "Berapa laporan dinilai sekaligus, 1 sampai 16. Lebih banyak lebih cepat, "
                           "tetapi lebih cepat pula kena batas pemakaian agy."),
        "batas-waktu": ("Batas waktu per butir", "Lama maksimal menunggu agy untuk satu butir. Terlewati berarti butir menunggu "
                        "dan bisa dinilai ulang. Kosong berarti mengikuti serve --timeout."),
        "perintah-konsol": ("Perintah konsol", "Hanya perintah di daftar yang bisa dijalankan. Argumen diperiksa sebelum "
                            "dijalankan; shell bebas tidak ada."),
        "proses": ("Proses", "Satu perintah yang dijalankan dari web, dicatat di Riwayat proses dengan status job."),
        "kemiripan": ("Kemiripan teks", "Persen potongan lima kata yang sama di teks jawaban dua laporan. Ini sinyal untuk "
                      "diperiksa, bukan vonis. Skor tidak diubah."),
        "sisi": ("Sisi A dan sisi B", "A adalah laporan yang Anda buka, B laporan lawan yang paling mirip. Penampil PDF "
                 "hanya ada di sisi A; Tukar sisi membalik keduanya."),
        "sampel": ("Sampel kalibrasi", "Delapan laporan acak berstatus dinilai atau sebagian dari satu batch (semuanya bila "
                   "kurang dari delapan). Pilihan tersimpan per batch."),
        "nilai-buta": ("Nilai buta", "Skor yang Anda isi sendiri untuk satu butir tanpa melihat skor otomatis. Disimpan per "
                       "modul, NIM, dan butir; menyimpan ulang menimpa yang lama."),
        "mae": ("MAE", "Rata-rata selisih mutlak antara skor otomatis dan nilai buta untuk satu butir, dalam poin. Makin "
                "kecil makin dekat dengan penilaian Anda. Pembandingnya skor otomatis, bukan override."),
        "kalibrasi-buruk": ("Kalibrasi buruk", f"Butir yang MAE-nya lebih dari {RASIO_BERMASALAH:.0%} bobot butir dengan "
                            f"minimal {MIN_SAMPEL} nilai buta. Butir itu berflag kalibrasi-buruk di Tinjau dan tidak ikut "
                            "setujui massal. Skornya tidak diubah."),
        "indikator-kasar": ("Indikator kasar", "Rata-rata selisih antara skor baru yang Anda tulis dan skor otomatis lama, "
                            "dari override biasa (nilai buta tidak ikut). Menunjukkan arah meleset, bukan ukuran akurasi."),
        "n-sampel": ("n (jumlah nilai buta)", f"Sampel kecil hanya memberi gambaran kasar. Di bawah {MIN_SAMPEL} nilai buta "
                            "sebuah butir tidak pernah ditandai bermasalah. Anggap MAE sebagai petunjuk, bukan vonis."),
        "status-job": ("Status job", _arti_status("job") + " Pekerjaan latar di web."),
    },
}


def perlu_dicek(r: dict | None) -> bool:
    """Butir masih menunggu keputusan asisten: perlu_dicek/menunggu dan belum disetujui."""
    return bool(r) and r["status"] in STATUS_PERLU_DICEK and not r["disetujui"]


def perintah_lanjut(batch: dict, data_dir: Path | None = None) -> str:
    """Perintah CLI persis untuk melanjutkan batch ini."""
    folder = shlex.quote(batch["folder"]) if batch.get("folder") else "<FOLDER>"
    cmd = f"menilai grade {folder} --modul {batch['modul']} --batch {batch['id']}"
    if batch.get("model"):
        cmd += f" --model {shlex.quote(batch['model'])}"
    if batch.get("paksa"):
        cmd += " --paksa-modul"
    if data_dir is not None:
        cmd += f" --data-dir {shlex.quote(str(Path(data_dir).resolve()))}"
    return cmd


def uvicorn_args(port: int) -> dict:
    """Argumen uvicorn: selalu loopback."""
    return {"host": "127.0.0.1", "port": port}


def _bisa_float(s: str) -> float:
    v = float(s.strip().replace(",", "."))
    if not math.isfinite(v):
        raise ValueError
    return v


def _cetak_event(e: dict) -> None:
    """Baris live ke terminal server (gaya non-TTY seperti CLI: satu baris per event)."""
    if e.get("level") not in ("warn", "error") and e.get("jenis") not in TAMPIL_LIVE:
        return
    print(format_baris(e), file=sys.stderr, flush=True)


def _terima_jejak(factory) -> bool:
    """True bila factory menerima argumen kedua (jejak); factory lama satu argumen tetap jalan."""
    try:
        params = inspect.signature(factory).parameters.values()
    except (TypeError, ValueError):
        return False
    posisi = [p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    return len(posisi) >= 2 or any(p.kind == p.VAR_POSITIONAL for p in params)

