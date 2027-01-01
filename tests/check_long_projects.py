"""Compatibility entry point for the native long-animation package checks."""
import os
from pathlib import Path
import sys
from native_packages import run

root = Path(__file__).resolve().parents[1]
projects = root / 'projects'
runtime = Path(next((x for x in sys.argv[1:] if not x.startswith('--')), root))
run(runtime.resolve(), Path(os.environ.get('SNOWYDAY_TEST_PROJECTS', projects)).resolve(), True)
