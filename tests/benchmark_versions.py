"""Compare extracted v2.0.x and v2.1.0 releases on the same local projects.

Run with paths to the two extracted runtimes and a directory of saved projects.
Each worker gets a fresh temporary data folder. No USB, installer or desktop UI.
"""
import argparse
from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import os
import re
import statistics
import subprocess
import tempfile
import time

from native_packages import Client, session, IMAGE, BOOT


@contextmanager
def previous(runtime, profile):
    data = profile / 'data'
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('SNOWYDAY_', 'PYTHON'))}
    env.update(SNOWYDAY_DATA_DIR=str(data), SNOWYDAY_BASE_DATA_DIR=str(data),
               SNOWYDAY_DESKTOP='1', SNOWYDAY_OUTPUT_DIR=str(profile / 'output'),
               SNOWYDAY_V3_IMAGE=str(runtime / 'firmware/ECHO NANO V3.0.0' / IMAGE))
    env['PATH'] = os.path.join(os.environ['SystemRoot'], 'System32')
    with subprocess.Popen([runtime / 'python/python.exe', '-B', runtime / 'editor/server.py',
                           '--no-browser', '--port', '0'], cwd=runtime, env=env,
                          creationflags=subprocess.CREATE_NO_WINDOW,
                          stdout=subprocess.PIPE, stdin=subprocess.DEVNULL) as proc:
        try:
            host = re.fullmatch(rb'SNOWYDAY http://127\.0\.0\.1:(\d+)', proc.stdout.readline().strip())
            if not host:
                raise RuntimeError('Previous build failed to start')
            api = Client(int(host[1]))
            yield api
            api.api('/api/shutdown', {})
            assert proc.wait(timeout=10) == 0
        finally:
            if proc.poll() is None:
                proc.terminate()


def measure(client, output, project):
    start = time.perf_counter()
    ticket = client.api('/api/build', project, 202)['id']
    while True:
        state = client.api('/api/jobs/' + ticket)
        if state['status'] == 'ready':
            break
        if state['status'] == 'failed' or time.perf_counter() - start > 200:
            raise RuntimeError(state['message'])
        time.sleep(0.02)
    elapsed = time.perf_counter() - start
    folder = output / ticket
    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
             for p in (folder / IMAGE, folder / BOOT) if p.is_file()}
    assert files[IMAGE] == state['manifest']['sha256']
    assert files.get(BOOT) == state['manifest'].get('externalBoot', {}).get('sha256')
    return elapsed, files


def compare(old, new, projects):
    with tempfile.TemporaryDirectory(prefix='snowyday-compare-') as tmp:
        roots = [Path(tmp) / version for version in ('old', 'new')]
        for folder in roots:
            folder.mkdir()
        with previous(old, roots[0]) as reference, session(new, roots[1]) as current:
            for file in ['SNOWYDAY-20FPS.snowyday', 'Boot-6702.snowyday']:
                project = json.loads((projects / file).read_bytes())
                timings = [[], []]
                for run in range(3):
                    hashes = [None, None]
                    for index in ([0, 1] if run % 2 == 0 else [1, 0]):
                        seconds, hashes[index] = measure((reference, current)[index], roots[index] / 'output', project)
                        timings[index].append(seconds)
                    assert hashes[0] == hashes[1], 'Firmware bytes differ for ' + file
                a, b = map(statistics.median, timings)
                print(json.dumps(dict(source=file, frames=len(project['intro']['frames']),
                      old_seconds=a, new_seconds=b, reduction_percent=100*(1-b/a),
                      samples=timings, identical=list(hashes[0]))), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('old', 'new', 'projects'):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    compare(args.old.resolve(), args.new.resolve(), args.projects.resolve())
