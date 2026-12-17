"""Vercel entrypoint: the same WSGI app from bot/app.py, no rewrite needed."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.app import build_app  # noqa: E402

app = build_app()
