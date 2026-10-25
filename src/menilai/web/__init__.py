"""Web UI review (spec 5.8): FastAPI + Jinja2 + JS vanila, hanya 127.0.0.1, tanpa aset eksternal."""
from menilai.web.app import create_app
from menilai.web.umum import (MODEL_DEFAULT, MODEL_LAIN, PENJELASAN_FLAG, perintah_lanjut,
                              perlu_dicek, uvicorn_args)

__all__ = ["create_app", "uvicorn_args", "perintah_lanjut", "PENJELASAN_FLAG", "perlu_dicek",
           "MODEL_DEFAULT", "MODEL_LAIN"]
