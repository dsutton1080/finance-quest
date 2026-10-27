import os
import sys
from pathlib import Path

import pytest

# Make `src` importable as a package without installing
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Set required env BEFORE any test imports config
os.environ.setdefault("PLAID_CLIENT_ID", "test-client-id")
os.environ.setdefault("PLAID_SECRET", "test-secret")
os.environ.setdefault("PLAID_ENV", "sandbox")
os.environ.setdefault("ALLOW_PRODUCTION_LINK", "0")
os.environ.setdefault("DB_PATH", "/tmp/finance-quest-test.db")


@pytest.fixture
def tmp_db(tmp_path):
    from src import db

    path = str(tmp_path / "finance-test.db")
    db.init_db(path)
    return path
