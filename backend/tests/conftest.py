from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
backend_path = str(BACKEND_ROOT)
if sys.path[0] != backend_path:
    sys.path.insert(0, backend_path)
