"""Build the offline x64 compiler from C and the V3 ARM object definitions."""
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
build = root / '.build'
objects = build / 'objects'
zig = Path(os.environ.get('SNOWYDAY_ZIG', root / '.tools/ziglang/zig.exe')).resolve()
env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(build/'zig-cache'), ZIG_LOCAL_CACHE_DIR=str(build/'zig-local'))
subprocess.run([sys.executable, 'build/freeze.py'], cwd=root, env=env, check=True)
out = build / 'snowyday-core.exe'
subprocess.run([zig, 'cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2', '-s',
                '-municode', '-I'+str(objects), 'core/engine.c', 'core/features.c',
                'core/controls.c', 'core/art.c', 'core/animations.c', '-lbcrypt', '-o', out],
               cwd=root, env=env, check=True)
subprocess.run([out, '--version'], check=True)
out.replace(root / 'core/snowyday-core.exe')
