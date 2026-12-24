"""Compare the local Windows compiler with an unmodified 1.2.0 checkout.

Usage: python tests/compare_v1.py path/to/v1/src path/to/projects
Only reads the checkout and input projects. Results stay in temporary folders.
"""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'src'))
import firmware
import native_engine

reference = """
from pathlib import Path
import sys, json
sys.path.insert(0, sys.argv[1])
import firmware, external_boot
p = firmware.validate_project(json.loads(Path(sys.argv[2]).read_bytes()))
stock, candidate, changes, *_ = firmware.compose(p)
candidate.set_date(sys.argv[3])
candidate.finalize()
firmware.audit(stock, candidate, changes)
Path('reference.img').write_bytes(candidate.d)
if firmware.streams_boot(changes):
    external_boot.write_animation(p, Path('reference.bin'))
"""


def main(src, projects):
    if json.loads((src.parent/'electron/package.json').read_bytes())['version'] != '1.2.0':
        raise ValueError('The reference checkout must be SNOWYDAY 1.2.0.')
    inputs = sorted(projects.glob('*.snowyday'))
    if not inputs:
        raise ValueError('No saved projects to compare.')
    date = '20261228'
    for path in inputs:
        project = firmware.validate_project(json.loads(path.read_bytes()))
        if project['wideMenus']:
            raise ValueError('Choose existing v1 projects with Wide Menus off.')
        with tempfile.TemporaryDirectory(dir=root/'.build') as temp:
            folder = Path(temp)
            subprocess.run([sys.executable, '-B', '-c', reference, src, path, date], cwd=folder, check=True)
            report = native_engine.compile_project(project, folder, date)
            for old, new in [('reference.img', 'candidate.bin'), ('reference.bin', 'SNOWBOOT.BIN')]:
                a, b = folder/old, folder/new
                if a.exists() != b.exists() or (a.exists() and a.read_bytes() != b.read_bytes()):
                    raise ValueError(f'{path.name} output mismatch in {new}.')
            print('PASS', path.name, report['sha256'], report['frames'], flush=True)


if __name__ == '__main__':
    main(*(Path(value).resolve() for value in sys.argv[1:]))
