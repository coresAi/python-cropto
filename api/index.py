"""Vercel serverless function entrypoint.

Vercel's Python runtime serves the ASGI ``app`` exported here for every request
that reaches ``/api/index`` (see ``vercel.json``). The actual routes live in
``app/main.py`` so the same app runs under ``uvicorn`` locally.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import app  # noqa: E402

__all__ = ["app"]
