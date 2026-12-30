"""Pytest bootstrap: point QuickShare at throwaway temp storage
before app.py is imported, so tests never touch real data."""

import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="quickshare-tests-")
os.environ["QUICKSHARE_DB"] = os.path.join(_TMP, "test.db")
os.environ["QUICKSHARE_UPLOADS"] = os.path.join(_TMP, "uploads")
os.environ["QUICKSHARE_BASE_URL"] = "http://localhost:5000"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
