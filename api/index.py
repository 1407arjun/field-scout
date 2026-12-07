"""Vercel entry point: serves the FieldScout FastAPI app (backend/app/api.py) as one Python function.

vercel.json rewrites every path here, so /help, /sites, /admin, /demo, ... reach FastAPI unchanged.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.api import app  # noqa: E402,F401
