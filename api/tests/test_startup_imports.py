import os
import subprocess
import sys
from pathlib import Path


def test_shared_finance_package_importable_right_after_startup():
    """Endpoints import finance_mcp directly; it must not depend on chat having run first."""
    api_dir = Path(__file__).resolve().parents[1]
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    code = "import src.main, finance_mcp.rules, finance_mcp.health"
    result = subprocess.run([sys.executable, '-c', code], cwd=api_dir, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
