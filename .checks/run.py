#!/usr/bin/env python3
"""Run the complete Brasfoot Next database integrity & anti-duplicate test suite.

Usage:
  python3 .checks/run.py
  python3 -m unittest discover -s .checks -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


def main() -> int:
    checks_dir = Path(__file__).resolve().parent
    sys.path.insert(0, str(checks_dir))
    loader = unittest.TestLoader()
    suite = loader.discover(str(checks_dir), pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
