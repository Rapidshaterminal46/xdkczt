"""Portable launcher used by the main workbench's AI decision process."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

for name, folder in {
    "TEMP": "tmp",
    "TMP": "tmp",
    "PIP_CACHE_DIR": "pip-cache",
    "TIKTOKEN_CACHE_DIR": "tiktoken",
    "HF_HOME": "huggingface",
    "XDG_CACHE_HOME": "cache",
}.items():
    target = LOCAL / folder
    target.mkdir(parents=True, exist_ok=True)
    os.environ[name] = str(target)

load_dotenv(ROOT / ".env", override=False)
os.environ.setdefault("TRADINGAGENTS_DEFAULT_TICKER", "SOL-USD")
os.environ["TRADINGAGENTS_RESULTS_DIR"] = str(LOCAL / "results")
os.environ["TRADINGAGENTS_CACHE_DIR"] = str(LOCAL / "cache")
os.environ["TRADINGAGENTS_MEMORY_LOG_PATH"] = str(LOCAL / "memory" / "trading_memory.md")

if sys.argv[1:] in ([], ["--sol"]):
    sys.path.insert(0, str(LOCAL))
    from sol_analysis import main

    raise SystemExit(main())

raise SystemExit("Only the --sol decision workflow is supported by this launcher.")
