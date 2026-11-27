"""Pytest configuration ensuring complete DB isolation from live production SQLite file."""

import os
import tempfile
from pathlib import Path

_tmp_dir = tempfile.mkdtemp(prefix="liq_ssd_test_")
_test_db_path = Path(_tmp_dir) / "test_liq_ssd.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_test_db_path.as_posix()}"
os.environ["PUBLIC_LIQ_WS_ENABLED"] = "false"
os.environ["PUBLIC_WS_MARKET_DATA_ENABLED"] = "false"
