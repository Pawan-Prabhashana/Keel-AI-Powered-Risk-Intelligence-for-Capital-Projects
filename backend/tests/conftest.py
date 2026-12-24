"""Pytest setup: make `backend/` importable so tests can use `repositories`.

The app is run from the backend directory (`python main.py`), so modules
import as `repositories.*` / `utils.*`. Tests get the same import root.
"""

import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)
